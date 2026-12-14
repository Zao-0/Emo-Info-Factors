"""Review long trading halts, intraday halts and delisting transition dates in the research month."""
from datetime import datetime, timezone
from io import BytesIO
import json
from pathlib import Path
import re
from zipfile import ZipFile

import httpx
import numpy as np
import pandas as pd
from pypdf import PdfReader

from tools.market_history import DTYPE, KEY, OHLC, sha, suspension_evidence
from tools.market_history_sources import BEGIN, END, ROOT, SOURCE


DEST=ROOT/"halt_review"
NOTICES={
    "002717_halt":("002717.SZ","2026-10-13","https://static.cninfo.com.cn/finalpage/2026-10-13/1225602315.PDF","开市起停牌"),
    "002717_decision":("002717.SZ","2026-11-27","https://www.szse.cn/disclosure/notice/company/t20261127_624120.html","不进入退市整理期"),
    "688121_halt":("688121.SH","2026-11-13","https://static.cninfo.com.cn/finalpage/2026-11-13/1225669558.PDF","公司股票已于2026年10月29日起停牌"),
    "688121_decision":("688121.SH","2026-11-27","https://www.sse.com.cn/disclosure/announcement/listing/stock/c/c_20261127_10839297.shtml","不进入退市整理期交易"),
    "688496_halt":("688496.SH","2026-09-11","https://static.cninfo.com.cn/finalpage/2026-09-11/1225558617.PDF","开市起停牌"),
    "002731_delist":("002731.SZ","2026-11-13","https://disc.static.szse.cn/download/disc/disk03/finalpage/2026-11-13/f0878011-459d-4e1b-88c4-4f50876ae48f.PDF","最后交易日期为2026年11月12日"),
    "301139_delist":("301139.SZ","2026-10-28","https://static.cninfo.com.cn/finalpage/2026-10-28/1225629444.PDF","最后交易日期为2026年10月27日"),
}
HALTED={"002717.SZ":"2026-10-13","688121.SH":"2026-10-29","688496.SH":"2026-09-11"}
DELISTED={"002731.SZ":"2026-11-13","301139.SZ":"2026-10-28"}


def capture(client,url,path):
    receipt_file=path.with_suffix(path.suffix+".receipt.json")
    if path.is_file() and receipt_file.is_file():
        receipt=json.loads(receipt_file.read_bytes())
        if receipt["url"]==url and receipt["sha256"]==sha(path):
            return path.read_bytes()
    r=client.get(url)
    r.raise_for_status()
    if path.suffix==".pdf" and not r.content.startswith(b"%PDF"):
        raise ValueError("Official PDF unavailable at "+url)
    path.write_bytes(r.content)
    receipt=dict(url=url,captured_at=datetime.now(timezone.utc).isoformat(),sha256=sha(path))
    receipt_file.write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding="utf8")
    return r.content


def notices(client):
    out=[]
    for name,(symbol,publication,url,proof) in NOTICES.items():
        path=DEST/"source"/(name+(".pdf" if url.lower().endswith("pdf") else ".html"))
        blob=capture(client,url,path)
        if path.suffix==".pdf":
            body="".join(page.extract_text() or "" for page in PdfReader(BytesIO(blob)).pages)
        else:
            body=re.sub(r"<[^>]*>","",blob.decode("utf8"))
        if proof not in re.sub(r"\s+","",body):
            raise ValueError("Evidence excerpt differed in "+name)
        out.append(dict(document=name,symbol=symbol,published_date=publication,excerpt=proof,url=url,
                        source_file="source/"+path.name,sha256=sha(path)))
    return pd.DataFrame(out)


def alternative_shanghai(client,expected):
    # The terminal 3 traded days before the October 29 halt are retained by both vendors.
    url="https://q.stock.sohu.com/hisHq?code=cn_688121&start=20261026&end=20261127&stat=0&order=A&period=d&rt=json"
    p=DEST/"source/sohu_688121.json"
    body=json.loads(capture(client,url,p).decode("gb18030"))[0]
    if body["code"]!="cn_688121":
        raise ValueError("Wrong Sohu identity")
    sina=capture(client,"https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData?symbol=sh688121&scale=240&ma=no&datalen=80",DEST/"source/sina_688121.json")
    independent={v["day"]:v for v in json.loads(sina)}
    out=[]
    for v in body["hq"]:
        q=dict(zip(OHLC,map(float,[v[1],v[6],v[5],v[2]])))
        second=independent[v[0]]
        if any(val!=float(second[k]) for k,val in q.items()):
            raise ValueError("Unconfirmed Shanghai pre-halt OHLC")
        volume=int(second["volume"])
        if abs(int(v[7])*100-volume)>100:
            raise ValueError("Shanghai pre-halt sources disagree on volume")
        out.append(dict(trade_date=v[0],symbol="688121.SH",**q,volume=volume,amount=round(float(v[8])*1e4,2),
                        price_source="Sohu/Sina",volume_source="Sina shares",amount_source="Sohu 0.01万元",
                        source_ref="halt_review/source/sohu_688121.json | halt_review/source/sina_688121.json"))
    if set(r["trade_date"] for r in out)!=set(expected):
        raise ValueError("Dates of Shanghai pre-halt bars differ")
    return out


