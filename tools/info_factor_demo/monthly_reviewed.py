"""Replay the November editorial decisions on the same originals and historical memberships as v6."""
import argparse
import json
from pathlib import Path
from shutil import copyfile

import duckdb
import pandas as pd
import pyarrow.parquet as pq

from tools.info_factor_demo import carry_news, monthly_news
from tools.info_factor_demo.monthly_publication import FINAL as PRIOR, RECEIPT_RELEASE, reference_files
from tools.info_factor_demo.monthly_replay import BASE, CHANNELS, FAMILIES, digest, publish


FINAL = PRIOR.parent / "demo_20261026_20261125_reviewed_scopes_v7"
CASE_RULES = {
    "R01": "同花顺行业与概念同名或近名时，泛称默认行业，明确说概念选概念；点名个股的盘面表现单独记录。",
    "R02": "同名概念默认使用客户端主概念；原文明示细分时选对应细分名单。文中点名股另记直接行情。",
    "R03": "物流业景气统计作为物流行业成员的共同背景，保留统计原文及指标变化。",
    "R04": "用当期名单逐一核对举例股；均吻合才用较窄概念承接宽主题，个股盘面事实独立记录。",
    "R05": "以原文披露的发起或股权关系记关联企业融资，保留实际融资主体和出资方角色。",
    "R06": "区分境内、北美与观点来源；广义国产算力采用同花顺东数西算(算力)概念。",
    "R07": "低开送钱的方向和机器人所指对象均有歧义，暂存待补上下文。",
    "R08": "对商品铜的明确观点保留在商品层。",
    "R09": "公司业务的观点归对应公司；另有中天科技分句才单独归中天。",
    "R10": "明确看好物理AI归主题；同一语境中点名仅存者的肯定评价归个股正向。",
}


def build_news(stage):
    from tools.info_factor_demo import review_news_relations, review_news_scopes

    def apply_rules(replay, work):
        review_news_scopes.apply(replay, work)
        review_news_relations.apply(replay, work)

    return monthly_news.build(stage, BASE, issuer_review=carry_news.review_issuers,
                              publication_clock=True, scope_review=apply_rules)


def verify_inputs(stage):
    for old in sorted(PRIOR.glob("noon_*")):
        if digest(stage / old.name) != digest(old):
            raise ValueError("Changed historical roster file " + old.name)
    docs = "monthly_news_documents.parquet"
    immutable = [n for n in pq.read_schema(PRIOR / docs).names if n not in ("status", "observation_ids")]
    def sorted_rows(path, name, cols, keys):
        return pd.read_parquet(path / name, columns=cols).sort_values(keys, ignore_index=True)
    pd.testing.assert_frame_equal(sorted_rows(PRIOR, docs, immutable, "document_id"),
                                  sorted_rows(stage, docs, immutable, "document_id"))
    pages = "monthly_emotion_pages.parquet"
    pd.testing.assert_frame_equal(sorted_rows(PRIOR, pages, None, ["source_path","run","endpoint"]),
                                  sorted_rows(stage, pages, None, ["source_path","run","endpoint"]))
    panel = "stock_info_daily.parquet"
    old_columns = pq.read_schema(PRIOR / panel).names
    if not set(old_columns).issubset(pq.read_schema(stage / panel).names):
        raise ValueError("Review dropped existing factors")
    keys = ["trade_date", "stock_id"]
    econ = [c for c in old_columns if c.startswith("NEWS_") and not c.endswith("_DOCUMENT_COUNT")]
    pd.testing.assert_frame_equal(sorted_rows(PRIOR, panel, keys+econ, keys),
                                  sorted_rows(stage, panel, keys+econ, keys), check_exact=True)
    verify_cases(stage)
    return dict(review_keeps_same_original_news_and_clocks=True, review_keeps_social_source_pages=True,
                review_keeps_dated_memberships=True, review_preserves_all_economic_score_cells=True,
                ten_reviewed_cases_reconciled_with_documents_and_stock_links=True)


