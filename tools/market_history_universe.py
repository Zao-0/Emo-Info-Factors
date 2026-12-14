"""Build the historical ordinary-A equity denominator independently of available price bars."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import time

import pandas as pd
import requests

from workspace_paths import PROJECT_ROOT


BASE = PROJECT_ROOT / "data/info_factors/demo_20261026_20261125_single_scope_v8/stock_days.parquet"
OUT = PROJECT_ROOT / "data/market_history/research_20261026_20261127/universe"
CALENDAR = PROJECT_ROOT / "config/calendars/xshg-2019-2026.json"
DAYS = ("2026-11-26", "2026-11-27")
DIRECTORY_DATE = "20261130"
SSE = "https://yunhq.sse.com.cn:32042/v1/sh1/list/exchange/equity"
SZSE = "https://www.szse.cn/api/report/ShowReport"
BSE = "https://www.bse.cn/nqhqController/nqhq_en.do"
CNINFO = "https://www.cninfo.com.cn/new/ipoSpecialArea/queryIPOEvent"
CNINFO_BULLETINS = "https://static.cninfo.com.cn/finalpage"
NAME_NOTICES = (
    ("600251.SH","2026-11-10","新疆冠农",CNINFO_BULLETINS+"/2026-11-05/1225657297.PDF"),
    ("600962.SH","2026-11-25","国投电子",CNINFO_BULLETINS+"/2026-11-20/1225679418.PDF"),
    ("603595.SH","2026-11-26","东尼电子",CNINFO_BULLETINS+"/2026-11-25/1225686184.PDF"),
    ("603955.SH","2026-11-23","灵动股份",CNINFO_BULLETINS+"/2026-11-18/1225676227.PDF"),
    ("688053.SH","2026-11-11","思科瑞",CNINFO_BULLETINS+"/2026-11-10/1225663598.PDF"),
    ("688225.SH","2026-11-09","亚信集团",CNINFO_BULLETINS+"/2026-11-04/1225655820.PDF"),
    ("300670.SZ","2026-11-26","ST大烨",CNINFO_BULLETINS+"/2026-11-25/1225686832.PDF"),
    ("603398.SH","2026-11-30","ST沐邦",CNINFO_BULLETINS+"/2026-11-27/1225690857.PDF"),
    ("600381.SH","2026-11-30","青海春天",CNINFO_BULLETINS+"/2026-11-27/1225690996.PDF"),
)


def read_source(raw_dir, name, url, referer, params):
    path = raw_dir / name
    receipt = path.with_name(path.name + ".receipt.json")
    if path.is_file() and receipt.is_file():
        data = path.read_bytes()
        if json.loads(receipt.read_bytes())["sha256"] != sha256(data).hexdigest():
            raise ValueError(f"Changed historical source {path}")
        return data
    for attempt in range(3):
        try:
            r = requests.get(url, params=params, headers={"Referer":referer, "User-Agent":"Mozilla/5.0"},
                             timeout=(12,80))
            r.raise_for_status()
            data = r.content
            if name.endswith(".xlsx") and not data.startswith(b"PK"):
                raise ValueError("Expected an Excel report")
            if name.endswith(".pdf") and not data.startswith(b"%PDF"):
                raise ValueError("Expected the issuer's original PDF")
            if name.endswith(".json") and not isinstance(r.json(), dict):
                raise ValueError("Expected a JSON object")
            if name.endswith(".jsonp") and '"content":' not in r.text:
                raise ValueError("Expected the official Beijing board")
            break
        except (requests.RequestException, ValueError):
            if attempt == 2:
                raise
            time.sleep(2 * (attempt+1))
    path.write_bytes(data)
    receipt.write_text(json.dumps(dict(url=r.url, retrieved_at=datetime.now(timezone.utc).isoformat(),
                        sha256=sha256(data).hexdigest()),ensure_ascii=False,indent=2),encoding="utf-8")
    return data


def sse_roster(raw):
    payload = json.loads(read_source(raw, "sse_board.json", SSE, "https://www.sse.com.cn/",
                                     dict(select="code,name",begin=0,end=6000)))
    if str(payload["date"]) != DIRECTORY_DATE or len(payload["list"]) != payload["total"]:
        raise ValueError("Need the complete archived 11/30 Shanghai board")
    return {c+".SH":name for c,name in payload["list"] if c.startswith(("600","601","603","605","688"))}


def bse_roster(raw):
    rows = []
    page = 0
    while True:
        data = read_source(raw, f"bse_{page:02d}.jsonp", BSE, "https://www.bse.cn/nq/quotation.html",
                           dict(page=page,type_en='["B"]',sortfield="hqcjsl",sorttype="desc",xxfcbj_en="[2]",zqdm=""))
        payload = json.loads(data[data.index(b"(")+1:data.rindex(b")")])[0]
        if page==0:
            total = payload["totalElements"]
        if total != payload["totalElements"] or not payload["content"]:
            raise ValueError("Beijing board pagination changed")
        rows.extend(payload["content"])
        if len(rows)>=total:
            break
        page += 1
        time.sleep(0.4)
    if (len(rows)!=total or len({r["hqzqdm"] for r in rows})!=total
            or {r["hqjsrq"] for r in rows}!={DIRECTORY_DATE}):
        raise ValueError("Incomplete or mixed-date Beijing board")
    return {r["hqzqdm"]+".BJ":r["hqzqjc"] for r in rows}


def szse_roster(raw, day):
    data = read_source(raw, "szse_"+day+".xlsx", SZSE, "https://www.szse.cn/",
                       dict(SHOWTYPE="xlsx",CATALOGID="1815_stock_snapshot",TABKEY="tab1",
                            txtBeginDate=day,txtEndDate=day,random="0.1"))
    frame = pd.read_excel(BytesIO(data),dtype=str)
    if set(pd.to_datetime(frame["交易日期"]).dt.strftime("%Y-%m-%d"))!={day} or not frame["证券代码"].is_unique:
        raise ValueError("Shenzhen report contains duplicate symbols or unexpected dates")
    a = frame[frame["证券代码"].str.startswith(("00","30"))]
    return dict(zip(a["证券代码"]+".SZ",a["证券简称"]))


def build(out=OUT):
    raw = out / "evidence"
    raw.mkdir(parents=True, exist_ok=True)
    historical = pd.read_parquet(BASE,columns=["day","stock_id","symbol","stock_name","permanent_row_index"])
    historical = historical.rename(columns={"day":"trade_date"})
    historical["exchange"] = historical.symbol.str[-2:]
    historical["membership_basis"] = "v8_frozen_stock_day"
    historical["name_basis"] = "v8_reference_label"
    latest = historical[historical.trade_date.eq("2026-11-25")]
    notices = []
    for symbol,effective,name,url in NAME_NOTICES:
        filename=symbol+"_"+effective+".pdf"
        data=read_source(raw,filename,url,url.split("/")[0]+"//"+url.split("/")[2]+"/",{})
        notices.append(dict(symbol=symbol,effective_date=effective,stock_name=name,url=url,
                            source_file="evidence/"+filename,sha256=sha256(data).hexdigest()))
    delisting_notice=CNINFO_BULLETINS+"/2026-11-28/1225693063.PDF"
    read_source(raw,"688121.SH_delisting.pdf",delisting_notice,"https://www.cninfo.com.cn/",{})
    with ThreadPoolExecutor(2) as pool:
        sh_handle = pool.submit(sse_roster,raw)
        bj_handle = pool.submit(bse_roster,raw)
        sh,bj = sh_handle.result(), bj_handle.result()
    snapshots = []
    extras = []
    for day in DAYS:
        ipo = json.loads(read_source(raw,"cninfo_"+day+".json",CNINFO,"https://www.cninfo.com.cn/",dict(queryDate=day)))
        if ipo.get("listed")!=[]:
            raise ValueError("Issue-listing calendar requires event review for "+day)
        dated = szse_roster(raw,day)
        copy = latest.copy()
        copy["trade_date"] = day
        for exchange, source in (("SH",sh),("BJ",bj),("SZ",dated)):
            mask = copy.exchange.eq(exchange)
            expected = set(copy.loc[mask,"symbol"])
            if expected!=set(source):
                raise ValueError(f"Review {exchange} {day} differences: {sorted(expected^set(source))}")
            verified_day = day if exchange=="SZ" else "2026-11-30"
            copy.loc[mask,"membership_basis"] = ("dated_exchange_report" if exchange=="SZ" else
                                                 "v8_roster_reconciled_to_subsequent_exchange_board_and_ipo_calendar")
            if exchange=="SZ":
                copy.loc[mask,"stock_name"] = copy.loc[mask,"symbol"].map(source)
                copy.loc[mask,"name_basis"] = "dated_szse_report"
            if exchange=="SZ" or day==DAYS[0]:
                snapshots.extend(dict(exchange=exchange,source_date=verified_day,symbol=key,source_name=name)
                                 for key,name in source.items())
        for r in notices:
            if r["effective_date"]<=day:
                mask=copy.symbol.eq(r["symbol"])
                if not mask.any():
                    raise ValueError("Missing security in a reviewed name notice")
                copy.loc[mask,"stock_name"] = r["stock_name"]
                copy.loc[mask,"name_basis"] = r["source_file"]
        extras.append(copy)
    roster = pd.concat([historical,*extras],ignore_index=True).sort_values(["trade_date","symbol"])
    sessions = json.loads(CALENDAR.read_bytes())["sessions"]
    if (roster.duplicated(["trade_date","symbol"]).any() or roster.duplicated(["trade_date","stock_id"]).any()
            or sorted(roster.trade_date.unique())!=[d for d in sessions if "2026-10-26"<=d<=DAYS[-1]]):
        raise ValueError("Invalid stock-day universe")
    roster.to_parquet(out/"expected_stock_days.parquet",index=False,compression="zstd")
    pd.DataFrame(snapshots).to_parquet(out/"official_roster_checks.parquet",index=False,compression="zstd")
    pd.DataFrame(notices).to_csv(out/"issuer_name_notices.csv",index=False,encoding="utf-8-sig")
    counts = roster.groupby(["trade_date","exchange"]).size().unstack().reset_index()
    counts["total"] = counts[["SH","SZ","BJ"]].sum(axis=1)
    counts.to_csv(out/"daily_universe.csv",index=False,encoding="utf-8-sig")
    summary = dict(first=roster.trade_date.min(),last=roster.trade_date.max(),sessions=len(counts),
                   distinct_symbols=roster.symbol.nunique(),expected_stock_days=len(roster),
                   latest_counts=counts.iloc[-1].to_dict(),frozen_stock_days_sha256=sha256(BASE.read_bytes()).hexdigest(),
                   listing_checks={d:"CNINFO listed array empty" for d in DAYS},
                   announced_delisting={"symbol":"688121.SH","decision_date":"2026-11-27","effective_date":"2026-12-04",
                                        "source_url":delisting_notice,"source_file":"evidence/688121.SH_delisting.pdf",
                                        "kept_in_denominator_through":DAYS[-1]},
                   ordinary_sh_scope="主板普通A股及688科创股，排除B股及689009九号公司存托凭证。",
                   historical_basis="10/26至11/25复用v8股票身份。11/26和11/27深市逐代码核对交易所当日报表；沪京用11/25和两端之间的IPO事件与11/30官方完整代码表交叉验证。",
                   suspension_policy="在市停牌仍属于预期股票库。无行情不证明停牌或退出。",
                   names="v8名称是参考表标签。11/26–27逐项按已核更名公告及生效日更新，其余深圳取当日报表、沪京保留基准参考标签；独立核对表保留11/30时点简称。",
                   availability="官方补查归档采集时刻保存在逐文件receipt中。此处重建历史代码身份，不表示当时已实收该目录。",
                   expected_stock_days_sha256=sha256((out/"expected_stock_days.parquet").read_bytes()).hexdigest())
    (out/"validation.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2,default=int),encoding="utf-8")
    return summary


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=OUT)
    print(json.dumps(build(parser.parse_args().output),ensure_ascii=False,indent=2,default=int))
