"""Freeze dated Shenzhen quote workbooks and EastMoney suspension notices for the research month."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import re
import subprocess
import zipfile

import requests

from workspace_paths import PROJECT_ROOT


ROOT = PROJECT_ROOT / "data/market_history/research_20261026_20261127"
SOURCE = ROOT/"source"
BEGIN, END = "2026-10-26", "2026-11-27"
SZSE = "https://www.szse.cn/api/report/ShowReport"
SUSPEND = "https://datapc.eastmoney.com/emdatacenter/tfg/list2"
SH_CHECK = ["600519","600000","600036","601318","688256","688981"]
TDX_ZIP = "https://data.tdx.com.cn/vipdoc/hsjday.zip"


def dates():
    calendar=json.loads((PROJECT_ROOT/"config/calendars/xshg-2019-2026.json").read_bytes())["sessions"]
    return [d for d in calendar if BEGIN<=d<=END]


def collect_tdx():
    out=SOURCE/"hsjday.zip"
    if out.is_file():
        with zipfile.ZipFile(out) as archive:
            if not archive.infolist():
                raise ValueError("Empty TDX day archive")
        return
    tmp=SOURCE/"hsjday.zip.part"
    headers=SOURCE/"tdx_download_headers.txt"
    subprocess.run(["curl.exe","-fsSL","--retry","2","--connect-timeout","12",
                    "-D",str(headers),"-o",str(tmp),TDX_ZIP],check=True)
    lengths=re.findall(r"(?im)^Content-Length:\s*(\d+)",headers.read_text())
    if not lengths or tmp.stat().st_size!=int(lengths[-1]) or not zipfile.is_zipfile(tmp):
        raise ValueError("Incomplete TDX day archive")
    tmp.rename(out)


def collect(day):
    xlsx=SOURCE/f"szse_{day.replace('-','')}.xlsx"
    if not xlsx.is_file():
        tmp=xlsx.with_suffix(".tmp")
        url=f"{SZSE}?SHOWTYPE=xlsx&CATALOGID=1815_stock_snapshot&TABKEY=tab1&txtBeginDate={day}&txtEndDate={day}"
        subprocess.run(["curl.exe","-fsSL","--compressed","--retry","2","--max-time","50",
                        "-e","https://www.szse.cn/","-o",str(tmp),url],check=True)
        with zipfile.ZipFile(tmp) as z:
            if "xl/workbook.xml" not in z.namelist():
                raise ValueError(f"Invalid market report for {day}")
        tmp.replace(xlsx)
    notices=SOURCE/f"suspension_{day}.json"
    if not notices.is_file():
        response=requests.get(SUSPEND,params=dict(mkt=1,st="SUSPEND_START_DATE",sr=-1,fd=day),timeout=25)
        response.raise_for_status()
        payload=response.json()
        if not payload.get("success") or payload["result"]["pages"]>1:
            raise ValueError(f"Incomplete suspension response: {day}")
        tmp=notices.with_suffix(".tmp")
        tmp.write_bytes(response.content)
        tmp.replace(notices)
    return day


def collect_sh_sample():
    for code in SH_CHECK:
        path=SOURCE/f"sohu_{code}.json"
        if path.is_file():
            continue
        resp=requests.get("https://q.stock.sohu.com/hisHq",params=dict(code="cn_"+code,
            start=BEGIN.replace("-",""),end=END.replace("-",""),stat=0,order="A",period="d",rt="json"),timeout=20)
        resp.raise_for_status()
        data=json.loads(resp.content.decode("gb18030"))
        if len(data)!=1 or data[0]["status"]!=0 or not data[0]["hq"]:
            raise ValueError(f"Missing independent quote sample for {code}")
        path.write_bytes(resp.content)


if __name__=="__main__":
    SOURCE.mkdir(parents=True,exist_ok=True)
    collect_tdx()
    with ThreadPoolExecutor(max_workers=3) as pool:
        for day in pool.map(collect,dates()):
            print(day,flush=True)
    collect_sh_sample()
