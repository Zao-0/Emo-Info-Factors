"""Resolve reviewed THS index identities to exact native exchange/code archive entries."""
from pathlib import Path
from zipfile import ZipFile
from html import unescape
import json
import re

import httpx
import numpy as np
import pandas as pd

from tools.market_history import DTYPE, OHLC, sha
from tools.market_history_sources import ROOT, SOURCE, dates
from tools.market_history_indices import CNI,request_json
from tools.market_history_universe import read_source
from workspace_paths import PROJECT_ROOT


CATALOG = PROJECT_ROOT / "data/info_factors/demo_20261026_20261125_single_scope_v8/noon_roster_catalog.parquet"
OFFICIAL = ROOT / "indices/index_bars.parquet"
VENUES = {"16":"SH","32":"SZ","144":"BJ"}
FORWARD_NOTICE = "https://www.cnindex.com.cn/zh_information/notices_news/2021/202107/t20210719_17406.html"


def cni_prices(raw,missing,calendar):
    """Require matching codes and issuer names; translate forwarded codes only with the official table."""
    raw.mkdir(exist_ok=True)
    notice=read_source(raw,"cni_forwarded_codes.html",FORWARD_NOTICE,"https://www.cnindex.com.cn/",{}).decode("utf8")
    aliases={}
    for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>",notice,re.I|re.S):
        cells=[unescape(re.sub(r"<[^>]+>","",s)).strip() for s in re.findall(r"<td\b[^>]*>(.*?)</td>",row,re.I|re.S)]
        if len(cells)==6 and cells[0].isdigit() and cells[2].isdigit():
            aliases[cells[0]]=(cells[1],cells[2])
    records,ids=[],[]
    with httpx.Client(timeout=20,follow_redirects=True,headers={"User-Agent":"Mozilla/5.0"}) as client:
        def history(code):
            file=raw/(code+".json")
            rec=file.with_suffix(".receipt.json")
            if not (rec.exists() and file.exists()):
                _,receipt=request_json(client,CNI,dict(indexCode=code,startDate=calendar[0],endDate=calendar[-1],frequency="day"),
                                       "https://www.cnindex.com.cn/",file)
                receipt["file"]=file.name
                rec.write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding="utf8")
            if sha(file)!=json.loads(rec.read_bytes())["sha256"]:
                raise ValueError("Changed issuer archive: "+str(file))
            obj=json.loads(file.read_bytes())
            data=obj["data"]
            if obj["code"]!=200 or data["indexCode"]!=code:
                raise ValueError("Issuer identity differs: "+code)
            return data
        for r in missing.itertuples():
            code,exchange=r.symbol.split(".")
            if exchange!="SZ":
                raise ValueError("Supplement only supports verified CNI securities")
            publisher=code
            dataset=history(code)
            if not dataset.get("data") and code in aliases:
                name,publisher=aliases[code]
                if name!=r.scope_name:
                    raise ValueError("Forwarding notice names a different security")
                dataset=history(publisher)
            if not dataset.get("data"):
                continue
            if r.scope_name not in (dataset["indexName"],dataset["indexEName"]):
                raise ValueError("Issuer name differs from reviewed scope: "+code)
            frame=pd.DataFrame(dataset["data"],columns=dataset["item"]).rename(columns={"timestamp":"trade_date"})
            if not frame.trade_date.is_unique or not set(frame.trade_date).issubset(calendar):
                raise ValueError("Invalid issuer session keys for "+code)
            prices=frame.reindex(columns=OHLC).apply(pd.to_numeric,errors="raise")
            for field in OHLC:
                prices.loc[prices[field].le(0),field]=np.nan
            if ((prices.low>prices[["open","close"]].min(axis=1))|(prices.high<prices[["open","close"]].max(axis=1))).any():
                raise ValueError("Issuer OHLC constraints violated for "+code)
            file="cni/"+publisher+".json"
            for day,values in zip(frame.trade_date,prices.to_dict("records")):
                if pd.notna(values["close"]):
                    records.append(dict(trade_date=day,symbol=r.symbol,**values,source_file=file,source="CNI",
                        source_code=publisher))
            ids.append(dict(symbol=r.symbol,quote_code=code,source_code=publisher,official_name=dataset["indexName"],
                            official_english_name=dataset["indexEName"],file=file,
                            match_basis="issuer_forwarding_notice" if publisher!=code else "identical_code_and_name"))
    return pd.DataFrame(records),pd.DataFrame(ids)


