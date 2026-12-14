"""Build the stock-day panel from single-hop, dated recipient edges."""
import json
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from tools.info_factor_demo.monthly_replay import KEY, setup
from tools.info_factor_demo.news import DIMS


CHANNELS = {
    "SELF": "直接点名的股票", "SW_INDUSTRY": "申万行业", "THS_INDUSTRY": "同花顺行业",
    "CONCEPT": "同花顺概念", "INDEX": "现货指数", "REGION": "地域", "STYLE": "风格", "MARKET": "全市场"
}
UNION = "THS_UNION"
LABELS = {**CHANNELS, UNION: "同花顺行业与概念的去重并集", "ALL": "全部渠道的去重并集"}
LEVEL_WEIGHT = {"stock":1., "industry_l1":0.4, "industry_l2":0.6, "industry_l3":1., "market":1.}
POLICY = ["NEWS_MARKET_POLICY_NEW_SCORE","NEWS_MARKET_POLICY_ACTIVE_SCORE"]
CLOCK = "上一交易日12时起至本交易日12时前发布"


def _require_empty(db, sql, explanation):
    if db.sql("SELECT count(*) FROM (" + sql + ") discrepancies").fetchall()[0][0]:
        raise ValueError(explanation)


def _resolve(db, stage):
    for table in ("stock_days","noon_stock_identity","economic_news_lineage"):
        db.read_parquet(str(stage / (table+".parquet"))).create_view(table)
    for code, family in (("NEWS","news"),("EMO","emotion")):
        db.execute(f"""CREATE OR REPLACE VIEW {code}_resolved AS SELECT l.*, CASE
            WHEN c.category='行业' THEN 'THS_INDUSTRY' WHEN c.category='概念' THEN 'CONCEPT'
            WHEN c.category='地域' THEN 'REGION' WHEN c.category='风格' THEN 'STYLE'
            WHEN c.category='指数' OR l.scope_type='index' THEN 'INDEX'
            WHEN l.scope_type IN ('self','stock') THEN 'SELF' WHEN l.scope_type='market' THEN 'MARKET'
            WHEN l.scope_type='industry' OR starts_with(l.scope_type,'industry_l') THEN 'SW_INDUSTRY'
            WHEN l.scope_type='region' THEN 'REGION' ELSE error('Unknown scope: ' || l.scope_id) END channel
            FROM monthly_{family}_links l LEFT JOIN noon_roster_catalog c USING(scope_id)""")
        _require_empty(db,f"""SELECT trade_date, observation_id,stock_id FROM {code}_resolved GROUP BY ALL
            HAVING count(*)!=1""",family+" duplicate observation recipient")
        _require_empty(db,f"""SELECT l.* FROM {code}_resolved l LEFT JOIN stock_days d
            ON l.trade_date=d.day AND l.stock_id=d.stock_id AND l.symbol=d.symbol
            WHERE d.stock_id IS NULL OR (l.channel='SELF' AND l.stock_id<>l.scope_id)
            OR (l.channel='SW_INDUSTRY' AND NOT (
               l.scope_id IS NOT NULL AND d.industry_known_by_noon AND
               coalesce(l.scope_id IN (d.industry_l1_id,d.industry_l2_id,d.industry_l3_id),false)))
            OR (l.channel='MARKET' AND NOT d.market_equity_known_by_noon)""",family+" recipient outside native scope")
        _require_empty(db,f"""SELECT l.* FROM {code}_resolved l JOIN noon_roster_catalog c USING(scope_id)
            ANTI JOIN noon_roster_members m USING(trade_date,scope_id,version_id,stock_id,symbol)
            WHERE l.channel IN ('THS_INDUSTRY','CONCEPT','STYLE','INDEX','REGION')""","Dated roster edge missing")
        _require_empty(db,f"""SELECT o.trade_date,o.observation_id FROM monthly_{family}_observations o
            LEFT JOIN (SELECT trade_date,observation_id,count(*) n FROM {code}_resolved GROUP BY ALL) l
            USING(trade_date,observation_id) WHERE coalesce(n,0)<>o.{"mapped_stock_count" if code=="NEWS" else "recipient_count"}
            OR (o.status='mapped') IS DISTINCT FROM (coalesce(n,0)>0)""",family+" observation counts inconsistent")


