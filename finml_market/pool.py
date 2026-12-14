"""Read-only inputs for daily factors. Dates are exchange-local ISO dates."""
from __future__ import annotations

import json
from functools import cached_property
from pathlib import Path

import pandas as pd

from tools.reference_data.acquire import equity_symbol
from tools.reference_data.api import release_visible
from tools.reference_data.cnequity_adapter import CNEquityAdapter
from tools.reference_data.core import stock_reference as reference_rows
from tools.reference_data.storage import read_release
from .stock_index import StockIndex


FIELDS = {
    "instruments": "symbol name exchange asset_type list_date delist_date",
    "trading_calendar": "trade_date is_trading",
    "trading_status": "trade_date symbol status is_trading risk_warning",
    "daily_bars": "trade_date symbol open high low close amount volume",
    "adj_factors": "trade_date symbol factor adjust_type",
    "index_bars": "trade_date symbol close frequency",
    "industry_members": "as_of_date symbol classification_system l1_code l1_name l2_code l2_name l3_code l3_name",
    "valuation_metrics": "trade_date symbol pe_ttm pb",
    "market_breadth": "trade_date metric_id value",
    "name_history": "symbol name valid_from valid_to",
}
DATES = ("trade_date", "as_of_date", "list_date", "delist_date", "valid_from", "valid_to")
RECONSTRUCTIBLE = {"daily_bars", "index_bars", "adj_factors", "instruments", "industry_members", "trading_calendar"}


def _date(value):
    return pd.Timestamp(value).date().isoformat()


def _utc(value):
    ts = pd.Timestamp(value)
    if ts.tzinfo is None:
        ts = ts.tz_localize("Asia/Shanghai")
    return ts.tz_convert("UTC")


def _empty(dataset):
    return pd.DataFrame(columns=FIELDS[dataset].split() + ["source", "data_version", "fetched_at"])


def _by_symbol(frame):
    if frame["symbol"].duplicated().any():
        raise ValueError("Ambiguous duplicate symbol in a single-date snapshot")
    return frame.set_index("symbol")


class MarketDataAdapter:
    """Pin committed CNEquity revisions at first read. Explicit Parquet overrides are standalone extracts."""

    def __init__(self, lake_root, dataset_roots=None, parquet_files=None):
        self.lake_root = Path(lake_root).resolve()
        if not self.lake_root.is_dir():
            raise FileNotFoundError(self.lake_root)
        self.dataset_roots = {k: Path(v).resolve() for k, v in (dataset_roots or {}).items()}
        self.parquet_files = {k: Path(v).resolve() for k, v in (parquet_files or {}).items()}
        self.sources = {}
        self._heads = {}

    @cached_property
    def identifier_changes(self):
        # Published exchange announcements establish the successor code's
        # first session even when instruments carries the predecessor's IPO.
        return CNEquityAdapter(self.lake_root).identifier_links(observed_at=None)

    def _generation(self, dataset, root, cutoff):
        from cnequity.query import dataset_state

        if dataset not in self._heads:
            item = {"kind": "cnequity", "path": str(root), "dataset": dataset}
            if not any((root / folder / dataset).exists() for folder in ("curated", "derived", "meta/revisions")):
                item["missing"] = True
            else:
                state = dataset_state(dataset, data_root=root)
                item.update(revision=state.revision_id, number=state.revision,
                            revision_at=state.revision_at, digest=state.content_digest)
            self._heads[dataset] = item
        head = self._heads[dataset]
        if cutoff is None or not head.get("revision_at") or _utc(head["revision_at"]) < cutoff:
            return head
        # The public reader accepts an exact generation. Select that generation
        # from retained commit receipts, never from mutable file timestamps.
        receipts = root / "meta" / "revisions" / dataset
        for path in sorted(receipts.glob("[0-9]*-*.json"), reverse=True):
            if int(path.name.split("-")[0]) >= head["number"]:
                continue
            receipt = json.loads(path.read_bytes())
            if receipt["dataset"] != dataset or _utc(receipt["committed_at"]) >= cutoff:
                continue
            return dict(head, revision=receipt["revision_id"], revision_at=receipt["committed_at"],
                        number=receipt["revision"], digest=receipt["content_digest"])
        return dict(head, missing=True, reason="no retained commit before cutoff")

    def read(self, dataset, start=None, end=None, cutoff=None):
        if dataset not in FIELDS:
            raise KeyError(dataset)
        if dataset in self.parquet_files:
            path = self.parquet_files[dataset]
            self.sources[dataset] = {"kind": "parquet_extract", "path": str(path)}
            return pd.read_parquet(path)
        from cnequity.query import load

        root = self.dataset_roots.get(dataset, self.lake_root)
        if not root.is_dir():
            raise FileNotFoundError(root)
        item = self._generation(dataset, root, cutoff)
        self.sources[dataset] = item
        if item.get("missing"):
            return _empty(dataset)
        # The pool applies Beijing's exchange start with its own PIT catalogue,
        # which may come from an independently versioned reference lake.
        frame = load(dataset, data_root=root, start=start, end=end, revision=item.get("revision"),
                     include_otc=dataset in {"daily_bars", "adj_factors"})
        return frame.to_pandas()


