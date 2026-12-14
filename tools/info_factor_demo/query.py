"""Inspect a stock's monthly-demo row and follow its shared-scope references."""
import argparse
import json
from pathlib import Path

import pyarrow.parquet as pq

from workspace_paths import PROJECT_ROOT
from tools.info_factor_demo.scope_policy import OUTPUT


def stock_day(directory, day, symbol, *, membership_mode=None):
    directory = Path(directory)
    meta = pq.read_schema(directory/"stock_info_daily.parquet").metadata or {}
    publication = meta.get(b"news_clock")==b"published_at"
    is_carry = publication or meta.get(b"factor_schema")==b"info_factors_noon_carry_v5"
    membership_mode = membership_mode or ("last_known" if is_carry else "strict")
    if membership_mode not in {"strict", "reconstructed", "last_known"}:
        raise ValueError("Unknown membership mode")
    if is_carry != (membership_mode == "last_known"):
        raise ValueError("Use last_known with the carry release, or select the original strict release")
    keys = [("trade_date", "=", day), ("symbol", "=", symbol.upper())]
    records = pq.read_table(directory / "stock_info_daily.parquet", filters=keys).to_pylist()
    if not records:
        raise KeyError(f"No stock-day {day} {symbol} in this release")
    row = records[0]
    sid = row["stock_id"]
    scopes = pq.read_table(directory / "stock_days.parquet",
                           filters=[("day", "=", day), ("stock_id", "=", sid)]).to_pylist()[0]
    if (directory / "noon_roster_daily.parquet").exists():
        if membership_mode == "reconstructed":
            raise ValueError("The noon release requires dated membership")
        result = dict(trade_date=day,stock_id=sid,symbol=row["symbol"],membership_mode=membership_mode,
                      news_clock="publisher_timestamp" if publication else "historical_availability",
                      reference=scopes, factors={k:v for k,v in row.items() if k.startswith(("NEWS_","EMO_"))})
        if (directory/"market_policy_daily.parquet").is_file():
            policy = pq.read_table(directory/"market_policy_daily.parquet",
                filters=[("trade_date","=",day)]).to_pylist() if scopes["market_equity_known_by_noon"] else []
            result["market_policy_daily"] = policy
            event_ids = sorted({eid for item in policy for field in ("new_event_ids","active_event_ids")
                                for eid in item[field]})
            result["market_policy_evidence"] = pq.read_table(directory/"market_policy_evidence.parquet",
                columns=["event_id","role","document_id","published_at","quote","source_url"],
                filters=[("event_id","in",event_ids),("role","in",["current","prior"])]).to_pylist() if event_ids else []
        for family in ("news", "emotion"):
            links = pq.read_table(directory / f"monthly_{family}_links.parquet", filters=keys).to_pylist()
            ids = sorted({r["observation_id"] for r in links})
            observations = pq.read_table(directory / f"monthly_{family}_observations.parquet",
                filters=[("trade_date","=",day),("observation_id","in",ids)]).to_pylist() if ids else []
            result[family] = dict(links=links,observations=observations)
            if is_carry:
                index_ids = sorted({r["scope_id"] for r in links if r["scope_type"]=="index"})
                result[family]["index_rosters"] = pq.read_table(directory/"noon_roster_daily.parquet",
                    columns=["scope_id","version_id","basis","available_at","source_effective_day"],
                    filters=[("trade_date","=",day),("scope_id","in",index_ids)]).to_pylist() if index_ids else []
            if family == "emotion":
                evidence = sorted({eid for o in observations for eid in o["evidence_ids"]})
                result[family]["evidence"] = pq.read_table(directory / "monthly_emotion_evidence.parquet",
                    filters=[("evidence_id","in",evidence)]).to_pylist() if evidence else []
        return result
    link_file = "shared_scope_strict_stock_links.parquet" if membership_mode == "strict" else "shared_scope_stock_links.parquet"
    shared = pq.read_table(directory / link_file, filters=keys).to_pylist()
    observations = pq.read_table(directory / "shared_scope_observations.parquet",
                                 filters=[("trade_date", "=", day)]).to_pylist()
    relevant = {link["observation_id"] for link in shared}
    direct_scopes = [sid, "CN_A", *(scopes.get(f"industry_l{k}_id") for k in (1, 2, 3))]
    facts = pq.read_table(directory / "news_scope_daily.parquet", filters=[
        ("trade_date", "=", day), ("scope_id", "in", [s for s in direct_scopes if s])]).to_pylist()
    values = {k:v for k,v in row.items() if k.startswith(("NEWS_", "EMO_"))}
    return dict(trade_date=day, stock_id=sid, symbol=row["symbol"], replay_mode="retrospective_research",
                factors=values, membership_mode=membership_mode, reference=scopes, native_news=facts,
                shared_observations=[o for o in observations if o["observation_id"] in relevant],
                shared_links=shared)


if __name__ == "__main__":
    from tools.info_factor_demo.monthly_replay import FINAL
    from tools.info_factor_demo.monthly_carry import FINAL as CARRY
    from tools.info_factor_demo.monthly_publication import FINAL as PUBLICATION
    from tools.info_factor_demo.monthly_reviewed import FINAL as REVIEWED
    from tools.info_factor_demo.monthly_single import FINAL as SINGLE
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path)
    parser.add_argument("--membership-mode", choices=("strict", "reconstructed","last_known"))
    parser.add_argument("--date", required=True)
    parser.add_argument("--symbol", required=True)
    args = parser.parse_args()
    directory = args.directory or (SINGLE if SINGLE.is_dir() and args.membership_mode in (None,"last_known")
                                   else REVIEWED if REVIEWED.is_dir() and args.membership_mode in (None,"last_known")
                                   else PUBLICATION if PUBLICATION.is_dir() and args.membership_mode in (None,"last_known")
                                   else CARRY if CARRY.is_dir() and args.membership_mode in (None,"last_known")
                                   else FINAL if FINAL.is_dir() and args.membership_mode!="reconstructed"
                                   else PROJECT_ROOT / OUTPUT)
    print(json.dumps(stock_day(directory, args.date, args.symbol, membership_mode=args.membership_mode),
                     ensure_ascii=False, indent=2, default=str))
