"""Build dated, unadjusted A-share daily bars and independently reconcile expected stock-days."""
from datetime import datetime, timezone
from hashlib import file_digest
import json
from pathlib import Path
import re
from zipfile import ZipFile

import numpy as np
import openpyxl
import pandas as pd

from tools.market_history_sources import BEGIN, END, ROOT, SOURCE, SH_CHECK, dates
from tools.reference_data.acquire import equity_symbol


KEY = ["trade_date","symbol"]
OHLC = ["open","high","low","close"]
VALUES = OHLC+["volume","amount"]
TDX = "通达信盘后日线"
SZSE = "深交所个股日行情"
OTHER_SECURITIES = {
    "821014.BJ":("公司债券","25川商01","https://www.bseinfo.net/disclosure/select_stop/200026969.html"),
    "899050.BJ":("指数","北证50","https://www.csindex.com.cn/#/indices/family/detail?indexCode=899050"),
    "899601.BJ":("指数","北证专精特新","https://www.bse.cn/important_news/200026188.html"),
}
DTYPE = np.dtype([(k,"<u4") for k in ["day",*OHLC]]+[("amount","<f4"),("volume","<u4"),("reserved","<u4")])


def sha(path):
    with path.open("rb") as f:
        return file_digest(f,"sha256").hexdigest()


def tdx_quotes():
    archive=SOURCE/"hsjday.zip"
    sessions={int(d.replace("-","")):d for d in dates()}
    rows=[]
    with ZipFile(archive) as z:
        for member in z.infolist():
            filename=member.filename.replace(chr(92),"/").lower()
            m=re.fullmatch(r"(sh|sz|bj)/lday/\1(\d{6})\.day",filename)
            if not m:
                continue
            ex,code=m.groups()
            symbol=equity_symbol(code)
            if symbol!=f"{code}.{ex.upper()}":
                continue
            data=np.frombuffer(z.read(member),dtype=DTYPE)
            period=data[(data["day"]>=min(sessions)) & (data["day"]<=max(sessions))]
            for r in period:
                day=sessions.get(int(r["day"]))
                if day is None:
                    raise ValueError(f"Non-session quote {symbol} {r['day']}")
                rows.append((day,symbol,*(int(r[k])/100 for k in OHLC),int(r["volume"]),
                             float(r["amount"]),member.filename))
    return pd.DataFrame(rows,columns=KEY+VALUES+["source_ref"]).set_index(KEY,verify_integrity=True).sort_index()


def szse_quotes():
    def number(value):
        return pd.to_numeric(str(value).replace(",",""),errors="coerce")
    packed=SOURCE/"szse_daily_reports.parquet"
    receipt=SOURCE/"szse_daily_reports.json"
    hashes={f.name:sha(f) for f in sorted(SOURCE.glob("szse_*.xlsx"))}
    if len(hashes)!=len(dates()):
        raise ValueError("Missing dated Shenzhen reports")
    if packed.is_file() and receipt.is_file():
        prior=json.loads(receipt.read_bytes())
        if prior["workbooks"]==hashes and prior["parquet_sha256"]==sha(packed):
            return pd.read_parquet(packed).set_index(KEY,verify_integrity=True).sort_index()
    rows=[]
    for day in dates():
        path=SOURCE/f"szse_{day.replace('-','')}.xlsx"
        book=openpyxl.load_workbook(path,read_only=True,data_only=True)
        sheet=book.active
        sheet.reset_dimensions()
        contents=iter(sheet.values)
        header=next(contents)
        if not {"证券代码","交易日期","今收","前收","成交量(万股)","成交金额(万元)"}.issubset(header):
            raise ValueError(f"Unknown Shenzhen report format {day}")
        for values in contents:
            q=dict(zip(header,values))
            sym=equity_symbol(q.get("证券代码"))
            if not sym or not sym.endswith(".SZ"):
                continue
            if str(q["交易日期"])[:10]!=day:
                raise ValueError(f"Unexpected date for {sym} in {path.name}")
            rows.append((day,sym,*(number(q[k]) for k in ("开盘","最高","最低","今收")),
                         number(q["成交量(万股)"])*10000,number(q["成交金额(万元)"])*10000,
                         number(q["前收"]),path.name))
        book.close()
    frame=pd.DataFrame(rows,columns=KEY+VALUES+["pre_close","source_ref"])
    frame.to_parquet(packed,index=False,compression="zstd")
    receipt.write_text(json.dumps(dict(workbooks=hashes,parquet_sha256=sha(packed)),indent=2),encoding="utf8")
    return frame.set_index(KEY,verify_integrity=True).sort_index()


