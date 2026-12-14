"""Publish the 23-session information replay from archived texts and noon rosters."""
from __future__ import annotations

import argparse
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import duckdb
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from tools.info_factor_demo.build import EMOTIONS, EMO_COLUMNS
from tools.info_factor_demo.monthly_economics import calculate, dated_stocks
from tools.info_factor_demo.news import NEWS_COLUMNS
from tools.info_factor_demo.scope_policy import OUTPUT
from workspace_paths import PROJECT_ROOT


BASE = PROJECT_ROOT / OUTPUT
FINAL = BASE.parent / "demo_20261026_20261125_noon_v4"
VERSION = "info_factors_noon_v4"
PUBLICATION_VERSION = "info_factors_news_publication_v6"
REVIEW_VERSION = "info_factors_reviewed_scopes_v7"
KEY = ["trade_date", "stock_id"]
CHANNELS = {"SELF": "个股直接", "BOARD": "同花顺板块", "INDEX": "现货指数",
            "INDUSTRY": "申万行业", "REGION": "独立地域", "MARKET": "全市场"}
FAMILIES = {"NEWS": "新闻", "EMO": "情绪"}


def digest(path):
    with path.open("rb") as f:
        return sha256_stream(f)


def sha256_stream(f):
    h = sha256()
    for block in iter(lambda: f.read(4 << 20), b""):
        h.update(block)
    return h.hexdigest()


def setup(stage):
    con = duckdb.connect()
    con.execute("SET threads=4")
    con.execute("SET memory_limit='2GB'")
    for name in ("noon_roster_daily", "noon_roster_catalog", "noon_roster_members",
                 "monthly_news_observations", "monthly_news_links", "monthly_emotion_observations",
                 "monthly_emotion_links", "monthly_emotion_evidence"):
        con.read_parquet(str(stage / (name + ".parquet"))).create_view(name)
    typ = """CASE WHEN c.scope_type='index' OR l.scope_type='index' THEN 'INDEX'
        WHEN c.scope_type IN ('board','style','ths_industry','region') OR l.scope_type='board' THEN 'BOARD'
        WHEN l.scope_type IN ('self','stock') THEN 'SELF' WHEN l.scope_type='market' THEN 'MARKET'
        WHEN l.scope_type='industry' OR starts_with(l.scope_type,'industry_l') THEN 'INDUSTRY'
        WHEN l.scope_type='region' THEN 'REGION' ELSE error('Unknown mapped channel ' || l.scope_type) END"""
    for family, table in (("NEWS", "news"), ("EMO", "emotion")):
        con.execute(f"""CREATE VIEW {family}_resolved AS SELECT l.*, {typ} AS channel
            FROM monthly_{table}_links l LEFT JOIN noon_roster_catalog c ON l.scope_id=c.scope_id""")
    return con


def doc_counts(db, family):
    if family == "NEWS":
        sources = """SELECT DISTINCT trade_date,observation_id,unnest(document_ids) AS doc
                     FROM monthly_news_observations"""
    else:
        sources = """SELECT DISTINCT m.trade_date,m.observation_id,e.document_id AS doc FROM
            (SELECT trade_date,observation_id,unnest(evidence_ids) AS eid FROM monthly_emotion_observations) m
            JOIN monthly_emotion_evidence e ON m.eid=e.evidence_id"""
    db.execute(f"""CREATE TEMP TABLE {family}_docs AS
        SELECT DISTINCT l.trade_date,l.stock_id,l.channel,s.doc FROM {family}_resolved l
        JOIN ({sources}) s USING(trade_date,observation_id) WHERE s.doc IS NOT NULL""")
    counts = db.sql(f"""SELECT trade_date,stock_id,coalesce(channel,'ALL') AS channel,
        count(DISTINCT doc) AS n FROM {family}_docs
        GROUP BY GROUPING SETS ((trade_date,stock_id,channel),(trade_date,stock_id))""").df()
    wide = counts.pivot(index=KEY, columns="channel", values="n")
    cols = [*CHANNELS, "ALL"]
    return wide.reindex(columns=cols).set_axis([f"{family}_{s}_DOCUMENT_COUNT" for s in cols], axis=1)


