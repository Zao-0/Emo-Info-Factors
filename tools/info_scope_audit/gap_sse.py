"""Recheck the 78 undated SSE records using CSI's published daily constituent workbooks."""
import argparse
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re
import time
import unicodedata
from zoneinfo import ZoneInfo

import pandas as pd
from pypdf import PdfReader
import requests
import xlrd

from workspace_paths import PROJECT_ROOT


BASE = PROJECT_ROOT / "data/info_scope_audit"
BEFORE = BASE / "20261125_exchange"
OUT = BASE / "20261125_gap_review"
DAY = "2026-11-25"
ZONE = ZoneInfo("Asia/Shanghai")
ORIGIN = "https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/file/autofile/cons/"
VENUES = {"上海证券交易所": "SH", "深圳证券交易所": "SZ", "北京证券交易所": "BJ", "香港联合交易所": "HK"}


def download(code, out, session, offline):
    archive = out / "sse_raw"
    archive.mkdir(parents=True, exist_ok=True)
    stamp = archive / (code + ".json")
    target = archive / (code + ".raw")
    url = ORIGIN + code + "cons.xls"
    if not stamp.exists():
        if offline or datetime.now(ZONE).date().isoformat() != DAY:
            raise ValueError("Missing response from this evening's collection")
        response = session.get(url, timeout=(7, 16))
        body = response.content
        receipt = dict(url=url, status=response.status_code, observed_at=datetime.now(ZONE).isoformat(),
                       http_date=response.headers.get("Date"), last_modified=response.headers.get("Last-Modified"),
                       sha256=sha256(body).hexdigest())
        target.write_bytes(body)
        stamp.write_text(json.dumps(receipt), encoding="utf8")
        time.sleep(.25)
    meta = json.loads(stamp.read_bytes())
    body = target.read_bytes()
    if sha256(body).hexdigest() != meta["sha256"] or meta["url"] != url:
        raise ValueError("Receipt identity or digest mismatch")
    return body, meta, target.relative_to(out).as_posix()


def norm(value):
    return "".join(unicodedata.normalize("NFKC", str(value)).split())


def verify_380_alias(scope, provider_name, session, offline):
    """Use the actual THS numeric alias and the row of the SSE 380 series rulebook."""
    native = pd.read_parquet(BEFORE/"universe_catalog.parquet",filters=[("quote_id","=",scope.quote_id)])
    if list(native.raw_name) != ["380电信|000112@s"] or provider_name != "380通信":
        raise ValueError("380 communication identity differs from the frozen client directory")
    path = OUT / "sse_raw/000112_identity.pdf"
    stamp = path.with_suffix(".json")
    url = ("https://www.sse.com.cn/market/sseindex/indexlist/indexdetails/indexmethods/c1/"
           "000110_000104-000113hbook_CN.pdf")
    if not stamp.exists():
        if offline or datetime.now(ZONE).date().isoformat() != DAY:
            raise ValueError("Missing index methodology")
        r = session.get(url,timeout=15)
        r.raise_for_status()
        path.write_bytes(r.content)
        stamp.write_text(json.dumps(dict(url=url, sha256=sha256(r.content).hexdigest(),
                         observed_at=datetime.now(ZONE).isoformat(),http_date=r.headers.get("Date"))),encoding="utf8")
    meta=json.loads(stamp.read_bytes())
    if sha256(path.read_bytes()).hexdigest()!=meta["sha256"] or meta["url"]!=url:
        raise ValueError("Methodology hash or URL changed")
    sheet = norm("".join(page.extract_text() for page in PdfReader(path).pages))
    if "上证380通信服务指数380通信SSE380CommunicationServicesIndex380Communication000112" not in sheet:
        raise ValueError("No matching 380 communication entry in the official methodology")
    return dict(identity_source=url,identity_evidence=path.relative_to(OUT).as_posix(),
                identity_sha256=meta["sha256"], identity_observed_at=meta["observed_at"])


