"""Export original-document coverage, per-basket recipients and replay limitations."""
import json

import pandas as pd

from tools.info_factor_demo.monthly_replay import FAMILIES, setup


REASONS = {
    "no_verified_historical_roster":"缺少可核完整的历史名单",
    "before_first_complete_receipt":"当日午前尚未收到首份可用完整名单",
    "outside_A_scope":"排除在本期 A 股研究范围外",
    "index_marked_missing":"指数已标记缺失，禁止下发",
    "known_effective_addition_missing_from_baseline":"已知新增成分已生效，旧名单未包含",
    "dated_roster_unconfirmed_for_session":"已有较早官方名单，缺少当日延续依据",
    "identified_scope_without_projection":"已识别作用域，未获得可用个股映射",
    "no_admitted_subject_predicate":"正文未命中本期可核验的主语与事实表述",
    "foreign_market_or_mixed_context_unrouted":"海外或混合市场表述未能拆出境内事实",
    "scope_language_without_unique_admitted_predicate":"出现行业或板块等词语，适用对象或事件仍不明确",
    "product_or_derivative_without_separately_admitted_fact":"产品或衍生品报道，未提取到独立的境内现货事实",
    "repeated_already_observed_claim":"重复报道已入库的同一陈述",
    "restricted_subgroup":"政策、统计或业务范围仅适用于部分成员",
    "research_lookup_only":"只建立研究检索关系，缺少实际成员投射依据",
    "review_decision_after_news_cutoff":"作用域人工裁决晚于原文所在午前窗口",
    "ambiguous_scope_name":"名称对应多个作用域",
    "board_name_unverified_at_noon":"原文使用的板块名称与当时已核实的名称不一致",
    "issuer_identity_unavailable_at_noon":"缺少午前可核的公司与证券代码对应证据",
    "outside_stock_day_universe":"证券不在该交易日的普通 A 股样本中",
    "ambiguous_security":"证券简称对应多个候选",
    "no_asof_stock_universe":"午前缺少可核验的市场股票池",
    "stock_name_unverified_at_noon":"个股简称在午前缺少唯一证券身份佐证",
    "unknown_scope":"明确表达了观点，但无法识别所指作用域",
    "theme_without_explicit_security_or_scope":"主题名称不足以区分产业、同名指数和个股",
    "ambiguous_target":"原文可能指向多个对象",
    "excluded_scope":"该作用域被排除",
    "empty_verified_A_projection":"名单内没有可核验的在市 A 股接收方",
    "no_eligible_a_share_members":"名单内没有可核验的在市 A 股接收方",
    "native_commodity":"商品本位情绪，按规则仅记录于商品层",
    "review_R04_examples_outside_roster":"宽主题报道的点名个股中，有股票不在较窄的当期名单内",
    "review_R04_examples_incomplete":"点名成分或原句暂不足以核实较窄名单能够承接宽主题",
}


