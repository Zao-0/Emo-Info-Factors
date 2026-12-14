"""Archive and check the complete constituents tab on the SSE public index page."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import threading
import time
from zipfile import ZipFile

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data/info_scope_audit/20261125_exchange"
OLD = ROOT / "data/info_scope_audit/20261125"
CN = timezone(timedelta(hours=8))
API = "https://query.sse.com.cn/commonSoaQuery.do"
PAGE = "https://www.sse.com.cn/market/sseindex/indexlist/basic/index.shtml?INDEX_Code="
LOCK = threading.Lock()
NEXT = 0.0
HALTED = False
SIZE = 2000


def page(code, number):
    global NEXT, HALTED
    path = OUT / "sse_raw" / f"{code}-{number}.json"
    if path.exists():
        data = json.loads(path.read_bytes())
        if sha256(data["body"].encode()).hexdigest() != data["sha256"]:
            raise ValueError("Damaged response")
        return json.loads(data["body"]), data
    if datetime.now(CN).date().isoformat() != "2026-11-25":
        raise ValueError("Use the archived evidence for this 25 November release")
    with LOCK:
        if HALTED:
            raise ValueError("provider_deferred")
        start = max(NEXT, time.monotonic())
        NEXT = start + 0.45
    time.sleep(max(start - time.monotonic(), 0))
    params = {"sqlId": "DB_SZZSLB_CFGLB", "indexCode": code, "isPagination": "true",
              "pageHelp.pageSize":SIZE, "pageHelp.pageNo":number, "pageHelp.beginPage":number,
              "pageHelp.cacheSize":1}
    for attempt in range(2):
        try:
            r = requests.get(API, params=params, headers={"Referer":PAGE + code, "User-Agent":"Mozilla/5.0"},
                             timeout=(6, 14))
            break
        except (requests.Timeout, requests.ConnectionError):
            if attempt:
                raise
    if r.status_code in (403,429):
        with LOCK:
            HALTED = True
    r.raise_for_status()
    body = r.content.decode("utf8")
    j = json.loads(body)
    meta = dict(url=r.url, observed_at=datetime.now(CN).isoformat(timespec="seconds"),
                server_http_date=r.headers.get("Date"), sha256=sha256(body.encode()).hexdigest(), body=body)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf8")
    tmp.replace(path)
    return j, meta


def baselines():
    base = {}
    with ZipFile(ROOT / "reports/新闻作用范围与板块复核_20261123.zip") as z:
        for r in json.loads(z.read("11月23日取证/index_1123_boards.json"))["boards"]:
            if r.get("source_sha256") and r.get("source_as_of") and r["expected"] == len(r["rows"]):
                base[r["webcode"]] = (r["source_as_of"], {i["code"] for i in r["rows"]})
    catalog = pd.read_parquet(OLD / "provider_index_catalog.parquet")
    members = pd.read_parquet(OLD / "provider_index_members.parquet")
    sets = members.groupby("webcode").symbol.agg(set).to_dict()
    for r in catalog.itertuples():
        if r.provider_status == "complete" and r.raw_count == r.domestic_count:
            base[r.webcode] = (r.source_as_of, {s.split(".")[0] for s in sets.get(r.webcode, set())})
    return base


def collect(row, reference):
    code, quote = row.external_code, row.quote_id
    report = dict(quote_id=quote, code=code, status="unverified", as_of=None, source=PAGE+code,
                  observed_at=None, native_count=None, sha256=None, oldest_entry_date=None,
                  newest_entry_date=None, comparison_date=None, added_vs_baseline=None, absent_vs_baseline=None,
                  evidence=None, reason=None)
    keys, members, hashes, paths = set(), [], [], []
    try:
        n, total = 1, None
        while True:
            obj, receipt = page(code, n)
            h = obj["pageHelp"]
            if obj.get("actionErrors") or obj.get("fieldErrors"):
                raise ValueError("exchange_error")
            on_page = h["data"] or []
            this_total = int(h["total"])
            report["observed_at"] = receipt["observed_at"]
            hashes.append(receipt["sha256"])
            paths.append(f"sse_raw/{code}-{n}.json")
            if this_total == 0:
                raise ValueError("no_published_rows")
            if total is None:
                total = this_total
            count, size = int(h["pageCount"]), int(h["pageSize"])
            if (this_total != total or n != int(h["pageNo"]) or count != (total + size - 1)//size
                    or len(on_page) != min(size, total-(n-1)*size)):
                raise ValueError("pagination_inconsistent")
            for entry in on_page:
                raw, label, market = entry["securityCode"], entry["securityAbbr"], str(entry["marketSource"])
                if not re.fullmatch(r"\d{6}", raw) or (market, raw) in keys:
                    raise ValueError("ambiguous_or_duplicate_security")
                if market == "1" and re.fullmatch(r"(?:60|68|90)\d{4}", raw):
                    sym = raw + ".SH"
                elif market == "2" and re.fullmatch(r"(?:00|30|20)\d{4}", raw):
                    sym = raw + ".SZ"
                else:
                    raise ValueError("outside_validated_stock_venues")
                keys.add((market, raw))
                members.append(dict(quote_id=quote, symbol=sym, member_name=label or None, entry_date=entry.get("inDate")))
            if n == count:
                break
            n += 1
        if len(keys) != total:
            raise ValueError("total_mismatch")
        dates = sorted(r["entry_date"] for r in members if r["entry_date"])
        report.update(native_count=total, oldest_entry_date=dates[0] if dates else None,
                      newest_entry_date=dates[-1] if dates else None, status="current_complete")
        if row.quote_code in reference:
            cmp_day, earlier = reference[row.quote_code]
            current = {code for _, code in keys}
            report.update(comparison_date=cmp_day, added_vs_baseline=len(current-earlier),
                          absent_vs_baseline=len(earlier-current))
            if current != earlier:
                report.update(status="mismatch", reason="undated_portal_disagrees_with_dated_file")
    except (ValueError, KeyError, TypeError, requests.RequestException) as e:
        report["reason"] = str(e)[:230]
        members = []
    report.update(evidence="|".join(paths) or None, sha256=sha256("".join(hashes).encode()).hexdigest() if hashes else None)
    return report, members


def build():
    (OUT/"sse_raw").mkdir(exist_ok=True, parents=True)
    universe = pd.read_parquet(OUT/"universe_catalog.parquet")
    sh = universe[universe.is_d2 & (universe.quote_market.astype(str) == "16") &
                  ~universe.exclude_from_a_share_fanout & universe.external_code.str.fullmatch(r"\d{6}",na=False)]
    if sh.external_code.duplicated().any():
        raise ValueError("Unresolved display-code aliases")
    ref = baselines()
    checks, members = [], []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for r, m in pool.map(lambda row: collect(row, ref), sh.sort_values("is_a_important",ascending=False).itertuples()):
            checks.append(r)
            members.extend(m)
    c = pd.DataFrame(checks)
    c.to_parquet(OUT/"sse_catalog.parquet",index=False)
    pd.DataFrame(members, columns=["quote_id","symbol","member_name","entry_date"]).to_parquet(OUT/"sse_members.parquet", index=False)
    print(c.status.value_counts().to_dict(),len(members))


if __name__ == "__main__":
    build()
