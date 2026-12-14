"""Daily, source-observation replay of admitted economic facts in a bounded sample."""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from tools.news_comparison.inputs import DIMS, LEVELS
from tools.info_factor_demo.scope_policy import SUBGROUP_BOUNDARIES
from tools.scope_news.processor import StructuredNewsStore, effective_session


NEWS_COLUMNS = [f"NEWS_{channel}_{dim}" for channel in ("SELF", "CONTEXT") for dim in DIMS]
# Map nearest shared level to the registered tree-difference weight.
WEIGHTS = (0.2, 0.4, 0.6, 1.0)


def _json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _extra_rows(extra_units, sessions):
    rows = []
    seen = set()
    for supplied in extra_units:
        row = dict(supplied)
        uid = row["unit_id"]
        if uid in seen:
            raise ValueError(f"Duplicate supplementary news unit {uid}")
        seen.add(uid)
        if row["scope_level"] not in LEVELS or not row["scope_targets"] or not row["evidence_spans"]:
            raise ValueError(f"Missing scope or source evidence for {uid}")
        scores = row["dimension_values"]
        if set(scores) - set(DIMS) or any(v not in (None, -2, -1, 0, 1, 2) for v in scores.values()):
            raise ValueError(f"Invalid economic dimension for {uid}")
        if not 0 <= row["extraction_confidence"] <= 1 or not 0 <= row.get("novelty", 1) <= 1:
            raise ValueError(f"Invalid news weight for {uid}")
        row.update(canonical_fact_id=row.get("canonical_fact_id", uid),
                   score_group_id=row.get("score_group_id", uid),
                   effective_trade_date=effective_session(row["available_at"], sessions),
                   dimension_values={dim: scores.get(dim) for dim in DIMS},
                   origin="supplement")
        rows.append(row)
    return rows


class IndustryPaths:
    def __init__(self, root):
        directory = Path(root) / "data/scope_mapping/reference"
        self.release = json.loads((directory / "CURRENT.json").read_text("utf8"))["revision"]
        self.rows = pq.read_table(directory / "releases" / self.release / "industry_hierarchy.parquet").to_pylist()

    def on(self, day):
        nodes = {}
        for row in sorted(self.rows, key=lambda r: (r["valid_from"], r.get("label_date") or "")):
            if row["valid_from"] <= day and (not row["valid_to"] or day < row["valid_to"]):
                nodes[row["industry_id"]] = row
        paths = {}
        for node_id, node in nodes.items():
            path = [None] * 3
            depth = LEVELS.index(node["industry_level"])
            for index in reversed(range(depth)):
                if not node or node["industry_level"] != LEVELS[index + 1]:
                    break
                path[index] = node["industry_id"]
                node = nodes.get(node["parent_industry_id"])
            paths[node_id] = tuple(path[:depth])
        return paths


@dataclass
class Group:
    group_id: str
    level: str
    targets: tuple
    paths: tuple
    values: np.ndarray
    projection_restriction: str | None = None

    def context_weight(self, target_path):
        if self.level == "market":
            return WEIGHTS[0]
        nearest = 0.0
        uncertain = False
        for source_path in self.paths:
            if not source_path:
                uncertain = True
                continue
            shared_depth = 0
            for source, receiver in zip(source_path, target_path):
                if source is None or receiver is None:
                    uncertain = True
                    break
                if source != receiver:
                    break
                shared_depth += 1
            nearest = max(nearest, WEIGHTS[shared_depth])
        if uncertain and nearest < max(WEIGHTS):
            return None
        return nearest or None


def _score_group(members):
    # Snapshot replay has already removed superseded formal units and selected
    # the unique directional owner for each dimension within the release.
    members.sort(key=lambda r: (-r.get("score_priority", 0), r["origin"] != "formal", r["canonical_fact_id"]))
    owners, values = {}, []
    for dim in DIMS:
        known = [r for r in members if r["dimension_values"].get(dim) is not None]
        directional = [r for r in known if r["dimension_values"][dim] != 0]
        if len({np.sign(r["dimension_values"][dim]) for r in directional}) > 1:
            raise ValueError(f"Conflicting {dim} directions in group {members[0]['score_group_id']}")
        # A duplicate's suppressed zero cannot convert an unknown to a true zero.
        owner = directional[0] if directional else (known[0] if len(known) == len(members) else None)
        if owner is None:
            values.append(np.nan)
            continue
        owners[dim] = owner["unit_id"]
        values.append(owner["dimension_values"][dim] * owner["extraction_confidence"] * owner.get("novelty", 1.0))
    return owners, np.array(values, dtype=float)