def suspension_evidence():
    rows=[]
    for day in dates():
        path=SOURCE/f"suspension_{day}.json"
        for item in json.loads(path.read_bytes())["result"]["data"] or []:
            start=item.get("SUSPEND_START_TIME")
            end=item.get("SUSPEND_END_TIME")
            if not start or start>day+" 09:30:00" or (end and end<day+" 15:00:00"):
                continue
            rows.append((day,item.get("SECUCODE"),path.name,str(item.get("SUSPEND_REASON",""))))
    return pd.DataFrame(rows,columns=KEY+["notice_ref","notice_reason"]).drop_duplicates(KEY).set_index(KEY)


def valid(frame):
    prices=frame[OHLC]
    return (np.isfinite(frame[VALUES]).all(axis=1) & prices.gt(0).all(axis=1)
            & frame.high.ge(prices.max(axis=1)) & frame.low.le(prices.min(axis=1))
            & frame.volume.gt(0) & frame.amount.gt(0))


def sh_crosscheck(bars):
    samples=[]
    for code in SH_CHECK:
        path=SOURCE/f"sohu_{code}.json"
        response=json.loads(path.read_bytes().decode("gb18030"))[0]
        if response["code"]!="cn_"+code:
            raise ValueError(f"Incorrect issuer in {path.name}")
        for r in response["hq"]:
            samples.append((r[0],code+".SH",*(float(r[i]) for i in (1,6,5,2)),float(r[7])*100,float(r[8])*10000))
    witness=pd.DataFrame(samples,columns=KEY+VALUES).set_index(KEY)
    paired=bars.loc[witness.index,VALUES].subtract(witness).abs()
    ratios=bars.loc[witness.index,["volume","amount"]]/witness[["volume","amount"]]
    if not ratios.median().between(.98,1.02).all():
        raise ValueError("Shanghai source quantity scale failed independent sample check")
    return dict(stock_days=len(paired),mismatched_stock_days=int(paired[OHLC].gt(.005).any(axis=1).sum()),
                median_volume_ratio=float(ratios.volume.median()),median_amount_ratio=float(ratios.amount.median()))


def write_parquet(frame, name):
    out=ROOT/name
    tmp=out.with_suffix(".parquet.tmp")
    frame.to_parquet(tmp,index=False,compression="zstd")
    tmp.replace(out)


