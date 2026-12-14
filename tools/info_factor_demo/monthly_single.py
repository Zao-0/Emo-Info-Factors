"""Build and verify the one-step scope replay from the frozen v7 research month."""
import argparse
from datetime import datetime
import json
from pathlib import Path
from shutil import copyfile
from zoneinfo import ZoneInfo

import duckdb
import pandas as pd
import pyarrow.parquet as pq

from tools.info_factor_demo.monthly_publication import window_bounds
from tools.info_factor_demo.monthly_replay import digest
from tools.info_factor_demo.monthly_reviewed import FINAL as PRIOR, mapped_documents
from tools.info_factor_demo.policy_extract import model_input


FINAL = PRIOR.parent / "demo_20261026_20261125_single_scope_v8"
VERSION = "info_factors_single_scope_v8"


def copy_inputs(stage, prior):
    for src in [*prior.glob("noon_*"), *(prior / name for name in
                ("stock_days.parquet","economic_news_lineage.parquet","publication_economic_inputs.parquet",
                 "news_name_ticker_bindings.parquet"))]:
        copyfile(src, stage/src.name)


def verify(stage, prior=PRIOR, *, check_hashes=True):
    stage, prior = Path(stage), Path(prior)
    checks = []
    for frozen in [*prior.glob("noon_*"),prior/"stock_days.parquet"]:
        if digest(frozen)!=digest(stage/frozen.name):
            raise ValueError("Membership input changed: "+frozen.name)
    checks.append("v7_universe_and_rosters_identical")
    panel = "stock_info_daily.parquet"
    schema = pq.read_schema(stage/panel)
    cols = [c for c in schema.names if c.startswith(("NEWS_","EMO_"))]
    dictionary = pd.read_csv(stage / "factor_dictionary.csv")
    if (any(c.startswith("NEWS_CONTEXT_") for c in cols) or set(cols)!=set(dictionary.factor)
            or len(cols)!=len(dictionary) or schema.metadata.get(b"factor_schema")!=VERSION.encode()):
        raise ValueError("Panel schema mismatch or legacy peer factor present")
    checks.append("single_scope_schema_and_dictionary")
    with duckdb.connect() as db:
        db.execute("SET threads=4")
        for table in ("stock_info_daily","stock_days","noon_roster_catalog","noon_roster_daily","noon_roster_members",
                      "monthly_news_documents","monthly_news_observations","monthly_news_links","monthly_emotion_evidence",
                      "monthly_emotion_observations","monthly_emotion_links","monthly_emotion_pages","market_policy_daily"):
            db.read_parquet(str(stage/(table+".parquet"))).create_view(table)
        def check(label, sql):
            n = db.sql("SELECT count(*) FROM ("+sql+") bad").fetchall()[0][0]
            if n:
                raise ValueError(f"{label}: {n} failing rows")
            checks.append(label)
        stock_keys="SELECT day AS trade_date,stock_id,symbol FROM stock_days"
        check("same_stock_day_identifiers","SELECT * FROM ("+stock_keys+") b FULL JOIN stock_info_daily p "
              "USING(trade_date,stock_id,symbol) WHERE p.stock_id IS NULL OR b.stock_id IS NULL")
        check("unique_stock_day","SELECT trade_date,stock_id FROM stock_info_daily GROUP BY ALL HAVING count(*)<>1")
        for table in ("monthly_news_documents","monthly_emotion_pages"):
            db.read_parquet(str(prior/(table+".parquet"))).create_view("v7_"+table)
            cols_sql = "* EXCLUDE (status,observation_ids)" if table=="monthly_news_documents" else "*"
            a,b = "SELECT "+cols_sql+" FROM "+table, "SELECT "+cols_sql+" FROM v7_"+table
            check(table+"_v7_inputs","("+a+" EXCEPT ALL "+b+") UNION ALL ("+b+" EXCEPT ALL "+a+")")
        bounds=window_bounds(db.sql("SELECT DISTINCT trade_date FROM stock_info_daily").df().trade_date)
        db.register("windows",bounds)
        check("publication_time_within_trade_date","""SELECT * FROM monthly_news_documents JOIN windows USING(trade_date)
              WHERE published_at::TIMESTAMPTZ < start_at OR published_at::TIMESTAMPTZ >= cutoff OR published_at IS NULL""")
        for family, nrec in (("news","mapped_stock_count"),("emotion","recipient_count")):
            obs,ln = "monthly_"+family+"_observations","monthly_"+family+"_links"
            check(family+"_valid_recipients",f"SELECT l.stock_id FROM {ln} l ANTI JOIN stock_info_daily p USING(trade_date,stock_id,symbol)")
            check(family+"_all_and_only_mapped",f"""SELECT o.observation_id FROM {obs} o FULL JOIN
                (SELECT trade_date,observation_id,count(*) n,count(DISTINCT stock_id) u FROM {ln} GROUP BY ALL) e
                USING(trade_date,observation_id) WHERE o.observation_id IS NULL OR n<>u
                OR (o.status='mapped')<>(coalesce(n,0)>0) OR o.{nrec}<>coalesce(n,0)""")
            check(family+"_no_excluded_baskets",f"""SELECT l.observation_id FROM {ln} l
                JOIN noon_roster_catalog c USING(scope_id) WHERE c.missing_index OR c.globally_excluded""")
            check(family+"_all_edges_are_members",f"""SELECT l.observation_id FROM {ln} l
                JOIN noon_roster_catalog c USING(scope_id) ANTI JOIN noon_roster_members m
                USING(trade_date,scope_id,version_id,stock_id,symbol)""")
            check(family+"_no_unsolicited_peers",f"""SELECT l.observation_id FROM {ln} l
                JOIN stock_days s ON s.day=l.trade_date AND s.stock_id=l.stock_id
                WHERE (l.scope_type IN ('self','stock') AND l.scope_id<>l.stock_id)
                OR (l.scope_type='market' AND NOT s.market_equity_known_by_noon)
                OR (l.scope_type='industry' AND NOT coalesce(l.scope_id IN
                    (s.industry_l1_id,s.industry_l2_id,s.industry_l3_id),false))""")
            mapped_documents(db,stage,"verify_"+family,family)
            check(family+"_all_document_counts",f"""SELECT p.stock_id FROM stock_info_daily p LEFT JOIN
                (SELECT trade_date,stock_id,count(DISTINCT doc) n FROM verify_{family}_mapped GROUP BY ALL) d
                USING(trade_date,stock_id) WHERE p.{('EMO' if family=='emotion' else 'NEWS')}_ALL_DOCUMENT_COUNT
                IS DISTINCT FROM d.n""")
        check("all_social_inputs_historically_available","""SELECT e.observation_id FROM monthly_emotion_observations e
              JOIN windows USING(trade_date) WHERE input_available_at IS NULL OR input_available_at::TIMESTAMPTZ>=cutoff""")
        check("each_news_citation_supported_in_window","""SELECT * FROM
              (SELECT trade_date,unnest(document_ids) document_id FROM monthly_news_observations) r
              ANTI JOIN monthly_news_documents USING(trade_date,document_id)""")
        check("each_emotion_citation_resolves","""SELECT * FROM
              (SELECT unnest(evidence_ids) evidence_id FROM monthly_emotion_observations) r
              ANTI JOIN monthly_emotion_evidence USING(evidence_id)""")
        check("daily_policy_no_cross_window_rows","""SELECT trade_date FROM market_policy_daily FULL JOIN windows USING(trade_date)
              WHERE windows.trade_date IS NULL OR market_policy_daily.trade_date IS NULL""")
        check("daily_policy_has_one_row_per_window","SELECT trade_date FROM market_policy_daily GROUP BY trade_date HAVING count(*)<>1")
        for table in ("market_policy_events","market_policy_intraday"):
            db.read_parquet(str(stage/(table+".parquet"))).create_view(table)
        db.read_parquet(str(stage/"market_policy_candidates.parquet")).create_view("market_policy_candidates")
        check("each_policy_candidate_has_a_monthly_source","""SELECT document_id FROM market_policy_candidates
              ANTI JOIN monthly_news_documents USING(document_id)""")
        check("one_policy_candidate_per_document","""SELECT document_id FROM market_policy_candidates
              GROUP BY document_id HAVING count(*)<>1""")
        scan = json.loads((stage/"market_policy_candidate_scan.json").read_bytes())
        counts=db.sql("""SELECT (SELECT count(*) FROM monthly_news_documents),
                      (SELECT count(*) FROM market_policy_candidates)""").fetchall()[0]
        if counts!=(scan["scanned_documents"],scan["candidate_documents"]):
            raise ValueError("Policy screen count differs from monthly news or candidate file")
        checks.append("policy_screen_matches_full_month_and_candidates")
        check("no_event_before_publication","""SELECT i.event_id FROM market_policy_intraday i
              JOIN market_policy_events e USING(event_id)
              WHERE i.as_of::TIMESTAMPTZ < e.published_at::TIMESTAMPTZ""")
        check("each_new_policy_event_in_its_first_daily_window","""SELECT e.event_id FROM
              (SELECT unnest(new_event_ids) AS event_id,window_start,cutoff FROM market_policy_daily) d
              LEFT JOIN market_policy_events e USING(event_id) WHERE e.event_id IS NULL OR
              e.published_at::TIMESTAMPTZ < d.window_start::TIMESTAMPTZ OR e.published_at::TIMESTAMPTZ>=d.cutoff::TIMESTAMPTZ""")
        check("each_policy_event_new_once_in_month","""SELECT eid FROM
              (SELECT unnest(new_event_ids) AS eid FROM market_policy_daily) ids GROUP BY eid HAVING count(*)<>1""")
        check("policy_new_zero_distinct_from_unreviewed","""SELECT trade_date FROM market_policy_daily
              WHERE (reviewed_new_events=0) <> (NEWS_MARKET_POLICY_NEW_SCORE IS NULL)""")
        for field in ("NEWS_MARKET_POLICY_NEW_SCORE","NEWS_MARKET_POLICY_ACTIVE_SCORE"):
            check(field.lower()+"_market_members_only",f"""SELECT p.stock_id FROM stock_info_daily p
                  JOIN stock_days s ON s.day=p.trade_date AND s.stock_id=p.stock_id
                  JOIN market_policy_daily d ON p.trade_date=d.trade_date
                  WHERE abs(coalesce(p.{field},0)-coalesce(CASE WHEN s.market_equity_known_by_noon THEN d.{field} END,0))>0.00001
                  OR (p.{field} IS NULL)<>(NOT s.market_equity_known_by_noon OR d.{field} IS NULL)""")
        wine = db.sql("""SELECT count(DISTINCT symbol) FILTER (WHERE scope_id='行业/881273'),
                  count(DISTINCT symbol) FILTER (WHERE scope_id='概念/885525'),count(DISTINCT symbol)
                  FROM noon_roster_members WHERE trade_date='2026-10-30' AND scope_id IN ('行业/881273','概念/885525')""").fetchall()[0]
        if wine!=(19,48,48):
            raise ValueError("Historical wine industry/concept membership disagrees")
        checks.append("dated_wine_industry_and_concept_union")
        r01=db.sql("""SELECT DISTINCT scope_id FROM monthly_news_observations o WHERE list_contains(document_ids,'doc_cls_detail_2520129')
                  AND scope_type='board' AND status='mapped'""").fetchall()
        if r01!=[("行业/881273",)]:
            raise ValueError("Explicit wine board mapped outside the dated industry")
        checks.append("r01_explicit_board_industry_only")
        r07_doc="eastmoney_guba:posts:1789545895"
        r07 = db.sql(f"""SELECT DISTINCT e.excerpt,e.score,l.symbol FROM monthly_emotion_evidence e
                 LEFT JOIN (SELECT trade_date,observation_id,unnest(evidence_ids) eid FROM monthly_emotion_observations) o
                 ON o.eid=e.evidence_id LEFT JOIN monthly_emotion_links l USING(trade_date,observation_id)
                 WHERE e.document_id='{r07_doc}'""").fetchall()
        if not r07 or any(stock!="300024.SZ" or score<=0 or "看好机器人" not in quote or "低开" in quote for quote,score,stock in r07):
            raise ValueError("R07 direction or smallest dated stock differs from the reviewed clause")
        checks.append("r07_only_positive_clause_to_robot_stock")
        stats=db.sql("SELECT count(*) AS rows,count(DISTINCT trade_date) AS days,count(DISTINCT stock_id) AS stocks FROM stock_info_daily").fetchall()[0]
    if check_hashes:
        index=json.loads((stage/"manifest.json").read_bytes())
        if index["version"]!=VERSION or index["market_factors"] or index["prior_manifest_sha256"]!=digest(prior/"manifest.json"):
            raise ValueError("Release version or baseline manifest mismatch")
        for name,expected in index["files"].items():
            if digest(stage/name)!=expected["sha256"]:
                raise ValueError("Changed release artifact: "+name)
    old=pd.read_parquet(prior/panel,columns=[s for s in pq.read_schema(prior/panel).names if s.startswith("NEWS_CONTEXT_")])
    edges=pd.read_parquet(stage/"single_economic_edges.parquet",columns=["trade_date","stock_id","channel"])
    native_shared=edges.loc[edges.channel.isin(["SW_INDUSTRY","MARKET"]),["trade_date","stock_id"]].drop_duplicates()
    return dict(status="passed",stock_rows=stats[0],sessions=stats[1],stocks=stats[2],factor_columns=len(cols),
                v7_context_nonempty_stock_days=int(old.notna().any(axis=1).sum()),
                v8_native_shared_economic_stock_days=len(native_shared),checks=checks)