def parse(body, code):
    wb = xlrd.open_workbook(file_contents=body)
    if wb.nsheets != 1:
        raise ValueError("Unexpected number of sheets")
    ws = wb.sheet_by_index(0)
    headers = [norm(s) for s in ws.row_values(0)]
    dt, idx, name, sec, title, venue = [headers.index(s) for s in
        ("日期Date", "指数代码IndexCode", "指数名称IndexName", "成份券代码ConstituentCode", "成份券名称ConstituentName", "交易所Exchange")]
    result = {}
    dates, names = set(), set()
    for i in range(1, ws.nrows):
        r = [str(s).strip() for s in ws.row_values(i)]
        if not any(r):
            continue
        if not r[name] or r[idx] != code or not r[title] or r[venue] not in VENUES:
            raise ValueError("Unresolved index or security identity")
        suffix = VENUES[r[venue]]
        if not re.fullmatch(r"\d{5}" if suffix=="HK" else r"\d{6}", r[sec]):
            raise ValueError("Unexpected security code")
        symbol = r[sec] + "." + suffix
        if symbol in result:
            raise ValueError("Duplicate security in the official workbook")
        result[symbol] = r[title]
        dates.add(r[dt])
        names.add(r[name])
    if not result or len(dates) != 1 or len(names) != 1:
        raise ValueError("Workbook is empty or has mixed dates or names")
    return dates.pop(), names.pop(), result


def build(offline=False):
    scopes = pd.read_parquet(BEFORE/"index_catalog.parquet").query("status=='current_undated'")
    old = pd.read_parquet(BEFORE/"sse_members.parquet").groupby("quote_id").symbol.agg(set).to_dict()
    old_candidates = pd.read_parquet(BASE/"20261125/provider_index_catalog.parquet")
    saved = old_candidates.set_index(["code","webcode"]).to_dict("index")
    checks = []
    members = []
    if len(scopes) != 78:
        raise ValueError("Input release changed")
    deferred = False
    with requests.Session() as session:
        for scope in scopes.itertuples():
            q, code = scope.quote_id, scope.external_code
            res = dict(quote_id=q, code=code, name=scope.name, decision="unresolved", reason=None, as_of=None,
                       observed_at=None, source=ORIGIN+code+"cons.xls", sha256=None, evidence=None, native_count=None,
                       portal_count=len(old[q]), added_vs_portal=None, absent_vs_portal=None, provider_name=None,
                       server_last_modified=None)
            try:
                body, meta, path = download(code, OUT, session, offline or deferred)
                res.update(observed_at=meta["observed_at"], sha256=meta["sha256"], evidence=path,
                           server_last_modified=meta["last_modified"])
                if meta["status"] == 429:
                    deferred=True
                if meta["status"] != 200:
                    raise ValueError(f"编制方文件 HTTP {meta['status']}")
                business_day, provider_name, observed = parse(body, code)
                prev = saved.get((code, scope.quote_code), {})
                names = {norm(scope.name)}
                if prev.get("provider_status")=="complete" and prev.get("provider_url")==res["source"]:
                    names.add(norm(prev["provider_name"]))
                res.update(provider_name=provider_name, as_of=datetime.strptime(business_day,"%Y%m%d").date().isoformat(),
                           native_count=len(observed), added_vs_portal=len(observed.keys()-old[q]),
                           absent_vs_portal=len(old[q]-observed.keys()))
                if norm(provider_name) not in names:
                    if code != "000112":
                        raise ValueError(f"指数简称尚待核对 {provider_name!r}")
                    res.update(verify_380_alias(scope, provider_name, session, offline))
                    res["observed_at"] = max(res["observed_at"], res["identity_observed_at"])
                if res["as_of"] != DAY:
                    raise ValueError(f"编制方名单业务日为 {res['as_of']}")
                res.update(decision="verified",reason="中证指数当日晚间完整样本文件逐行标注11月25日")
                members.extend(dict(quote_id=q, symbol=s, security_name=n) for s,n in observed.items())
            except (ValueError, OSError, requests.RequestException, xlrd.XLRDError) as ex:
                res["reason"] = str(ex)
            checks.append(res)
            print(code,res["decision"],res["native_count"],res["reason"],flush=True)
    frame = pd.DataFrame(checks)
    edges = pd.DataFrame(members,columns=["quote_id","symbol","security_name"])
    if edges.duplicated(["quote_id","symbol"]).any() or len(edges)!=frame.loc[frame.decision.eq("verified"),"native_count"].sum():
        raise ValueError("Member counts are inconsistent")
    frame.to_parquet(OUT/"sse_decisions.parquet",index=False)
    edges.to_parquet(OUT/"sse_members.parquet",index=False)
    print(frame.decision.value_counts().to_dict(), len(edges))


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--offline", action="store_true")
    build(p.parse_args().offline)
