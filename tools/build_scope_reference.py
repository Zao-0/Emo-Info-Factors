"""Build the portable, offline ETF research release and its phase-one report."""
from collections import Counter, defaultdict
from datetime import date, timedelta
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from finml_market.index_evidence import load_index_evidence


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "data/scope_mapping/reference"
REPORT = ROOT / "reports/etf_mapping_report.md"
SNAPSHOT = "2026-10-30"
CATALOG = "2026-11-16"


def next_day(day):
    return (date.fromisoformat(day) + timedelta(days=1)).isoformat()


def enrich_profiles(profiles, mandates, relations):
    """Only apply benchmark facts to a disclosed matching code in this snapshot."""
    by_code = {r["tracking_index_id"]: r for r in mandates}
    by_product = {r["etf_id"]: r for r in mandates}
    by_id = defaultdict(list)
    for row in relations:
        by_id[row["etf_id"]].append(row)
    aliases = {"399976": {"CS新能车"}, "399986": {"中证银行"}}
    observed = []
    # Candidate names refer to specific SW nodes; themes like AI have no single SW node.
    candidates = {"银行": "480000", "半导体": "270100", "医药": "370000"}
    out_links = list(relations)
    evidence = json.loads((ROOT / "config/etf_index_evidence.json").read_text("utf8"))
    for original in profiles:
        row = dict(original)
        day, eid = row["as_of_date"], row["etf_id"]
        code = row.get("tracking_index_id")
        term = by_code.get(code)
        same_product = by_product.get(eid)
        name = row.get("tracking_index_name")
        # A known alias/explicit mandate guards against a numeric ID collision
        # between index families. A nameless, unverified listing stays pending.
        confirmed = term and (name in {term["tracking_index_name"], *aliases.get(code, ())}
                              or (same_product and code == same_product["tracking_index_id"]))
        if confirmed:
            row["etf_type"] = term["etf_type"]
            row["tracking_index_name"] = name or term["tracking_index_name"]
            row["classification_method"] = "exchange_benchmark_and_index_mandate"
            row["evidence_level"] = "verified"
            row["evidence"] = f"{row.get('evidence', '')} | {term['evidence']}"
            for link in by_id[term["etf_id"]]:
                if same_product and same_product["tracking_index_id"] == code and day < same_product["valid_to"]:
                    continue  # The older signed terms already cover this observation.
                out_links.append(dict(link, etf_id=eid, valid_from=day, valid_to=next_day(day),
                                      evidence=row["evidence"], source=row["source"],
                                      first_seen_at=row["first_seen_at"]))
        elif (row.get("classification_method") == "exchange_index_id_and_name_with_csi_category"
              and row["etf_type"] == "industry" and code in evidence["current_crosswalk"]
              and day == evidence["observed_on"]):
            nodes, quality, reason, source_url = evidence["current_crosswalk"][code]
            for node in nodes:
                out_links.append(dict(etf_id=eid, industry_id="sw:2021:"+node,
                                      tracking_index_id=code, relation_type="tracks_industry_index",
                                      exposure_weight=None, classification_method="reviewed_index_methodology",
                                      first_seen_at=evidence.get("crosswalk_review_dates", {}).get(code, evidence["crosswalk_reviewed_at"]),
                                      evidence_level=quality,
                                      valid_from=day, valid_to=next_day(day), source=row["source"]+"+csindex",
                                      evidence=f"{reason} | {source_url} | {row['evidence']}"))
        elif row.get("etf_type") in {"unclassified", "other_equity", "industry", "thematic"}:
            for token, industry in candidates.items():
                if token in (row["etf_name"] or ""):
                    out_links.append(dict(etf_id=eid, tracking_index_id=code,
                                          industry_id="sw:2021:" + industry, relation_type="candidate",
                                          exposure_weight=None, classification_method="name_for_review",
                                          evidence_level="candidate", valid_from=day, valid_to=next_day(day),
                                          first_seen_at=row["first_seen_at"], source=row["source"],
                                          evidence=f"{row['etf_name']} 含 {token}；待核验指数范围。"))
        observed.append(row)
    return [*mandates, *observed], out_links


def percent(n, total):
    return f"{n:,}/{total:,}（{n/total:.1%}）" if total else "无分母"