def comparison(stage, prior):
    rows = []
    with duckdb.connect() as db:
        for family,label in (("news","新闻"),("emotion","情绪")):
            mapped_documents(db,prior,"old",family)
            mapped_documents(db,stage,"new",family)
            for keys,metric in (("doc","有股票接收的不同原文"),("stock_id","不同股票"),
                                ("trade_date,stock_id","有原文的股日"),("trade_date,stock_id,doc","股日与原文组合")):
                before,after,gained,lost=db.sql(f"""WITH a AS (SELECT DISTINCT {keys},1 was FROM old_mapped),
                    b AS (SELECT DISTINCT {keys},1 now_covered FROM new_mapped)
                    SELECT count(was),count(now_covered),count(*) FILTER (WHERE was IS NULL),
                           count(*) FILTER (WHERE now_covered IS NULL) FROM a FULL JOIN b USING({keys})""").fetchall()[0]
                rows.append(dict(来源=label,口径=metric,v7=before,v8=after,净变动=after-before,新增=gained,减少=lost))
    frame = pd.DataFrame(rows)
    frame.to_csv(stage/"v7到v8原文覆盖.csv",index=False,encoding="utf-8-sig")
    return rows


def write_gap_counts(stage, prior):
    levels = (("新闻原文","monthly_news_documents","document_id"),
              ("新闻事实与作用域","monthly_news_observations","observation_id"),
              ("情绪日度作用域指标","monthly_emotion_observations","observation_id"))
    pieces = []
    for label, table, key in levels:
        frames = {}
        for name, root in (("v7",prior),("v8",stage)):
            records = pd.read_parquet(root/(table+".parquet"),columns=["status",key])
            frames[name] = records.groupby("status")[key].nunique()
        both = pd.concat(frames,axis=1).fillna(0).astype(int)
        both["净变动"] = both.v8-both.v7
        both.insert(0,"统计单位",label)
        pieces.append(both.reset_index().rename(columns={"status":"处理结果"}))
    pd.concat(pieces,ignore_index=True).to_csv(stage/"原文及作用域处理结果.csv",index=False,encoding="utf-8-sig")