def emotion_factors(db):
    # Individual and market aggregates have one target per recipient and channel.
    cells = db.sql("""SELECT l.trade_date,l.stock_id,l.channel,o.metric,o.value
        FROM EMO_resolved l JOIN monthly_emotion_observations o USING(trade_date,observation_id)
        WHERE l.channel IN ('SELF','MARKET')""").df()
    # For overlapping baskets, pool distinct original statements and give each author equal weight.
    # The native target-specific scores and their separate roster versions stay in the long tables.
    shared = db.sql("""WITH cited AS (
        SELECT trade_date,observation_id,metric,unnest(evidence_ids) eid FROM monthly_emotion_observations
        WHERE ends_with(metric,'_STANCE') OR metric='KOL_OUTLOOK' OR ends_with(metric,'_FEAR_SHARE')
    ), original AS (
        SELECT DISTINCT l.trade_date,l.stock_id,l.channel,o.metric,e.platform,e.author_id,
               e.document_id,e.excerpt,e.score FROM EMO_resolved l JOIN cited o USING(trade_date,observation_id)
        JOIN monthly_emotion_evidence e ON o.eid=e.evidence_id WHERE l.channel IN ('BOARD','INDEX')
    ), authors AS (
        SELECT trade_date,stock_id,channel,metric,platform,author_id,avg(score) AS value FROM original
        GROUP BY ALL
    ), aggregated AS (
        SELECT trade_date,stock_id,channel,metric,avg(value) AS level,var_pop(value) AS dispersion,
               count(*) AS n_authors FROM authors GROUP BY ALL
    ) SELECT trade_date,stock_id,channel,metric,level AS value FROM aggregated
      UNION ALL
      SELECT trade_date,stock_id,channel,replace(metric,'_STANCE','_DISAGREEMENT'),dispersion
      FROM aggregated WHERE ends_with(metric,'_STANCE') AND n_authors>=2""").df()
    cells = pd.concat([cells, shared], ignore_index=True)
    cells["factor"] = "EMO_" + cells.channel + "_" + cells.metric
    wide = cells.pivot(index=KEY, columns="factor", values="value")
    fixed = [*EMO_COLUMNS, "EMO_BOARD_RETAIL_STANCE", "EMO_INDEX_RETAIL_STANCE"]
    return wide.reindex(columns=fixed + sorted(set(wide) - set(fixed)))


def describe(name):
    family, channel, metric = name.split("_", 2)
    if metric == "DOCUMENT_COUNT":
        target = CHANNELS.get(channel, "全部已映射作用域")
        return f"{target}在本股当日贡献的不同原文数。跨同类作用域和指标按原文去重。", (
            "随观点指标窗口" if family == "EMO" else "当日首次可用")
    if family == "NEWS":
        prefix = "公司直接经济事实" if channel == "SELF" else "按当日已知申万路径计算的经济上下文"
        return f"{prefix} · {metric}。事实分值乘置信度及新颖度。", "当日首次可用"
    meaning = EMOTIONS.get(metric, metric.replace("COMMUNITY_", "雪球普通社区作者 · "))
    return meaning + ("。同类板块或指数作用域按贡献原句去重后按作者等权。"
                      if channel in ("BOARD", "INDEX") else "。"), (
        "最近五个交易日" if metric.startswith(("KOL_", "PROFESSIONAL_")) else "当日窗口")