def verify_cases(stage):
    cases = pd.read_csv(PRIOR / "对象人工复核10例.csv",dtype=str).set_index("编号")
    news = pd.read_parquet(stage / "monthly_news_observations.parquet").explode("document_ids")
    social = pd.read_parquet(stage / "monthly_emotion_observations.parquet").explode("evidence_ids")
    ev = pd.read_parquet(stage / "monthly_emotion_evidence.parquet",columns=["document_id","evidence_id"])
    social = social.merge(ev,left_on="evidence_ids",right_on="evidence_id",validate="m:1")
    maps = {fam:pd.read_parquet(stage / f"monthly_{fam}_links.parquet",
                                columns=["observation_id","scope_type","scope_id","symbol"])
            for fam in ("news","emotion")}
    for case, info in cases.iterrows():
        raw = info["原文ID"]
        fam = "news" if raw.startswith("doc_") else "emotion"
        obs = news[news.document_ids.eq(raw)] if fam=="news" else social[social.document_id.eq(raw)]
        links = maps[fam][maps[fam].observation_id.isin(obs.observation_id)]
        individual = set(links[links.scope_type.isin(["stock","self"])].symbol)
        baskets = set(links[links.scope_type.eq("board")].scope_id)
        if case=="R01":
            ok = baskets=={"行业/881273"} and len(individual)==6
        elif case=="R02":
            ok = individual=={"300393.SZ","002506.SZ","603806.SH","688599.SH"} and baskets=={"概念/886053"}
        elif case=="R03":
            ok = baskets=={"行业/881152"}
        elif case=="R04":
            ok = "概念/ths-local:ABDB" not in baskets and individual=={
                "688486.SH","688018.SH","688591.SH","688286.SH","688332.SH","603068.SH"}
        elif case=="R05":
            ok = individual=={"688802.SH"} and "affiliate_fundraising" in set(obs.relation)
        elif case=="R06":
            ok = baskets=={"概念/885957"} and not individual
        elif case=="R07":
            ok = obs.empty and links.empty
        elif case=="R08":
            ok = "native_commodity" in set(obs.status) and links.empty
        elif case=="R09":
            ok = individual=={"600487.SH"} and not baskets
        elif case=="R10":
            positive = obs[obs.status.eq("mapped") & obs.metric.str.endswith("_STANCE") & obs.value.gt(0)]
            ok = (individual=={"301313.SZ"} and baskets=={"概念/ths-local:A5F7"}
                  and {"self","board"}<=set(positive.scope_type))
        else:
            raise ValueError("Unknown editorial example "+case)
        if not ok:
            raise ValueError(f"{case} failed: {individual}, {baskets}, {set(obs.status)}")


def mapped_documents(db, root, version, family):
    for kind in ("observations", "links", *(("evidence",) if family == "emotion" else ())):
        db.read_parquet(str(root / f"monthly_{family}_{kind}.parquet")).create_view(f"{version}_{kind}",replace=True)
    if family == "news":
        src = f"SELECT trade_date,observation_id,unnest(document_ids) AS doc FROM {version}_observations"
    else:
        src = f"""SELECT o.trade_date,o.observation_id,e.document_id AS doc FROM
                 (SELECT trade_date,observation_id,unnest(evidence_ids) AS eid FROM {version}_observations) o
                 JOIN {version}_evidence e ON o.eid=e.evidence_id"""
    db.execute(f"""CREATE OR REPLACE TEMP TABLE {version}_mapped AS
        SELECT DISTINCT l.trade_date,l.stock_id,s.doc FROM {version}_links l JOIN ({src}) s USING(trade_date,observation_id)""")


