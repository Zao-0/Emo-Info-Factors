"""Run the local real-news scope demo, reopen its Parquets and generate the review."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path

from finml_market.etf_reference import MarketReferenceProvider
from .inputs import load_demo
from .mapping import ScopeMapper
from .processor import NewsProcessor, StructuredNewsStore, TABLE_NAMES, LEVELS


ROOT = Path(__file__).resolve().parents[2]


def ratio(n, d):
    return f"{n}/{d}（{n / d:.1%}）" if d else "无分母"


def verify(tables, raw):
    records = {r["news_id"]: r for r in raw}
    units = {u["unit_id"]: u for u in tables["news_units"]}
    assert len(units) == len(tables["news_units"])
    assert set(records) == {r["news_id"] for r in tables["news_records"]}
    target_pairs = {(r["unit_id"], r["target_id"]) for r in tables["news_unit_targets"]}
    assert len(target_pairs) == len(tables["news_unit_targets"])
    assert target_pairs == {(uid, target) for uid, u in units.items() for target in u["scope_targets"]}
    for u in [*units.values(), *tables["news_unresolved"]]:
        for e in u["evidence_spans"]:
            r = records[e["news_id"]]
            assert e["quote"] == r[e["field"]][e["start"]:e["end"]]
            assert e["content_hash"] == r["content_hash"]
    for edge in tables["news_unit_etf_links"]:
        assert edge["unit_id"] in units and edge["etf_id"] and edge["evidence_level"]
    assert all(u["scope_level"] in LEVELS and u["scope_targets"] for u in units.values())


def write_report(tables, reference, release, fact_count, run_availability, strictly_available):
    records = tables["news_records"]
    resolved, unresolved = tables["news_units"], tables["news_unresolved"]
    facts = resolved + unresolved
    source_counts = Counter(r["source"] for r in records)
    scope_counts = Counter(u["scope_level"] for u in resolved)
    grouped = defaultdict(list)
    links = defaultdict(list)
    for f in facts:
        for news_id in f["evidence_news_ids"]:
            grouped[news_id].append(f)
    for link in tables["news_unit_etf_links"]:
        links[link["unit_id"]].append(link)
    nonlisted = {r["entity_id"] for r in tables["entity_registry"] if r.get("is_listed") is False
                 and r["entity_type"] in {"unlisted_company","company_group","corporate_group","enterprise_group","private_company"}}
    mentioned = {e for u in facts for e in u["mentioned_entity_ids"]}
    doc_stock = {nid for u in resolved if u["scope_level"] == "stock" for nid in u["evidence_news_ids"]}
    doc_industry = {nid for u in resolved if u["scope_level"].startswith("industry_") for nid in u["evidence_news_ids"]}
    cohort = {s["stock_id"] for s in reference.get_stock_registry("2026-11-16")
              if "2025-01-01" <= (s.get("listed_at") or "") <= "2026-09-30"}
    ipo_targets = {t for u in resolved if u["scope_level"] == "stock" for t in u["scope_targets"]} & cohort
    etf_linked = {u["unit_id"] for u in resolved if any(l.get("role") == "relevant" or
                  l.get("relation_type") in {"industry_exposure","thematic_overlap","tracks_industry_index","candidate"}
                  for l in links[u["unit_id"]])}
    refs = sum(bool(r["provenance"].get("structured_event_refs")) for r in records)
    duplicates = sum(bool(r["duplicate_of"]) for r in records)
    shared = sum(len(u["evidence_news_ids"]) > 1 for u in facts)
    citations = sum(len(u["evidence_news_ids"]) for u in resolved)
    proxies = sum(r["availability_quality"] == "publication_proxy" for r in records)
    backfilled = sum(r["first_seen_at"] is not None and r["published_at"][:10] < r["first_seen_at"][:10] for r in records)
    reasons = Counter(u.get("route_reason") or u.get("reason") or "待判断" for u in unresolved)
    routes = Counter(u["route_status"] for u in facts)
    report = [
        "# 财联社与金十新闻的直接作用域", "",
        f"本次从本地原文选取 **{len(records)} 篇**新闻（财联社 {source_counts['cls']}，金十 {source_counts['jin10']}），形成 **{len(tables['news_clusters'])} 个事件聚类**、**{len(resolved)} 个可定位的信息单位**。另保留 {len(unresolved)} 条未进入直接作用等级的事实。全部事实的路由为 {dict(sorted(routes.items()))}。",
        "", "| 直接作用等级 | 唯一信息单位数 |", "|---|---:|",
        *[f"| {level} | {scope_counts[level]} |" for level in LEVELS],
        "", f"- 标为 boring 的原文共 {sum(r['boring'] for r in records)} 篇。每篇平均产生 {len(resolved)/len(records):.2f} 个唯一已定位单位；按每篇参与佐证的全部单位计为 {citations/len(records):.2f}。",
        f"- 成功映射个股的原文占 {ratio(len(doc_stock),len(records))}，成功映射行业的原文占 {ratio(len(doc_industry),len(records))}。两项按原文去重，同一文章可同时计入。",
        f"- 直接个股目标中，有 {len(ipo_targets)} 家公司在 2025-01-01 至 2026-09-30 期间上市。",
        f"- 带行业相关 ETF 的已定位单位占 {ratio(len(etf_linked),len(resolved))}。每条关系保存类型、日期和证据等级，同一 ETF 出现在原文的角色另记。",
        f"- 注册表内 {len(nonlisted)} 个未上市企业或集团，样本提及其中 {len(nonlisted & mentioned)} 个。政府机构单列。{refs} 篇原文与既有结构化事件索引相连。",
        f"- 原文完整正文 SHA-256 相同的重复记录 {duplicates} 条。{shared} 条唯一事实有多篇佐证。输入映射时又合并 {fact_count-len(facts)} 条重复事实输入；已定位单位的跨文重复引用为 {citations-len(resolved)} 条。不会按证据篇数增加单位数。",
        f"- 原文中 {backfilled} 篇在发布日之后才被记录，{proxies} 篇仅有发布代理时间。对同一完整事实取最早充分证据的可得时刻，多份材料合在一起才能成立时取最后一份的可得时刻。",
        "", "### 历史口径与复查", "",
        f"2026-11-16 12:00 北京时间，严格按结构化结果可得时点查询为 {strictly_available} 个单位。显式选择原文研究回放时得到 {run_availability} 个单位，身份与行业解释采用本次参考发布。",
        "", "本次优先抽取 IPO、行业政策、宏观指标、非上市主体与同事件报道。样本经过有目的的选择；下列覆盖率仅适用于这些原文。全文和证据位置随 Parquet 保存，可对照原始日文件重查。",
        "", "评分复用项目 §4.2 定义的 12 个经济语义维度。已完成语义判断且无影响的项为 0，整条未评分或单项不确定使用空值。新事实、辟谣和声明修改可保留不同版本，同一直接单位共用稳定 ID。",
        "", "### 无法定位的原因", "",
    ]
    for reason, count in reasons.most_common():
        report.append(f"- {count} 条：{reason}")
    if not reasons:
        report.append("本次样本均可定位。")
    report += ["", "### 人工检查样例", ""]
    # Prefer short, inspectable articles and cover each direct level, both feeds,
    # unresolved examples, different entities, and cross-source or ETF links.
    selected = []
    def take(rows, n):
        for row in rows:
            if row not in selected:
                selected.append(row)
                n -= 1
                if n == 0:
                    break
    ordered = sorted(records, key=lambda r: (len(grouped[r["news_id"]]) > 6, len(r["full_text"] or ""),r["news_id"]))
    for level in ["industry_l3","industry_l2","industry_l1","stock","market"]:
        take((r for r in ordered if any(u["scope_level"] == level for u in grouped[r["news_id"]])), 2)
    for test in (lambda u: len(u["scope_targets"]) > 1, lambda u: len(u["evidence_news_ids"]) > 1,
                 lambda u: bool(set(u["mentioned_entity_ids"]) & nonlisted), lambda u: bool(u["mentioned_etf_ids"]),
                 lambda u: u["scope_level"] is None):
        take((r for r in ordered if any(test(u) for u in grouped[r["news_id"]])), 1)
    take((r for r in ordered if r["source"] == "jin10" and grouped[r["news_id"]]), 2)
    if len(selected) < 15:
        take((r for r in ordered if grouped[r["news_id"]]),15-len(selected))
    for i,r in enumerate(selected,1):
        nid = r["news_id"]
        raw = r["source_file"]
        report.extend([f"#### {i}. {r.get('mode_headline') or r['title']}", "",
                       f"{r['source']} · {r['published_at']} · 首见 {r['first_seen_at']} · 信息池 {r['effective_trade_date']}。"
                       f"[原文日文件](../{raw}) 中第 {r['provenance']['array_index']+1} 项，文档标识 `{nid}`。",""])
        for u in grouped[nid]:
            evidence = [e for e in u["evidence_spans"] if e["news_id"] == nid]
            quotes = " / ".join(f"“{e['quote']}” [{e['start']}, {e['end']})" for e in evidence)
            day = u["published_at"][:10]
            labels = {n["industry_id"]: n["industry_name"] for n in reference.get_industries(day)}
            labels["CN_A"] = "中国 A 股市场"
            if u["scope_level"] == "stock":
                labels.update({s["stock_id"]: (s.get("stock_name") or s.get("symbol")) for s in reference.get_stock_registry(day)})
            targets = "、".join(f"{labels.get(t) or ' / '.join(u['target_labels'])}（{t}）" for t in u["scope_targets"])
            report.extend([f"- **{u['unit_summary']}**", f"  - 原文 {quotes}",
                           f"  - 聚类 `{u['cluster_id']}`，单位 `{u['unit_id']}`。直接作用等级 {u['scope_level'] or '待定'}，目标 {targets or '待核验'}。",
                           f"  - 依据为 {u.get('reason') or u['provenance']['extractor']}。证据等级 {u['evidence_level']}。"])
            etfs = links[u["unit_id"]]
            report.append("  - ETF " + ("，".join(f"{e['etf_id']}（{e['relation_type']}，{e['evidence_level']}，{e['as_of_date']}）" for e in etfs) if etfs else "无有据的相关产品。"))
        report.append("")
    report.extend(["### 错误与边界复核", "",
                   "报道的国别、直接对象与消息来源分别判断。可确认的境外直接对象标记为 OUT_OF_UNIVERSE。第一、第二、第三产业与申万层级无法直接对应时保留标签供复核。"])
    for u in unresolved:
        if "英国" in (u.get("reason") or "") and u["provenance"]["extractor"].endswith("information_units.json"):
            e = u["evidence_spans"][0]
            report.extend(["", f"{u['unit_summary']} 的原文“{e['quote']}”指向英国。路由 {u['route_status']}，直接目标为空。记录 {u['unit_id']} 引用 {e['news_id']} 的 [{e['start']}, {e['end']})。"])
            break
    report.extend([
                   "", "后续优先补充带有效起止日的曾用名和公司全称、更多日期的 ETF 跟踪变更与指数成分。扩大原文范围前，还需对行业粒度、事件修订和歧义实体做独立人工抽检。",
                   "", f"本次结构化发布为 `{release.name}`。输入、运行命令、版本与时间口径见[运行说明](../docs/scope_mapping.md)。"])
    (ROOT/"reports/news_mapping_report.md").write_text("\n".join(report)+"\n","utf8")


def process_sample(reference, records, facts):
    # Observing the pinned local release now gives a conservative, witnessed time.
    # File modification times do not establish when an earlier service saw it.
    reference_seen = datetime.now(timezone.utc).isoformat()
    calendar = json.loads((ROOT/"config/calendars/xshg-2019-2026.json").read_text("utf8"))
    processor = NewsProcessor(ScopeMapper(reference), calendar["sessions"],
                              reference_revision=reference.directory.name, reference_available_at=reference_seen)
    tables = processor.process(records, facts)
    for name in ("news_units", "news_unresolved"):
        for fact in tables[name]:
            fact["provenance"].update(reference_revision=reference.directory.name,
                                      calendar_version=calendar["calendar_version"], schema_version="news-scope-2")
    verify(tables, records)
    return tables


def main():
    reference = MarketReferenceProvider(ROOT/"data/scope_mapping/reference")
    records, facts = load_demo(ROOT)
    tables = process_sample(reference, records, facts)
    store = StructuredNewsStore(ROOT/"data/scope_mapping/news")
    release = store.write(tables)
    persisted = {name: store.read(name) for name in TABLE_NAMES}
    verify(persisted, records)
    cutoff = datetime.fromisoformat("2026-11-16T12:00:00+08:00")
    available = len(store.available_units(cutoff, allow_legacy_reconstruction=True))
    write_report(persisted, reference, release, len(facts), available, len(store.available_units(cutoff)))
    print(release)
    print({k:len(v) for k,v in persisted.items()})


if __name__ == "__main__":
    main()
