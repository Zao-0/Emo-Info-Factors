"""Read committed CNEquity reference snapshots and the dated CSI issuer directory.

This is the market-side source adapter. Reads are offline. No CNEquity dependency
is required by consumers of the published reference store.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from collections import Counter
from datetime import datetime, timedelta, timezone
from importlib import metadata
from pathlib import Path

from tools.reference_data.cnequity_adapter import json_value

SHANGHAI = timezone(timedelta(hours=8))
DATE_COLUMNS = {
    "instruments": ("list_date", "current security directory; dates denote listing"),
    "industry_members": ("as_of_date", "historical reconstructed month-end snapshots"),
    "etf_profiles": ("as_of_date", "exchange directory observation"),
    "index_constituents": ("as_of_date", "dated constituent snapshot"),
    "index_bars": ("trade_date", "historical bars"),
    "trading_calendar": ("trade_date", "historical and scheduled trading dates"),
    "name_history": ("start_date", "historical names"),
    "industry_taxonomy": ("as_of_date", "taxonomy snapshot"),
    "industry_crosswalk": ("as_of_date", "taxonomy crosswalk"),
}
CSI_EQUITY_TYPES = {
    "规模": "broad_market", "行业": "industry", "主题": "thematic",
    "策略": "style_strategy", "风格": "style_strategy", "综合": "other_equity",
}


def _lake_roots(root):
    data = root / "data"
    known = [data / "cnequity", data / "market_mvp/lake", data / "market_mvp/status_check/lake",
             *sorted(data.glob("cnequity_refresh_*/**/lake")), data / "etf"]
    return [lake for lake in known if lake.is_dir()]


def _csi_directory(root):
    from openpyxl import load_workbook

    location = root / "data/reference_sources/etf_catalog_lake"
    receipt_file = location / "csi_directory_receipt.json"
    if not receipt_file.is_file():
        return {}, {}
    receipt = json.loads(receipt_file.read_text(encoding="utf-8"))
    path = location / receipt["file"]
    if hashlib.sha256(path.read_bytes()).hexdigest() != receipt["sha256"]:
        raise ValueError(f"CSI index directory digest mismatch: {path}")
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        # The issuer sets the worksheet dimension to A1 even on full exports.
        workbook.active.reset_dimensions()
        raw = workbook.active.values
        header = next(raw)
        indexes = {}
        for values in raw:
            row = dict(zip(header, values))
            code = str(row["指数代码"])
            if code in indexes:
                raise ValueError(f"Duplicate issuer index code: {code}")
            indexes[code] = row
        if len(indexes) != receipt["rows"]:
            raise ValueError("Incomplete CSI index directory")
        return indexes, receipt
    finally:
        workbook.close()


def _registry_row(row, index, receipt):
    code = row["tracking_index_code"]
    name = row["tracking_index_name"]
    snapshot = row["as_of_date"]
    basis = row["classification_basis"]
    status = row["eligibility_status"]
    investment = row["investment_category"]
    evidence = [row["source_url"], basis]
    scope = "domestic_a_shares" if status == "eligible" else "unknown"
    kind, method = "unclassified", "no_matched_issuer_index_category"
    if investment in ("债券基金", "货币市场基金"):
        scope, kind, method = "non_equity", "non_equity", "exchange_investment_category"
    elif investment == "股票基金" and scope == "unknown":
        scope = "equity_market_unverified"
    # A bare index code can collide across publishers. Require the official
    # code and a full/short name match. Never join dated metadata backwards.
    observed = datetime.fromisoformat(receipt["first_seen_at"]).astimezone(SHANGHAI) if receipt else None
    used_csi = bool(index and observed.date().isoformat() == snapshot
                    and name and name in (index["指数全称"], index["指数简称"]))
    if used_csi:
        asset, category = index["资产类别"], index["指数类别"]
        if asset == "股票":
            if kind == "non_equity":
                raise ValueError(f"Conflicting asset evidence for {row['symbol']}")
            if scope == "unknown":
                scope = "equity_market_unverified"
            kind = CSI_EQUITY_TYPES.get(category, "unclassified")
        elif asset in ("固定收益", "期货"):
            scope, kind = "non_equity", "non_equity"
        if kind != "unclassified":
            method = "exchange_index_id_and_name_with_csi_category"
        evidence.append(f"CSI {receipt['url']} sha256={receipt['sha256']} code={code} asset={asset} category={category}")
    elif code in {"399006", "399330", "399673"} and basis.startswith("szse_official_index_methodology:"):
        kind, method = "broad_market", "exchange_verified_size_index_methodology"
    first_seen = row["fetched_at"]
    return dict(etf_id=row["symbol"], etf_name=row["name"], exchange=row["exchange"],
                tracking_index_id=code, tracking_index_name=name,
                fund_category=row["fund_category"], investment_category=investment,
                listed_at=row["list_date"], delisted_at=None, asset_scope=scope,
                eligibility_status=status, as_of_date=snapshot, source=row["source"],
                source_version=row["data_version"], first_seen_at=first_seen, etf_type=kind,
                classification_method=method, evidence=" | ".join(evidence),
                classification_seen_at=max(datetime.fromisoformat(first_seen), observed).isoformat()
                if used_csi else first_seen,
                evidence_level="verified" if kind != "unclassified" else "insufficient")


def _constituent_row(row):
    # CNEquity v0.22 weight is a fraction. Its row contract does not certify
    # completeness. Retain positive membership; never infer a negative member.
    weight = row["weight"]
    if weight is not None and not 0 <= weight <= 1:
        raise ValueError(f"Invalid weight for {row['index_symbol']}/{row['symbol']}")
    # Only an individually established crosswalk may remove a venue suffix.
    code = {"000300.SH": "000300", "399300.SZ": "000300"}.get(row["index_symbol"], row["index_symbol"])
    return dict(tracking_index_id=code, as_of_date=row["as_of_date"], symbol=row["symbol"],
                constituent_weight=weight, complete=False, source=row["source"],
                first_seen_at=row["fetched_at"],
                evidence=f"CNEquity index_constituents {row['index_symbol']} {row['data_version']} {row['fetched_at']}")


def _dataset_audit(frame, column, mode):
    info = {"rows": frame.height, "date_column": column, "mode": mode}
    for field in (column, "fetched_at"):
        if field in frame.columns:
            series = frame[field].drop_nulls()
            info[field] = dict(min=json_value(series.min()), max=json_value(series.max()),
                               distinct=series.n_unique())
    return info


def _add_snapshot(rows, key, row):
    previous = rows.get(key)
    if previous is not None and previous != row:
        raise ValueError(f"Conflicting snapshots across lakes for {key}")
    rows[key] = row


def _project_reference(root):
    store = root / "data/reference"
    if not (store / "CURRENT.json").exists():
        return {}
    revision = json.loads((store / "CURRENT.json").read_text("utf-8"))["data_revision"]
    folder = store / "releases" / revision / "tables"
    counts = {}
    for name in ("stocks", "stock_order", "security_identifiers", "stock_industry_history",
                 "industry_nodes", "identity_crosswalk", "entity_aliases"):
        with (folder / (name + ".jsonl")).open(encoding="utf-8") as stream:
            counts[name] = sum(1 for line in stream if line.strip())
    indices = {}
    for path in [root / "data/market_mvp/stock_index/stock_index.sqlite",
                 *sorted((root / "data").glob("cnequity_refresh_*/factor_check/result/stock_index/stock_index.sqlite"))]:
        if path.exists():
            conn = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
            try:
                indices[path.relative_to(root).as_posix()] = conn.execute("SELECT COUNT(*) FROM rows").fetchone()[0]
            finally:
                conn.close()
    return {"revision": revision, "rows": counts, "stock_index_rows": indices}


def load_reference_inputs(root=Path(".")):
    """Return dated ETF registry rows, constituent rows and per-lake coverage."""
    from cnequity.query import load

    root = Path(root).resolve()
    indexes, receipt = _csi_directory(root)
    audit = {"cnequity_version": metadata.version("cnequity"), "lakes": {},
             "project_reference": _project_reference(root), "index_directory": receipt}
    profiles, members = {}, {}
    for lake in _lake_roots(root):
        lake_info = {}
        audit["lakes"][lake.relative_to(root).as_posix()] = lake_info
        for name, (column, mode) in DATE_COLUMNS.items():
            # Inspect real partitions first. Empty, unsupported optional tables
            # must not create new per-dataset metadata just by being audited.
            if not any((lake / "curated" / name).glob("**/*.parquet")):
                lake_info[name] = {"rows": 0, "mode": "absent"}
                continue
            frame = load(name, data_root=lake)
            lake_info[name] = _dataset_audit(frame, column, mode)
            if name == "etf_profiles":
                for source_row in frame.iter_rows(named=True):
                    row = json_value(source_row)
                    entry = _registry_row(row, indexes.get(row["tracking_index_code"]), receipt)
                    _add_snapshot(profiles, (row["symbol"], row["as_of_date"]), entry)
            elif name == "index_constituents":
                for source_row in frame.iter_rows(named=True):
                    entry = _constituent_row(json_value(source_row))
                    _add_snapshot(members, (entry["tracking_index_id"], entry["as_of_date"], entry["symbol"]), entry)
    registry = [profiles[key] for key in sorted(profiles)]
    audit["registry"] = {
        "rows": len(registry),
        "linked_rows": sum(bool(r["tracking_index_id"]) for r in registry),
        "distinct_index_codes": len({r["tracking_index_id"] for r in registry if r["tracking_index_id"]}),
        "eligibility_status": dict(Counter(r["eligibility_status"] for r in registry)),
        "types": dict(Counter(r["etf_type"] for r in registry)),
    }
    return registry, [members[key] for key in sorted(members)], audit


if __name__ == "__main__":
    _, _, audit = load_reference_inputs()
    print(json.dumps(audit, indent=2, ensure_ascii=False))
