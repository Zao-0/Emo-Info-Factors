"""Reconstruct 2022 membership from the archived official SW 2021 workbooks."""
from collections import defaultdict
from datetime import date, datetime, timedelta
import hashlib
import json
from pathlib import Path

from tools.reference_data.acquire import official_sw_intervals, official_sw_nodes
from tools.reference_data.core import SCHEMA_VERSION


def load_2022_history(root):
    """Return Stage A rows on [2022-01-01, 2023-01-01); the files were observed in 2026."""
    root = Path(root)
    reference = root / "data/reference"
    revision = json.loads((reference / "CURRENT.json").read_text("utf8"))["data_revision"]
    release = reference / "releases" / revision
    stocks = defaultdict(dict)
    for line in (release / "tables/stocks.jsonl").read_text("utf8").splitlines():
        row = json.loads(line)
        if not row["is_demo"] and row["list_date"]:
            key = (row["stock_id"], row["list_date"], row["delist_date"])
            stocks[row["symbol"]][key] = row

    sources = root / "data/reference_sources"
    workbook = sources / "official_sw_probe/StockClassifyUse_stock.xls"
    raw, receipt = official_sw_intervals(workbook, workbook.with_name("receipt.json"))
    names = sources / "official_sw_names/SwClassCode_2021.xls"
    nodes = {n["industry_id"]: n for n in official_sw_nodes(
        names, names.with_name("receipt.json"), "2022-01-01")}
    spells = defaultdict(list)
    for row in raw:
        spells[row["symbol"]].append(row)

    history = []
    for symbol, changes in sorted(spells.items()):
        identities = stocks.get(symbol, {})
        if len(identities) != 1:
            continue
        stock = next(iter(identities.values()))
        # Use every change to close the preceding spell, even if a newer code
        # cannot be resolved. A later correction supersedes the same start.
        changes.sort(key=lambda r: (r["classification_valid_from"], r["source_row_updated_at"]))
        latest = {r["classification_valid_from"]: r for r in changes}
        dates = list(latest)
        for start, end in zip(dates, dates[1:] + ["2023-01-01"]):
            valid_from = max(start, "2022-01-01", stock["list_date"])
            valid_to = min(end, "2023-01-01")
            if stock["delist_date"]:
                exclusive = date.fromisoformat(stock["delist_date"]) + timedelta(days=1)
                valid_to = min(valid_to, exclusive.isoformat())
            if valid_from >= valid_to:
                continue
            source = latest[start]
            leaf = nodes.get("sw:2021:" + source["industry_code"])
            if not leaf or leaf["level"] != "T":
                continue
            parent = nodes[leaf["parent_id"]]
            top = nodes[parent["parent_id"]]
            observed = receipt["observed_at"]
            available = max((observed, leaf["available_at"], stock["available_at"]),
                            key=datetime.fromisoformat)
            evidence = (f"{workbook.relative_to(root).as_posix()}#row={source['source_row']}"
                        f";sha256={receipt['sha256']}")
            key = json.dumps([stock["stock_id"], symbol, valid_from, valid_to, evidence,
                              leaf["source_ref"].split("#", 1)[-1], revision])
            history.append(dict(
                record_id="stock_industry_history_" + hashlib.sha256(key.encode()).hexdigest()[:24],
                stock_id=stock["stock_id"], symbol=symbol, taxonomy_id="sw:2021",
                f_id=top["industry_id"], s_id=parent["industry_id"], t_id=leaf["industry_id"],
                valid_from=valid_from, valid_to=valid_to, snapshot_date=valid_from,
                observed_at=observed, available_at=available, source_published_at=None,
                source="swsresearch_official_classification_file", source_ref=evidence,
                assignment_quality="source_reconstructed", time_precision="day",
                schema_version=SCHEMA_VERSION, is_demo=False))
    return history
