"""Independently reconcile every published membership edge and document-count cell."""
from pathlib import Path
import json

import pandas as pd
import pyarrow.parquet as pq

from tools.info_factor_demo.monthly_replay import CHANNELS, PUBLICATION_VERSION, REVIEW_VERSION, setup


def verify(directory):
    stage = Path(directory)
    meta = pq.read_schema(stage/"stock_info_daily.parquet").metadata or {}
    reviewed = meta.get(b"factor_schema")==REVIEW_VERSION.encode()
    publication = reviewed or meta.get(b"factor_schema")==PUBLICATION_VERSION.encode()
    db = setup(stage)
    checks = {}

    def reject(label, sql):
        errors = db.sql(sql).fetchall()[0][0]
        if errors:
            raise ValueError(f"{label}: {errors} discrepancies")
        checks[label] = True

    def load(name):
        db.read_parquet(str(stage / (name + ".parquet"))).create_view(name)

    for table in ("stock_info_daily", "stock_days"):
        load(table)
    noon = "CAST(trade_date || 'T12:00:00+08:00' AS TIMESTAMPTZ)"
    reject("panel_identity", """SELECT count(*) FROM stock_days s FULL JOIN stock_info_daily p
        ON p.trade_date=s.day AND p.stock_id=s.stock_id AND p.symbol=s.symbol
        WHERE s.day IS NULL OR p.trade_date IS NULL""")
    reject("unique_panel_key","""SELECT count(*) FROM
        (SELECT trade_date,stock_id FROM stock_info_daily GROUP BY ALL HAVING count(*)>1)""")
    reject("dated_complete_versions",f"""SELECT count(*) FROM noon_roster_daily WHERE eligible AND
        (version_id IS NULL OR available_at IS NULL OR available_at::TIMESTAMPTZ >= {noon}
         OR source_effective_day IS NULL OR source_effective_day>trade_date)""")
    reject("catalog_exclusions","""SELECT count(*) FROM noon_roster_daily r JOIN noon_roster_catalog c
        USING(scope_id) WHERE (c.globally_excluded OR c.missing_index) AND (r.eligible OR r.member_count>0)""")
    b = db.sql("""SELECT count(*),count(DISTINCT trade_date) FROM noon_roster_daily
        WHERE scope_id='16:1B0851' AND status='index_marked_missing' AND NOT eligible""").fetchall()[0]
    sessions = db.sql("SELECT count(DISTINCT trade_date) FROM stock_info_daily").fetchall()[0][0]
    if b != (sessions, sessions) or sessions != 23:
        raise ValueError("Missing-index decision or trading calendar disagrees")
    reject("all_roster_member_counts","""SELECT count(*) FROM noon_roster_daily r FULL JOIN
        (SELECT trade_date,scope_id,version_id,count(*) n,count(DISTINCT stock_id) n_unique
         FROM noon_roster_members GROUP BY ALL) m USING(trade_date,scope_id,version_id)
         WHERE r.trade_date IS NULL OR coalesce(n,0)<>r.member_count OR n<>n_unique""")
    reject("every_member_has_dated_universe_identity", f"""SELECT count(*) FROM noon_roster_members m
        LEFT JOIN stock_days s ON s.day=m.trade_date AND s.stock_id=m.stock_id AND s.symbol=m.symbol
        WHERE s.day IS NULL OR m.stock_available_at IS NULL
        OR (NOT s.stock_known_by_noon AND
           (m.raw_market_token IS NULL OR m.stock_identity_source IS NULL OR m.stock_identity_basis IS NULL))
        OR m.stock_available_at::TIMESTAMPTZ >= {noon}""")
    for family, prefix, count in (("news", "NEWS", "mapped_stock_count"), ("emotion", "EMO", "recipient_count")):
        ln = "monthly_" + family + "_links"
        obs = "monthly_" + family + "_observations"
        reject(family+"_exact_observation_fanout", f"""SELECT count(*) FROM {obs} o FULL JOIN
            (SELECT trade_date,observation_id,count(*) n,count(DISTINCT stock_id) u FROM {ln} GROUP BY ALL) l
             USING(trade_date,observation_id) WHERE o.trade_date IS NULL OR (o.status='mapped')<>(coalesce(l.n,0)>0)
             OR o.{count}<>coalesce(l.n,0) OR l.u<>l.n""")
        if family=="news" and publication:
            from tools.info_factor_demo.monthly_publication import window_bounds
            load("monthly_news_documents")
            bounds = window_bounds(db.sql("SELECT DISTINCT trade_date FROM stock_info_daily").df().trade_date)
            db.register("windows",bounds)
            reject("news_each_original_assigned_by_publication", """SELECT count(*) FROM monthly_news_documents n
                LEFT JOIN windows w USING(trade_date) WHERE w.trade_date IS NULL OR n.published_at IS NULL
                OR n.published_at::TIMESTAMPTZ < w.start_at OR n.published_at::TIMESTAMPTZ >= w.cutoff
                OR n.factor_event_at::TIMESTAMPTZ IS DISTINCT FROM n.published_at::TIMESTAMPTZ""")
            reject("news_one_admitted_version_per_document", """SELECT count(*) FROM
               (SELECT document_id FROM monthly_news_documents GROUP BY document_id HAVING count(*)<>1)""")
            reject("news_observation_clock_and_evidence",f"""SELECT count(*) FROM {obs} o LEFT JOIN windows w USING(trade_date)
                WHERE w.trade_date IS NULL OR o.published_at IS NULL OR o.latest_published_at IS NULL
                OR o.published_at::TIMESTAMPTZ < w.start_at OR o.latest_published_at::TIMESTAMPTZ >= w.cutoff
                OR o.published_at::TIMESTAMPTZ > o.latest_published_at::TIMESTAMPTZ
                OR o.factor_event_at::TIMESTAMPTZ IS DISTINCT FROM o.latest_published_at::TIMESTAMPTZ""")
            reject("news_each_cited_original_in_publication_window",f"""SELECT count(*) FROM
                (SELECT trade_date,unnest(document_ids) AS document_id FROM {obs}) refs
                ANTI JOIN monthly_news_documents d USING(trade_date,document_id)""")
        else:
            reject(family+"_observed_before_noon", f"""SELECT count(*) FROM {obs} WHERE raw_available_at IS NULL OR
                 raw_available_at::TIMESTAMPTZ >= {noon} OR
                 {('latest_evidence_available_at' if family=='news' else 'input_available_at')}::TIMESTAMPTZ >= {noon}""")
        reject(family+"_valid_stock_day", f"""SELECT count(*) FROM {ln} l ANTI JOIN
               stock_info_daily s USING(trade_date,stock_id,symbol)""")
        reject(family+"_market_requires_known_universe", f"""SELECT count(*) FROM {ln} l JOIN stock_days s
            ON s.day=l.trade_date AND s.stock_id=l.stock_id WHERE l.scope_type='market' AND NOT s.market_equity_known_by_noon""")
        reject(family+"_verified_market_universe_size", f"""WITH recipients AS (
            SELECT day,count(*) n FROM stock_days WHERE market_equity_known_by_noon GROUP BY day)
            SELECT count(*) FROM {obs} o JOIN recipients r ON r.day=o.trade_date
            WHERE o.scope_type='market' AND o.status='mapped' AND o.{count}<>r.n""")
        reject(family+"_every_shared_edge_in_noon_roster", f"""SELECT count(*) FROM {prefix}_resolved l
            LEFT JOIN noon_roster_members m USING(trade_date,scope_id,version_id,stock_id,symbol)
            WHERE l.channel IN ('BOARD','INDEX') AND m.stock_id IS NULL""")
        reject(family+"_full_verified_baskets", f"""SELECT count(*) FROM
            (SELECT DISTINCT trade_date,observation_id,scope_id,version_id FROM {prefix}_resolved
             WHERE channel IN ('BOARD','INDEX')) s JOIN noon_roster_daily r USING(trade_date,scope_id,version_id)
             JOIN {obs} o USING(trade_date,observation_id) WHERE o.{count}<>r.member_count""")
        reject(family+"_missing_indices_never_project", f"""SELECT count(*) FROM {ln}
            JOIN noon_roster_catalog c USING(scope_id) WHERE c.globally_excluded OR c.missing_index""")
        if family == "news":
            unnest_docs = f"SELECT trade_date,observation_id,unnest(document_ids) AS doc FROM {obs}"
            reject("news_link_receipt", f"""SELECT count(*) FROM {ln} WHERE membership_available_at IS NULL
                OR membership_available_at::TIMESTAMPTZ >= {noon}""")
        else:
            unnest_docs = f"""SELECT s.trade_date,s.observation_id,e.document_id AS doc FROM
                (SELECT trade_date,observation_id,unnest(evidence_ids) AS eid FROM {obs}) s
                JOIN monthly_emotion_evidence e ON s.eid=e.evidence_id"""
            reject("emotion_evidence_exists", f"""SELECT count(*) FROM
                (SELECT unnest(evidence_ids) AS eid FROM {obs}) s ANTI JOIN monthly_emotion_evidence e
                ON s.eid=e.evidence_id""")
            reject("emotion_events_within_factor_windows", f"""WITH d AS (
                SELECT trade_date,dense_rank() OVER(ORDER BY trade_date) AS num FROM
                (SELECT DISTINCT trade_date FROM stock_info_daily)),
                expanded AS (SELECT trade_date,metric,unnest(evidence_ids) AS id FROM {obs})
                SELECT count(*) FROM expanded x JOIN monthly_emotion_evidence e ON x.id=e.evidence_id
                JOIN d ON d.trade_date=x.trade_date JOIN d first_day ON first_day.trade_date=e.first_trade_date
                WHERE d.num-first_day.num NOT BETWEEN 0 AND
                     CASE WHEN starts_with(x.metric,'KOL_') OR starts_with(x.metric,'PROFESSIONAL_') THEN 4 ELSE 0 END
                OR e.input_available_at::TIMESTAMPTZ >= (d.trade_date || 'T12:00:00+08:00')::TIMESTAMPTZ""")
        broad = {k:(f"FILTER (WHERE channel='{k}')" if k!="ALL" else "") for k in [*CHANNELS, "ALL"]}
        fields = ",".join(f"nullif(count(DISTINCT doc) {v},0) AS {prefix}_{k}_DOCUMENT_COUNT" for k,v in broad.items())
        mismatch = " OR ".join(f"p.{prefix}_{k}_DOCUMENT_COUNT IS DISTINCT FROM c.{prefix}_{k}_DOCUMENT_COUNT" for k in broad)
        reject(family+"_panel_original_document_counts", f"""WITH c AS (
            SELECT trade_date,stock_id,{fields} FROM {prefix}_resolved l JOIN ({unnest_docs}) d
            USING(trade_date,observation_id) GROUP BY trade_date,stock_id)
            SELECT count(*) FROM stock_info_daily p LEFT JOIN c USING(trade_date,stock_id) WHERE {mismatch}""")
    cols = pq.read_schema(stage / "stock_info_daily.parquet").names[3:]
    dictionary = pd.read_csv(stage / "factor_dictionary.csv")
    if list(dictionary.factor) != cols or any(not c.startswith(("NEWS_", "EMO_")) for c in cols):
        raise ValueError("Factor schema or dictionary disagrees")
    load("economic_news_lineage")
    reject("every_admitted_economic_unit_has_mapped_raw_news",
           """WITH cited AS (SELECT trade_date,unnest(unit_ids) uid FROM monthly_news_observations WHERE status='mapped')
              SELECT count(*) FROM economic_news_lineage e ANTI JOIN cited c ON e.trade_date=c.trade_date AND e.unit_id=c.uid
              WHERE e.noon_projection_restriction IS NULL""")
    reject("economic_context_has_historical_stock_identity",
           "SELECT count(*) FROM stock_info_daily p JOIN stock_days s ON s.day=p.trade_date AND s.stock_id=p.stock_id "
           + "WHERE NOT s.stock_known_by_noon AND coalesce("+",".join(c for c in cols if c.startswith("NEWS_CONTEXT_"))+") IS NOT NULL")
    # Independent value readback for original stock/market scores and every single-basket projection.
    for channel in ("SELF","MARKET","BOARD","INDEX"):
        for metric, in db.sql(f"""SELECT DISTINCT o.metric FROM EMO_resolved l JOIN monthly_emotion_observations o
            USING(trade_date,observation_id) WHERE l.channel='{channel}'""").fetchall():
            col = f"EMO_{channel}_{metric}"
            if col not in cols:
                continue
            reject("emotion_value_"+channel+"_"+metric, f"""WITH solo AS (
                SELECT l.trade_date,l.stock_id,min(o.value) expected FROM EMO_resolved l
                JOIN monthly_emotion_observations o USING(trade_date,observation_id)
                WHERE l.channel='{channel}' AND o.metric='{metric}' GROUP BY ALL HAVING count(*)=1)
                SELECT count(*) FROM solo JOIN stock_info_daily p USING(trade_date,stock_id)
                WHERE p.{col} IS NULL OR abs(p.{col}-expected)>0.00001""")
    actual = db.sql("SELECT "+",".join(f'count("{c}")' for c in cols)+" FROM stock_info_daily").fetchall()[0]
    if list(actual) != list(dictionary.non_null_stock_days):
        raise ValueError("Factor dictionary coverage disagrees")
    rows = db.sql("SELECT count(*) FROM stock_info_daily").fetchall()[0][0]
    db.close()
    if publication or meta.get(b"factor_schema")==b"info_factors_noon_carry_v5":
        from tools.info_factor_demo.monthly_carry import verify_policy
        checks.update(verify_policy(stage))
    if reviewed:
        from tools.info_factor_demo.monthly_reviewed import verify_inputs
        checks.update(verify_inputs(stage))
    elif publication:
        from tools.info_factor_demo.monthly_publication import verify_reference
        checks.update(verify_reference(stage))
    return dict(status="passed",stock_rows=rows,sessions=sessions,missing_baifa_days=b[0],
                factor_columns=len(cols),checks=checks)


if __name__=="__main__":
    import sys
    print(json.dumps(verify(sys.argv[1]),ensure_ascii=False,indent=2))