def write_policy_example(stage):
    evidence = pd.read_parquet(stage/"market_policy_evidence.parquet")
    current = evidence[(evidence.role=="current") & evidence.published_at.astype(str).str.startswith("2026-11-27")]
    if current.empty or current.event_id.nunique()!=1:
        raise ValueError("Expected one November 27 market-policy example")
    event_id = current.event_id.iloc[0]
    def documents(rows):
        result = []
        for (doc, stamp), group in rows.groupby(["document_id","published_at"],sort=False):
            quotes = group.quote.dropna().drop_duplicates().tolist()
            if quotes:
                result.append(dict(id=doc,published_at=pd.Timestamp(stamp).isoformat(),text="\n".join(quotes)))
        return result
    source, = documents(current)
    source["authority_verified"] = True
    packet = dict(issue="本次会议关于资本市场稳市机制的增量安排",source=source,
                  history=documents(evidence[(evidence.event_id==event_id) & (evidence.role=="prior")]))
    if not packet["history"]:
        raise ValueError("Missing dated policy baseline")
    model_input(packet)
    (stage/"政策模型输入示例.json").write_text(json.dumps(packet,ensure_ascii=False,indent=2),encoding="utf8")


def publish(stage, prior=PRIOR, output=FINAL, prepared=False):
    stage, prior, output = Path(stage), Path(prior), Path(output)
    if output.exists():
        raise FileExistsError(output)
    stage.mkdir(parents=True,exist_ok=True)
    if not prepared:
        from tools.info_factor_demo import policy_candidates, single_scope_text, single_policy
        copy_inputs(stage,prior)
        single_scope_text.build(stage,prior)
        single_policy.build(stage,prior)
        policy_candidates.build(stage,prior)
    from tools.info_factor_demo import single_panel
    report=single_panel.build(stage,prior)
    write_policy_example(stage)
    result=verify(stage,prior,check_hashes=False)
    changes=comparison(stage,prior)
    write_gap_counts(stage,prior)
    (stage/"validation.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf8")
    write_readme(stage,result,changes)
    manifest=dict(version=VERSION,prior_release=prior.name,prior_manifest_sha256=digest(prior/"manifest.json"),
                  start=min(report["sessions"]),end=max(report["sessions"]),sessions=report["sessions"],
                  built_at=datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(),stock_rows=result["stock_rows"],
                  distinct_stocks=result["stocks"],columns=report["columns"],market_factors=[],
                  cutoff="12:00 Asia/Shanghai exclusive",news_clock="publisher_timestamp",
                  emotion_clock="historical_availability",coverage_comparison=changes,
                  files={p.name:{"bytes":p.stat().st_size,"sha256":digest(p)} for p in sorted(stage.iterdir())
                         if p.is_file() and p.name!="manifest.json"},
                  code_sha256={p.name:digest(p) for p in sorted(Path(__file__).parent.glob("*.py"))})
    (stage/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf8")
    stage.rename(output)
    return manifest


def write_readme(stage, result, changes):
    totals="\n".join(f"| {r['来源']} | {r['口径']} | {r['v7']:,} | {r['v8']:,} | {r['净变动']:+,} |" for r in changes)
    guide=f"""# 单层信息因子月库 v8

研究区间为 2026-10-26 至 2026-11-25，共 {result['sessions']} 个交易日、{result['stocks']:,} 只股票、{result['stock_rows']:,} 个股日。stock_info_daily.parquet 按交易日和股票保存 {result['factor_columns']} 列信息因子。[因子字典](factor_dictionary.csv) 列出各列实际测量的股日数。

## 生效范围

每条事实只作用于点名股票或其明确作用域的当期成员。同行及兄弟行业不共享该事实。同花顺行业、申万行业与概念各自保留来源。裸称“白酒”取同花顺行业 881273 与概念 885525 的并集。“白酒板块”指 881273，“白酒概念”指 885525。单篇原文可以包含多条独立事实，全部渠道的原文总数按股日和原文 ID 去重。

新闻采用原文标注的发布时间，情绪采用原有实收可得时间。月度窗口覆盖上一交易日 12:00 至本交易日 12:00 之前。market_policy_daily.parquet 保存已人工核过的政策样本在各窗口的新增和延续分值，观察范围随样本留存。market_policy_intraday.parquet 包含 11 月 27 日与 30 日的独立时间回放。该样例仅检验信号何时可见。量价因子在本版留空。

政策分档针对会议中的单项议题。0 档用于经评审仅属例行重申或缺少 A 股全市场作用的内容。1 档有新增的全市场政策方向。2 档还需要可核验的执行主体、政策工具及相对旧口径的实质变化。方向单列，演示权重依次为 0、1、2。生效强度按 480 个交易分钟的半衰期衰减，满 1,200 个交易分钟退出。相对权重和衰减速度均待历史独立样本校准。

政策日新增为空表示本窗没有已评审的新样本，明确评为 0 档才写零。盘中与午前日库用同一事件 ID，聚合时各自按窗口判断是否新增。实盘需要记录实际收件和模型处理完成时刻；本次回放以公开发布时间计算。

[全月政策候选筛查](market_policy_candidate_scan.json) 和候选表 market_policy_candidates.parquet 保留待核文档及命中证据，可以用于后续盲评和调用本地模型。候选命中本身不产生政策分值。

## 覆盖变化

下表按成功映射的原文链接统计。政策样本的分值另列，旧版沿行业传播的经济分值也不计作原文直接映射。

[原文及作用域处理结果](原文及作用域处理结果.csv) 按新闻原文、新闻事实与作用域、情绪日度作用域指标三种统计单位，分别列出已下发和各类未下发结果。一篇原文可以产生多项观测，各单位的行数应分别解读。

| 来源 | 口径 | v7 | v8 | 净变动 |
|---|---|---:|---:|---:|
{totals}

## 复现

在项目根目录使用 `.venv-reference` 中的 Python。可用 `-m tools.info_factor_demo.monthly_single --stage data/info_factors/.v8_replay --output data/info_factors/v8_replay` 生成独立副本。使用 `-m tools.info_factor_demo.verify data/info_factors/demo_20261026_20261125_single_scope_v8` 核对数据，或用 `-m tools.info_factor_demo.query --date 2026-11-02 --symbol 300024.SZ` 查看股日证据。

[政策模型输入示例](政策模型输入示例.json) 只包含 11 月 27 日当期的原文摘录和之前已发布的对照材料。接入兼容的本地推理服务后，运行 `-m tools.info_factor_demo.policy_extract data/info_factors/demo_20261026_20261125_single_scope_v8/政策模型输入示例.json --endpoint http://localhost:11434/v1 --model 模型名` 可取得结构化候选。程序逐字验证引文并检查对照发布时间。证据不足记为待审，人工评审样本与模型候选分开保存。
"""
    (stage/"README.md").write_text(guide,encoding="utf8")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage",type=Path,required=True)
    parser.add_argument("--output",type=Path,default=FINAL)
    parser.add_argument("--prepared",action="store_true")
    args=parser.parse_args()
    m=publish(args.stage,output=args.output,prepared=args.prepared)
    print(f"{args.output} | {m['stock_rows']} stock-days")