def coverage(stage, stocks, panel):
    counts = [f"{fam}_{ch}_DOCUMENT_COUNT" for fam in FAMILIES for ch in [*CHANNELS, "ALL"]]
    hits = panel[counts].notna()
    hits.columns = [name.removesuffix("_DOCUMENT_COUNT") for name in hits]
    for family in FAMILIES:
        hits[family + "_BOARD_INDEX"] = hits[[family + "_BOARD", family + "_INDEX"]].any(axis=1)
        hits[family + "_FOCUSED"] = hits[[family + "_" + ch for ch in CHANNELS if ch != "MARKET"]].any(axis=1)
    hits["BOTH_FOCUSED"] = hits.NEWS_FOCUSED & hits.EMO_FOCUSED
    hits["BOTH"] = hits.NEWS_ALL & hits.EMO_ALL
    per_stock = hits.groupby("stock_id").sum().astype(int)
    daily = hits.groupby("trade_date").sum().astype(int)
    meta = stocks.sort_values("day").drop_duplicates("stock_id", keep="last").set_index("stock_id")
    per_stock = meta[["symbol", "stock_name"]].join(per_stock)
    daily.insert(0, "午前主档可识别在市股票", stocks.groupby("day").stock_known_by_noon.sum())
    daily.insert(0, "午前有证券级身份依据的在市股票", stocks.groupby("day").market_equity_known_by_noon.sum())
    daily.insert(0, "在市样本行", stocks.groupby("day").size())
    daily["有经济新闻上下文数值"] = panel.filter(regex="^NEWS_CONTEXT_").notna().any(axis=1).groupby("trade_date").sum()
    titles = {f"{f}_{k}": FAMILIES[f]+v for f in FAMILIES for k,v in {
        **CHANNELS, "BOARD_INDEX":"板块或指数", "ALL":"任一来源", "FOCUSED":"除全市场外任一来源"}.items()}
    titles.update(BOTH="新闻情绪均有", BOTH_FOCUSED="新闻情绪均有非全市场来源")
    per_stock.rename(columns={"symbol":"代码","stock_name":"样本末次简称",**titles}).sort_values("代码").to_csv(
        stage / "个股映射覆盖天数.csv",encoding="utf-8-sig",index_label="stock_id")
    daily.rename(columns=titles).to_csv(stage / "每日映射股票数.csv",encoding="utf-8-sig",index_label="交易日")
    return {k:{"stocks":int(hits[k].groupby("stock_id").any().sum()), "stock_days":int(hits[k].sum()),
               "days":int(hits[k].groupby("trade_date").any().sum())} for k in hits}


def assemble(stage, base=BASE, *, version=VERSION):
    stocks = dated_stocks(base)
    identity = pd.read_parquet(stage / "noon_stock_identity.parquet",
        columns=["trade_date","stock_id","symbol","stock_available_at","stock_identity_basis"]).rename(
            columns={"trade_date":"day","stock_available_at":"market_equity_available_at"})
    stocks = stocks.merge(identity, how="left", on=["day","stock_id","symbol"], validate="1:1")
    stocks["market_equity_known_by_noon"] = stocks.market_equity_available_at.notna()
    if (stocks.stock_known_by_noon & ~stocks.market_equity_known_by_noon).any():
        raise ValueError("Dated security identity table omitted an available ordinary-stock master row")
    days = sorted(stocks.day.unique())
    stocks.to_parquet(stage / "stock_days.parquet", index=False, compression="zstd")
    publication = version in (PUBLICATION_VERSION, REVIEW_VERSION)
    economics = (calculate(base, stage, stocks, publication_clock=True) if publication
                 else calculate(base, stage, stocks)).set_index(KEY)
    with setup(stage) as db:
        blocks = [economics, emotion_factors(db), *(doc_counts(db, f) for f in FAMILIES)]
        stock_index = stocks.rename(columns={"day":"trade_date"}).set_index(KEY)
        for table in blocks:
            if not table.index.is_unique or not table.index.difference(stock_index.index).empty:
                raise ValueError("Mapped observations outside the traded security panel")
        panel = stock_index[["symbol"]].join(blocks)
    factors = panel.columns.drop("symbol").tolist()
    for column in factors:
        panel[column] = panel[column].astype("Int32" if column.endswith("_DOCUMENT_COUNT") else "Float32")
    data = panel.reset_index()
    metadata = {b"factor_schema":version.encode(), b"decision_cutoff":b"12:00 Asia/Shanghai exclusive"}
    if publication:
        metadata.update({b"news_clock":b"published_at",b"membership_policy":b"last_known"})
    schema = pa.Schema.from_pandas(data, preserve_index=False).with_metadata(metadata)
    with pq.ParquetWriter(stage / "stock_info_daily.parquet", schema, compression="zstd") as w:
        for _, group in data.groupby("trade_date"):
            w.write_table(pa.Table.from_pandas(group, schema=schema, preserve_index=False))
    dictionary = []
    for name in factors:
        meaning, window = describe(name)
        if publication and name.startswith("NEWS_"):
            window = "上一交易日12时起至本交易日12时前发布"
        if version==REVIEW_VERSION and name=="NEWS_SELF_DOCUMENT_COUNT":
            meaning = "明确归到该股票的不同原文数，包括点名盘面、发行人自身事实和明确的关联企业融资。可查逐条观测的 relation 区分关系。"
        measured = panel[name].notna()
        dictionary.append(dict(factor=name, meaning=meaning, window=window, non_null_stock_days=int(measured.sum()),
                               dates_measured=int(measured.groupby("trade_date").any().sum())))
    pd.DataFrame(dictionary).to_csv(stage / "factor_dictionary.csv", index=False, encoding="utf-8-sig")
    stats = coverage(stage, stocks, panel)
    return dict(version=version, stock_rows=len(stocks), distinct_stocks=stocks.stock_id.nunique(),
                sessions=days, start=days[0], end=days[-1], prior_release=base.name,
                cutoff="12:00 Asia/Shanghai exclusive", market_factors=[], columns=factors,
                measured_columns=[r["factor"] for r in dictionary if r["non_null_stock_days"]],
                text_mapping=stats)