def _counts(db, family):
    source = ("SELECT trade_date,observation_id,unnest(document_ids) AS doc FROM monthly_news_observations"
              if family=="NEWS" else """SELECT o.trade_date,o.observation_id,e.document_id AS doc FROM
                (SELECT trade_date,observation_id,unnest(evidence_ids) eid FROM monthly_emotion_observations) o
                JOIN monthly_emotion_evidence e ON e.evidence_id=o.eid""")
    db.execute(f"""CREATE TEMP TABLE {family}_docs AS SELECT DISTINCT l.trade_date,l.stock_id,l.channel,s.doc
        FROM {family}_resolved l JOIN ({source}) s USING(trade_date,observation_id) WHERE s.doc IS NOT NULL""")
    df = db.sql(f"""SELECT trade_date,stock_id,coalesce(channel,'ALL') channel,count(DISTINCT doc) n
        FROM {family}_docs GROUP BY GROUPING SETS ((trade_date,stock_id,channel),(trade_date,stock_id))
        UNION ALL SELECT trade_date,stock_id,'{UNION}',count(DISTINCT doc) FROM {family}_docs
        WHERE channel IN ('THS_INDUSTRY','CONCEPT') GROUP BY trade_date,stock_id""").df()
    result = df.pivot(index=KEY,columns="channel",values="n").reindex(columns=LABELS)
    if ((result[UNION].fillna(0)>result.ALL.fillna(0)) |
        (result.ALL.fillna(0)>result[list(CHANNELS)].fillna(0).sum(axis=1))).any():
        raise ValueError("Unique document counts exceed their input bounds")
    return result.set_axis([f"{family}_{ch}_DOCUMENT_COUNT" for ch in result],axis=1)


def _emotion(db, prior_dict):
    direct = db.sql("""SELECT l.trade_date,l.stock_id,l.channel,o.metric,o.value FROM EMO_resolved l
        JOIN monthly_emotion_observations o USING(trade_date,observation_id)
        WHERE l.channel IN ('SELF','MARKET')""").df()
    # Retain the established author-equal estimator. A statement can reach a stock via both a
    # concept and an industry. Pool the two sets of original clauses again for their union.
    shared = db.sql(f"""WITH cited AS (SELECT trade_date,observation_id,metric,unnest(evidence_ids) eid
        FROM monthly_emotion_observations WHERE ends_with(metric,'_STANCE') OR metric='KOL_OUTLOOK'
        OR ends_with(metric,'_FEAR_SHARE')), original AS (
        SELECT DISTINCT l.trade_date,l.stock_id,l.channel,o.metric,e.platform,e.author_id,e.document_id,
            e.excerpt,e.score FROM EMO_resolved l JOIN cited o USING(trade_date,observation_id)
            JOIN monthly_emotion_evidence e ON e.evidence_id=o.eid WHERE l.channel NOT IN ('SELF','MARKET')
        ), sources AS (SELECT * FROM original UNION ALL SELECT DISTINCT trade_date,stock_id,'{UNION}' channel,
            metric,platform,author_id,document_id,excerpt,score FROM original WHERE channel IN ('THS_INDUSTRY','CONCEPT')
        ), per_author AS (SELECT trade_date,stock_id,channel,metric,platform,author_id,avg(score) v
            FROM sources GROUP BY ALL), levels AS (SELECT trade_date,stock_id,channel,metric,
            avg(v) stance,var_pop(v) dispersion,count(*) n FROM per_author GROUP BY ALL)
        SELECT trade_date,stock_id,channel,metric,stance AS value FROM levels UNION ALL SELECT trade_date,stock_id,
            channel,replace(metric,'_STANCE','_DISAGREEMENT'),dispersion FROM levels WHERE ends_with(metric,'_STANCE') AND n>=2""").df()
    all_rows = pd.concat([direct,shared],ignore_index=True)
    all_rows["factor"] = "EMO_"+all_rows.channel+"_"+all_rows.metric
    frame = all_rows.pivot(index=KEY,columns="factor",values="value")
    fixed = [col for col in prior_dict.index if col.startswith(("EMO_SELF_","EMO_MARKET_","EMO_INDEX_"))
             and not col.endswith("_DOCUMENT_COUNT")]
    return frame.reindex(columns=fixed + sorted(set(frame) - set(fixed)))


