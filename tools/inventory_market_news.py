"""Measure the canonical archive and the two read-only CNEquity roots."""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import polars as pl

SHANGHAI = ZoneInfo("Asia/Shanghai")
DATASETS = {
    "instruments": "list_date", "trading_calendar": "trade_date",
    "daily_bars": "trade_date", "trading_status": "trade_date", "adj_factors": "trade_date",
    "index_bars": "trade_date", "industry_members": "as_of_date", "market_breadth": "trade_date",
    "valuation_metrics": "trade_date", "name_history": "start_date",
    "macro_indicators": "period", "news_headlines": "publish_date",
}


def raw_news(directory):
    ids = set()
    dates = Counter()
    statuses = Counter()
    files = rows = bodies = preferred = 0
    for path in sorted(directory.glob("*.json")):
        if not re.fullmatch(r"(tele|article|flash|news)_\d{8}", path.stem):
            continue
        files += 1
        for row in json.loads(path.read_text("utf-8-sig")):
            rows += 1
            if row.get("document_id"):
                ids.add(row["document_id"])
            published = row.get("published_at_bjt") or row.get("published_at_utc")
            if published:
                day = str(datetime.fromisoformat(published).astimezone(SHANGHAI).date())
                dates[day] += 1
                preferred += "2025-01-01" <= day <= "2026-09-30"
            bodies += bool((row.get("body") or "").strip())
            statuses[row.get("full_text_status")] += 1
    return dict(path=str(directory), files=files, rows=rows, unique_ids=len(ids), nonempty_body=bodies,
                archive_status=dict(statuses), first=min(dates, default=None), last=max(dates, default=None),
                observed_dates=len(dates), preferred_window_rows=preferred)


def events(directory):
    pointer_path = directory / "CURRENT.json"
    if not pointer_path.is_file():
        return {"path": str(directory), "status": "no current delivery pointer", "rows": None}
    pointer = json.loads(pointer_path.read_text("utf-8-sig"))
    view = directory / pointer["preferred_consumption_view"]
    dates = Counter()
    ids = set()
    for path in sorted((view / "events").glob("event_documents_*_v2.json")):
        for row in json.loads(path.read_text("utf-8-sig")):
            day = datetime.fromisoformat(row["latest_source_time"]).astimezone(SHANGHAI).date()
            dates[str(day)] += 1
            ids.add(row["document_id"])
    links = None
    if (view / "source_index.jsonl").exists():
        with (view / "source_index.jsonl").open(encoding="utf-8") as stream:
            links = sum(1 for line in stream if line.strip())
    return dict(path=str(view), rows=sum(dates.values()), unique_ids=len(ids), source_index_rows=links,
                first=min(dates, default=None), last=max(dates, default=None), observed_dates=len(dates))


def lake(root):
    datasets = {}
    for name, date_col in DATASETS.items():
        paths = sorted(p for base in ("curated", "derived") for p in (root/base/name).rglob("*.parquet"))
        if not paths:
            datasets[name] = {"rows": 0, "files": 0}
            continue
        frame = pl.concat([pl.scan_parquet(p, hive_partitioning=False) for p in paths], how="diagonal_relaxed")
        schema = frame.collect_schema()
        cols = [pl.len().alias("rows")]
        if date_col in schema:
            cols.extend([pl.col(date_col).min().alias("first"), pl.col(date_col).max().alias("last"),
                         pl.col(date_col).n_unique().alias("dates")])
        if "symbol" in schema:
            cols.append(pl.col("symbol").n_unique().alias("symbols"))
        for col in ("fetched_at",):
            if col in schema:
                cols.extend([pl.col(col).min().alias(col+"_min"), pl.col(col).max().alias(col+"_max")])
        datasets[name] = dict(frame.select(cols).collect().row(0, named=True),
                              files=len(paths), schema={k:str(v) for k,v in schema.items()})
    return datasets


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = {
        "raw_news": {s:raw_news(args.data/"raw_news"/s) for s in ("cls", "jin10")},
        "structured_events": {s:events(args.data/"structured_events"/s) for s in ("cls", "jin10")},
        "original_lake": lake(args.data/"cnequity"),
        "pilot_lake": lake(args.data/"market_mvp"/"lake"),
        "status_control_lake": lake(args.data/"market_mvp"/"status_check"/"lake"),
    }
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(result, out, ensure_ascii=False, indent=2, default=str)
        out.write("\n")


if __name__ == "__main__":
    main()