def build():
    out = ROOT / "index_coverage"
    out.mkdir(exist_ok=True)
    archive = SOURCE / "hsjday.zip"
    calendar = dates()
    by_day = {int(d.replace("-","")):d for d in calendar}
    catalog = pd.read_parquet(CATALOG).query("scope_type=='index'").copy()
    official = pd.read_parquet(OFFICIAL)
    if official.duplicated(["symbol","trade_date"]).any():
        raise ValueError("Duplicate benchmark rows")
    official_symbols = set(official.symbol)
    records,observations = [],[]
    with ZipFile(archive) as z:
        paths = {n.lower().replace(chr(92),"/"):n for n in z.namelist()}
        if len(paths)!=len(z.namelist()):
            raise ValueError("Duplicate zip member identity")
        for r in catalog.itertuples():
            market = VENUES[r.scope_id.partition(":")[0]]
            native = r.external_code
            symbol = f"{native}.{market}"
            rec = dict(scope_id=r.scope_id,scope_name=r.scope_name,quote_code=r.quote_code,symbol=symbol,
                       excluded=bool(r.globally_excluded or r.missing_index),zip_member=None,
                       tdx_sessions=0,rejected_sessions=0,official_sessions=0)
            records.append(rec)
            if rec["excluded"]:
                rec["status"] = "missing_index_excluded" if r.missing_index else "out_of_scope"
                continue
            if not (len(native)==6 and native.isascii() and native.isdigit()):
                raise ValueError("Eligible index without numeric external identity: "+r.scope_id)
            key = f"{market.lower()}/lday/{market.lower()}{native}.day"
            member = paths.get(key)
            rec["zip_member"] = member
            rec["status"] = "native_file_absent"
            if member is None:
                continue
            data = np.frombuffer(z.read(member),dtype=DTYPE)
            mask = (data["day"]>=min(by_day)) & (data["day"]<=max(by_day))
            period = data[mask]
            if len(period)!=len(np.unique(period["day"])) or not set(period["day"]).issubset(by_day):
                raise ValueError("Invalid date or duplicate in "+member)
            for p in period:
                op,hi,lo,cl = [int(p[field])/100.0 for field in OHLC]
                if not (lo>0 and lo<=min(op,cl) and max(op,cl)<=hi):
                    rec["rejected_sessions"]+=1
                    continue
                observations.append((by_day[int(p["day"])],symbol,op,hi,lo,cl,member))
                rec["tdx_sessions"]+=1
            rec["status"] = ("tdx_complete" if rec["tdx_sessions"]==len(calendar) else
                             "tdx_partial" if rec["tdx_sessions"] else "no_valid_prices_in_period")
    keys = ["trade_date","symbol"]
    vendor = pd.DataFrame(observations,columns=[*keys,*OHLC,"source_file"])
    coverage = pd.DataFrame(records)
    memberships = pd.read_parquet(CATALOG.with_name("noon_roster_daily.parquet"),
        filters=[("trade_date","=","2026-11-25")],columns=["scope_id","status","eligible"])
    coverage = coverage.merge(memberships.rename(columns={"status":"v8_roster_status_1125",
                                                          "eligible":"v8_roster_eligible_1125"}),
                              on="scope_id",how="left",validate="1:1")
    valid = coverage[~coverage.excluded]
    if not valid.symbol.is_unique or not official_symbols.issubset(valid.symbol):
        raise ValueError("Ambiguous code or official benchmark outside admitted catalog")
    comp = official[keys+OHLC].merge(vendor[keys+OHLC],how="left",on=keys,validate="1:1",suffixes=("_official","_tdx"))
    for field in OHLC:
        comp[field+"_error_points"] = comp[field+"_tdx"]-comp[field+"_official"]
        measured = comp.dropna(subset=[field+"_tdx"])
        if not (measured[field+"_tdx"]/measured[field+"_official"]).between(.98,1.02).all():
            raise ValueError(f"Native index price scale differs on {field}")
    if not {"000001.SH","399001.SZ"}.issubset(set(comp.loc[comp.close_tdx.notna(),"symbol"])):
        raise ValueError("Price scaling lacks exchange-official crosschecks")
    comp.to_csv(out/"benchmark_price_checks.csv",index=False,encoding="utf-8-sig")
    # The independently collected primary-source benchmarks take precedence for their common keys.
    extra = vendor[~vendor.symbol.isin(official_symbols)].assign(source="TDX_盘后日线")
    missing=valid[~valid.symbol.isin(official_symbols | set(vendor.symbol))]
    supplement, identities=cni_prices(out/"cni",missing,calendar)
    identities.to_csv(out/"cni_code_checks.csv",index=False,encoding="utf-8-sig")
    bars = pd.concat([extra,official[[*keys,*OHLC,"source_file","source"]],supplement],ignore_index=True)
    bars = bars.merge(valid[["symbol","scope_name","scope_id"]],on="symbol",validate="m:1").sort_values(keys)
    bars["source_code"] = bars.source_code.fillna(bars.symbol.str.split(".").str[0])
    bars["denomination"]=bars.symbol.map({"988006.SZ":"HKD","988106.SZ":"HKD","988007.SZ":"USD","988107.SZ":"USD"})
    bars["price_unit"]="native_index_points"
    if bars.duplicated(keys).any() or not set(bars.trade_date).issubset(calendar):
        raise ValueError("Duplicate index bars or out-of-period weekdays")
    coverage["official_sessions"] = coverage.symbol.map(official.groupby("symbol").size()).fillna(0).astype(int)
    coverage["cni_supplement_sessions"] = coverage.symbol.map(supplement.groupby("symbol").size()).fillna(0).astype(int)
    counts=bars.dropna(subset=OHLC).groupby("symbol").size()
    coverage["ohlc_sessions"]=coverage.symbol.map(counts).fillna(0).astype(int)
    coverage.loc[coverage.cni_supplement_sessions.gt(0),"status"]="official_cni_history"
    coverage["published_sessions"] = coverage.symbol.map(bars.groupby("symbol").size()).fillna(0).astype(int)
    coverage["all_sessions"] = coverage.published_sessions.eq(len(calendar))
    session_sets = bars.groupby("symbol").trade_date.agg(set).to_dict()
    coverage["missing_sessions"] = [None if row.excluded else ",".join(d for d in calendar if d not in session_sets.get(row.symbol,()))
                                    for row in coverage.itertuples()]
    coverage.to_csv(out/"scope_coverage.csv",index=False,encoding="utf-8-sig")
    bars.to_parquet(out/"index_bars.parquet",index=False,compression="zstd")
    errors = [s+"_error_points" for s in OHLC]
    compared = comp.dropna(subset=["close_tdx"])
    summary = dict(first=calendar[0],last=calendar[-1],sessions=len(calendar),catalog_size=len(coverage),
        excluded=int(coverage.excluded.sum()),eligible=len(valid),
        eligible_with_verified_roster_at_v8_end=int(valid.v8_roster_eligible_1125.fillna(False).sum()),
        native_matched=int(coverage.zip_member.notna().sum()),
        tdx_complete=int(coverage.tdx_sessions.eq(len(calendar)).sum()),complete=int(coverage.all_sessions.sum()),
        complete_ohlc=int(coverage.ohlc_sessions.eq(len(calendar)).sum()),cni_supplemental_symbols=len(identities),
        cni_supplemental_rows=len(supplement),
        symbols_with_bars=bars.symbol.nunique(),rows=len(bars),published_by_venue=bars.groupby(
                bars.symbol.str[-2:]).symbol.nunique().to_dict(),official_benchmarks=len(official_symbols),
        benchmark_crosscheck_rows=len(compared),compared_benchmarks=compared.symbol.nunique(),
        max_benchmark_abs_error_points={f:float(compared[f+"_error_points"].abs().max()) for f in OHLC},
        benchmark_rows_above_0_011_point_tolerance=int(compared[errors].abs().max(axis=1).gt(.011).sum()),
        unit="指数点，盘后收盘数据；原始通达信行情整数按100缩放。仅包含价格。",
        basis="按v8已核目录的原生市场及外部代码与通达信分区及文件名称精确配对。同标的优先采用编制方/交易所基准行情。指数行情不构成当时成分名单有效的证明。",
        currency_note="纯外汇与ETF未纳入。以港币/美元计价的创业板股票指数属于权益指数，保留目录中相应的发布方代码。",
        currency_source=FORWARD_NOTICE,
        sha256={str(p.relative_to(PROJECT_ROOT)):sha(p) for p in (CATALOG,OFFICIAL,archive,out/"index_bars.parquet",
                out/"scope_coverage.csv",out/"benchmark_price_checks.csv",out/"cni_code_checks.csv", *(out/"cni").glob("*"))})
    (out/"manifest.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2,default=int),encoding="utf8")
    return summary


if __name__=="__main__":
    print(json.dumps(build(),ensure_ascii=False,indent=2,default=int))