def _economic(db, stage):
    lineage = pd.read_parquet(stage/"economic_news_lineage.parquet")
    values = []
    for row in lineage[lineage.noon_projection_restriction.isna()].itertuples():
        native = LEVEL_WEIGHT[row.scope_level]
        dims = json.loads(row.semantic_values_json)
        for dim, owner in json.loads(row.dimension_owners_json).items():
            if owner==row.unit_id:
                score = row.extraction_confidence * row.novelty * dims[dim]
                for target in row.scope_targets:
                    values.append((row.trade_date,row.score_group_id,row.unit_id,row.scope_level,target,dim,score,native))
    scoring = pd.DataFrame(values, columns=["trade_date","fact","unit_id","level","scope_id","dim","score","weight"])
    db.register("scoring",scoring)
    db.execute("""CREATE TEMP TABLE fact_edges AS WITH cited AS (SELECT trade_date,observation_id,
        unnest(unit_ids) AS unit_id FROM monthly_news_observations WHERE status='mapped')
        SELECT DISTINCT l.trade_date,s.fact,s.unit_id,s.level,s.scope_id,l.channel,l.stock_id,s.weight
        FROM (SELECT DISTINCT trade_date,fact,unit_id,level,scope_id,weight FROM scoring) s
        JOIN cited o USING(trade_date,unit_id) JOIN NEWS_resolved l ON l.trade_date=s.trade_date AND
        l.observation_id=o.observation_id AND l.scope_id=s.scope_id""")
    _require_empty(db,"""SELECT s.* FROM scoring s ANTI JOIN fact_edges e
        USING(trade_date,fact,unit_id,scope_id)""","Scored owner lacks mapped original and exact recipient")
    _require_empty(db,"""SELECT e.* FROM fact_edges e LEFT JOIN stock_days d
        ON e.trade_date=d.day AND e.stock_id=d.stock_id WHERE d.stock_id IS NULL OR NOT coalesce(CASE e.level
        WHEN 'stock' THEN e.channel='SELF' AND e.scope_id=e.stock_id
        WHEN 'industry_l1' THEN e.channel='SW_INDUSTRY' AND e.scope_id=d.industry_l1_id AND d.industry_known_by_noon
        WHEN 'industry_l2' THEN e.channel='SW_INDUSTRY' AND e.scope_id=d.industry_l2_id AND d.industry_known_by_noon
        WHEN 'industry_l3' THEN e.channel='SW_INDUSTRY' AND e.scope_id=d.industry_l3_id AND d.industry_known_by_noon
        WHEN 'market' THEN e.channel='MARKET' AND d.market_equity_known_by_noon ELSE false END,false)""",
        "Economic recipient outside exact target")
    edges = db.sql("""SELECT * FROM fact_edges ORDER BY trade_date,fact,unit_id,scope_id,stock_id""").df()
    edges.to_parquet(stage/"single_economic_edges.parquet",index=False,compression="zstd")
    # An owner can name several targets. Resolve duplicate receiver paths within a fact before adding it.
    _require_empty(db,"""SELECT trade_date,fact,dim FROM scoring GROUP BY ALL HAVING count(DISTINCT unit_id)>1""",
                   "A fact dimension has multiple scoring owners")
    cells = db.sql("""WITH one_fact AS (
        SELECT e.trade_date,e.stock_id,e.channel,e.fact,s.dim,min(s.score)*max(e.weight) value
        FROM fact_edges e JOIN scoring s USING(trade_date,fact,scope_id,unit_id)
        GROUP BY e.trade_date,e.stock_id,e.channel,e.fact,s.dim)
        SELECT trade_date,stock_id,channel,dim,sum(value) AS value FROM one_fact GROUP BY ALL""").df()
    cells["factor"] = "NEWS_"+cells.channel+"_"+cells.dim
    frame = cells.pivot(index=KEY,columns="factor",values="value")
    return frame.reindex(columns=[f"NEWS_{scope}_{d}" for scope in ("SELF","SW_INDUSTRY","MARKET") for d in DIMS]), edges


def _policy(stage, stocks):
    policy = pd.read_parquet(stage/"market_policy_daily.parquet").set_index("trade_date")
    if not policy.index.is_unique or set(policy.index)!=set(stocks.index.get_level_values("trade_date")):
        raise ValueError("Incomplete or duplicated policy window")
    scores = stocks[["market_equity_known_by_noon"]].join(policy[POLICY],on="trade_date",validate="m:1")
    return scores[POLICY].where(scores.market_equity_known_by_noon,axis="index")


def _definition(name, prior_dict):
    if name==POLICY[0]:
        return "已评审全市场政策的本窗新增有符号分值，按独立政策事件计；评审覆盖缺失留空。", CLOCK
    if name==POLICY[1]:
        return "已评审全市场政策在截点仍有效的有符号强度。延续与新消息分开保存。", "截至本交易日12时前"
    family = name.split("_",1)[0]
    channel = next(ch for ch in LABELS if name.startswith(f"{family}_{ch}_"))
    metric = name.removeprefix(f"{family}_{channel}_")
    if metric=="DOCUMENT_COUNT":
        return (LABELS[channel]+"在本股本窗贡献的不同原文数，按原文ID去重，空值表示缺少实测。", 
                CLOCK if family=="NEWS" else "随各原生观点指标窗口")
    if family=="NEWS":
        weights = "，一级0.4、二级0.6、三级1.0" if channel=="SW_INDUSTRY" else ""
        return LABELS[channel]+"原生经济维度 "+metric+"，同一事实和维度对单股最多计一次"+weights+"。", CLOCK
    if name in prior_dict.index:
        old = prior_dict.loc[name]
        return old.meaning,old.window
    return LABELS[channel]+"观点指标 "+metric+"，按原句、作者、原文去重后按作者等权。", (
        "最近五个交易日" if metric.startswith(("KOL_","PROFESSIONAL_")) else "当日可得窗口")