class NewsDemo:
    def __init__(self, release, industry_release):
        self.release_id = release
        self.industry_release = industry_release
        self.days = {}
        self.direct_ids = {}
        self.cache = {}
        self.daily_counts = {}
        self.lineage = []
        self.scope_rows = []

    def stock_values(self, day, stock_id, industry_path):
        path = tuple(v or None for v in industry_path)
        if len(path) != 3:
            raise ValueError("Expected (L1, L2, L3) for the decision date")
        sid = stock_id if stock_id in self.direct_ids[day] else None
        key = (day, sid, path)
        if key not in self.cache:
            sums = np.zeros((2, len(DIMS)))
            observed = np.zeros_like(sums, dtype=bool)
            for group in self.days[day]:
                if group.projection_restriction:
                    continue
                direct = group.level == "stock" and sid in group.targets
                weight = 1.0 if direct else group.context_weight(path)
                if weight is None:
                    continue
                i = 0 if direct else 1
                known = np.isfinite(group.values)
                sums[i, known] += weight * group.values[known]
                observed[i, known] = True
            self.cache[key] = {name: float(v) for name, v, valid in
                               zip(NEWS_COLUMNS, sums.ravel(), observed.ravel()) if valid}
        return self.cache[key]

    def add_day(self, day, groups):
        self.days[day] = groups
        self.direct_ids[day] = {target for g in groups if g.level == "stock" for target in g.targets}
        by_scope = defaultdict(list)
        for g in groups:
            for target in g.targets:
                by_scope[g.level, target].append(g)
        for (level, target), observed in sorted(by_scope.items()):
            matrix = np.stack([g.values for g in observed])
            for index, dim in enumerate(DIMS):
                known = np.isfinite(matrix[:, index])
                self.scope_rows.append(dict(trade_date=day, scope_level=level, scope_id=target,
                                            dimension=dim, value=float(matrix[known, index].sum()) if known.any() else None,
                                            known_groups=int(known.sum()), unknown_groups=int((~known).sum()),
                                            score_group_ids=[g.group_id for g in observed],
                                            native_only_groups=[g.group_id for g in observed if g.projection_restriction]))

    def write(self, out):
        out = Path(out)
        out.mkdir(exist_ok=True, parents=True)
        pq.write_table(pa.Table.from_pylist(self.scope_rows, schema=pa.schema([
            ("trade_date", pa.string()), ("scope_level", pa.string()), ("scope_id", pa.string()),
            ("dimension", pa.string()), ("value", pa.float64()), ("known_groups", pa.int64()),
            ("unknown_groups", pa.int64()), ("score_group_ids", pa.list_(pa.string())),
            ("native_only_groups", pa.list_(pa.string())),
        ])), out / "news_scope_daily.parquet", compression="zstd")
        pq.write_table(pa.Table.from_pylist(self.lineage, schema=pa.schema([
            ("trade_date", pa.string()), ("unit_id", pa.string()), ("score_group_id", pa.string()),
            ("origin", pa.string()), ("scope_level", pa.string()), ("scope_targets", pa.list_(pa.string())),
            ("target_sw_paths_json", pa.string()), ("canonical_fact_id", pa.string()), ("revision", pa.int64()),
            ("available_at", pa.string()), ("published_at", pa.string()), ("derived_available_at", pa.string()),
            ("extraction_confidence", pa.float64()), ("novelty", pa.float64()),
            ("semantic_values_json", pa.string()), ("dimension_owners_json", pa.string()),
            ("evidence_json", pa.string()), ("supersedes_unit_id", pa.string()), ("projection_restriction", pa.string())
        ])), out / "news_unit_lineage.parquet", compression="zstd")
        info = dict(formal_release=self.release_id, industry_reference_release=self.industry_release,
                    replay_mode="retrospective_research", news_source_coverage="purposive_sample_partial",
                    cutoff="observed local source evidence, strictly before 12:00 Asia/Shanghai",
                    score_rule="Daily newly available score group. Owner impact × extraction confidence × novelty; absent novelty uses binary first-arrival=1. Superseded formal units excluded as of cutoff.",
                    projection="SELF direct. For others weight by nearest shared SW ancestor: L3=1,L2=.6,L1=.4,market=.2. Each group contributes at most once per stock. Unknown membership may preclude projection.",
                    missing="Finite values sum known admitted groups only. Missing = no contributing measured dimension. Zero = assessed zero or cancellation within observed sample. Source coverage is partial on all dates.",
                    daily=self.daily_counts)
        (out / "news_coverage.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf8")


