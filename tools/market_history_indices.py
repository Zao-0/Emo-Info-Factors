"""Archive and verify the project's eight CNEquity benchmarks plus the BSE 50."""
from datetime import date, datetime
from hashlib import sha256
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep
from zoneinfo import ZoneInfo

import httpx
import pandas as pd
from cnequity.adapters.tdx_protocol.client import INDEX_SYMBOLS, fetch_index_bars

from workspace_paths import PROJECT_ROOT


CALENDAR = PROJECT_ROOT / "config/calendars/xshg-2019-2026.json"
SINA = "https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData"
CSI = "https://www.csindex.com.cn/csindex-home/perf/index-perf"
CNI = "http://hq.cnindex.com.cn/market/market/getIndexDailyDataWithDataFormat"
PRICES = ["open", "high", "low", "close"]
KEYS = ["trade_date","symbol"]
SYMBOLS = [f"{code}.{exchange}" for code, exchange in INDEX_SYMBOLS] + ["899050.BJ"]


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def now():
    return datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(timespec="seconds")


def request_json(client, url, params, referrer, file):
    for attempt in range(3):
        try:
            response = client.get(url, params=params, headers={"Referer":referrer})
            response.raise_for_status()
            data = response.json()
            break
        except (httpx.HTTPError, ValueError):
            if attempt==2:
                raise
            sleep(1+attempt)
    file.write_bytes(response.content)
    return data,dict(file="raw/"+file.name,sha256=digest(file),url=str(response.url),captured_at=now())


def official(client, symbol, start, end, raw):
    code,exchange = symbol.split(".")
    if exchange=="SZ":
        source = "CNI"
        url,referrer=CNI,"https://www.cnindex.com.cn/"
        params=dict(indexCode=code,startDate=start,endDate=end,frequency="day")
    else:
        source = "CSI"
        url,referrer=CSI,"https://www.csindex.com.cn/"
        params=dict(indexCode=code,startDate=start.replace("-",""),endDate=end.replace("-",""))
    obj,receipt=request_json(client,url,params,referrer,raw/f"{source}_{symbol}.json")
    if str(obj["code"])!="200":
        raise ValueError(f"{source} request failed: {symbol}")
    if source=="CNI":
        body=obj["data"]
        if body["indexCode"]!=code:
            raise ValueError("CNI index code mismatch")
        frame=pd.DataFrame(body["data"],columns=body["item"]).rename(columns={"timestamp":"trade_date"})
        frame["index_name"]=body["indexName"]
        # The provider quotes constituent turnover in 亿元 and volume in 万手.
        frame["volume_shares"]=(frame.volume.astype(float)*1_000_000).round().astype("int64")
        frame["amount_yuan"]=(frame.amount.astype(float)*100_000_000).round().astype("int64")
    else:
        frame=pd.DataFrame(obj["data"])
        if set(frame.indexCode)!={code}:
            raise ValueError("CSI index code mismatch")
        frame["trade_date"]=pd.to_datetime(frame.tradeDate,format="%Y%m%d").dt.strftime("%Y-%m-%d")
        frame["index_name"]=frame.indexNameCn
        frame["volume_shares"]=frame.tradingVol.astype("int64")
        frame["amount_yuan"]=(frame.tradingValue.astype(float)*100_000_000).round().astype("int64")
    frame["symbol"]=symbol
    frame["asset_type"]="index"
    frame["source"]=source
    frame["source_file"]=receipt["file"]
    frame["retrieved_at"]=receipt["captured_at"]
    return frame[KEYS+["index_name","asset_type"]+PRICES+["volume_shares","amount_yuan","source","source_file","retrieved_at"]],receipt


def verify(root):
    manifest=json.loads((root/"manifest.json").read_bytes())
    for name,checksum in manifest["files"].items():
        if digest(root/name)!=checksum:
            raise ValueError(f"Hash mismatch: {name}")
    daily=pd.read_parquet(root/"index_bars.parquet")
    checks=pd.read_parquet(root/"price_crosscheck.parquet")
    expected={(d,s) for d in json.loads(CALENDAR.read_bytes())["sessions"]
              if manifest["start"]<=d<=manifest["end"] for s in SYMBOLS}
    for frame in (daily,checks):
        if set(frame[KEYS].itertuples(index=False,name=None))!=expected or frame.duplicated(KEYS).any():
            raise ValueError("Daily index coverage differs from trading calendar or scope")
    if (daily[PRICES+["volume_shares","amount_yuan"]].isna().any().any() or
            (daily[PRICES+["volume_shares","amount_yuan"]]<=0).any().any() or
            (daily.low>daily[["open","close"]].min(axis=1)).any() or
            (daily.high<daily[["open","close"]].max(axis=1)).any()):
        raise ValueError("Invalid OHLC or turnover")
    if checks[[f"{f}_abs_diff" for f in PRICES]].isna().any().any():
        raise ValueError("Missing independent OHLC comparison")
    return manifest


