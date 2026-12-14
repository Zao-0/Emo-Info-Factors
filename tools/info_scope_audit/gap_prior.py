"""Refresh official constituent files for the 111 historical-list cases of 25 November."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import threading
import time

import pandas as pd
import requests

from tools.info_scope_audit.exchange_universe import DAY, OUT as BASE, TZ
from tools.info_scope_audit.provider_index import CNI, CSI, parse_file


OUT = BASE.parent / "20261125_gap_review"
PAUSE = threading.Event()
LOCK = threading.Lock()
NEXT = 0.0


def fetch(url, raw, offline):
    global NEXT
    key = sha256(url.encode()).hexdigest()[:24]
    path = raw / (key + ".xls")
    receipt = raw / (key + ".json")
    if receipt.exists():
        value = json.loads(receipt.read_bytes())
        if value["url"] != url or (value["http_status"] == 200 and sha256(path.read_bytes()).hexdigest() != value["sha256"]):
            raise ValueError("Frozen payload digest or identity mismatch")
        return value, path
    if offline or datetime.now(TZ).date().isoformat() != DAY:
        raise ValueError("Missing contemporaneous frozen receipt")
    with LOCK:
        start = max(NEXT, time.monotonic())
        NEXT = start + 0.32
    time.sleep(max(0, start - time.monotonic()))
    if PAUSE.is_set():
        raise ValueError("Provider rate-limited")
    for attempt in range(2):
        try:
            response = requests.get(url, timeout=(6, 15))
            break
        except (requests.ConnectionError, requests.Timeout):
            if attempt:
                raise
    stamp = datetime.now(TZ).isoformat(timespec="milliseconds")
    result = dict(url=url, observed_at=stamp, http_status=response.status_code,
                  last_modified=response.headers.get("Last-Modified"), http_date=response.headers.get("Date"),
                  sha256=sha256(response.content).hexdigest())
    if response.status_code == 429:
        PAUSE.set()
    path.write_bytes(response.content)
    receipt.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
    return result, path


def verify(row, raw, old_members, offline):
    q, url = row.quote_id, row.source
    if not url.startswith((CNI, CSI)):
        raise ValueError(f"Unexpected origin: {url}")
    result = dict(quote_id=q, display_code=row.display_code, name=row.name, previous_as_of=row.source_as_of,
                  previous_native_count=int(row.native_count), decision="unresolved", reason=None, as_of=None,
                  observed_at=None, source=url, sha256=None, evidence=None, native_count=None,
                  source_last_modified=None, added_symbols=None, removed_symbols=None)
    members = []
    try:
        receipt, path = fetch(url, raw, offline)
        result.update(observed_at=receipt["observed_at"], sha256=receipt["sha256"],
                      evidence=path.relative_to(raw.parent).as_posix(), source_last_modified=receipt["last_modified"])
        if receipt["http_status"] != 200:
            result["reason"] = f"publisher_http_{receipt['http_status']}"
            return result, []
        day, _, count, entries = parse_file(path, url)
        result.update(as_of=day, native_count=count)
        if not entries or len(entries) != count:
            raise ValueError("Unresolved native security identity")
        current = dict(entries)
        if len(current) != count:
            raise ValueError("Duplicate security identity in official list")
        result.update(added_symbols=sorted(current.keys() - old_members), removed_symbols=sorted(old_members - current.keys()))
        if day != DAY:
            result["reason"] = "publisher_file_dated_" + day
        elif count != int(row.native_count):
            result["reason"] = "new_native_count_requires_review"
        else:
            result.update(decision="verified", reason="official_named_constituents_dated_2026-11-25")
            members = [dict(quote_id=q, symbol=s, security_name=n) for s, n in sorted(current.items())]
    except (ValueError, requests.RequestException, OSError) as e:
        result["reason"] = str(e)
    return result, members


def apply_morning_receipts(out, results, edges, old_members, offline):
    """Promote only a fully dated target-day file captured by the next trading noon."""
    folder = out / "prior_raw" / "next_morning"
    start = datetime.fromisoformat("2026-11-26T00:00:00+08:00")
    end = datetime.fromisoformat("2026-11-26T12:00:00+08:00")
    for record in results:
        code = record["display_code"][2:]
        if code not in ("399317", "399422"):
            continue
        path = folder / (code+".xls")
        url = CNI + code
        if not path.with_suffix(".json").exists():
            if offline or not start <= datetime.now(TZ) < end:
                continue
            response = requests.get(url, timeout=(6,15))
            folder.mkdir(parents=True, exist_ok=True)
            path.write_bytes(response.content)
            receipt = dict(url=url,http_status=response.status_code,observed_at=datetime.now(TZ).isoformat(),
                           sha256=sha256(response.content).hexdigest(),last_modified=response.headers.get("Last-Modified"))
            path.with_suffix(".json").write_text(json.dumps(receipt), encoding="utf8")
        receipt = json.loads(path.with_suffix(".json").read_bytes())
        if receipt["url"] != url or sha256(path.read_bytes()).hexdigest() != receipt["sha256"]:
            raise ValueError("Morning issuer download does not match its receipt")
        observed = datetime.fromisoformat(receipt["observed_at"])
        if not start <= observed < end:
            raise ValueError("Morning observation falls outside the decision window")
        if receipt["http_status"] != 200:
            continue
        day, _, count, pairs = parse_file(path, url)
        by_symbol = dict(pairs)
        if day != DAY or count != len(pairs) or count != len(by_symbol):
            continue
        q = record["quote_id"]
        if count != record["previous_native_count"] or set(by_symbol) != old_members[q]:
            raise ValueError(f"Changed official list needs reconciliation for {code}")
        if record["basis"] == "rule_reconstructed":
            if {x["symbol"] for x in edges if x["quote_id"] == q} != by_symbol.keys():
                raise ValueError("Official list and prior rule reconstruction differ")
        else:
            partial = pd.read_parquet(out / "prior_partial_members.parquet")
            if set(partial.loc[partial.quote_id.eq(q), "symbol"]) != {s for s in by_symbol if not s.endswith(".BJ")}:
                raise ValueError("Official list and exchange SH/SZ slice differ")
        edges[:] = [r for r in edges if r["quote_id"] != q]
        edges.extend(dict(quote_id=q, symbol=s, security_name=n) for s,n in sorted(by_symbol.items()))
        record.update(evening_decision=record["decision"], evening_basis=record["basis"],
                      evening_evidence=record["evidence"], evening_observed_at=record["observed_at"],
                      decision="verified", basis="dated_publisher", as_of=day,
                      reason="official_2026-11-25_roster_received_next_trading_morning",
                      observed_at=receipt["observed_at"], native_count=count, source=url,
                      source_last_modified=receipt.get("last_modified"), sha256=receipt["sha256"],
                      evidence=path.relative_to(out).as_posix())


def build(out, offline):
    raw = out / "prior_raw"
    raw.mkdir(parents=True, exist_ok=True)
    catalog = pd.read_parquet(BASE / "index_catalog.parquet")
    selected = catalog[catalog.status.isin(["older_only", "corroborated_older_roster"])]
    if len(selected) != 111 or selected.quote_id.duplicated().any():
        raise ValueError("Unexpected starting cohort")
    old = pd.read_parquet(BASE / "index_members.parquet", columns=["quote_id","symbol"])
    old_members = old.groupby("quote_id").symbol.agg(set).to_dict()
    results, edges = [], []
    order = selected.sort_values("is_a_important", ascending=False)
    def retrieve(url):
        try:
            fetch(url, raw, offline)
        except (OSError, ValueError, requests.RequestException) as exc:
            print(url, str(exc), flush=True)
    with ThreadPoolExecutor(max_workers=5) as workers:
        list(workers.map(retrieve, order.source.drop_duplicates()))
    for row in order.itertuples():
        record, members = verify(row, raw, old_members[row.quote_id], True)
        record["basis"] = "dated_publisher" if record["decision"] == "verified" else None
        results.append(record)
        edges.extend(members)
    from tools.info_scope_audit.gap_prior_rule import reconstruct
    reconstruct(out, results, edges)
    apply_morning_receipts(out, results, edges, old_members, offline)
    verdicts = pd.DataFrame(results)
    verdicts.to_parquet(out / "prior_decisions.parquet", index=False)
    pd.DataFrame(edges, columns=["quote_id", "symbol", "security_name"]).to_parquet(out / "prior_members.parquet", index=False)
    print(verdicts.groupby(["decision","reason"]).size().to_string(), flush=True)
    print(verdicts[verdicts.display_code.isin(["SH000001","SH000888"])].to_string(index=False), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    build(args.out, args.offline)
