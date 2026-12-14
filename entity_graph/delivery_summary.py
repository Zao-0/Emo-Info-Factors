"""Human-readable handoff generated only from validated frozen artifacts."""
from .production import BASE,RELEASE,read

def main():
    if (BASE/'releases'/RELEASE/'context/manifest.json').exists():
        from .context_delivery import main as context_main
        return context_main()
    root=BASE/'releases'/RELEASE;qa=read(root/'qa_report.json')
    package=read(BASE/'releases'/(RELEASE+'-package-validation.json'))
    assert package['status']=='passed' and qa['integration_validation']['status']=='passed'
    assert qa['unit_tests']['status']=='passed'
    full=qa['full_annual_history_expansion'];v=full['validation'];canonical=qa['canonical_scope_review']
    lines=['# 02A 暂停前交付汇总','',
        '用户已要求完成本轮后暂停研究。本轮采集已停止，正式增量、十季度快照、历史查询、QA 与离线数据包已整理。02A 的原始完整 scope 保持不变；当前完整性门槛仍为 FAIL，不能将暂停视为完成。','',
        f'当前版本：**{RELEASE}**。核心候选 1,500 家；正式 admitted facts **{qa["admitted_core_record_count"]:,}** 条，另有 40 份快照清单。','',
        f'- [离线数据包](releases/{package["archive"]})',
        f'- [完整 QA 报告](releases/{RELEASE}/QA_REPORT.md)',
        f'- [机器可读 QA](releases/{RELEASE}/qa_report.json)',
        f'- [独立验证](releases/{RELEASE}/integration_validation.json)',
        f'- [完整性门槛](releases/{RELEASE}/completeness_gate.json)',
        f'- [15,000 个实体季度完整性单元](releases/{RELEASE}/completeness_ledger.jsonl)','',
        '## 当前正式数据','',
        '| 类型 | 历史记录数 | 独立 ID 数 |','|---|---:|---:|']
    labels={'entity':'Entity Profile','relationship':'Relationship','exposure':'Exposure','security_mapping':'Security Mapping'}
    for kind,label in labels.items():lines.append(f'| {label} | {qa["record_counts"][kind]:,} | {qa["unique_counts"][kind]:,} |')
    lines+=['',f'全部实体 ID 包括 1,500 个核心候选和 {qa["unique_counts"]["entity"]-1500} 个辅助节点；核心候选不等于已经通过历史资格筛查的可交易池。暴露 ID 可区分不同报告年度，不应把多个年度相加为经营规模。修订记录 {qa["amendment_count"]:,} 条，明确 valid_to 的记录 {qa["expired_record_count"]} 条。','',
        '## 十季度期初快照','',
        '| 季度 | 实体 | 关系 | 暴露 | 证券映射 | 有暴露的核心候选 |','|---|---:|---:|---:|---:|---:|']
    for q in qa['quarterly_coverage']:
        lines.append('| '+q['quarter']+' | '+' | '.join(str(q[k]) for k in ('entity','relationship','exposure','security_mapping','core_with_exposure'))+' |')
    lines+=['','快照采用季度期初可知边界。2026Q2 的知识截止为 2026-03-31 日末；2026 年 4–6 月的披露只进入其公开后的日内历史查询。','',
        '## 本轮实际增量与来源库存','',
        f'新增 {full["admitted_records"]} 条正式暴露，覆盖 {full["distinct_core_entities"]} 家核心企业；v10 的 {full["parent_facts_byte_identical"]:,} 条事实逐字节保留。深圳能源 FY2023–FY2025 和川能动力 FY2024 均保留原始报告年度与披露范围；不推断经济有效区间、直接法律经营主体、控制权或收入比例。','',
        f'650 家境内核心候选的目录计数及分页核对完成，共识别 {v["catalog_full_reports"]:,} 份完整年报及修订版。暂停时已留存并提取 {v["retained_original_reports"]} 份，另 {v["not_collected_at_user_pause"]:,} 份为未获取。完整目录不代表原文收集或业务覆盖已经完成。','',
        f'- [逐公司目录](releases/{RELEASE}/full_annual_catalog_collection.json)',
        f'- [原文留存／暂停未获取清单](releases/{RELEASE}/full_annual_download_results.json)',
        f'- [正式入库与排除理由](releases/{RELEASE}/full_annual_activity_admission.json)',
        f'- [采集停止边界](releases/{RELEASE}/full_annual_collection_pause.json)','',
        '## 验证结果与时间语义','',
        f'{qa["unit_tests"]["count"]} 项测试通过；RC1 兼容 schema、原契约未修改、40 组季度/记录类型独立重放、无未来信息以及离线解包校验均通过。新批次重提取 {v["original_pdf_pages_reextracted"]} 个原页，完成 {v["pit_boundary_checks"]} 项 PIT 边界和 {v["fiscal_period_api_checks"]} 项报告年度查询检查。','',
        '`known_from` 取原始披露及身份依赖的可知时间下界；`available_at` 与 `recorded_at` 保留实际 2026 年加工时间。未知 `valid_from / valid_to` 为 null，不表示无限持续有效。旧年度更正不能替换较新年度观察；年度报告缺席不作为终止。','',
        '## 仍未完成的原始范围','',
        f'- canonical identity：已关闭 {canonical["closed_entity_quarters"]:,} / 15,000 个实体季度单元，剩余 {canonical["pending_entity_quarters"]:,} 个。',
        '- 历史证券资格：完整上市、退市、ST/*ST、停牌等审查尚无核心主体全部通过，不能由未发现警示推定合格。',
        '- 港股独立发行人及证券生命周期覆盖不足；当前核心候选的港股映射仍为 0。',
        f'- 具名经营关系覆盖 {qa["completeness"]["core_entities_with_operating_relationships"]} 家核心候选；收入驱动暴露覆盖 {qa["completeness"]["core_with_revenue_driver_exposure"]} 家，均未达到完整范围。',
        '- 母子公司／控制、季度内变化及其余经营暴露审查未闭合；会计合并、股权、表决权和基金出资未混同。',
        '- 政治献金、公众职务和经济体贸易／政策关系仍有 RC1 契约缺口，不以其他边类型冒充。',
        '- 非上市分类、重要性及其他市场覆盖仍需核验。','',
        '完整性失败项：'+', '.join(qa['completeness_gate']['failed_checks'])+'。','',
        '## 使用与恢复','',
        '解压数据包后安装其中 requirements.txt，再运行 `python verify_package.py` 可离线核对。默认 GraphProduct 拒绝该不完整产品作为 03 正式输入；仅在显式检查部分数据时设置 `allow_incomplete=True`。','',
        '`reported_principal_activities(entity_id, known_at=..., report_year=None)` 返回当时可见的最新报告年度；传入 report_year 检查指定年度。它目前只覆盖完整年报附注入库清单，空结果不是无业务。通用 support / lookup / replay 保留全部原始事实与时间语义。','',
        '恢复工作时以 v11 为不可变父版本；先处理暂停未获取清单和已识别资格／业务缺口，再建立新的 admission 工作库与 release。不要重跑覆盖 v11，不能仅修改 PASS 标签。所有原始证据、失败与部分传输保留在 source_cache；恢复下载须另建批次清单，源缓存可复用并续传。','',
        f'数据包 SHA-256：`{package["sha256"]}`。大小 {package["bytes"]:,} 字节。包内不重复包含原始 PDF、完整源归档和本地提取运行时；这些保留在工作区，原文复核须使用它们。','']
    path=BASE/'DELIVERY_SUMMARY.md';path.write_text('\n'.join(lines),encoding='utf8');print(path,flush=True)

if __name__=='__main__':main()
