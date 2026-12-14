"""Replay the original economic score dimensions with noon-dated identity and SW paths."""
from collections import defaultdict
from datetime import datetime
import json

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from tools.info_factor_demo.news import DIMS, Group, NEWS_COLUMNS, NewsDemo


def before(value, day):
    return bool(value) and datetime.fromisoformat(value) < datetime.fromisoformat(day + "T12:00:00+08:00")


def dated_stocks(base):
    stocks = pq.read_table(base / "stock_days.parquet").to_pandas()
    cutoff = pd.to_datetime(stocks.day + "T12:00:00+08:00", utc=True)
    for kind in ("stock", "industry"):
        stamp = pd.to_datetime(stocks[kind + "_available_at"], utc=True, format="mixed")
        stocks[kind + "_known_by_noon"] = stamp.lt(cutoff)
    stocks["industry_known_by_noon"] &= stocks.stock_known_by_noon
    cols = [f"industry_l{k}_id" for k in (1, 2, 3)]
    stocks.loc[~stocks.industry_known_by_noon, cols] = None
    stocks["reference_mode"] = "historical_panel_keys_with_noon_membership_mask"
    return stocks


def calculate(base, stage, stocks, *, publication_clock=False):
    source = stage / "publication_economic_inputs.parquet" if publication_clock else base / "news_unit_lineage.parquet"
    lineage = pq.read_table(source).to_pylist()
    mapped = defaultdict(set)
    if publication_clock:
        for observation in pq.read_table(stage / "monthly_news_observations.parquet",
                columns=["trade_date","unit_ids","scope_id"], filters=[("status","=","mapped")]).to_pylist():
            for uid in observation["unit_ids"]:
                mapped[observation["trade_date"], uid].add(observation["scope_id"])
    by_day = defaultdict(lambda: defaultdict(list))
    for row in lineage:
        by_day[row["trade_date"]][row["score_group_id"]].append(row)
    demo = NewsDemo(None, None)
    panel = []
    for day, pool in stocks.groupby("day", sort=True):
        paths = {r.stock_id: (r.industry_l1_id, r.industry_l2_id, r.industry_l3_id)
                 for r in pool[pool.industry_known_by_noon].itertuples()}
        valid_branches = {key: path[:k] for path in paths.values() for k, key in enumerate(path, 1) if key}
        pool_ids = set(pool.stock_id)
        symbols = dict(zip(pool.stock_id, pool.symbol))
        known = set(pool.loc[pool.stock_known_by_noon, "stock_id"])
        admitted = []
        for gid, units in by_day[day].items():
            first = units[0]
            level, targets = first["scope_level"], tuple(first["scope_targets"])
            restriction = first["projection_restriction"]
            time_key = "factor_event_at" if publication_clock else "available_at"
            if not all(before(u[time_key], day) for u in units):
                raise ValueError(f"Late economic source {gid}")
            if publication_clock and not all(set(targets) <= mapped[day, u["unit_id"]] for u in units):
                restriction = restriction or "原文发布窗口内缺少该对象的已核实映射"
            if level == "stock":
                if publication_clock:
                    backed = set().union(*(mapped[day, u["unit_id"]] for u in units))
                else:
                    backed = set()
                    for u in units:
                        for span in json.loads(u["evidence_json"]):
                            binding = span.get("identity") or {}
                            if before(binding.get("available_at"), day):
                                backed.update(s for s in targets if s in symbols and (
                                    symbols[s] == binding.get("symbol") or symbols[s] in binding.get("quote", "")))
                if not set(targets) <= pool_ids & (known | backed):
                    restriction = restriction or "公司身份在午前缺少可复核的代码依据"
                dated_paths = tuple(paths.get(t) for t in targets)
            elif level == "market":
                dated_paths = ()
            else:
                dated_paths = tuple(valid_branches.get(t) for t in targets)
                if not all(dated_paths):
                    restriction = restriction or "行业路径在午前缺少可复核的成员"
            values = {}
            for u in units:
                scores = json.loads(u["semantic_values_json"])
                for dim, owner in json.loads(u["dimension_owners_json"]).items():
                    if owner == u["unit_id"]:
                        values[dim] = scores[dim] * u["extraction_confidence"] * u["novelty"]
                u.update(noon_projection_restriction=restriction, noon_source_paths=dated_paths)
            admitted.append(Group(gid, level, targets, dated_paths,
                                  np.array([values.get(d, np.nan) for d in DIMS]), restriction))
        demo.add_day(day, admitted)
        for r in pool.itertuples():
            vals = {}
            if r.stock_known_by_noon or r.stock_id in demo.direct_ids[day]:
                vals = demo.stock_values(day, r.stock_id, paths.get(r.stock_id, (None,) * 3))
                if not r.stock_known_by_noon:
                    vals = {k: v for k, v in vals.items() if k.startswith("NEWS_SELF_")}
            panel.append((day, r.stock_id, *(vals.get(k) for k in NEWS_COLUMNS)))
    for u in lineage:
        u["noon_source_paths"] = json.dumps(u["noon_source_paths"])
    pd.DataFrame(lineage).to_parquet(stage / "economic_news_lineage.parquet", index=False, compression="zstd")
    return pd.DataFrame(panel, columns=["trade_date", "stock_id", *NEWS_COLUMNS])