def publish(stage, output, base=BASE, *, carry_from=None, publication_from=None, review_from=None):
    if output.exists():
        raise FileExistsError(output)
    version = PUBLICATION_VERSION if publication_from else "info_factors_noon_carry_v5" if carry_from else VERSION
    if review_from is not None:
        if publication_from is None:
            raise ValueError("Scope review requires a publication-clock baseline")
        version = REVIEW_VERSION
    manifest = assemble(stage, base, version=version)
    from tools.info_factor_demo.monthly_verify import verify
    checks = verify(stage)
    if carry_from is not None:
        from tools.info_factor_demo.monthly_carry import compare
        compare(stage, carry_from, manifest)
    if publication_from is not None:
        from tools.info_factor_demo.monthly_publication import compare
        compare(stage, publication_from, manifest)
    if review_from is not None:
        from tools.info_factor_demo.monthly_reviewed import compare_review
        compare_review(stage, review_from, manifest)
    (stage / "validation.json").write_text(json.dumps(checks,ensure_ascii=False,indent=2), encoding="utf8")
    from tools.info_factor_demo.monthly_report import report
    from tools.info_factor_demo.monthly_rosters import ARCHIVE, BOARD, INDEX
    report(stage, manifest)
    backup = PROJECT_ROOT / "data/reference_sources/ths_client/20261028_stocklink_backup.zip"
    manifest.update(built_at=datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(),
                    text_replay=("Development news replay using publisher timestamps; emotion by historical availability"
                                 if publication_from else "Retrospective extraction on sources available before each cutoff"),
                    prior_manifest_sha256=digest(base / "manifest.json"),
                    roster_inputs={p.relative_to(PROJECT_ROOT).as_posix():digest(p) for p in (INDEX,BOARD,ARCHIVE,backup)},
                    files={p.name:dict(bytes=p.stat().st_size,sha256=digest(p)) for p in sorted(stage.iterdir())
                           if p.is_file() and p.name!="manifest.json"},
                    code_sha256={p.name:digest(p) for p in sorted(Path(__file__).parent.glob("*.py"))
                                 if p.name.startswith("monthly") or (carry_from and "carry" in p.stem)
                                 or publication_from})
    (stage / "manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2), encoding="utf8")
    stage.rename(output)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=FINAL)
    parser.add_argument("--assemble-existing-inputs", action="store_true")
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    args.stage.mkdir(parents=True,exist_ok=True)
    if not args.assemble_existing_inputs:
        from tools.info_factor_demo import monthly_rosters, monthly_news, monthly_emotion
        monthly_rosters.build(args.stage)
        monthly_news.build(args.stage, BASE)
        monthly_emotion.build(args.stage, BASE)
    m = publish(args.stage, args.output)
    print(f"{args.output} | {m['stock_rows']} stock-days | {len(m['columns'])} factors")