def report(stage, manifest):
    days = manifest["sessions"]
    publication = manifest.get("news_clock")=="publisher_timestamp"
    reviewed = "review_baseline" in manifest
    evidence = pd.read_parquet(stage / "monthly_news_documents.parquet")
    emotion = pd.read_parquet(stage / "monthly_emotion_daily_coverage.parquet").set_index("trade_date")
    roster = pd.read_parquet(stage / "noon_roster_daily.parquet")
    catalog = pd.read_parquet(stage / "noon_roster_catalog.parquet")
    roster = roster.merge(catalog[["scope_id","scope_name","category","globally_excluded"]],on="scope_id",validate="m:1")
    roster["分组"] = roster.scope_type.eq("index").map({True:"指数",False:"板块"})
    roster["计数"] = 1
    rc = roster[roster.eligible].pivot_table(columns="分组",values="计数",index="trade_date",aggfunc="sum")
    daily = pd.DataFrame(index=pd.Index(days, name="trade_date"))
    daily["午前可用板块"] = rc["板块"]
    daily["午前可用指数行情标识"] = rc["指数"]
    daily["本窗发布新闻原文" if publication else "本窗新收新闻原文"] = evidence.groupby("trade_date").document_id.nunique()
    daily["本窗收到情绪接口页"] = emotion.raw_response_pages
    daily["本窗收到情绪接口原始行含重复"] = emotion.raw_response_rows
    daily["本窗新提取情绪原文"] = emotion.new_documents
    daily.fillna(0).astype(int).to_csv(stage/"每日来源与名单覆盖.csv",encoding="utf-8-sig",index_label="交易日")
    gaps = []
    def add(df, keys, source, unit):
        for v, n in df.groupby(keys,dropna=False).size().items():
            scope, reason = v if isinstance(v,tuple) else ("",v)
            gaps.append(dict(来源=source,作用域=scope,状态=reason,原因说明=REASONS.get(reason,reason),数量=int(n),计数单位=unit))
    add(roster[~roster.eligible], ["分组","status"],"成分名单","作用域×交易日")
    add(evidence[~evidence.status.eq("has_mapped_observation")],["status"],"新闻原文","原文版本")
    news = pd.read_parquet(stage/"monthly_news_observations.parquet")
    emo = pd.read_parquet(stage/"monthly_emotion_observations.parquet")
    for source, frame, unit in (("新闻",news,"有出处的作用域观测"),("情绪",emo,"作用域日指标")):
        add(frame[~frame.status.isin(["mapped","native_commodity"])],["scope_type","status"],source,unit)
    pd.DataFrame(gaps).to_csv(stage/"缺口汇总.csv",index=False,encoding="utf-8-sig")
    blocked = roster.loc[~roster.eligible, ["trade_date","scope_name","scope_id","category","status"]].copy()
    blocked["原因说明"] = blocked.status.map(REASONS).fillna(blocked.status)
    blocked.rename(columns=dict(trade_date="交易日",scope_name="作用域名称",category="类别",status="状态")).to_csv(
        stage/"每日未采用名单.csv",index=False,encoding="utf-8-sig")
    with setup(stage) as db:
        frames = []
        for family, source in FAMILIES.items():
            q = f"""SELECT trade_date,channel,scope_id,symbol,stock_id,version_id,count(DISTINCT observation_id) AS n
                   FROM {family}_resolved WHERE channel IN ('BOARD','INDEX') GROUP BY ALL"""
            t = db.sql(q).df()
            t.insert(1,"source",source)
            frames.append(t)
    keys = ["trade_date","scope_id","version_id"]
    rc_meta = roster.loc[roster.eligible, keys+["scope_name_at_source","basis","source_effective_day","available_at"]]
    recipients = pd.concat(frames,ignore_index=True).merge(rc_meta,on=keys,validate="m:1")
    names = pd.read_parquet(stage/"stock_days.parquet",columns=["day","stock_id","stock_name"])
    recipients = recipients.merge(names.rename(columns={"day":"trade_date"}),on=["trade_date","stock_id"],validate="m:1")
    recipients = recipients.rename(columns={"scope_name_at_source":"scope_name"}).sort_values(
        ["trade_date","source","channel","scope_id","symbol"])
    recipients.rename(columns=dict(trade_date="交易日",source="信息类型",channel="板块或指数",scope_name="作用域名称",
        symbol="代码",stock_name="股票简称",basis="名单选择依据",source_effective_day="名单基准日",
        available_at="名单可用时刻",n="有出处的观测数")).to_csv(stage/"板块指数对应个股.csv",index=False,encoding="utf-8-sig")
    # The unexpanded original record is useful alongside a 100- or 1,000-stock basket.
    sample = []
    e = pd.read_parquet(stage/"monthly_emotion_evidence.parquet").set_index("evidence_id")
    nlookup = catalog.set_index("scope_id").scope_name.to_dict()
    past_names = roster[roster.eligible].set_index(["trade_date","scope_id"]).scope_name_at_source.to_dict()
    for source, frame in (("新闻",news),("情绪",emo)):
        for r in frame[frame.status.eq("mapped") & frame.scope_id.isin(nlookup)].itertuples():
            if source=="新闻":
                quote,docs,clock,stocks = r.claim,r.document_ids,r.raw_available_at,r.mapped_stock_count
            else:
                ev = e.loc[list(r.evidence_ids)]
                quote,docs,clock,stocks = " ｜ ".join(ev.excerpt.drop_duplicates()),ev.document_id.unique(),r.raw_available_at,r.recipient_count
            sample.append(dict(交易日=r.trade_date,信息类型=source,当时作用域名称=past_names[r.trade_date,r.scope_id],
                               目录名称=nlookup[r.scope_id],scope_id=r.scope_id,
                               原始表述=quote,原文ID=" | ".join(docs),收件时刻=clock,映射股票数=stocks,observation_id=r.observation_id))
            if publication and source=="新闻":
                sample[-1]["原文最早发布时间"] = r.published_at
    pd.DataFrame(sample).to_csv(stage/"板块指数已映射观测.csv",index=False,encoding="utf-8-sig")
    mapped_news = news[news.status.eq("mapped")]
    mapped_emo = emo[emo.status.eq("mapped")]
    mapped_evidence = {eid for events in mapped_emo.evidence_ids for eid in events}
    manifest["source_coverage"] = dict(news_documents=evidence.document_id.nunique(),news_versions=len(evidence),
        retained_news_days=int(evidence.trade_date.nunique()),no_new_news_days=sorted(set(days)-set(evidence.trade_date)),
        news_observations=len(news),mapped_news_observations=len(mapped_news),
        mapped_news_documents=len({doc for docs in mapped_news.document_ids for doc in docs}),
        emotion_observations=len(emo),mapped_emotion_observations=len(mapped_emo),
        mapped_emotion_documents=e.loc[sorted(mapped_evidence)].document_id.nunique(),
        emotion_evidence=len(e),emotion_documents=e.document_id.nunique())
    manifest["roster_coverage"] = dict(catalog=len(catalog), board_catalog=int(catalog.scope_type.ne("index").sum()),
        index_catalog=int(catalog.scope_type.eq("index").sum()), index_missing=int(catalog.missing_index.sum()),
        excluded_indices=int(catalog.globally_excluded.sum()), daily={
            day:{"board":int(daily.at[day,"午前可用板块"]) if pd.notna(daily.at[day,"午前可用板块"]) else 0,
                 "index":int(daily.at[day,"午前可用指数行情标识"]) if pd.notna(daily.at[day,"午前可用指数行情标识"]) else 0}
            for day in days})
    coverage = manifest["text_mapping"]
    carry = "comparison_release" in manifest
    index_policy = (
        "对未见客户端更新、且午前没有已收生效调样依据的指数，沿用上一次已核实的完整名单。逐日选择表保留实际取得时刻、版本和沿用标记。后补名单仅用于独立核对，沿用期可能与真实生效成分有差异。"
        if carry or publication else "较早官方文件缺少当日延续依据时保留上次版本和待核理由。")
    module = "monthly_carry" if carry else "monthly_replay"
    release = "demo_20261026_20261125_noon_carry_v5" if carry else "demo_20261026_20261125_noon_v4"
    clock_description = "原文归入发布和实际收件均严格早于 12 时的首个交易日。后补正文或内容修订使用相应版本的采集时刻。"
    if publication:
        module,release = "monthly_publication","demo_20261026_20261125_news_publication_v6"
        clock_description = ("开发版新闻按来源标注的发布时间归入下一个交易日午间截面。每个窗口从上一交易日 12:00 起，"
                             "到本交易日 12:00 前结束，含中间的周末或假日。实际收件时刻随原文留存。情绪继续按历史收件时钟计算。")
    title = "新闻按发布时间归日的开发版" if publication else "午前成分重跑"
    if reviewed:
        module,release = "monthly_reviewed","demo_20261026_20261125_reviewed_scopes_v7"
        title = "人工裁决后的新闻与情绪映射"
    text = f"""# A 股信息因子月库 · {title}

2026-10-26 至 2026-11-25 的 {len(days)} 个交易日，共 {manifest['distinct_stocks']:,} 只股票、{manifest['stock_rows']:,} 个股日。所有时间均以北京时间解释。{clock_description}五日观点按相应滚动窗口保留。文本分类是本次回放生成的研究标注。

| 本月有对应证据的不同股票 | 新闻 | 情绪 |
|---|---:|---:|
| 个股直接 | {coverage['NEWS_SELF']['stocks']:,} | {coverage['EMO_SELF']['stocks']:,} |
| 同花顺板块，含地域 | {coverage['NEWS_BOARD']['stocks']:,} | {coverage['EMO_BOARD']['stocks']:,} |
| 现货指数 | {coverage['NEWS_INDEX']['stocks']:,} | {coverage['EMO_INDEX']['stocks']:,} |
| 板块与指数去重并集 | {coverage['NEWS_BOARD_INDEX']['stocks']:,} | {coverage['EMO_BOARD_INDEX']['stocks']:,} |
| 纳入个股、板块、指数、申万等具体对象 | {coverage['NEWS_FOCUSED']['stocks']:,} | {coverage['EMO_FOCUSED']['stocks']:,} |
| 再计入市场级文本 | {coverage['NEWS_ALL']['stocks']:,} | {coverage['EMO_ALL']['stocks']:,} |

## 查一只股票

“个股映射覆盖天数.csv”按代码给出各渠道实际覆盖天数，包含零覆盖股票。“每日映射股票数.csv”按股去重，可看到市场广播和板块、指数各自贡献。两个渠道有交集，合计数取并集。“板块指数对应个股.csv”逐日列出每个被观测板块或指数的实际接收股票、成分版本及取得时刻。“板块指数已映射观测.csv”可查原句、文档及影响范围。

在项目根目录运行以下命令可查完整股日因子、逐条新闻、情绪、引用原文与名单版本。

```powershell
.\\.venv-reference\\Scripts\\python.exe -X utf8 -m tools.info_factor_demo.query --directory data/info_factors/{release} --date 2026-11-23 --symbol 600887.SH
```

## 因子和覆盖的读法

主表 stock_info_daily.parquet 按股日存储 {len(manifest['columns'])} 个信息因子，market factor 留空。factor_dictionary.csv 给出每列的定义、窗口、有效股日数。新闻与情绪原文数按相同渠道、股日和原文 ID 去重，ALL 再跨渠道去重。未取得可计入证据的单元格留空。覆盖报表用 0 表示该样本没有成功映射。按市场广播的一篇文章有许多接收股票，独立原文仍为一篇。

经济维度沿用原月库的事实分组、维度所有者、置信度和新颖度。公司 SELF 要求当时可核验的公司与代码，CONTEXT 依已知申万路径加权，同一事实对单股最多一次。economic_news_lineage.parquet 同时保留原标注时刻、原文、投射限制与本次实际使用的来源路径。该上下文的股日覆盖单列，股票直接／板块／指数等原文覆盖统计只认有明确对象的链接。

同花顺同名板块只用于接收对应主题背景。盘面涨跌是原文报道的板块或指数表现。可查的板块涨幅和行业政策不会据此转换为成员公司的实际涨跌、盈利或个人观点。情绪保留原作者的明确观点、对象、窗口和出处。板块与指数的不同证据按股日、原句和作者去重后计算作者等权立场，完整的原作用域指标保存在 monthly_emotion_observations.parquet。

## 名单与缺口

noon_roster_catalog.parquet 保存同花顺行情标识、板块类别和缺失指数标记。noon_roster_daily.parquet 保存每个交易日的候选名单、取得时刻、版本和采用或排除原因，noon_roster_members.parquet 只含当日可下发的在市 A 股。10 月 28 日 12:16:54 的客户端下载登记与原生成分文件的 CRC32 相符，可从 10 月 29 日午前使用经核实的版本。完整同花顺板块旧版可沿用至已知更新，若已知变更与旧版冲突，暂缓整板。指数优先使用可核验的当日或前收官方文件，或有证据确认身份的有效客户端版本。{index_policy}百发100及所有标缺指数排除。研究窗结束后取得的 11 月 25 日下午成分名单及 11 月 26 日的名单汇总用于事后核对。

stock_days.parquet 的日期和代码用于连接历史样本。全量股票主档在 11 月 6 日晚取得，11 月 9 日起可用于午前的股票池及已知申万路径。此前市场观点可广播至当时已有独立普通 A 股身份凭据的股票子集。noon_stock_identity.parquet 记录每只可用股票的时钟和依据。归档原文或平台证券标签中的代码也可以验证被直接点名的公司。

“每日来源与名单覆盖.csv”列出归入每个窗口的新闻数、实际收到的情绪页数及可用名单。“缺口汇总.csv”区分名单缺档、语义或身份不确定、原生范围限制与源文本未被现有规则接纳。“每日未采用名单.csv”按日期和名称查询被排除的具体作用域及原因。各项按所列单位计数。新闻仅覆盖本地财联社、金十归档及规则识别范围，情绪仅覆盖已收并可判读的股吧、雪球及所选 B 站作者材料。

## 重跑与验证

```powershell
.\\.venv-reference\\Scripts\\python.exe -X utf8 -m tools.info_factor_demo.{module} --stage data/info_factors/.replay_tmp --output data/info_factors/noon_replay_copy
.\\.venv-reference\\Scripts\\python.exe -X utf8 -m tools.info_factor_demo.verify data/info_factors/{release}
```

manifest.json 固定本次产物、输入标识和代码摘要。validation.json 记录全量核验结果。
"""
    if reviewed:
        text += """
## 人工裁决与覆盖变化

[十例裁决与实际映射](十例裁决与实际映射.csv) 保留原文、出处、当时的歧义及本次处理。[逐条映射](十例逐条映射明细.csv) 可查每个目标的接收股数。

[规则全月命中](人工规则全月命中.csv) 按原文、规则、状态汇总。各规则可能命中同一篇报道。[名单来源](R01至R04名单来源.csv) 可追溯到历史客户端的具体文件和节点。[BC 电池成分对照](R02两份BC电池名单逐股对照.csv) 逐股列出主概念和细分节点的异同。

[人工规则覆盖对比](人工规则覆盖对比.csv) 比较相同新闻原文、情绪采集页和成分版本下的两次运行。[逐日对比](人工规则逐日覆盖对比.csv) 给出各渠道覆盖。[新闻发布时间逐日对照](新闻发布时间逐日对照.csv) 保留旧版收件时钟作为单独的时间口径对照。新闻的股票文档计数包括明确指向股票的关联企业融资，经济因子仅采用原有评分规则。
"""
    elif publication:
        text += """
## 发布时间与待判断原文

[新闻发布时间逐日对照](新闻发布时间逐日对照.csv) 列出每个交易日窗口内的原文数、当日上午发布数、实际迟收数和成功映射数。可用 monthly_news_documents.parquet 的 published_at 和 content_available_at 回查单篇原文。

[对象人工复核10例](对象人工复核10例.csv) 收录六条新闻、四条情绪的原句及档案位置。可按编号回复目标、如何区分发言方和被评价对象，以及相同情形下应采用的规则。
"""
    if carry:
        text += """
## 对照上版

新旧个股覆盖对比.csv 分别列出原版、仅更改成分沿用规则及完整重跑。中间一组固定原版新闻与情绪观测，逐条重放在新可用的成分名单上。仅沿用名单新增的原观测.csv 给出相应观测和个股数。新取得的历史证据只用于核对当时采用的名单是否与事后资料一致。

466个指数逐项复核.csv 列出原名单基准日、各日完整文件或有效区间、取证时间和结论。六个指数调样成分明细.csv 可查每只调入调出证券和日期依据。历史业务日、原文公布日和本地获得凭据的日期分别记录。

新闻发布与午前实收.csv 按来源和发布日期核对 11 月 24、25 日的原文及实际收件。新闻未下发与变化逐项.csv 与新闻原文与未下发口径.json 解释一篇多观测、部分成功及整体未能投射之间的数量关系。

上版222项情绪未下发逐项复核.csv 提供来源、原句、原文 ID、旧状态及本次归属。首五个午前各平台发表与收件.csv 把当时已收和日后补采分列。B站名单作者归档覆盖.csv 记录各作者原文的覆盖区间。
"""
    (stage/"README.md").write_text(text,encoding="utf8")