def _coverage(panel):
    result = {}
    for family in ("NEWS","EMO"):
        channels = {channel:panel[f"{family}_{channel}_DOCUMENT_COUNT"].notna() for channel in LABELS}
        channels["FOCUSED"] = pd.concat([channels[ch] for ch in CHANNELS if ch!="MARKET"],axis=1).any(axis=1)
        for ch,hits in channels.items():
            result[f"{family}_{ch}"] = dict(stocks=int(hits.groupby("stock_id").any().sum()),stock_days=int(hits.sum()),
                                            days=int(hits.groupby("trade_date").any().sum()))
    return result


def build(stage, prior):
    """Assemble the v8 panel and verify every signed economic recipient against its direct scope."""
    stage,prior=Path(stage),Path(prior)
    stocks = pd.read_parquet(stage/"stock_days.parquet").rename(columns={"day":"trade_date"}).set_index(KEY)
    if not stocks.index.is_unique:
        raise ValueError("Duplicate stock-day keys")
    prior_dict=pd.read_csv(prior/"factor_dictionary.csv").set_index("factor")
    with setup(stage) as db:
        _resolve(db,stage)
        economic,edges = _economic(db,stage)
        blocks = [economic,_emotion(db,prior_dict),_counts(db,"NEWS"),_counts(db,"EMO"),_policy(stage,stocks)]
        for data in blocks:
            if not data.index.is_unique or not data.index.difference(stocks.index).empty:
                raise ValueError("Invalid recipient key in factor block")
        panel = stocks[["symbol"]].join(blocks)
    factors = panel.columns.drop("symbol").tolist()
    for name in factors:
        panel[name]=panel[name].astype("Int32" if name.endswith("_DOCUMENT_COUNT") else "Float32")
    self_cols=[c for c in economic if c.startswith("NEWS_SELF_")]
    old = pd.read_parquet(prior/"stock_info_daily.parquet",columns=KEY+self_cols).set_index(KEY)
    pd.testing.assert_frame_equal(panel[self_cols].sort_index(),old.astype("Float32").sort_index(),check_exact=True)
    cols = []
    for name in factors:
        meaning,window = _definition(name,prior_dict)
        measured = panel[name].notna()
        cols.append(dict(factor=name,meaning=meaning,window=window,non_null_stock_days=int(measured.sum()),
                         dates_measured=int(measured.groupby("trade_date").any().sum())))
    pd.DataFrame(cols).to_csv(stage/"factor_dictionary.csv",index=False,encoding="utf-8-sig")
    data=panel.reset_index()
    schema=pa.Schema.from_pandas(data,preserve_index=False).with_metadata({
        b"factor_schema":b"info_factors_single_scope_v8",b"news_clock":b"published_at",
        b"decision_cutoff":b"12:00 Asia/Shanghai exclusive",b"membership_policy":b"last_known",
        b"projection":b"native_scope_only"})
    with pq.ParquetWriter(stage/"stock_info_daily.parquet",schema,compression="zstd") as writer:
        for _,day in data.groupby("trade_date"):
            writer.write_table(pa.Table.from_pandas(day,schema=schema,preserve_index=False))
    totals = {ch:dict(facts=group.fact.nunique(),stock_days=len(group[KEY].drop_duplicates()),
                      fact_stock_days=len(group[KEY+["fact"]].drop_duplicates()))
              for ch,group in edges.groupby("channel")}
    checks = dict(unique_stock_day_keys=True,all_edges_in_universe=True,shared_edges_from_dated_members=True,
                  native_economic_recipients_checked=True,one_owner_per_fact_dimension=True,
                  self_economic_cells_identical_to_v7=True,document_intersections_deduplicated=True,
                  coverage_excludes_standalone_policy_scores=True)
    summary=dict(stock_rows=len(panel),distinct_stocks=stocks.index.get_level_values("stock_id").nunique(),
                 sessions=sorted(stocks.index.get_level_values("trade_date").unique()),columns=factors,
                 market_factors=[],coverage=_coverage(panel),native_economic_coverage=totals,checks=checks)
    (stage/"单层面板核验.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf8")
    return summary