def build_news(days, root, *, reference, extra_units=()):
    root = Path(root)
    calendar = json.loads((root / "config/calendars/xshg-2019-2026.json").read_text("utf8"))
    days = sorted(set(days))
    if set(days) - set(calendar["sessions"]):
        raise ValueError("News factor dates must be XSHG sessions")
    store = StructuredNewsStore(root / "data/scope_mapping/news")
    hierarchy = IndustryPaths(root)
    demo = NewsDemo(store.release.name, hierarchy.release)
    extra = [r for r in _extra_rows(extra_units, calendar["sessions"])
             if not any("ETF" in e["quote"].upper() for e in r["evidence_spans"])]
    formal_ids = {r["unit_id"] for r in store.read("news_units")}
    if formal_ids.intersection(r["unit_id"] for r in extra):
        raise ValueError("A supplementary unit collides with a formal unit ID")
    for day in days:
        cutoff = day + "T12:00:00+08:00"
        recalled = store.available_units(cutoff, allow_legacy_reconstruction=True)
        formal = []
        for r in recalled:
            nonfund = [s for s in r["evidence_spans"] if "ETF" not in s["quote"].upper()]
            if "ETF" not in r["unit_summary"].upper() and nonfund:
                formal.append(dict(r, evidence_spans=nonfund))
        for r in formal:
            r["origin"] = "formal"
        strict = store.available_units(cutoff)
        supplemental = [r for r in extra if r["effective_trade_date"] <= day]
        rows = formal + supplemental
        superseded = {r["supersedes_unit_id"] for r in supplemental if r.get("supersedes_unit_id")}
        rows = [r for r in rows if r["unit_id"] not in superseded]
        incoming = {r["score_group_id"] for r in rows if r["effective_trade_date"] == day}
        groups = defaultdict(list)
        for row in rows:
            if row["score_group_id"] in incoming:
                groups[row["score_group_id"]].append(row)
        admitted, prior_duplicates = [], 0
        stock_paths = {}
        if any(r["scope_level"] == "stock" for group in groups.values() for r in group):
            stock_paths = {r["stock_id"]: tuple(r.get(f"industry_l{k}_id") for k in (1, 2, 3))
                           for r in reference.stock_days(day)}
        branches = hierarchy.on(day)
        origins = Counter()
        for group_id, members in sorted(groups.items()):
            if min(r["effective_trade_date"] for r in members) < day:
                prior_duplicates += 1
                continue
            subjects = {(r["scope_level"], tuple(sorted(set(r["scope_targets"])))) for r in members}
            if len(subjects) != 1:
                raise ValueError(f"Scope inconsistency within score group {group_id}")
            level, targets = subjects.pop()
            if level == "market" and targets != ("CN_A",):
                raise ValueError(f"Unrecognized market target in {group_id}")
            paths = tuple((stock_paths if level == "stock" else branches).get(t) for t in targets)
            owners, values = _score_group(members)
            restriction = next((SUBGROUP_BOUNDARIES[r["unit_id"]] for r in members
                                if r["unit_id"] in SUBGROUP_BOUNDARIES), None)
            admitted.append(Group(group_id, level, targets, paths, values, restriction))
            for row in members:
                origins[row["origin"]] += 1
                demo.lineage.append(dict(trade_date=day, unit_id=row["unit_id"], score_group_id=group_id,
                    origin=row["origin"], scope_level=level, scope_targets=list(targets),
                    target_sw_paths_json=_json(paths), canonical_fact_id=row["canonical_fact_id"],
                    revision=row.get("revision", 1), available_at=row["available_at"],
                    published_at=row.get("published_at"), derived_available_at=row.get("derived_available_at"),
                    extraction_confidence=row["extraction_confidence"], novelty=row.get("novelty", 1.0),
                    semantic_values_json=_json(row["dimension_values"]), dimension_owners_json=_json(owners),
                    evidence_json=_json(row["evidence_spans"]), supersedes_unit_id=row.get("supersedes_unit_id"),
                    projection_restriction=restriction))
        demo.add_day(day, admitted)
        demo.daily_counts[day] = dict(formal_research_pool=len(formal), formal_strict_pool=len(strict),
            formal_strict_effective_today=sum(r["derived_effective_trade_date"] == day for r in strict),
            admitted_units_by_origin=dict(origins), score_groups=len(admitted), suppressed_prior_groups=prior_duplicates,
            native_only_groups=sum(bool(g.projection_restriction) for g in admitted),
            groups_with_nonzero_value=sum(bool(np.any(np.isfinite(g.values) & (g.values != 0))) for g in admitted))
    return demo