class _FrameAdapter:
    def __init__(self, frames):
        self.frames = frames
        self.sources = {name: {"kind": "in_memory"} for name in frames}

    def read(self, dataset, start=None, end=None, cutoff=None):
        return self.frames.get(dataset, _empty(dataset)).copy()


def _visible(frame, cutoff):
    # A published fact can enter the lake later. All supplied time constraints
    # must hold, and at least one local observation clock must be known.
    seen = pd.Series(False, index=frame.index)
    allowed = pd.Series(True, index=frame.index)
    for col in ("fetched_at", "observed_at", "available_at", "source_published_at"):
        if col in frame:
            ts = pd.to_datetime(frame[col], format="mixed", utc=True, errors="coerce")
            allowed &= frame[col].isna() | ts.lt(cutoff)
            if col != "source_published_at":
                seen |= ts.notna()
    return frame.loc[allowed & seen]


class MarketDataPool:
    def __init__(self, adapter, reference_store=None, mode="strict"):
        if mode not in {"strict", "reconstructed"}:
            raise ValueError("mode must be strict or reconstructed")
        self.adapter = adapter
        self.reference_store = reference_store
        self.mode = mode
        self.review_sources = {}

    @classmethod
    def from_frames(cls, frames, mode="strict"):
        return cls(_FrameAdapter(frames), mode=mode)

    @property
    def sources(self):
        return {"availability_mode": self.mode, **self.adapter.sources, "retrospective_review": self.review_sources.copy()}

    def read(self, dataset, start=None, end=None, as_of=None):
        """Filter source vintages and exchange dates. read without as_of is for inventory/review."""
        strict = self.mode == "strict" or dataset not in RECONSTRUCTIBLE
        cutoff = _utc(as_of) if as_of is not None else None
        frame = self.adapter.read(dataset, start, end, cutoff=cutoff if strict else None).copy()
        if frame.empty:
            return _empty(dataset)
        required = set(FIELDS[dataset].split()) - {"risk_warning", "l1_name", "l2_name", "l3_name", "name", "exchange"}
        missing = required.difference(frame.columns)
        if missing:
            raise ValueError(f"{dataset} lacks required fields: {sorted(missing)}")
        for col in set(DATES).intersection(frame.columns):
            frame[col] = pd.to_datetime(frame[col]).dt.strftime("%Y-%m-%d").astype("string")
        day_col = next((c for c in ("trade_date", "as_of_date") if c in frame), None)
        if day_col:
            if start is not None:
                frame = frame.loc[frame[day_col].ge(_date(start))]
            if end is not None:
                frame = frame.loc[frame[day_col].le(_date(end))]
        if as_of is not None:
            if day_col and dataset != "trading_calendar":
                frame = frame.loc[frame[day_col].le(cutoff.tz_convert("Asia/Shanghai").date().isoformat())]
            if strict:
                frame = _visible(frame, cutoff)
        if dataset == "daily_bars":
            # v1 mixes lots and shares across sources. Other columns retain their source values.
            versions = frame.get("data_version", pd.Series(index=frame.index, dtype="string"))
            frame.loc[~versions.eq("v2").fillna(False), "volume"] = float("nan")
        if dataset in {"daily_bars", "adj_factors"}:
            beijing = frame["symbol"].str.endswith(".BJ")
            if beijing.any():
                dates = frame.loc[beijing, "trade_date"]
                listings = frame.loc[beijing, "symbol"].map(self.instruments(as_of)["list_date"])
                listed_on_exchange = dates.ge("2020-07-27") & dates.ge(listings)
                frame = frame.drop(dates.index[~listed_on_exchange.fillna(False)])
        return frame

    def sessions(self, start=None, end=None, as_of=None):
        cal = self.read("trading_calendar", start, end, as_of)
        if cal["trade_date"].duplicated().any():
            raise ValueError("Duplicate calendar date")
        return sorted(cal.loc[cal["is_trading"].eq(True), "trade_date"].dropna())

    def instruments(self, as_of=None):
        rows = self.read("instruments", as_of=as_of)
        ordinary = rows["symbol"].map(lambda s: isinstance(s, str) and equity_symbol(s.partition(".")[0]) == s)
        rows = rows.loc[rows["asset_type"].eq("stock") & ordinary]
        return _by_symbol(rows)

    def stock_ids(self):
        return sorted(self.instruments().index)

    def _code_periods(self, as_of):
        changes = getattr(self.adapter, "identifier_changes", ())
        for change in changes:
            if self.mode == "strict" and _utc(change["source_published_at"]) >= _utc(as_of):
                continue
            yield change["old_symbol"], change["new_symbol"], change["effective_date"], change["source_ref"]

    def eligibility(self, trade_date, as_of, stock_ids):
        day = _date(trade_date)
        attrs = self.instruments(as_of).reindex(stock_ids)
        result = pd.DataFrame(index=pd.Index(stock_ids, name="stock_id"))
        listed, delisted = attrs["list_date"].astype("string"), attrs["delist_date"].astype("string")
        delisted_now = delisted.lt(day).fillna(False).where(listed.notna() | delisted.notna())
        invalid = delisted.lt(listed).fillna(False)
        result["delisted_mask"] = delisted_now.mask(invalid).astype("boolean")
        result["listed_mask"] = (listed.le(day) & ~delisted_now).mask(invalid).astype("boolean")
        for old, new, effective, _ in self._code_periods(as_of):
            if day < effective and new in result.index:
                result.at[new, "listed_mask"] = False
            if day >= effective and old in result.index:
                result.at[old, "listed_mask"] = False
                result.at[old, "delisted_mask"] = True
        status = self.read("trading_status", day, day)
        self.review_sources["trading_status"] = self.adapter.sources.get("trading_status", {}).copy()
        review = _by_symbol(status).reindex(stock_ids)
        result["review_status"] = review["status"].astype("string")
        result["review_is_st"] = _risk_warning(review)
        result["review_source"] = review.get("source")
        result["review_fetched_at"] = review.get("fetched_at")
        visible = self.read("trading_status", day, day, as_of)
        # Carried status and bar-derived decisions cannot certify a noon observation.
        if "source" not in visible:
            visible = visible.assign(source=pd.NA)
        sources = visible["source"].astype("string")
        visible = visible.loc[sources.notna() & ~sources.str.endswith("_cached").fillna(False)]
        current_boards = visible["source"].isin(["eastmoney", "tdx_protocol"])
        if current_boards.any():
            snapshots = visible.loc[current_boards]
            times = pd.to_datetime(snapshots["fetched_at"], format="mixed", utc=True, errors="coerce")
            same_session = times.dt.tz_convert("Asia/Shanghai").dt.strftime("%Y-%m-%d").eq(day)
            visible = visible.drop(snapshots.index[~same_session.fillna(False)])
        if _utc(as_of).tz_convert("Asia/Shanghai") < pd.Timestamp(day, tz="Asia/Shanghai") + pd.Timedelta(hours=15):
            visible = visible.loc[~visible["source"].isin(["derived_bar_gap", "derived_traded", "baostock"])]
        known = _by_symbol(visible).reindex(stock_ids)
        result["suspended_mask"] = known["status"].astype("string").eq("suspended")
        result["is_trading"] = known["is_trading"].astype("boolean") & ~known["status"].astype("string").isin(["suspended", "delisted"])
        result["is_st"] = _risk_warning(known)
        return result

    @cached_property
    def reference_revision(self):
        if self.reference_store is None:
            return None
        return json.loads((Path(self.reference_store) / "CURRENT.json").read_bytes())["data_revision"]

    @cached_property
    def _reference_release(self):
        return read_release(self.reference_store, revision=self.reference_revision)

    def stock_master(self, trade_date, as_of=None):
        """As-of ticker master. Stage A supplies separately dated aliases, industry levels and issuer lineage."""
        day = _date(trade_date)
        cutoff = _utc(as_of or day + " 12:00")
        inst = self.instruments(cutoff).rename_axis("stock_id")
        master = inst.rename(columns={"name": "stock_name", "list_date": "listing_date",
                                      "delist_date": "delisting_date"}).copy()
        # Name is an as-observed snapshot, so a reconstructed old listing cannot inherit its current name.
        seen = pd.to_datetime(master.get("fetched_at", pd.Series(pd.NaT, index=master.index)),
                              format="mixed", utc=True).dt.tz_convert("Asia/Shanghai")
        master["valid_from"] = seen.dt.strftime("%Y-%m-%d")
        master["valid_to"] = None
        master.loc[seen.isna() | seen.gt(cutoff) | master["valid_from"].gt(day), "stock_name"] = None
        master["company_name"] = None
        master["aliases"] = [[] for _ in master.index]
        master["alias_history"] = [[] for _ in master.index]
        master["industry_system"] = None
        master["industry_observation_date"] = None
        master["industry_valid_from"] = None
        master["industry_valid_to"] = None
        master["name_valid_from"] = master["valid_from"]
        master["name_valid_to"] = None
        master["permanent_id"] = None
        master["legacy_row_index"] = pd.Series(pd.NA, index=master.index, dtype="Int64")
        for n in (1, 2, 3):
            master[f"industry_l{n}_id"] = None
            master[f"industry_l{n}_name"] = None
        master["provenance"] = master.get("source", pd.Series("input", index=master.index)).astype("string") + ":instruments"
        if self.reference_store is not None:
            self._join_reference(master, day, cutoff)
        else:
            industry = self.read("industry_members", end=day, as_of=cutoff)
            sw = industry.loc[industry["classification_system"].eq("sw")]
            # Use one complete dated snapshot. A missing name or membership stays unknown.
            if not sw.empty:
                snapshot = _by_symbol(sw.loc[sw["as_of_date"].eq(sw["as_of_date"].max())]).reindex(master.index)
                master["industry_system"] = snapshot["classification_system"]
                master["industry_observation_date"] = snapshot["as_of_date"]
                for n in (1, 2, 3):
                    master[f"industry_l{n}_id"] = snapshot[f"l{n}_code"]
                    master[f"industry_l{n}_name"] = snapshot.get(f"l{n}_name")
                master.loc[snapshot["as_of_date"].notna(), "provenance"] += ";industry_members:sw"
        names = self.read("name_history", as_of=cutoff)
        names = names.loc[names["valid_from"].le(day) & names["symbol"].isin(master.index)]
        for symbol, group in names.groupby("symbol"):
            records = group[["name", "valid_from", "valid_to"]].rename(columns={"name": "alias"}).to_dict("records")
            master.at[symbol, "alias_history"] = master.at[symbol, "alias_history"] + records
            active = group.loc[group["valid_to"].isna() | group["valid_to"].gt(day)]
            if not active.empty:
                if active["name"].nunique() != 1:
                    raise ValueError(f"Conflicting effective names for {symbol} on {day}")
                latest = active.sort_values("valid_from").iloc[-1]
                master.at[symbol, "stock_name"] = latest["name"]
                master.at[symbol, "name_valid_from"] = latest["valid_from"]
                master.at[symbol, "name_valid_to"] = latest["valid_to"]
                master.at[symbol, "provenance"] += ";name_history"
        for old, new, effective, evidence in self._code_periods(cutoff):
            if new in master.index:
                master.at[new, "valid_from"] = effective
                master.at[new, "provenance"] += f";identifier_notice:{evidence}"
            if old in master.index:
                master.at[old, "valid_from"] = master.at[old, "listing_date"]
                master.at[old, "valid_to"] = effective
                master.at[old, "provenance"] += f";identifier_notice:{evidence}"
        master["availability_mode"] = self.mode
        return master.reset_index()

    def _join_reference(self, master, day, cutoff):
        tables, manifest = self._reference_release
        if not release_visible(manifest, day, self.mode, cutoff.to_pydatetime()):
            return
        known_at = cutoff.isoformat() if self.mode == "strict" else None
        rows = reference_rows(tables, day, mode=self.mode, known_at=known_at, include_inactive=True)
        stocks = {r["record_id"]: r for r in tables["stocks"]}
        mappings = {r["record_id"]: r for r in tables["stock_industry_history"]}
        orders = {r["stock_id"]: r["row_id"] for r in tables["stock_order"]}
        alias_history = {}
        for r in tables["entity_aliases"]:
            if self.mode == "strict" and _utc(r["available_at"]) >= cutoff:
                continue
            if r.get("valid_from") and r["valid_from"] > day:
                continue
            alias_history.setdefault(r["entity_id"], []).append(
                {k: r.get(k) for k in ("alias", "valid_from", "valid_to", "available_at", "source_ref")})
        # Preserve the permanent-ID crosswalk for retired codes as well.
        for identifier in tables["security_identifiers"]:
            code = identifier["symbol"]
            if code in master.index and (self.mode != "strict" or _utc(identifier["available_at"]) < cutoff):
                master.at[code, "permanent_id"] = identifier["stock_id"]
                master.at[code, "legacy_row_index"] = orders[identifier["stock_id"]]
        for row in rows:
            code = row.get("symbol")
            if code not in master.index:
                continue
            stock = stocks.get(row.get("stock_record_id"), {})
            mapping = mappings.get(row.get("mapping_record_id"), {})
            for name, value in {
                "stock_name": row.get("stock_name"), "company_name": row.get("company_legal_name"),
                "name_valid_from": stock.get("name_valid_from"), "name_valid_to": stock.get("name_valid_to"),
                "valid_from": stock.get("symbol_valid_from"), "valid_to": stock.get("symbol_valid_to"),
                "aliases": row.get("other_names", []), "alias_history": alias_history.get(stock.get("issuer_id"), []),
                "industry_system": row.get("taxonomy_id"), "industry_observation_date": row.get("mapping_date"),
                "industry_valid_from": mapping.get("valid_from"), "industry_valid_to": mapping.get("valid_to"),
            }.items():
                master.at[code, name] = value
            master.at[code, "provenance"] += f";{manifest['data_revision']};{row.get('mapping_record_id') or ''}"
            for n, level in enumerate(("f", "s", "t"), 1):
                for field in ("id", "name"):
                    master.at[code, f"industry_l{n}_{field}"] = row.get(f"{level}_{field}")


def _risk_warning(status):
    warning = status.get("risk_warning", pd.Series(pd.NA, index=status.index, dtype="boolean")).astype("boolean")
    return warning.mask(status["status"].astype("string").str.lower().isin(["st", "*st"]), True)