def compare_review(stage, prior, manifest):
    baseline = json.loads((prior / "manifest.json").read_bytes())
    manifest.update(review_baseline=prior.name, review_baseline_sha256=digest(prior / "manifest.json"))
    summary = []
    def add(family, channel, metric, old, new, added=None, removed=None):
        summary.append(dict(来源=family,渠道=channel,指标=metric,上版=int(old),本版=int(new),净变动=int(new-old),
                            新覆盖=added,失去覆盖=removed))

    with duckdb.connect() as db:
        db.execute("SET threads=4")
        for family, label in (("news","新闻"),("emotion","情绪")):
            mapped_documents(db,prior,"old",family)
            mapped_documents(db,stage,"new",family)
            for keys, metric in (("doc","成功映射不同原文"),("stock_id","不同接收股票"),("trade_date,stock_id","有映射的股日"),
                                 ("trade_date,stock_id,doc","不同股日原文组合")):
                old,new,added,lost = db.sql(f"""WITH a AS (SELECT DISTINCT {keys},1 AS was FROM old_mapped),
                    b AS (SELECT DISTINCT {keys},1 AS is_now FROM new_mapped)
                    SELECT count(was),count(is_now),count(*) FILTER (WHERE was IS NULL),
                    count(*) FILTER (WHERE is_now IS NULL) FROM a FULL JOIN b USING({keys})""").fetchall()[0]
                add(label,"全部",metric,old,new,added,lost)
    for fam, label in FAMILIES.items():
        for ch, name in dict(CHANNELS, FOCUSED="除全市场外").items():
            key = f"{fam}_{ch}"
            for metric, unit in (("stocks","不同接收股票"),("stock_days","有映射的股日")):
                add(label,name,unit,baseline["text_mapping"][key][metric],manifest["text_mapping"][key][metric])
    coverage = pd.DataFrame(summary)
    for col in ("新覆盖", "失去覆盖"):
        coverage[col] = coverage[col].astype("Int64")
    coverage.to_csv(stage / "人工规则覆盖对比.csv", index=False, encoding="utf-8-sig")

    daily = "每日映射股票数.csv"
    before = pd.read_csv(prior / daily).set_index("交易日")
    after = pd.read_csv(stage / daily).set_index("交易日")
    col = [c for c in after if c.startswith(("新闻","情绪"))]
    changes = pd.concat({"上版":before[col], "本版":after[col], "净变动":after[col]-before[col]},axis=1)
    changes.columns = [" · ".join(k) for k in changes.columns]
    changes.to_csv(stage / "人工规则逐日覆盖对比.csv",encoding="utf-8-sig")
    case_audit(stage, prior)
    bc_members(stage)
    rule_totals(stage)


def rule_totals(stage):
    with duckdb.connect() as db:
        for family, tables in (("news",["observations","links"]),("emotion",["observations","evidence","links"])):
            for table in tables:
                db.read_parquet(str(stage/f"monthly_{family}_{table}.parquet")).create_view(f"{family}_{table}")
        rule_facts = """SELECT '新闻' AS family,rule AS policy,status,observation_id,trade_date,
                   unnest(document_ids) AS doc FROM news_observations WHERE starts_with(rule,'review_R')
            UNION ALL SELECT '情绪',e.method,o.status,o.observation_id,o.trade_date,e.document_id
            FROM (SELECT *,unnest(evidence_ids) AS eid FROM emotion_observations) o
            JOIN emotion_evidence e ON o.eid=e.evidence_id WHERE starts_with(e.method,'人工规则')"""
        totals = db.sql(f"""WITH facts AS ({rule_facts}), l AS (
              SELECT '新闻' AS family,observation_id,stock_id FROM news_links UNION ALL
              SELECT '情绪',observation_id,stock_id FROM emotion_links)
            SELECT family AS 来源,policy AS 规则,status AS 状态,count(DISTINCT doc) AS 不同原文数,
                count(DISTINCT f.observation_id) AS 观测数,count(DISTINCT stock_id) AS 接收股票数,
                count(DISTINCT (trade_date,stock_id)) FILTER (WHERE stock_id IS NOT NULL) AS 接收股日数
            FROM facts f LEFT JOIN l USING(family,observation_id)
            GROUP BY family,policy,status ORDER BY family,policy,status""").df()
    totals.to_csv(stage/"人工规则全月命中.csv",index=False,encoding="utf-8-sig")


def bc_members(stage):
    day = "2026-11-06"
    main, small = "概念/886053","概念/ths-local:AD4B"
    roster = pd.read_parquet(stage / "noon_roster_members.parquet",
                             columns=["scope_id","symbol","stock_id","version_id"],
                             filters=[("trade_date","=",day),("scope_id","in",[main,small])])
    company = pd.read_parquet(stage / "stock_days.parquet",columns=["symbol","stock_name"],
                              filters=[("day","=",day)]).set_index("symbol")
    members = roster.pivot(index="symbol",columns="scope_id",values="version_id")
    members = members.rename(columns={main:"主概念C024名单版本",small:"光伏细分AD4B名单版本"})
    members.insert(0,"样本简称",company.loc[members.index,"stock_name"])
    members.insert(1,"本条报道点名",members["样本简称"].isin(["中来股份","协鑫集成","福斯特","天合光能"]))
    members.to_csv(stage / "R02两份BC电池名单逐股对照.csv",encoding="utf-8-sig",index_label="股票代码")