def build():
    expected=pd.read_parquet(ROOT/"universe/expected_stock_days.parquet")
    expected["trade_date"]=pd.to_datetime(expected.trade_date).dt.strftime("%Y-%m-%d")
    base=expected.set_index(KEY,verify_integrity=True).sort_index()
    if sorted(set(expected.trade_date))!=dates():
        raise ValueError("Expected universe omits research sessions")
    vendor=tdx_quotes()
    sz=szse_quotes()
    bj=pd.read_parquet(ROOT/"beijing/bars.parquet")
    bj["trade_date"]=pd.to_datetime(bj.trade_date).dt.strftime("%Y-%m-%d")
    bj=bj.set_index(KEY,verify_integrity=True).sort_index()
    if not bj.index.get_level_values("symbol").str.endswith(".BJ").all():
        raise ValueError("Unexpected exchange in Beijing table")
    outside=[]
    for label,frame in ((TDX,vendor),(SZSE,sz),("北交所",bj)):
        extra=frame[valid(frame)].index.difference(base.index).to_frame(index=False)
        extra["source"]=label
        outside.append(extra)
    exclusions=pd.concat(outside,ignore_index=True)
    for i,col in enumerate(("证券类型","名称","核验依据")):
        exclusions[col]=exclusions.symbol.map({code:record[i] for code,record in OTHER_SECURITIES.items()})
    exclusions.to_csv(ROOT/"名单外有成交记录.csv",index=False,encoding="utf-8-sig")
    quote=vendor.reindex(base.index).copy()
    raw_state=quote.volume.copy()
    quote["source"]=TDX
    quote["pre_close"]=np.nan
    szp=sz.reindex(base.index)
    pair=valid(quote)&valid(szp)
    dif=(quote[OHLC]-szp[OHLC]).abs()
    disagrees=pair & dif.gt(.005).any(axis=1)
    quote.loc[disagrees,OHLC]=szp.loc[disagrees,OHLC]
    quote.loc[disagrees,"source"]=TDX+"；深交所核定价格"
    quote.loc[disagrees,"source_ref"]+=" | "+szp.loc[disagrees,"source_ref"]
    quote.loc[szp.pre_close.gt(0),"pre_close"]=szp.pre_close
    fill=~valid(quote)&valid(szp)
    quote.loc[fill,VALUES+["source_ref"]]=szp.loc[fill,VALUES+["source_ref"]]
    quote.loc[fill,"source"]=SZSE
    bj_valid=bj[valid(bj)].index.intersection(base.index)
    bj_pair=quote.loc[bj_valid]
    bj_pair=bj_pair[valid(bj_pair)]
    bj_diff=bj_pair[OHLC].subtract(bj.loc[bj_pair.index,OHLC]).abs().gt(.005).any(axis=1)
    bj_fields=[k for k in VALUES+["source","source_ref","pre_close"] if k in bj]
    quote.loc[bj_valid,bj_fields]=bj.loc[bj_valid,bj_fields]
    notices=suspension_evidence().reindex(base.index)
    traded=valid(quote)
    status=base[["stock_id"]].join(notices)
    status["status"]="缺行情待核"
    no_trade=szp.volume.eq(0) & szp.amount.eq(0)
    if len(bj):
        no_trade |= bj.volume.eq(0).reindex(base.index,fill_value=False) & bj.amount.eq(0).reindex(base.index,fill_value=False)
    status.loc[no_trade,"status"]="交易所记录无成交"
    status.loc[status.notice_ref.notna(),"status"]="已核全日停牌"
    status.loc[traded,"status"]="有成交日线"
    status["tdx_reported_volume"]=raw_state
    status["exchange"]=base.index.get_level_values("symbol").str[-2:]
    collision=traded & notices.notice_ref.notna()
    status["positive_bar_and_suspension_notice"]=collision
    if collision.any():
        status.loc[collision,"status"]="行情与停牌记录待复核"
    bars=quote[traded & ~collision].join(base[["stock_id"]]).copy()
    if not np.allclose(bars.volume,bars.volume.round(),atol=0.001,rtol=0):
        raise ValueError("Non-integer share count")
    bars["volume"]=bars.volume.round().astype("int64")
    exchange_totals=pd.concat([sz[["volume","amount"]],bj.loc[bj.source.eq("bse_official_daily_kline"),["volume","amount"]]])
    bars=bars.join(exchange_totals.rename(columns={"volume":"exchange_reported_volume","amount":"exchange_reported_amount"}))
    bars["data_version"]="v2"
    bars["fetched_at"]=datetime.now(timezone.utc)
    bars["available_at"]=bars["fetched_at"]
    status=status.reset_index()
    write_parquet(bars.reset_index(),"daily_bars.parquet")
    write_parquet(status,"stock_day_status.parquet")
    status[status.status.ne("有成交日线")].to_csv(ROOT/"无成交或待核股日.csv",index=False,encoding="utf-8-sig")
    groups=status.groupby(["trade_date","exchange","status"]).size().unstack(fill_value=0)
    groups["预期股数"]=groups.sum(axis=1)
    groups.to_csv(ROOT/"每日行情覆盖.csv",encoding="utf-8-sig")
    return dict(expected=len(base),stocks=int(expected.symbol.nunique()),sessions=len(dates()),bars=len(bars),
                dispositions=status.status.value_counts().to_dict(),
                last_day=status.loc[status.trade_date.eq(END),"status"].value_counts().to_dict(),
                valid_outside_universe_rows=int(len(pd.concat(outside).drop_duplicates(KEY))),
                unclassified_outside_universe_rows=int(exclusions[exclusions["证券类型"].isna()].drop_duplicates(KEY).shape[0]),
                szse_ohlc_compared=int(pair.sum()),szse_ohlc_corrected=int(disagrees.sum()),szse_gap_fills=int(fill.sum()),
                beijing_ohlc_compared=len(bj_pair),beijing_ohlc_differences=int(bj_diff.sum()),
                sh_crosscheck=sh_crosscheck(bars))


if __name__=="__main__":
    result=build()
    (ROOT/"stock_validation.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf8")
    print(json.dumps(result,ensure_ascii=False,indent=2))
