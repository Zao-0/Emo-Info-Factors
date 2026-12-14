"""Independently read back a monthly release, including a sample of stock projections."""
from __future__ import annotations

from collections import Counter, defaultdict
import csv
from datetime import datetime
import json
from math import isclose
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from tools.news_comparison.inputs import DIMS
from tools.info_factor_demo.scope_policy import VERSION, SUBGROUP_BOUNDARIES


def _before(stamp, day):
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")) < datetime.fromisoformat(day + "T12:00:00+08:00")


def _check(condition, message):
    if not condition:
        raise ValueError(message)


def verify(directory):
    directory = Path(directory)
    if (pq.read_schema(directory/"stock_info_daily.parquet").metadata or {}).get(b"factor_schema")==b"info_factors_single_scope_v8":
        from tools.info_factor_demo.monthly_single import verify as verify_single
        return verify_single(directory)
    if (directory / "noon_roster_daily.parquet").exists():
        from tools.info_factor_demo.monthly_verify import verify as verify_noon
        return verify_noon(directory)
    with pq.ParquetFile(directory / "stock_info_daily.parquet") as panel:
        return _verify(directory, panel)


def _verify(directory, panel):
    scoped_v3 = (panel.schema_arrow.metadata or {}).get(b"factor_schema") == VERSION.encode("ascii")
    master = pq.read_table(directory / "stock_days.parquet").to_pandas()
    master = master.set_index(["day", "stock_id"])
    _check(master.index.is_unique, "Duplicate reference stock-day")
    names = panel.schema_arrow.names[3:]
    _check(len(names) == len(set(names)) == 50, "Unexpected factor dictionary")
    with (directory / "factor_dictionary.csv").open(encoding="utf-8-sig") as stream:
        dictionary = list(csv.DictReader(stream))
    _check([r["factor"] for r in dictionary] == names, "Dictionary order")
    source = pq.read_table(directory / "news_unit_lineage.parquet").to_pylist()
    groups = defaultdict(dict)
    for row in source:
        day, gid = row["trade_date"], row["score_group_id"]
        _check(_before(row["available_at"], day), f"Late news source {gid}")
        if scoped_v3:
            _check("ETF" not in " ".join(e["quote"].upper() for e in json.loads(row["evidence_json"])),
                   "Fund evidence in active news channel")
            if row["unit_id"] in SUBGROUP_BOUNDARIES:
                _check(bool(row["projection_restriction"]), "Subgroup row missing projection restriction")
            if row["projection_restriction"]:
                continue
        g = groups[day].setdefault(gid, {"level": row["scope_level"], "targets": row["scope_targets"],
                                         "paths": json.loads(row["target_sw_paths_json"]), "values": {}})
        impacts = json.loads(row["semantic_values_json"])
        for dim, owner in json.loads(row["dimension_owners_json"]).items():
            if owner == row["unit_id"]:
                g["values"][dim] = impacts[dim] * row["extraction_confidence"] * row["novelty"]
    eco = pq.read_table(directory / "emotion_evidence.parquet").to_pylist()
    for e in eco:
        _check(_before(e["input_available_at"], e["day"]), f"Late opinion {e['document_id']}")
    shared = pq.read_table(directory / "shared_scope_observations.parquet").to_pylist()
    links = pq.read_table(directory / "shared_scope_stock_links.parquet").to_pylist()
    shared_keys = {s["observation_id"] for s in shared}
    if scoped_v3:
        _check(all(s["lookup_type"] != "etf" and "ETF" not in s["metric"].upper() for s in shared),
               "Fund scope appears in active observations")
        _check(any(s["native_scope"]=="index" and s["native_target_id"]=="指数/000688"
                   and s["value"]==0.48 for s in shared), "Missing direct cash-index observation")
        for filename in ("member_facts","membership_snapshots","membership_missing_review"):
            observed=pq.read_table(directory/(filename+".parquet"),columns=["scope_type","scope_name"]).to_pandas()
            _check(not observed.scope_type.eq("etf").any() and
                   not observed.scope_name.fillna("").str.contains("ETF",case=False).any(), "Fund path in "+filename)
        _check("etf" not in pq.read_table(directory/"membership_refresh_daily.parquet",
               columns=["family"])["family"].to_pylist(), "Fund family in active refresh")
        native=pq.read_table(directory/"news_scope_daily.parquet",columns=["native_only_groups"]).to_pylist()
        native_ids={gid for r in native for gid in r["native_only_groups"]}
        _check(native_ids=={r["score_group_id"] for r in source if r["projection_restriction"]},
               "Native-only observations were lost.")
    for row in shared:
        _check(_before(row["last_evidence_available_at"], row["trade_date"]), "Late shared evidence")
    for link in links:
        _check(link["observation_id"] in shared_keys and
               (link["trade_date"], link["stock_id"]) in master.index, "Invalid shared foreign key")
    strict_file = directory / "shared_scope_strict_stock_links.parquet"
    if strict_file.exists():
        strict_links = pq.read_table(strict_file).to_pylist()
        for link in strict_links:
            _check(link["observation_id"] in shared_keys and
                   (link["trade_date"], link["stock_id"]) in master.index, "Invalid strict shared foreign key")
            _check(_before(link["membership_available_at"], link["trade_date"]), "Late strict membership")
        for mode, records in (("research", links), ("strict", strict_links)):
            by_observation = Counter(link["observation_id"] for link in records)
            _check(len({(r["observation_id"], r["stock_id"]) for r in records}) == len(records),
                   f"Duplicate {mode} members")
            for obs in shared:
                _check(by_observation[obs["observation_id"]] == obs[mode + "_member_count"],
                       f"Inconsistent {mode} membership total")
    seen_days = set()
    finite = {k: 0 for k in names}
    examples = []
    for index in range(panel.num_row_groups):
        tab = panel.read_row_group(index)
        day_list = set(tab["trade_date"].to_pylist())
        _check(len(day_list) == 1, "Mixed date partition")
        day = day_list.pop()
        _check(day not in seen_days, "Repeated date partition")
        seen_days.add(day)
        frame = tab.to_pandas().set_index("stock_id")
        daily = master.loc[day]
        _check(frame.index.is_unique and list(frame.index) == list(daily.index), "Stock order mismatch")
        _check(list(frame["symbol"]) == list(daily["symbol"]), "Ticker mismatch")
        data = frame[names].to_numpy()
        _check(not np.any(np.isinf(data)), "Infinite factor")
        for name in names:
            finite[name] += len(tab) - tab[name].null_count
            _check(frame[name].count() == len(tab) - tab[name].null_count, f"Unmasked NaN: {name}")
            if name.startswith("EMO_MARKET_"):
                _check(frame[name].nunique(dropna=False) == 1, "Inconsistent market broadcast")
        direct = [sid for g in groups[day].values() if g["level"] == "stock" for sid in g["targets"] if sid in frame.index]
        candidates = list(dict.fromkeys(direct[:3] + [frame.index[0], frame.index[-1]]))
        for sid in candidates:
            receiver = tuple(daily.at[sid, f"industry_l{i}_id"] for i in (1, 2, 3))
            expected = defaultdict(float)
            for g in groups[day].values():
                channel = "CONTEXT"
                if g["level"] == "stock" and sid in g["targets"]:
                    channel, weight = "SELF", 1.0
                elif g["level"] == "market":
                    weight = 0.2
                else:
                    weights, uncertain = [], False
                    for path in g["paths"]:
                        k = 0
                        if not path:
                            uncertain = True
                            continue
                        for a, b in zip(path, receiver):
                            if pd.isna(a) or pd.isna(b):
                                uncertain = True
                                break
                            if a != b:
                                break
                            k += 1
                        weights.append((0.2, 0.4, 0.6, 1.0)[k])
                    if not weights or (uncertain and max(weights) < 1):
                        continue
                    weight = max(weights)
                for dim, score in g["values"].items():
                    expected[f"NEWS_{channel}_{dim}"] += score * weight
            for prefix in ("NEWS_SELF_", "NEWS_CONTEXT_"):
                for dim in DIMS:
                    col = prefix + dim
                    value = frame.at[sid, col]
                    matches = isclose(float(value), expected[col], abs_tol=1e-5, rel_tol=1e-6) if col in expected else np.isnan(value)
                    _check(matches, f"News reconciliation failed: {day} {sid} {col}")
            examples.append((day, sid))
    for r in dictionary:
        _check(finite[r["factor"]] == int(r["non_null_stock_days"]), "Column coverage mismatch")
    _check(sorted(seen_days) == sorted(set(master.index.get_level_values(0))), "Missing sessions")
    return dict(status="passed", stock_days=len(master), distinct_sessions=len(seen_days),
                factor_columns=len(names), news_lineage_rows=len(source), emotion_evidence_rows=len(eco),
                news_stock_days_recomputed=len(examples), news_cells_recomputed=len(examples)*24,
                shared_observations=len(shared), shared_membership_links=len(links),
                validations=["stock-day uniqueness and ordered stock/ticker identity",
                             "time cutoff on news, emotion and shared observations",
                             "nullable finite columns and coverage counts",
                             "market broadcast consistency and sampled news cell reconstruction"])


if __name__ == "__main__":
    import sys
    print(json.dumps(verify(Path(sys.argv[1])), ensure_ascii=False, indent=2))