def case_audit(stage, prior):
    cases = pd.read_csv(prior / "对象人工复核10例.csv", dtype=str).set_index("编号")
    cases["本次裁决"] = pd.Series(CASE_RULES)
    news = pd.read_parquet(stage / "monthly_news_observations.parquet").explode("document_ids")
    emo = pd.read_parquet(stage / "monthly_emotion_observations.parquet").explode("evidence_ids")
    ev = pd.read_parquet(stage / "monthly_emotion_evidence.parquet", columns=["evidence_id","document_id"])
    emo = emo.merge(ev,left_on="evidence_ids",right_on="evidence_id",validate="m:1")
    stocks = pd.read_parquet(stage/"stock_days.parquet", columns=["day","stock_id","stock_name","symbol"])
    stocks["display"] = stocks.stock_name+" ("+stocks.symbol+")"
    names = stocks.set_index(["day","stock_id"]).display.to_dict()
    rosters = pd.read_parquet(stage/"noon_roster_daily.parquet",columns=["trade_date","scope_id","scope_name_at_source"])
    names.update(rosters.dropna().set_index(["trade_date","scope_id"]).scope_name_at_source.to_dict())
    links = {fam:pd.read_parquet(stage/f"monthly_{fam}_links.parquet",columns=["observation_id","symbol"])
             for fam in ("news","emotion")}
    details = []
    for case, row in cases.iterrows():
        if case in ("R07","R08","R09","R10"):
            rows = emo[emo.document_id.eq(row["原文ID"])].rename(columns={"metric":"陈述或指标","recipient_count":"接收股票数"})
        else:
            rows = news[news.document_ids.eq(row["原文ID"])].rename(columns={"claim":"陈述或指标","mapped_stock_count":"接收股票数"})
        rows = rows.drop_duplicates("observation_id")
        channel = "news" if str(row["原文ID"]).startswith("doc_") else "emotion"
        actual = links[channel][links[channel].observation_id.isin(rows.observation_id)]
        cases.at[case,"去重接收股票数"] = actual.symbol.nunique()
        labels, native = set(), set()
        for r in rows.to_dict("records"):
            label = names.get((r["trade_date"], r["scope_id"]), r.get("scope_name") or r["scope_id"])
            if r["status"]=="mapped":
                labels.add(label)
            if r["status"]=="native_commodity":
                native.add(label)
            details.append({"编号":case,"交易日":r["trade_date"],"陈述或指标":r["陈述或指标"],
                            "对象":label,"对象标识":r["scope_id"],"本期状态":r["status"],"接收股票数":r["接收股票数"],
                            "关系":r.get("relation"),"观测ID":r["observation_id"]})
        cases.at[case,"向个股下发的对象"] = "、".join(sorted(labels))
        cases.at[case,"单独保留"] = "、".join(sorted(native)) or ("原句待补上下文" if case=="R07" else "")
    cases["去重接收股票数"] = cases["去重接收股票数"].astype(int)
    cases.drop(columns=["你的判断","可复用规则或例外"]).rename(columns={"本期观测ID":"上版观测ID","系统当前状态":"上版状态"}).to_csv(
        stage / "十例裁决与实际映射.csv",encoding="utf-8-sig")
    pd.DataFrame(details).to_csv(stage / "十例逐条映射明细.csv",index=False,encoding="utf-8-sig")


def build(stage, output, prepared=False):
    stage, output = Path(stage), Path(output)
    if output.exists():
        raise FileExistsError(output)
    stage.mkdir(parents=True, exist_ok=True)
    if not prepared:
        from tools.info_factor_demo import review_emotion
        for old in reference_files(PRIOR) + [PRIOR / "stock_days.parquet"]:
            copyfile(old, stage / old.name)
        build_news(stage)
        review_emotion.build(stage, PRIOR)
    return publish(stage, output, publication_from=RECEIPT_RELEASE, review_from=PRIOR)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=FINAL)
    parser.add_argument("--assemble-existing-inputs", action="store_true")
    args = parser.parse_args()
    result = build(args.stage, args.output, args.assemble_existing_inputs)
    print(f"{args.output} | {result['stock_rows']} stock-days")