def write_report(provider, audit, historical, directory):
    profiles = provider.get_etf_registry(CATALOG)
    types = Counter(r["etf_type"] for r in profiles)
    eligible = Counter(r["eligibility_status"] for r in profiles)
    maps = pq.read_table(directory / "etf_industry_map.parquet").to_pylist()
    active = [r for r in maps if r["valid_from"] <= CATALOG and
              (not r["valid_to"] or CATALOG < r["valid_to"])]
    levels = Counter(r["evidence_level"] for r in active)
    associated = {r["etf_id"] for r in active if r["evidence_level"] in {"derived","verified"}}
    stockmap = pq.read_table(directory / "stock_industry_etf_map.parquet",
                             columns=["stock_id","etf_id","relation_type","is_actual_constituent","as_of_date","evidence_level"]).to_pylist()
    catalog_stocks = provider.get_stock_registry(CATALOG)
    stocks = {r["stock_id"] for r in catalog_stocks}
    industry_ids = {r["etf_id"] for r in profiles if r["etf_type"] == "industry"}
    covered = {r["stock_id"] for r in stockmap if r["as_of_date"] == CATALOG
               and r["etf_id"] in industry_ids and r["relation_type"] == "tracks_industry_index"
               and r["evidence_level"] in {"verified","derived"}}
    constituents = [r for r in stockmap if r["as_of_date"] == SNAPSHOT]
    actual = {(r["stock_id"],r["etf_id"]) for r in constituents if r["is_actual_constituent"] is True}
    ipos = {r["stock_id"] for r in catalog_stocks if "2025-01-01" <= (r.get("listed_at") or "") <= "2026-09-30"}
    pair_states = {state: len({(r["stock_id"],r["etf_id"]) for r in constituents
                               if r["is_actual_constituent"] is state}) for state in [True,False,None]}
    indexes = {r.get("tracking_index_id") for r in profiles if r.get("tracking_index_id")}
    tracked = sum(bool(r.get("tracking_index_id")) for r in profiles)
    sample = provider.get_etf_constituents("512800.SH", SNAPSHOT)
    if not sample or not provider.get_stock_related_etfs(sample[0]["stock_id"], SNAPSHOT):
        raise ValueError("Real ETF→member→related ETF query did not round-trip")
    if provider.get_etf_constituents("512800.SH", "2026-10-29"):
        raise ValueError("Current constituents leaked into the past")
    unknown_causes = Counter()
    for r in profiles:
        if r["etf_type"] == "unclassified":
            reason = ("交易所缺跟踪指数代码" if not r.get("tracking_index_id") else
                      "有代码，交易所缺可核对的指数名称" if not r.get("tracking_index_name") else
                      "有代码和名称，但缺同一发布方的已核实类别")
            unknown_causes[reason] += 1
    report = [
        "# 行业 ETF 映射检查报告", "",
        f"本报告对应不可变参考版本 `{provider.directory.name}`。查询示例携带同一版本号。", "",
        f"截至 {CATALOG}，交易所目录共 **{len(profiles):,}** 只 ETF。代码级可连接的跟踪标的为 {tracked:,} 只 ETF、{len(indexes):,} 个指数代码。此数反映目录披露，不代表每个指数都有可用的成分表。",
        "", "| 截面分类 | ETF 数 |", "|---|---:|",
        *[f"| {k} | {types[k]:,} |" for k in
          ("industry","thematic","broad_market","style_strategy","other_equity","non_equity","unclassified")],
        "", "### 关系与证据", "",
        f"- 目录资格分布为 {dict(eligible)}。按原始资格分别保存[本次目录快照](../data/scope_mapping/reference/eligibility/{CATALOG})；历史声明与当前目录均保留在主表。",
        f"- 当日有已核验或可推导行业关联的 ETF 为 {percent(len(associated),len(profiles))}。当日关系行按证据等级为 {dict(levels)}。直接验证占 {percent(levels['verified'],len(active))}，候选占 {percent(levels['candidate'],len(active))}。中证编制方案直接采用申万行业的记录可以核验；中证行业与申万之间按业务范围建立的对照保留为推导。",
        f"- 在市股票具备有据行业 ETF 关联的比例为 {percent(len(covered & stocks),len(stocks))}。2025 年至 2026Q3 上市且仍在该目录的股票中，覆盖 {percent(len(covered & ipos),len(ipos))}。",
        f"- {SNAPSHOT} 成分名单覆盖 {len({eid for _,eid in actual})} 只历史可查产品，确认 {len(actual)} 对指数成分关系。该日映射表内唯一股票–ETF 对按 true / false / null 分别为 {pair_states[True]} / {pair_states[False]} / {pair_states[None]}。具备肯定成分证据的比例为 {percent(len(actual),sum(pair_states.values()))}。",
        f"- 未归类记录按原因计数为 {dict(unknown_causes)}。没有行业方法学的股票 ETF，单凭交易所股票基金子类无法区分行业、主题、风格和宽基。",
        "", "### 数据日期与复验", "",
        f"CNEquity 原湖没有 ETF 档案与成分分区。本次仅采集 {CATALOG} 单次目录，另取 7 个中证指数的单日完整收盘权重。指数与股票的实际成分只在文件业务日 {SNAPSHOT} 生效。百分比换算为小数，保留发布方舍入误差。成分是跟踪指数的成分，ETF 实物持仓和申赎清单另有口径。",
        "", f"申万 2021 沿用 Stage A 的永久证券 ID。归档的官方分类文件补充了 {len(historical):,} 条与 2022 年相交的重建区间。后补数据保留观察时间；按业务日期研究与按当时已知信息查询应分别使用。",
        "", "8 只产品另有发行人历史条款。按已披露合同追踪基准延续至下一变更或本次审计截止，有观测间隔。其余产品单日目录不能覆盖早期新闻。半导体产品与设备指数 H30184 在中证目录归为主题，其选样业务与申万半导体重叠。缺少完整表或行业归属时，行业权重留空。",
        "", "股票身份以 11 月 6 日永久 ID 发布为基础，复用同一构建规则从 11 月 16 日原始 instruments 补入 688827.SH，追加至永久行序末尾。两个 StockIndex 的原始行号和永久身份对照保存在 stock_index_crosswalk.parquet。新身份的构建可用时间和新名称资料的观察时间保留为 11 月 20 日。指数与交易所目录之间的代码匹配保留名称和资格证据。",
        "", "摩尔线程的上市文件，以及道通科技、雷科防务、金杯汽车、华锡有色、汉邦科技的 2026 年半年报提供有日期的名称声明。名称延续区间明确标为 last_disclosed 重建，截至 2026-11-20；不代表每天均有观测。其余新增公司全称仅适用于证据对应日。原始文件、抓取方式和哈希见 data/reference_sources/issuer_names_20261120/receipts.json。",
        "", f"查询已验证：512800.SH 在 {SNAPSHOT} 返回 {len(sample)} 个指数成分，任选其中一只股票可反查相关 ETF，前一日查询无该份成分。查询示例、历史条款与原始收盘表均可离线复验。",
        "", "逐湖记录数、业务日期、观测日期和来源版本见[本次数据审计](../data/scope_mapping/reference/source_audit.json)。行业与主题对照见[指数及产品证据](../config/etf_index_evidence.json)，权重文件见[来源及 SHA-256](../data/reference_sources/etf_index_sample/receipts.json)。上游声明见[数据目录](https://rootsunc.github.io/CNEquity/datasets/catalog/)和[字段定义](https://rootsunc.github.io/CNEquity/datasets/schema/)。"
    ]
    report.extend(["", "### 实际湖分区", "",
                   f"已安装 CNEquity {audit['cnequity_version']}。不同湖的日期可能重复，表中逐湖列出物理记录。",
                   "", "| 数据湖 | 数据集 | 行数 | 字段及覆盖日期 | 数据性质 |", "|---|---|---:|---|---|"])
    for lake, sets in audit["lakes"].items():
        for dataset, info in sets.items():
            if info["rows"]:
                field = info["date_column"]
                span = info.get(field, {})
                report.append(f"| {lake} | {dataset} | {info['rows']:,} | {field} {span.get('min')} 至 {span.get('max')} | {info['mode']} |")
    empty = [key for key in next(iter(audit["lakes"].values()))
             if all(not sets[key]["rows"] for sets in audit["lakes"].values())]
    report.append("\n所有审计湖均为零行的数据集为 " + "、".join(empty) + "。申万节点、别名和换码证据来自独立的 Stage A 发布。")
    REPORT.write_text("\n".join(report) + "\n", encoding="utf8")


