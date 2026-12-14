"""Freeze the THS stock index directory and the providers' public constituent files."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
from html import unescape
import json
from pathlib import Path
import re
import threading
import time
from urllib.parse import urlsplit
from zipfile import ZipFile

import pandas as pd
import requests
import xlrd

ROOT = Path(__file__).resolve().parents[2]
CN = timezone(timedelta(hours=8))
THS = "https://q.10jqka.com.cn/zs/"
CSI = "https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/file/autofile/cons/"
CNI = "https://www.cnindex.com.cn/sample-detail/download?indexcode="
LOCAL = threading.local()
PACE_LOCK = threading.Lock()
NEXT_REQUEST = {}
DEFERRED = {}
HEADER = {"User-Agent": "Mozilla/5.0", "Referer": "https://q.10jqka.com.cn/"}
BIFF = bytes.fromhex("d0cf11e0")


def stamp():
    return datetime.now(CN).isoformat(timespec="seconds")


def json_write(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def session():
    if not hasattr(LOCAL, "http"):
        LOCAL.http = requests.Session()
        LOCAL.http.headers["User-Agent"] = "Mozilla/5.0"
    return LOCAL.http


def csi(code):
    return CSI + code + "cons.xls"


def wait_for_provider(url):
    host = urlsplit(url).hostname
    with PACE_LOCK:
        now = time.monotonic()
        if DEFERRED.get(host, 0) > now:
            return False
        start = max(now, NEXT_REQUEST.get(host, now))
        NEXT_REQUEST[host] = start + 1.0
    time.sleep(max(0.0, start - now))
    with PACE_LOCK:
        return DEFERRED.get(host, 0) <= time.monotonic()


def defer_provider(url, value):
    if not value:
        return
    try:
        seconds = int(value) if value.isdigit() else (parsedate_to_datetime(value) - datetime.now(CN)).total_seconds()
    except (TypeError, ValueError, OverflowError):
        return
    host = urlsplit(url).hostname
    with PACE_LOCK:
        DEFERRED[host] = max(DEFERRED.get(host, 0), time.monotonic() + max(0, seconds))


def fetch(out, url, offline=False):
    slug = sha256(url.encode()).hexdigest()[:24]
    receipt, binary = out / (slug + ".json"), out / (slug + ".xls")
    if receipt.exists():
        row = json.loads(receipt.read_text(encoding="utf-8"))
        if row["status"] == "downloaded" and binary.is_file():
            if sha256(binary.read_bytes()).hexdigest() == row["sha256"]:
                return row
        if row["status"] != "downloaded" and (offline or row["status"] in {"http_403", "http_404", "http_410"}):
            return row
    if offline:
        raise ValueError(f"Missing or damaged frozen receipt: {url}")
    for attempt in range(2):
        row = dict(provider_url=url, observed_at=stamp(), sha256=None, path=None)
        try:
            if not wait_for_provider(url):
                row["status"] = "deferred_retry_after"
                break
            r = session().get(url, timeout=(5, 14))
            row.update(observed_at=stamp(), status=f"http_{r.status_code}")
            if r.ok and r.content.startswith(BIFF):
                binary.write_bytes(r.content)
                row.update(sha256=sha256(r.content).hexdigest(), path=binary.name,
                           status="downloaded")
                break
            if r.ok:
                row["status"] = "no_constituent_workbook"
            if r.status_code in {403, 404, 410, 429}:
                if r.status_code == 429:
                    row["retry_after"] = r.headers.get("Retry-After")
                    defer_provider(url, row["retry_after"])
                break
        except requests.RequestException as exc:
            row["status"] = type(exc).__name__
    json_write(receipt, row)
    return row


def directories(out, offline=False):
    baseline = ROOT / "reports/新闻作用范围与板块复核_20261123.zip"
    with ZipFile(baseline) as z:
        old = json.loads(z.read("11月23日取证/index_1123_boards.json"))["boards"]
    previous = {b["webcode"]: b for b in old}
    html = out / "provider_ths_directory.html"
    official = out / "provider_csi_directory.xlsx"
    receipt = out / "provider_directories.json"
    if not receipt.exists():
        if offline:
            raise ValueError("Missing frozen directory receipt")
        r = requests.get(THS, headers=HEADER, timeout=20)
        r.raise_for_status()
        if b"/zs/detail/code/" not in r.content:
            raise ValueError("Empty THS directory")
        html.write_bytes(r.content)
        ths_time = stamp()
        seed = ROOT / "data/reference_sources/etf_catalog_lake/csi_directory_receipt.json"
        req = json.loads(seed.read_text(encoding="utf-8"))
        r = requests.post(req["url"], json=req["body"], timeout=(7, 45))
        r.raise_for_status()
        if not r.content.startswith(b"PK"):
            raise ValueError("Missing CSI directory")
        official.write_bytes(r.content)
        json_write(receipt, dict(ths_url=THS, ths_observed_at=ths_time,
                   ths_sha256=sha256(html.read_bytes()).hexdigest(), csi_url=req["url"],
                   csi_request=req["body"], csi_observed_at=stamp(), csi_sha256=sha256(r.content).hexdigest()))
    evidence = json.loads(receipt.read_text(encoding="utf-8"))
    if not offline and evidence["ths_observed_at"][:10] != stamp()[:10]:
        raise ValueError("Choose a new dated output directory for a new acquisition; --offline replays the old one.")
    if any(sha256(p.read_bytes()).hexdigest() != evidence[k] for p, k in
           [(html, "ths_sha256"), (official, "csi_sha256")]):
        raise ValueError("Directory digest mismatch")
    pattern = r'href="(?:https?:)?//q\.10jqka\.com\.cn/zs/detail/code/(\w+)/"[^>]*>([^<]+)</a>'
    entries = {}
    navigation = html.read_bytes().decode("gb18030").split('<table class="m-table', 1)[0]
    for web, label in re.findall(pattern, navigation):
        name = unescape(label).strip()
        old = previous.get(web, {})
        if web in entries and entries[web]["name"] != name:
            raise ValueError(f"Ambiguous THS identity {web}")
        entries[web] = dict(code=old.get("code", web), webcode=web, name=name, old=old)
    if len(entries) < .9 * len(previous):
        raise ValueError("Incomplete THS directory acquisition")
    directory = pd.read_excel(official, dtype=str).fillna("")
    equity = directory[directory["资产类别"] == "股票"]
    csi_rows = [dict(code=r["指数代码"], webcode=r["指数代码"], name=r["指数简称"],
                     full_name=r["指数全称"], expected=int(r["样本数量"]) if str(r["样本数量"]).isdigit() else None)
                for r in equity.to_dict("records")]
    return list(entries.values()), csi_rows


def candidates(board):
    code, old = board["code"], board["old"]
    prev_url = old.get("member_url") or ""
    if old.get("coverage", "").startswith("含非股票资产"):
        return []
    if prev_url.startswith((CSI, CNI)):
        return [prev_url]
    if code == "100001" or not re.fullmatch(r"[0-9]{6}", code):
        return []
    if code.startswith(("399", "98", "97")):
        return [CNI + code, csi(code)]
    return [csi(code)]


def stock_symbol(code, exchange):
    if exchange and exchange not in ("上海证券交易所", "深圳证券交易所", "北京证券交易所"):
        return None
    if not re.fullmatch(r"\d{6}", code):
        return None
    rules = [("SH", "上海证券交易所", r"(?:60|68|90)\d{4}"),
             ("SZ", "深圳证券交易所", r"(?:00|20|30)\d{4}"),
             ("BJ", "北京证券交易所", r"(?:92|4[3-9]|8[0-9])\d{4}")]
    for suffix, venue, pattern in rules:
        if (not exchange or venue == exchange) and re.fullmatch(pattern, code):
            return f"{code}.{suffix}"
    return None


def as_text(x):
    return str(int(x) if isinstance(x, float) and x.is_integer() else x).strip()


def parse_file(path, url):
    wb = xlrd.open_workbook(file_contents=path.read_bytes(), on_demand=True)
    sheet = wb.sheet_by_index(0)
    if sheet.nrows < 2:
        raise ValueError("empty_workbook")
    head = [as_text(x).replace(" ", "") for x in sheet.row_values(0)]
    is_csi = url.startswith(CSI)
    if is_csi:
        idx = url[len(CSI):-len("cons.xls")]
        dt, sec, title, venue, ident, label = (head.index(k) for k in
            ("日期Date", "成份券代码ConstituentCode", "成份券名称ConstituentName", "交易所Exchange",
             "指数代码IndexCode", "指数名称IndexName"))
    else:
        idx = url.split("=")[-1]
        if not sheet.name.startswith(idx + "_cons_"):
            raise ValueError("index_identity_mismatch")
        dt, sec, title = (head.index(k) for k in ("日期", "样本代码", "样本简称"))
    records, keys, dates, names = [], set(), set(), set()
    for i in range(1, sheet.nrows):
        vals = sheet.row_values(i)
        if not any(v != "" for v in vals):
            continue
        code, name, date = (as_text(vals[k]) for k in (sec, title, dt))
        exch = as_text(vals[venue]) if is_csi else ""
        if is_csi:
            if as_text(vals[ident]) != idx:
                raise ValueError("index_identity_mismatch")
            names.add(as_text(vals[label]))
        if not (code and name and date) or (exch, code) in keys:
            raise ValueError("missing_or_duplicate_sample")
        keys.add((exch, code))
        dates.add(date)
        symbol = stock_symbol(code, exch)
        # CNI preserves Hong Kong tickers as five digits including leading zeroes.
        if symbol is None and (exch in ("上海证券交易所", "深圳证券交易所", "北京证券交易所")
                               or (not is_csi and not re.fullmatch(r"\d{5}", code))):
            raise ValueError("unknown_domestic_asset")
        if symbol:
            records.append((symbol, name))
    if len(dates) != 1 or (is_csi and len(names) != 1):
        raise ValueError("mixed_or_missing_dates_or_identities")
    return pd.Timestamp(dates.pop()).date().isoformat(), names.pop() if names else None, len(keys), records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=10)
    parser.add_argument("--offline", action="store_true", help="Verify and replay this dated run from its frozen receipts.")
    args = parser.parse_args()
    out = args.out.resolve()
    raw = out / "provider_raw"
    raw.mkdir(parents=True, exist_ok=True)
    ths, official = directories(out, args.offline)
    for b in ths:
        b["urls"] = candidates(b)
    for b in official:
        b["urls"] = [csi(b["code"])]
    urls = list(dict.fromkeys(u for b in ths + official for u in b["urls"]))
    print(f"THS {len(ths)}, CSI equity {len(official)}, provider URLs {len(urls)}", flush=True)
    receipts, decoded = {}, {}
    def run(url):
        return fetch(raw, url, args.offline)
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        for url, record in zip(urls, ex.map(run, urls)):
            receipts[url] = record
    coverage = dict(urls_checked=len(receipts), files_received=sum(r["status"] == "downloaded" for r in receipts.values()),
                    http_results=pd.Series([r["status"] for r in receipts.values()]).value_counts().to_dict())
    for family, items in [("index", ths), ("csi", official)]:
        catalog, members = [], []
        for board in items:
            web, code = board["webcode"], board["code"]
            base = dict(code=code, webcode=web, name=board["name"], provider_url=None,
                        provider_status="unverified", source_as_of=None, observed_at=None, raw_count=None,
                        domestic_count=None, sha256=None, issue="no_verified_equity_file", provider_name=None)
            issues = []
            for url in board["urls"]:
                r = receipts[url]
                base.update(provider_url=url, observed_at=r["observed_at"], sha256=r["sha256"])
                if r["status"] != "downloaded":
                    issues.append(r["status"])
                    continue
                if url not in decoded:
                    try:
                        decoded[url] = parse_file(raw / r["path"], url)
                    except (ValueError, IndexError, xlrd.XLRDError) as exc:
                        decoded[url] = str(exc)
                parsed = decoded[url]
                if isinstance(parsed, str):
                    issues.append(parsed)
                    continue
                date, label, total, rows = parsed
                base.update(source_as_of=date, raw_count=total, domestic_count=len(rows), provider_name=label)
                expected = board.get("expected")
                if date > r["observed_at"][:10] or (expected and expected != total):
                    issues.append("business_date_or_directory_sample_count_mismatch")
                    continue
                if family == "index":
                    old = board["old"]
                    if old.get("member_url") == url:
                        if (label and old.get("provider_name") and label != old["provider_name"]):
                            issues.append("provider_name_changed")
                            continue
                        if old.get("expected") and total < .8 * old["expected"]:
                            issues.append("large_sample_decrease_review")
                            continue
                    elif label and label.replace(" ", "") != board["name"].replace(" ", ""):
                        issues.append("unverified_name_alias")
                        continue
                base.update(provider_status="complete", issue=None)
                members.extend((code, web, symbol, name, date) for symbol, name in rows)
                break
            if base["provider_status"] != "complete" and issues:
                base["issue"] = " | ".join(dict.fromkeys(issues))
            if family == "index" and board["old"].get("coverage", "").startswith("含非股票资产"):
                base.update(provider_status="non_equity", issue="fund_or_bond_constituents")
            catalog.append(base)
        df = pd.DataFrame(catalog)
        df.to_parquet(out / f"provider_{family}_catalog.parquet", index=False)
        m = pd.DataFrame(members, columns=["code","webcode","symbol","member_name","source_as_of"])
        m.to_parquet(out / f"provider_{family}_members.parquet", index=False)
        verified = df[df["provider_status"] == "complete"]
        if m.duplicated(["webcode", "symbol"]).any() or df["webcode"].duplicated().any():
            raise ValueError("Duplicate index or constituent within a published identity")
        sizes = m.groupby("webcode").size().to_dict()
        if any(sizes.get(r.webcode, 0) != r.domestic_count for r in verified.itertuples()):
            raise ValueError("Projected count does not match decoded workbook")
        coverage[family] = dict(catalogued=len(df), memberships=len(m), status=df["provider_status"].value_counts().to_dict(),
                                business_dates=verified["source_as_of"].value_counts().to_dict(),
                                issues=df["issue"].value_counts().to_dict())
        print(family, df["provider_status"].value_counts().to_dict(), len(m), flush=True)
    json_write(out / "provider_coverage.json", coverage)


if __name__ == "__main__":
    main()
