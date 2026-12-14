"""Append evidenced missing identities and reconcile the two existing ticker orders."""
from collections import defaultdict
from pathlib import Path
import hashlib
import sqlite3

import pyarrow.parquet as pq

from tools.reference_data.core import build_reference_tables


def reconcile_reference(tables, root):
    root = Path(root)
    raw = root / "data/cnequity_refresh_20261116/reference/lake/curated/instruments/part-merged.parquet"
    source = "data/cnequity_refresh_20261116/reference/lake/curated/instruments/part-merged.parquet"
    digest = hashlib.sha256(raw.read_bytes()).hexdigest()
    known = {r["symbol"] for r in tables["stocks"]}
    additions = []
    for row in pq.ParquetFile(raw).read().to_pylist():
        if row["asset_type"] == "stock" and row["symbol"] not in known:
            additions.append(dict(row, source_ref=f"{source}#symbol={row['symbol']};sha256={digest}"))
    # The original Stage A release remains a stable input. Reuse its ID and
    # append-order rules when materializing the enriched portable reference.
    if additions:
        tables = build_reference_tables(additions, [], existing_tables=tables,
                                        observed_at="2026-11-20T06:21:31+00:00")
    by_symbol = defaultdict(set)
    permanent_order = {r["stock_id"]:r["row_id"] for r in tables["stock_order"]}
    for r in tables["stocks"]:
        by_symbol[r["symbol"]].add(r["stock_id"])
    reconciliation = []
    paths = ["data/market_mvp/stock_index/stock_index.sqlite",
             "data/cnequity_refresh_20261116/factor_check/result/stock_index/stock_index.sqlite"]
    for relative in paths:
        path = root / relative
        with sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True) as db:
            for row_index, symbol in db.execute("SELECT row_index,stock_id FROM rows ORDER BY row_index"):
                ids = by_symbol[symbol]
                stock_id = next(iter(ids)) if len(ids) == 1 else None
                reconciliation.append(dict(stock_index_source=relative, stock_index_row=row_index,
                    symbol=symbol, stock_id=stock_id,
                    permanent_row_index=permanent_order.get(stock_id),
                    status="resolved" if stock_id else "ambiguous" if ids else "missing",
                    evidence=source+"#sha256="+digest if symbol not in known else "Stage A security_identifiers",
                    source_observation_date="2026-11-16" if symbol not in known else "2026-11-06"))
    if any(r["status"] != "resolved" for r in reconciliation):
        raise ValueError("StockIndex contains identities that need explicit reconciliation")
    return tables, reconciliation