def main():
    from finml_market.etf_reference import MarketReferenceProvider, build_reference
    from finml_market.etf_source import load_reference_inputs
    from finml_market.sw_history import load_2022_history

    profiles, local_members, audit = load_reference_inputs(ROOT)
    mandates, edges, csi_members = load_index_evidence(ROOT)
    registry, edges = enrich_profiles(profiles, mandates, edges)
    historical = load_2022_history(ROOT)
    build_reference(OUTPUT, registry, edges, [*local_members, *csi_members],
                    store=ROOT/"data/reference", extra_history=historical, demo_dates=(SNAPSHOT,CATALOG))
    (OUTPUT/"source_audit.json").write_text(json.dumps(audit, ensure_ascii=False, default=str, indent=2), "utf8")
    provider = MarketReferenceProvider(OUTPUT)
    profiles = provider.get_etf_registry(CATALOG)
    subsets = OUTPUT / "eligibility" / CATALOG
    subsets.mkdir(parents=True, exist_ok=True)
    for status in sorted({r["eligibility_status"] for r in profiles}):
        rows = [r for r in profiles if r["eligibility_status"] == status]
        schema = pq.read_schema(OUTPUT / "etf_registry.parquet")
        pq.write_table(pa.Table.from_pylist(rows, schema=schema), subsets / f"{status}.parquet", compression="zstd")
    write_report(provider, audit, historical, OUTPUT)
    from tools.etf_mapping_demo import query_demo
    for day in (SNAPSHOT, CATALOG):
        (OUTPUT / f"query_demo_{day.replace('-', '')}.json").write_text(
            json.dumps(query_demo(provider, day), ensure_ascii=False, indent=2) + "\n", "utf8")
    print(REPORT)


if __name__ == "__main__":
    main()