def build(output,start,end):
    if output.exists():
        existing=verify(output)
        if (existing["start"],existing["end"])!=(start,end):
            raise ValueError("Existing release has different period")
        return existing
    output.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=output.parent,prefix=".index_history_") as tmp:
        result=Path(tmp)/"publish"
        raw=result/"raw"
        raw.mkdir(parents=True)
        frames,receipts=[],[]
        with httpx.Client(timeout=18,follow_redirects=True,headers={"User-Agent":"Mozilla/5.0"}) as client:
            for symbol in SYMBOLS:
                frame,receipt=official(client,symbol,start,end,raw)
                frames.append(frame)
                receipts.append(receipt)
            # Size the request to reach the requested start on later reruns.
            lookback=(datetime.now(ZoneInfo("Asia/Shanghai")).date()-date.fromisoformat(start)).days+7
            bse,receipt=request_json(client,SINA,dict(symbol="bj899050",scale=240,ma="no",datalen=lookback),
                                     "https://finance.sina.com.cn/",raw/"sina_899050.BJ.json")
            receipts.append(receipt)
        daily=pd.concat(frames,ignore_index=True).sort_values(KEYS)
        daily.to_parquet(result/"index_bars.parquet",index=False,compression="zstd")
        bse=pd.DataFrame(bse).rename(columns={"day":"trade_date"})
        bse=bse[bse.trade_date.between(start,end)].assign(symbol="899050.BJ",validation_source="Sina")
        tdx=fetch_index_bars(date.fromisoformat(start),date.fromisoformat(end),allow_mock=False,backfill=True).to_pandas()
        tdx.to_parquet(raw/"tdx_cnequity_response.parquet",index=False)
        receipts.append(dict(file="raw/tdx_cnequity_response.parquet",sha256=digest(raw/"tdx_cnequity_response.parquet"),
                             url="tdx_protocol via cnequity.adapters.tdx_protocol.client.fetch_index_bars",
                             captured_at=now(),format="decoded adapter response"))
        tdx["trade_date"]=tdx.trade_date.astype(str)
        paired=pd.concat([tdx.assign(validation_source="CNEquity TDX"),bse])[KEYS+["validation_source"]+PRICES]
        paired[PRICES]=paired[PRICES].astype(float)
        paired=daily[KEYS+PRICES].merge(paired,on=KEYS,how="left",validate="1:1",suffixes=("_official","_second"))
        for f in PRICES:
            paired[f+"_abs_diff"]=(paired[f+"_official"].astype(float)-paired[f+"_second"].astype(float)).abs().round(6)
        paired.to_parquet(result/"price_crosscheck.parquet",index=False,compression="zstd")
        manifest=dict(start=start,end=end,sessions=daily.trade_date.nunique(),symbols=SYMBOLS,rows=len(daily),
                      instrument_type="cash market index; scoped separately from equity codes",
                      timing="historical end-of-day settlement; receipt timestamp is the research retrieval",
                      benchmark_scope="CNEquity INDEX_SYMBOLS plus 899050.BJ",
                      units="points; constituent turnover in CNY and constituent volume in shares; publisher rounding retained",
                      turnover_resolution_yuan=1_000_000,
                      cni_volume_resolution_shares=10_000,
                      sources=receipts,source_fields={"CSI":"volume in shares; tradingValue in CNY 100 million",
                                                     "CNI":"volume in 10,000 lots; amount in CNY 100 million"},
                      cni_units_reference="https://www.cnindex.com.cn/module/index-detail.html?act_menu=1&indexCode=399001",
                      max_abs_point_differences={f:float(paired[f+"_abs_diff"].max()) for f in PRICES},
                      close_disagreements_over_0_02=int((paired.close_abs_diff>0.02).sum()),
                      files={p.relative_to(result).as_posix():digest(p) for p in sorted(result.rglob("*")) if p.is_file()})
        (result/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf8")
        verify(result)
        result.rename(output)
        return manifest


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start",required=True)
    parser.add_argument("--end",required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    report=build(args.output,args.start,args.end)
    print(report["rows"],report["max_abs_point_differences"])
