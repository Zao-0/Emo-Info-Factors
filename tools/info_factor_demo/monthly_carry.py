"""Replay the month using the last complete index basket until a known change."""
import argparse
import json
from pathlib import Path

import duckdb
import pandas as pd

from tools.info_factor_demo.monthly_rosters import INDEX
from tools.info_factor_demo.monthly_replay import BASE, FINAL as ORIGINAL, digest, publish
from workspace_paths import PROJECT_ROOT


FINAL = ORIGINAL.parent / "demo_20261026_20261125_noon_carry_v5"
POLICY = "last_verified_publisher_roster_client_unchanged"


def verify_policy(stage, prior=ORIGINAL):
    keys = ["trade_date","scope_id"]
    old = pd.read_parquet(prior/"noon_roster_daily.parquet").set_index(keys).sort_index()
    new = pd.read_parquet(stage/"noon_roster_daily.parquet").set_index(keys).sort_index()
    if not old.index.is_unique or not old.index.equals(new.index):
        raise ValueError("Different scope/date universe in the comparison")
    carried = new.carried_without_new_verification.fillna(False)
    unchanged = ["eligible","status","basis","version_id","member_count","source_effective_day","available_at"]
    pd.testing.assert_frame_equal(new.loc[~carried,unchanged],old.loc[~carried,unchanged],check_dtype=False)
    rows, old_rows = new.loc[carried], old.loc[carried]
    if not (rows.eligible.all() and rows.basis.eq(POLICY).all() and rows.scope_type.eq("index").all()
            and old_rows.status.eq("dated_roster_unconfirmed_for_session").all()
            and rows.version_id.equals(old_rows.last_known_version_id)
            and rows.available_at.equals(old_rows.last_known_available_at)
            and rows.source_effective_day.equals(old_rows.last_known_source_effective_day)):
        raise ValueError("Carried roster differs from the prior complete version or its receipt")
    return dict(carry_preserves_other_scope_dates=True,carry_preserves_source_version_and_clock=True)