def delisted_prices(client,universe):
    # Reuse the saved daily official files. The exchange rounds quantity to 0.01 万股.
    from openpyxl import load_workbook
    out=[]
    scopes=universe[universe.symbol.isin(DELISTED)]
    for day,records in scopes.groupby("trade_date"):
        path=SOURCE/f"szse_{day.replace('-','')}.xlsx"
        book=load_workbook(path,read_only=True,data_only=True)
        try:
            sheet=book.active
            sheet.reset_dimensions()
            it=iter(sheet.values)
            names=next(it)
            wanted=set(records.symbol)
            for row in it:
                rec=dict(zip(names,row))
                symbol=str(rec["证券代码"])+".SZ"
                if symbol not in wanted:
                    continue
                def number(name):
                    return float(str(rec[name]).replace(",",""))
                out.append(dict(trade_date=day,symbol=symbol,open=number("开盘"),high=number("最高"),low=number("最低"),
                       close=number("今收"),volume=round(number("成交量(万股)")*1e4),amount=round(number("成交金额(万元)")*1e4,2),
                       price_source="SZSE",volume_source="SZSE 0.01万股",amount_source="SZSE 0.01万元",
                       source_ref="source/"+path.name))
                wanted.remove(symbol)
                if not wanted:
                    break
            if wanted:
                raise ValueError("Missing traded stock in official file: "+str(wanted))
        finally:
            book.close()
    return out


def package_check(bars):
    path=SOURCE/"hsjday.zip"
    if not path.is_file():
        return "awaiting_complete_zip"
    rows=[]
    with ZipFile(path) as z:
        # Inspect instrument members even if a future archive no longer carries a removed symbol.
        names={s.replace("\\","/").lower():s for s in z.namelist()}
        for sym,group in bars.groupby("symbol"):
            code,mkt=sym.lower().split(".")
            member=names.get(f"{mkt}/lday/{mkt}{code}.day")
            values=np.frombuffer(z.read(member),dtype=DTYPE) if member else np.empty(0,dtype=DTYPE)
            lookup={str(x["day"]):x for x in values}
            for r in group.itertuples():
                q=lookup.get(r.trade_date.replace("-",""))
                rows.append(dict(symbol=sym,trade_date=r.trade_date,member=member,quoted_in_zip=q is not None,
                                 exact_ohlc=all(abs(q[k]/100-getattr(r,k))<0.00001 for k in OHLC) if q is not None else None))
    frame=pd.DataFrame(rows)
    frame.to_csv(DEST/"zip_vs_historical_sources.csv",encoding="utf-8-sig",index=False)
    return dict(checked=len(frame),present=int(frame.quoted_in_zip.sum()),absent=int((~frame.quoted_in_zip).sum()))


def build():
    (DEST/"source").mkdir(parents=True,exist_ok=True)
    universe=pd.read_parquet(ROOT/"universe/expected_stock_days.parquet")
    with httpx.Client(timeout=25,follow_redirects=True,headers={"User-Agent":"Mozilla/5.0"}) as client:
        ledger=notices(client)
        ledger.to_csv(DEST/"official_notices.csv",index=False,encoding="utf-8-sig")
        expected=universe.loc[(universe.symbol=="688121.SH") & (universe.trade_date<HALTED["688121.SH"]),"trade_date"]
        rows=alternative_shanghai(client,expected)+delisted_prices(client,universe)
    bars=pd.DataFrame(rows).sort_values(KEY)
    if bars.duplicated(KEY).any() or not bars.volume.gt(0).all() or not bars.amount.gt(0).all():
        raise ValueError("Invalid pre-delisting daily bars")
    bars.to_parquet(DEST/"fallback_bars.parquet",index=False)
    evidence=suspension_evidence().reset_index()
    instances=[]
    for symbol,start in HALTED.items():
        expected=universe[(universe.symbol==symbol)&(universe.trade_date>=start)][KEY]
        covered=expected.merge(evidence,on=KEY,how="left",validate="1:1")
        covered["halt_start"]=start
        covered["interval_evidence"]=symbol[:6]+"_halt"
        covered["termination_decision_date"]="2026-11-27" if symbol!="688496.SH" else None
        covered["delisted_during_window"]=False
        instances.append(covered)
    instances=pd.concat(instances).sort_values(KEY)
    instances.to_parquet(DEST/"verified_long_halt_days.parquet",index=False)
    bse=pd.read_parquet(ROOT/"beijing/bars.parquet").copy()
    bse["trade_date"]=pd.to_datetime(bse.trade_date).dt.strftime("%Y-%m-%d")
    bkeys=set(map(tuple,universe.loc[universe.exchange=="BJ",KEY].to_numpy()))
    actual=set(map(tuple,bse.loc[bse.volume.gt(0),KEY].to_numpy()))
    j=bse.loc[(bse.symbol=="920309.BJ") & (bse.trade_date=="2026-11-17")].iloc[0]
    summary=dict(period=[BEGIN,END],price_rows=len(bars),expected_before_delisting=dict(universe[universe.symbol.isin(DELISTED)].symbol.value_counts()),
                 delisting_dates=DELISTED,confirmed_long_halts=int(len(instances)),halt_in_daily_notice=int(instances.notice_ref.notna().sum()),
                 bse_expected=len(bkeys),bse_confirmed_traded=len(bkeys&actual),bse_unconfirmed=len(bkeys-actual),
                 intraday_bse_example={"symbol":"920309.BJ","trade_date":"2026-11-17","volume":int(j.volume),"close":float(j.close)},
                 tdx_package_check=package_check(bars))
    (DEST/"summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2,default=int),encoding="utf8")
    return summary


if __name__=="__main__":
    print(build())
