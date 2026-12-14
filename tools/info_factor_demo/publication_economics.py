"""Apply the existing issuer disclosure rules to the original publication versions."""
from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import timedelta
from functools import lru_cache
import json
from pathlib import Path

import pandas as pd

from tools.info_factor_demo import issuer_news as issuer
from tools.info_factor_demo.news import DIMS, _json
from workspace_paths import PROJECT_ROOT


def add_issuer_units(stage, base, docs, units):
    master = pd.read_parquet(base / "stock_master.parquet")
    by_name = {name: rows.drop_duplicates("stock_id").to_dict("records")
               for name, rows in master.groupby("stock_name")}
    bindings = {(r.stock_name, r.symbol): r for r in
                pd.read_parquet(stage / "news_name_ticker_bindings.parquet").itertuples()}
    news_root = PROJECT_ROOT / "data/scope_mapping/news"
    rev = json.loads((news_root / "CURRENT.json").read_bytes())["revision"]
    formal = set(pd.read_parquet(news_root / "releases" / rev / "news_records.parquet", columns=["news_id"]).news_id)
    sessions = json.loads((PROJECT_ROOT / "config/calendars/xshg-2019-2026.json").read_bytes())["sessions"]
    noons = [issuer._time(day + "T12:00:00+08:00") for day in sessions]
    first = min(d["trade_date"] for d in docs)
    lower = noons[sessions.index(first) - 1]
    warmup = lower - timedelta(days=35)
    counts = defaultdict(Counter)
    known = {}
    prior = {r["unit_id"]: r for r in units.to_dict("records")}
    replaced = set()
    supplement = []

    def headline(d):
        h = d["headline"] or ""
        if h.startswith("【") and "】" in h:
            h = h[1:h.index("】")]
        name, _, title = h.partition("：")
        if name in by_name and (issuer.REPORT.match(title) or d["document_id"].rsplit("_", 1)[-1] in issuer.CASES):
            return name, title
        return None

    def identity(name, stock, body, d):
        pubday = d["time"].date().isoformat()
        if pubday < stock["list_date"] or pd.notna(stock["delist_date"]) and pubday > stock["delist_date"]:
            return None
        for m in issuer.TICKER.finditer(body):
            if ".".join(m.groups()) == stock["symbol"] and body[:m.start()].endswith(name):
                return dict(source=d["file"], news_id=d["document_id"], quote=name + m[0],
                            field="body", start=m.start()-len(name), end=m.end(), row=d["row"],
                            body_sha256=issuer._digest(body), published_at=d["published_at"],
                            available_at=d["published_at"], content_available_at=d["available_at"],
                            first_received_at=d.get("first_received_at", d["available_at"]),
                            symbol=stock["symbol"], clock_basis="same_source_publication")
        noon = issuer._time(d["trade_date"] + "T12:00:00+08:00")
        b = bindings.get((name, stock["symbol"]))
        if b and issuer._time(b.published_at) <= d["time"] and issuer._time(b.available_at) < noon:
            return dict(source=b.source_file, news_id=b.document_id, quote=b.quote, available_at=b.available_at)
        if (stock["name_valid_from"] <= pubday and (pd.isna(stock["name_valid_to"]) or pubday < stock["name_valid_to"])
                and issuer._time(stock["available_at"]) < noon):
            return dict(source=(base.resolve() / "stock_master.parquet").relative_to(PROJECT_ROOT).as_posix(),
                        symbol=stock["symbol"], name=name, available_at=stock["available_at"])
        return None

    @lru_cache(maxsize=2)
    def rows(filename):
        return json.loads((PROJECT_ROOT / filename).read_bytes())

    def examine(d, prior_window=False):
        tally = counts["warmup" if prior_window else d["trade_date"]]
        tally["warmup_candidate_headings" if prior_window else "original_tele_or_flash"] += 1
        if d["document_id"] in formal:
            tally["formal_document_excluded_from_supplement"] += 1
            return
        heading = headline(d)
        if not heading:
            return
        raw = rows(d["file"])[d["row"]]
        body = raw.get("body") or ""
        if raw["document_id"] != d["document_id"] or (d.get("body_sha256") and issuer._digest(body) != d["body_sha256"]):
            raise ValueError("Publication scan encountered a different original version for " + d["document_id"])
        name, title = heading
        fact = issuer.scored_disclosure(d["document_id"], d["time"], name, title, body, tally)
        if fact is None:
            return
        tally["frozen_rule_hit"] += 1
        targets = [(s["stock_id"], identity(name, s, body, d)) for s in by_name[name]]
        backed = [(s, binding) for s, binding in targets if binding]
        if len(backed) != 1:
            tally["issuer_identity_unresolved"] += 1
            return
        sid, binding = backed[0]
        dim, quote, measure, sign, score = fact
        uid = "issuer_" + issuer._digest(sid + "|" + measure)[:24]
        if uid in known:
            tally["repeated_fact" if known[uid] == score else "changed_value_requires_review"] += 1
            return
        known[uid] = score
        if prior_window:
            replaced.add(uid)
            return
        if uid in prior and issuer._time(prior[uid]["factor_event_at"]) <= d["time"]:
            tally["existing_unit_at_first_publication"] += 1
            return
        if uid in prior:
            replaced.add(uid)
            tally["existing_unit_moved_to_earlier_source"] += 1
        else:
            tally["new_unit_from_full_rescan"] += 1
        pos = body.index(quote)
        span = dict(news_id=d["document_id"], source=d["file"], row=d["row"], field="body", start=pos,
                    end=pos+len(quote), quote=quote, body_sha256=issuer._digest(body), canonical_measure=measure,
                    reported_yoy_pct=score, identity=binding, rule="frozen_action_v1" if score is None else "realized_yoy_v1")
        supplement.append(dict(trade_date=d["trade_date"], unit_id=uid, score_group_id=uid, origin="supplement",
            scope_level="stock", scope_targets=[sid], target_sw_paths_json="[]", canonical_fact_id=uid, revision=1,
            available_at=d["available_at"], published_at=d["published_at"], derived_available_at=None,
            extraction_confidence=1., novelty=1., semantic_values_json=_json({k:sign if k == dim else None for k in DIMS}),
            dimension_owners_json=_json({dim:uid}), evidence_json=_json([span]), supersedes_unit_id=None,
            projection_restriction=None, prior_receipt_trade_date=prior.get(uid, {}).get("prior_receipt_trade_date"),
            factor_event_at=d["published_at"]))

    # Suppress a repeated reporting-period fact even if the prior original fell
    # outside the exported month. Later revisions do not create new publications.
    warm_docs = []
    for path in sorted((PROJECT_ROOT / "data/raw_news").glob("*/*_20*.json")):
        if (not path.name.startswith(("tele_", "flash_")) or
                not warmup.strftime("%Y%m%d") <= path.stem[-8:] <= lower.strftime("%Y%m%d")):
            continue
        rel = path.relative_to(PROJECT_ROOT).as_posix()
        for i, raw in enumerate(rows(rel)):
            if raw.get("supersedes_record_id") or not raw.get("published_at_utc"):
                continue
            pub = pd.Timestamp(raw["published_at_utc"]).tz_convert("Asia/Shanghai").to_pydatetime()
            if not warmup <= pub < lower:
                continue
            d = dict(document_id=raw["document_id"], file=rel, row=i, time=pub, published_at=pub.isoformat(),
                     available_at=raw.get("first_received_at"), trade_date=sessions[bisect_right(noons, pub)],
                     headline=raw.get("headline"))
            if headline(d):
                warm_docs.append(d)
    for d in sorted(warm_docs, key=lambda d:(d["time"], d["document_id"])):
        examine(d, prior_window=True)
    for d in sorted(docs, key=lambda d:(d["time"], d["document_id"])):
        counts[d["trade_date"]]["all_original_documents"] += 1
        if Path(d["file"]).name.startswith(("tele_", "flash_")):
            examine(d)
    rows.cache_clear()
    (stage / "publication_economic_scan.json").write_text(json.dumps(dict(days=dict(sorted(counts.items())),
        warmup_start=warmup.isoformat(), formal_news_revision=rev,
        previous_window_fact_ids_excluded=sorted(replaced & set(prior) - {r["unit_id"] for r in supplement})),
        ensure_ascii=False, indent=2), encoding="utf8")
    result = pd.concat([units.loc[~units.unit_id.isin(replaced)], pd.DataFrame(supplement, columns=units.columns)],
                       ignore_index=True)
    if result.unit_id.duplicated().any():
        raise ValueError("Duplicate publication-dated economic unit")
    return result.sort_values(["trade_date", "unit_id"], ignore_index=True)