def compare(stage, prior, manifest):
    """Hold v4 texts fixed to isolate carry from changes to source data or text extraction."""
    totals = []
    recipients = []
    with duckdb.connect() as db:
        db.execute("SET memory_limit='2GB'")
        db.execute("SET threads=4")
        for directory, label in ((prior, "old"), (stage, "new")):
            for t in ("noon_roster_daily", "noon_roster_members", "monthly_news_observations", "monthly_news_links",
                      "monthly_emotion_observations", "monthly_emotion_links"):
                db.read_parquet(str(directory / (t + ".parquet"))).create_view(label+"_"+t)
        db.sql("""CREATE TEMP TABLE promoted AS SELECT r.trade_date,r.scope_id,r.version_id,
            r.available_at,r.source_effective_day FROM new_noon_roster_daily r
            JOIN old_noon_roster_daily o USING(trade_date,scope_id)
            WHERE r.eligible AND NOT o.eligible""")
        changes = db.sql("SELECT trade_date,count(*) n FROM promoted GROUP BY trade_date ORDER BY trade_date").df()
        errors = db.sql(f"""SELECT count(*) FROM promoted p JOIN old_noon_roster_daily o USING(trade_date,scope_id)
            JOIN new_noon_roster_daily r USING(trade_date,scope_id)
            WHERE r.basis IS DISTINCT FROM '{POLICY}' OR o.status<>'dated_roster_unconfirmed_for_session'
            OR o.last_known_version_id IS DISTINCT FROM p.version_id
            OR o.last_known_available_at IS DISTINCT FROM p.available_at
            OR o.last_known_source_effective_day IS DISTINCT FROM p.source_effective_day""").fetchall()[0][0]
        if errors:
            raise ValueError("An added roster has no matching version and receipt in the original release")
        db.read_parquet(str(INDEX.parent/"index_members.parquet")).create_view("later_index_members")
        db.sql("""CREATE TEMP TABLE changed_a AS WITH ids AS (SELECT DISTINCT scope_id FROM promoted),
            baseline AS (SELECT scope_id,symbol FROM old_noon_roster_members JOIN ids USING(scope_id)
                         WHERE trade_date='2026-11-23'),
            later AS (SELECT quote_id AS scope_id,symbol FROM later_index_members JOIN ids ON quote_id=scope_id
                      WHERE policy_strict AND is_active_a)
            SELECT DISTINCT coalesce(b.scope_id,l.scope_id) AS scope_id FROM baseline b FULL JOIN later l
            ON b.scope_id=l.scope_id AND b.symbol=l.symbol WHERE b.symbol IS NULL OR l.symbol IS NULL""")
        manifest["posthoc_changed_a_component_ids"] = sorted(x[0] for x in db.sql("SELECT scope_id FROM changed_a").fetchall())
        manifest["mapped_text_on_changed_carried_indices"] = {}
        for family, label in (("news","新闻"),("emotion","情绪")):
            old_links = f"old_monthly_{family}_links"
            new_links = f"new_monthly_{family}_links"
            old_obs = f"old_monthly_{family}_observations"
            k = db.sql(f"""SELECT count(DISTINCT observation_id),count(*) FROM {new_links}
                JOIN promoted USING(trade_date,scope_id) JOIN changed_a USING(scope_id)""").fetchall()[0]
            manifest["mapped_text_on_changed_carried_indices"][family] = dict(observations=k[0],links=k[1])
            db.sql(f"""CREATE OR REPLACE TEMP TABLE extra AS SELECT o.trade_date,o.observation_id,o.scope_type,
                o.scope_id,m.stock_id FROM {old_obs} o JOIN promoted p USING(trade_date,scope_id)
                JOIN new_noon_roster_members m ON m.trade_date=p.trade_date AND m.scope_id=p.scope_id
                    AND m.version_id=p.version_id WHERE o.status='dated_roster_unconfirmed_for_session'""")
            columns = "trade_date,observation_id,scope_type,scope_id,stock_id"
            db.sql(f"""CREATE OR REPLACE TEMP VIEW same_text AS SELECT {columns} FROM {old_links} UNION ALL
                    SELECT {columns} FROM extra""")
            for relation, run in ((old_links,"原版"),("same_text","仅沿用名单"),(new_links,"新版全量重跑")):
                for channel, condition in (("全部", "true"), ("指数", "scope_type='index'"),
                        ("具体对象", "scope_type<>'market'"),("直接个股","scope_type IN ('stock','self')")):
                    cmd = f"""SELECT count(DISTINCT observation_id),count(*),count(DISTINCT stock_id),
                           count(DISTINCT (trade_date,stock_id)) FROM {relation} WHERE {condition}"""
                    n, edges, stocks, stock_days = db.sql(cmd).fetchall()[0]
                    totals.append(dict(文本=label,作用域=channel,版本=run,有映射观测=n,观测至股票条数=edges,
                                       不同股票=stocks,股日数=stock_days))
            detail = db.sql(f"""SELECT e.trade_date,e.scope_id,e.observation_id,count(*) AS stocks
                FROM extra e GROUP BY ALL ORDER BY trade_date,scope_id,observation_id""").df()
            detail["family"] = family
            recipients.append(detail)
        manifest["carry_promotions_by_day"] = dict(zip(changes.trade_date, changes.n.astype(int)))
    pd.DataFrame(totals).to_csv(stage/"新旧个股覆盖对比.csv",index=False,encoding="utf-8-sig")
    pd.concat(recipients,ignore_index=True).to_csv(stage/"仅沿用名单新增的原观测.csv",index=False,encoding="utf-8-sig")
    manifest["comparison_release"] = prior.name
    manifest["comparison_manifest_sha256"] = digest(prior/"manifest.json")
    provenance = PROJECT_ROOT/"data/reference_sources/index_carry_20261126"
    manifest["after_the_fact_evidence"] = {f.relative_to(PROJECT_ROOT).as_posix():digest(f)
                                           for f in sorted(provenance.glob("*")) if f.is_file()}
    manifest["carry_comparison"] = totals
    audit = pd.read_parquet(stage/"index_carry_audit.parquet")
    affected = audit[audit.outcome.str.startswith("changed_")]
    if set(affected.scope_id)!=set(manifest["posthoc_changed_a_component_ids"]):
        raise ValueError("Independent official native-basket comparison disagrees with the A-share difference list")
    manifest["posthoc_index_outcomes"] = audit.outcome.value_counts().to_dict()
    news = json.loads((stage/"新闻原文与未下发口径.json").read_bytes())["此次重跑"]
    emotion = pd.read_csv(stage/"上版222项情绪未下发逐项复核.csv")
    if news["归档独立新闻"]==0 or len(emotion)!=222 or len(audit)!=466:
        raise ValueError("Expected original sources or a required audit is incomplete")


def build(stage, output, prepared=False):
    stage, output = Path(stage), Path(output)
    if output.exists():
        raise FileExistsError(output)
    stage.mkdir(exist_ok=True, parents=True)
    if not prepared:
        from tools.info_factor_demo import index_carry, monthly_emotion, carry_news, emotion_carry_audit
        index_carry.build(stage, ORIGINAL)
        carry_news.build(stage, BASE)
        monthly_emotion.build(stage, BASE)
        emotion_carry_audit.first_week(stage)
        emotion_carry_audit.compare(stage)
    return publish(stage, output, carry_from=ORIGINAL)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage",type=Path,required=True)
    parser.add_argument("--output",type=Path,default=FINAL)
    parser.add_argument("--assemble-existing-inputs",action="store_true")
    args=parser.parse_args()
    m=build(args.stage,args.output,args.assemble_existing_inputs)
    print(f"{args.output}: {m['stock_rows']} stock-days")
