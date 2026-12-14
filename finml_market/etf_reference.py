"""Dated industry, ETF and tracked-index reference. All intervals are [start,end).

Default queries reconstruct source-effective history. Supplying known_at additionally
restricts all source observations to before that instant. Constituents are exact-day
tracked-index evidence, never claims about the fund's own physical portfolio.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timezone
from functools import lru_cache
from pathlib import Path
import math
import tempfile
import json
import hashlib
import os
import sqlite3
from contextlib import closing

import pyarrow as pa
import pyarrow.parquet as pq

from .reference_catalog import LEVELS, distinct, earliest, following, latest, stage_catalog

DEFAULT = Path("data/scope_mapping/reference")
REGISTRY = "etf_id etf_name exchange tracking_index_id tracking_index_name fund_category investment_category listed_at delisted_at asset_scope eligibility_status as_of_date source source_version first_seen_at etf_type valid_from valid_to evidence evidence_level".split()
RELATION = "etf_id industry_id relation_type exposure_weight classification_method evidence_level valid_from valid_to tracking_index_id source evidence first_seen_at".split()
CONSTITUENT = "tracking_index_id as_of_date symbol constituent_weight complete source evidence first_seen_at".split()
STOCK_MAP = "stock_id symbol industry_l1_id industry_l2_id industry_l3_id etf_id relation_type matched_industry_id is_actual_constituent constituent_weight as_of_date source evidence_level constituent_source constituent_evidence constituent_basis".split()
TYPES = {"exposure_weight": pa.float64(), "constituent_weight": pa.float64(),
         "is_actual_constituent": pa.bool_(), "complete": pa.bool_(), "is_listed": pa.bool_(),
         "aliases": pa.list_(pa.string())}


def _write(path, rows, required=()):
    cols = dict.fromkeys([*required, *(k for row in rows for k in row)])
    arrays = {}
    for col in cols:
        values = [r.get(col) for r in rows]
        if any(isinstance(v, dict) for v in values):
            values = [json.dumps(v, ensure_ascii=False, sort_keys=True) if isinstance(v, dict) else v for v in values]
        dtype = TYPES.get(col)
        if dtype is None and not any(v is not None for v in values):
            dtype = pa.string()
        arrays[col] = pa.array(values, type=dtype)
    pq.write_table(pa.table(arrays), path, compression="zstd")


def _records(rows):
    if hasattr(rows, "to_dict"):
        rows = rows.astype(object).where(rows.notna(), None).to_dict("records")
    return [dict(r) for r in rows]


def _within(row, day):
    return row["valid_from"] <= day and (not row.get("valid_to") or day < row["valid_to"])


def _day(value):
    return date.fromisoformat(str(value)[:10]).isoformat()


def _instant(value):
    stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("known_at and observation clocks require a timezone")
    return stamp.astimezone(timezone.utc)


def _last_observation(*clocks):
    clocks = [c for c in clocks if c]
    return max(clocks, key=_instant) if clocks else None


def _profiles(registry):
    out = []
    by_id = defaultdict(list)
    for r in registry:
        by_id[r["etf_id"]].append(r)
    for rows in by_id.values():
        ordered = sorted(rows, key=lambda r: r.get("valid_from") or r["as_of_date"])
        for i, row in enumerate(ordered):
            supplied_start = row.get("valid_from")
            start = latest(supplied_start or row["as_of_date"], row.get("listed_at"))
            end = earliest(row.get("valid_to"), following(row.get("delisted_at")),
                           (ordered[i+1].get("valid_from") or ordered[i+1]["as_of_date"])
                           if i + 1 < len(ordered) else None,
                           following(row["as_of_date"]) if not supplied_start else None)
            if end and start >= end:
                if i + 1 < len(ordered) and (ordered[i+1].get("valid_from") or ordered[i+1]["as_of_date"]) == (supplied_start or row["as_of_date"]):
                    raise ValueError(f"Conflicting ETF profiles at the same effective date: {row['etf_id']}")
                continue
            out.append(dict(row, valid_from=start, valid_to=end))
    return out


def _relations(inputs, profiles):
    out = []
    by_id = defaultdict(list)
    for p in profiles:
        by_id[p["etf_id"]].append(p)
    for r in inputs:
        if r["relation_type"] not in {"tracks_industry_index", "industry_exposure", "thematic_overlap", "candidate"}:
            raise ValueError("Unknown ETF relation")
        if r["relation_type"] == "candidate" and r["evidence_level"] not in {"candidate", "insufficient"}:
            raise ValueError("Candidate relation requires candidate or insufficient evidence")
        pinned_index = r.get("tracking_index_id")
        if not pinned_index:
            active = [p for p in by_id[r["etf_id"]] if _within(p, r["valid_from"])]
            pinned_index = active[0].get("tracking_index_id") if active else None
        for p in by_id[r["etf_id"]]:
            if p.get("tracking_index_id") != pinned_index:
                continue
            start = latest(r["valid_from"], p["valid_from"])
            end = earliest(r.get("valid_to"), p.get("valid_to"))
            if not end or start < end:
                out.append(dict(r, valid_from=start, valid_to=end, tracking_index_id=pinned_index,
                                first_seen_at=_last_observation(r.get("first_seen_at"), p.get("first_seen_at"),
                                                                p.get("classification_seen_at"))))
    return out


class MarketReferenceProvider:
    """A portable Parquet reference API. No collection modules, feeds or network."""

    def __init__(self, directory=DEFAULT, *, known_at=None):
        self.directory = Path(directory)
        pointer = self.directory / "CURRENT.json"
        if pointer.exists():
            version = json.loads(pointer.read_text("utf8"))["revision"]
            if len(version) != 64 or any(c not in "0123456789abcdef" for c in version):
                raise ValueError("Invalid ETF reference revision")
            self.directory = self.directory / "releases" / version
        self.known_at = _instant(known_at) if known_at else None
        self._tables = {}
        for name in ["stocks", "identifiers", "industry_hierarchy", "stock_industry_history",
                     "entity_records", "entity_aliases", "etf_registry", "etf_industry_map",
                     "index_constituents"]:
            rows = pq.ParquetFile(self.directory / (name + ".parquet")).read().to_pylist()
            if self.known_at:
                rows = [r for r in rows if self._visible(r)]
            self._tables[name] = rows

    def _visible(self, row):
        stamp = _last_observation(row.get("first_seen_at"), row.get("available_at"),
                                  row.get("classification_seen_at"))
        return bool(stamp and _instant(stamp) < self.known_at)

    def get_entity_aliases(self):
        return [dict(r) for r in self._tables["entity_aliases"]]

    def get_entity_records(self):
        return [dict(r) for r in self._tables["entity_records"]]

    def get_etf_registry(self, as_of):
        return [dict(r) for r in self._tables["etf_registry"] if _within(r, _day(as_of))]

    @lru_cache(maxsize=8)
    def _industries(self, day):
        rows = sorted((r for r in self._tables["industry_hierarchy"] if _within(r, day)),
                      key=lambda r: (r["industry_id"], r["valid_from"], r.get("label_date") or ""))
        return {r["industry_id"]: r for r in rows}

    def get_industries(self, as_of):
        return [dict(r) for r in self._industries(_day(as_of)).values()]

    def get_industry_parent(self, industry_id, as_of):
        nodes = self._industries(_day(as_of))
        parent = nodes.get(industry_id, {}).get("parent_industry_id")
        return dict(nodes[parent]) if parent in nodes else None

    def get_industry_children(self, industry_id, as_of):
        return [r for r in self.get_industries(as_of) if r["parent_industry_id"] == industry_id]

    @lru_cache(maxsize=8)
    def _assignments(self, day):
        # Latest dated claim wins only within one system/version, if unambiguous.
        groups = defaultdict(list)
        for r in self._tables["stock_industry_history"]:
            if _within(r, day):
                groups[r["stock_id"], r["taxonomy_id"], r["industry_level"]].append(r)
        result = defaultdict(list)
        for (sid, _, _), values in groups.items():
            latest_date = max(r["snapshot_date"] for r in values)
            latest_rows = [r for r in values if r["snapshot_date"] == latest_date]
            if len({(r["symbol"], r["industry_id"]) for r in latest_rows}) == 1:
                result[sid].append(latest_rows[0])
        return result

    def get_stock_industries(self, stock_id, as_of):
        day = _day(as_of)
        nodes = self._industries(day)
        return [nodes.get(r["industry_id"], {}) | r |
                {"relation_type": "industry_membership", "evidence_level": "derived"
                 if r["assignment_quality"] == "source_reconstructed" else "verified"}
                for r in self._assignments(day).get(stock_id, [])]

    def get_industry_stocks(self, industry_id, as_of):
        day = _day(as_of)
        return [r | {"relation_type": "industry_membership", "evidence_level": "derived"
                     if r["assignment_quality"] == "source_reconstructed" else "verified"}
                for members in self._assignments(day).values() for r in members if r["industry_id"] == industry_id]

    @lru_cache(maxsize=8)
    def _stock_rows(self, day):
        ids = defaultdict(list)
        for r in self._tables["identifiers"]:
            if _within(r, day):
                ids[r["stock_id"]].append(r)
        stocks = {}
        history = self._assignments(day)
        for s in self._tables["stocks"]:
            if not s["list_date"] or s["list_date"] > day or (s["delist_date"] and s["delist_date"] < day):
                continue
            sid = s["stock_id"]
            symbol_ids = ids[sid]
            verified = {r["symbol"] for r in symbol_ids if r["verification_status"] == "verified"}
            symbols = verified or {r["symbol"] for r in symbol_ids} or {r["symbol"] for r in history.get(sid, [])}
            symbol = s["symbol"] if symbols == {s["symbol"]} else None
            if symbols and not symbol:
                continue
            name = s["name_valid_from"] and s["name_valid_from"] <= day and (not s["name_valid_to"] or day < s["name_valid_to"])
            membership = {r["industry_level"] + "_id": r["industry_id"] for r in history.get(sid, [])
                          if r["taxonomy_id"] == "sw:2021"}
            stocks[sid] = dict(stock_id=sid, symbol=symbol, stock_name=s["stock_name"] if name else None,
                               company_legal_name=s["company_legal_name"] if name else None,
                               entity_id=s["issuer_id"], listed_at=s["list_date"], delisted_at=s["delist_date"],
                               source=s["source"], evidence=s["source_ref"], **{k+"_id": membership.get(k+"_id") for k in LEVELS})
        legal_names = defaultdict(list)
        for alias in self._tables["entity_aliases"]:
            if alias.get("alias_type") == "company_legal_name" and _within(alias, day):
                legal_names[alias["entity_id"]].append(alias)
        for row in stocks.values():
            names = legal_names.get(row["entity_id"], [])
            newest = max((n["valid_from"] for n in names), default=None)
            latest_names = [n for n in names if n["valid_from"] == newest]
            if len({n["alias"] for n in latest_names}) == 1:
                row["company_legal_name"] = latest_names[0]["alias"]
                row["company_name_evidence"] = latest_names[0]["evidence"]
                row["company_name_valid_from"] = newest
                row["company_name_valid_to"] = latest_names[0]["valid_to"]
                row["company_name_validity_basis"] = latest_names[0].get("validity_basis")
                row["company_name_available_at"] = latest_names[0].get("available_at")
                row["company_name_source_published_at"] = latest_names[0].get("source_published_at")
        return stocks

    def get_stock_registry(self, as_of):
        return [dict(r) for r in self._stock_rows(_day(as_of)).values()]

    @lru_cache(maxsize=8)
    def _relations_on(self, day):
        profiles = {r["etf_id"]: r for r in self.get_etf_registry(day)}
        return [dict(r, etf_name=profiles[r["etf_id"]]["etf_name"],
                     etf_type=profiles[r["etf_id"]]["etf_type"], as_of_date=day)
                for r in self._tables["etf_industry_map"] if _within(r, day) and r["etf_id"] in profiles]

    def get_industry_etfs(self, industry_id, as_of):
        return [dict(r) for r in self._relations_on(_day(as_of)) if r["industry_id"] == industry_id]

    def get_etf_industry_exposures(self, etf_id, as_of):
        return [dict(r) for r in self._relations_on(_day(as_of)) if r["etf_id"] == etf_id]

    @lru_cache(maxsize=8)
    def _components_on(self, day):
        by_index = defaultdict(dict)
        symbols = defaultdict(list)
        for sid, row in self._stock_rows(day).items():
            if row["symbol"]:
                symbols[row["symbol"]].append(sid)
        for c in self._tables["index_constituents"]:
            if c["as_of_date"] != day:
                continue
            key = c["symbol"]
            stock_ids = symbols[key]
            index = by_index[c["tracking_index_id"]]
            if key in index:
                raise ValueError(f"Duplicate index constituent {day} {c['tracking_index_id']} {key}")
            index[key] = dict(c, stock_id=stock_ids[0] if len(stock_ids) == 1 else None,
                              relation_type="index_constituent", evidence_level="verified")
        return by_index

    def get_etf_constituents(self, etf_id, as_of):
        day = _day(as_of)
        for profile in self.get_etf_registry(day):
            if profile["etf_id"] == etf_id:
                return [dict(c, etf_id=etf_id) for c in
                        self._components_on(day).get(profile.get("tracking_index_id"), {}).values()]
        return []

    @lru_cache(maxsize=4)
    def _stock_map_on(self, day):
        stocks = self._stock_rows(day)
        indirect = defaultdict(list)
        industry_members = defaultdict(list)
        for sid, members in self._assignments(day).items():
            for m in members:
                industry_members[m["industry_id"]].append(sid)
        for r in self._relations_on(day):
            # An observed exposure in an index is insufficient to call the fund
            # a related industry ETF for every other stock in that industry.
            if r["relation_type"] != "industry_exposure":
                for sid in industry_members[r["industry_id"]]:
                    indirect[r["etf_id"]].append((sid, r))
        output = defaultdict(list)
        for p in self.get_etf_registry(day):
            etf = p["etf_id"]
            components = self._components_on(day).get(p.get("tracking_index_id"), {})
            complete = bool(components) and all(c.get("complete") is True for c in components.values())
            links = defaultdict(list)
            for sid, r in indirect[etf]:
                links[sid].append(r)
            for c in components.values():
                if c["stock_id"]:
                    links.setdefault(c["stock_id"], [])
            for sid, relations in links.items():
                if sid not in stocks:
                    continue
                s = stocks[sid]
                component = components.get(s["symbol"])
                c = component if component and component["stock_id"] == sid else None
                actual = True if c else (False if complete and s["symbol"] and not component else None)
                for r in relations or [None]:
                    proof = c or (next(iter(components.values())) if actual is False else {})
                    output[sid].append(dict(stock_id=sid, symbol=s["symbol"], etf_id=etf,
                                            **{k + "_id": s[k + "_id"] for k in LEVELS},
                                            relation_type=r["relation_type"] if r else "index_constituent",
                                            matched_industry_id=r["industry_id"] if r else None,
                                            is_actual_constituent=actual, constituent_weight=c.get("constituent_weight") if c else None,
                                            as_of_date=day, source=(r or c)["source"], evidence_level=(r or c)["evidence_level"],
                                            evidence=(r or c)["evidence"], constituent_source=proof.get("source"),
                                            constituent_evidence=proof.get("evidence"), constituent_basis="tracked_index" if proof else None))
        return output

    def get_stock_related_etfs(self, stock_id, as_of):
        return [dict(r) for r in self._stock_map_on(_day(as_of)).get(stock_id, [])]


def _exposures(provider, dates):
    result = []
    for day in sorted(dates):
        stocks = provider._stock_rows(day)
        profiles = provider.get_etf_registry(day)
        for index, by_symbol in provider._components_on(day).items():
            components = list(by_symbol.values())
            weights = [c.get("constituent_weight") for c in components]
            weighted = (all(c.get("complete") is True for c in components)
                        and all(isinstance(w, (float, int)) and math.isfinite(w) and 0 <= w <= 1 for w in weights)
                        and abs(sum(weights) - 1) <= .001)
            groups = defaultdict(list)
            missing = set()
            for c in components:
                stock = stocks.get(c["stock_id"], {})
                for level in LEVELS:
                    iid = stock.get(level + "_id")
                    if iid:
                        groups[level, iid].append(c)
                    else:
                        missing.add(level)
            for p in profiles:
                if p.get("tracking_index_id") != index:
                    continue
                member_sources = [a["available_at"] for c in components
                                  for a in provider._assignments(day).get(c["stock_id"], [])]
                observations = [p.get("first_seen_at"), *(c.get("first_seen_at") for c in components), *member_sources]
                clock = max(observations, key=_instant) if observations and all(observations) else None
                for (level, iid), group in groups.items():
                    weight = sum(c["constituent_weight"] for c in group) if weighted and level not in missing else None
                    result.append(dict(etf_id=p["etf_id"], industry_id=iid, tracking_index_id=index,
                                       relation_type="industry_exposure", exposure_weight=weight,
                                       valid_from=day, valid_to=following(day), classification_method="dated_index_members_by_sw2021",
                                       evidence_level="derived", source=components[0]["source"],
                                       evidence=f"{group[0]['evidence']} | {len(group)}/{len(components)} members; SW2021 on {day}",
                                       first_seen_at=clock))
    return result


def build_reference(output, registry, relations, constituents, *, store="data/reference",
                    extra_history=(), demo_dates=("2026-10-30", "2026-11-16")):
    """Build from Stage A plus normalized provider inputs, without new collection."""
    from tools.reference_data.storage import read_release

    tables, manifest = read_release(store)
    if manifest.get("is_demo"):
        raise ValueError("A demonstration release cannot supply real ETF reference data")
    from .reference_reconciliation import reconcile_reference
    tables, reconciliation = reconcile_reference(tables, Path(__file__).resolve().parents[1])
    catalog = stage_catalog(tables, extra_history)
    catalog["stock_index_crosswalk"] = reconciliation
    names = json.loads((Path(__file__).resolve().parents[1] / "config/dated_issuer_names.json").read_text("utf8"))
    return write_reference(output, catalog, registry, relations, constituents, demo_dates,
                           stock_revision=manifest["data_revision"], name_observations=names)


def write_reference(output, catalog, registry, relations, constituents, demo_dates=(), *,
                    stock_revision=None, name_observations=()):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    registry = _profiles(_records(registry))
    relations = _relations(_records(relations), registry)
    constituents = _records(constituents)
    with tempfile.TemporaryDirectory(dir=output.parent) as temporary:
        stage = Path(temporary)
        for name, rows in catalog.items():
            _write(stage / (name + ".parquet"), rows)
        _write(stage / "etf_registry.parquet", registry, REGISTRY)
        _write(stage / "index_constituents.parquet", constituents, CONSTITUENT)
        _write(stage / "etf_industry_map.parquet", relations, RELATION)
        provider = MarketReferenceProvider(stage)
        from .index_aliases import dated_names

        entities, aliases = dated_names(provider, [*constituents, *name_observations])
        if entities:
            _write(stage / "entity_records.parquet", catalog["entity_records"] + entities)
            _write(stage / "entity_aliases.parquet", catalog["entity_aliases"] + aliases)
        dates = {c["as_of_date"] for c in constituents}
        relations.extend(_exposures(provider, dates))
        _write(stage / "etf_industry_map.parquet", relations, RELATION)
        provider._tables["etf_industry_map"] = relations
        snapshots = sorted(dates | set(demo_dates) | {p["as_of_date"] for p in registry})
        stock_map = [r for day in snapshots for rows in provider._stock_map_on(day).values() for r in rows]
        _write(stage / "stock_industry_etf_map.parquet", stock_map, STOCK_MAP)
        # Readers pin an immutable revision. A killed or competing writer cannot
        # expose a mixed generation through the provider. Root exports use hard
        # links to the same Parquets; reruns refresh them without duplicating data.
        from tools.reference_data.storage import atomic_json

        files = sorted(stage.glob("*.parquet"))
        digests = {}
        for file in files:
            with file.open("rb") as handle:
                digests[file.name] = hashlib.file_digest(handle, "sha256").hexdigest()
        metadata = dict(sha256=digests, stock_revision=stock_revision)
        version = hashlib.sha256(json.dumps(metadata, sort_keys=True).encode()).hexdigest()
        release = output / "releases" / version
        with closing(sqlite3.connect(output / "publish.sqlite", timeout=60)) as gate, gate:
            gate.execute("BEGIN IMMEDIATE")
            release.mkdir(parents=True, exist_ok=True)
            for file in files:
                pinned = release / file.name
                if not pinned.exists():
                    os.link(file, pinned)
                file.replace(output / file.name)
            atomic_json(release / "manifest.json", dict(metadata, revision=version))
            atomic_json(output / "CURRENT.json", {"revision": version})
    return MarketReferenceProvider(output)
