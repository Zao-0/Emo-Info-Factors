"""Publish measured delivery status after release and integration validation.

This is not a completion override: missing scope remains a failed readiness gate.
"""
import hashlib
import re
import shutil
from .production import *
from schema_validation.validate import ROOT


def main():
    output=BASE/'releases'/RELEASE
    qa=read(output/'qa_report.json');integration=read(output/'integration_validation.json')
    assert integration['status']=='passed' and qa['snapshot_replay_equality']=='passed'
    if (output/'hk_counter_admission.json').exists():
        qa['hk_counter_expansion']={**integration['hk_counter_checks'],
            'parent_facts_byte_identical':integration['immutable_parent_release']['preserved_factual_records'],
            'new_mappings_in_this_release':0 if 'fact_validation_reuse' in integration else 2,
            'historical_risk_review_complete':False}
    if (output/'context/validation.json').exists():
        context=read(output/'context/validation.json');assert context['status']=='passed'
        qa['context_supplement']={'coverage':read(output/'context/coverage.json'),
            'validation':context,'not_counted_as_rc1_admitted_records':True}
    assert qa['no_future_information']=='passed' and qa['contract_validation']['base_rc1_unchanged']
    log=BASE/('production_test_run_'+RELEASE.rsplit('-',1)[-1]+'.log');text=log.read_text(encoding='utf8')
    match=re.search(r'Ran (\d+) tests in ([0-9.]+)s\s+OK',text)
    if not match:raise RuntimeError('Successful actual unit-test log required')
    shutil.copy2(log,output/'unit_test_run.log')
    qa['unit_tests']={'status':'passed','count':int(match[1]),'elapsed_seconds':float(match[2]),'log':'unit_test_run.log'}
    qa['integration_validation']=integration
    fixtures=read(BASE/'compatible_fixture_validation.json');assert fixtures['status']=='passed'
    qa['original_fixture_compatibility']=fixtures
    from .store import load_bundle
    records=list(load_bundle(output/'records.jsonl'));universe=read(output/'universe.json')['entities']
    core={x['entity_id'] for x in universe}
    categories={x['entity_id']:x['category'] for x in universe}
    denominators={name:sum(x['category']==name for x in universe) for name in sorted(set(categories.values()))}
    mapping_coverage=[]
    for quarter in qa['quarterly_coverage']:
        path=output/'snapshots'/quarter['quarter']/'security_mapping.jsonl'
        mapped={json.loads(line)['entity_id'] for line in path.read_text(encoding='utf8').splitlines()}&core
        mapping_coverage.append({'quarter':quarter['quarter'],'core_with_mapping':len(mapped),'core_candidate_denominator':len(core),
            'by_category':{name:{'mapped_core_entities':sum(categories[eid]==name for eid in mapped),'candidate_denominator':denominator}
                           for name,denominator in denominators.items()},'complete_lifecycle_review':False,'eligibility_pass_inferred':False})
    qa['quarterly_core_mapping_coverage']=mapping_coverage
    industry={r['entity_id'] for k,r in records if k=='exposure' and r['exposure_kind']=='industry'}
    groups=defaultdict(list)
    for kind,record in records:
        if kind=='entity':groups[record['entity_id']].append(record)
    with (output/'entity_index.jsonl').open('w',encoding='utf8',newline='\n') as stream:
        for eid,versions in sorted(groups.items()):
            latest=max(versions,key=lambda r:(r['temporal']['known_from'],r['recorded_at']))
            stream.write(encoded({'entity_id':eid,'is_core_candidate':eid in core,'latest_label':latest['canonical_name'],'label_known_from':latest['temporal']['known_from'],'latest_record_id':latest['record_id'],'first_identity_known_from':min(r['temporal']['known_from'] for r in versions),'record_ids':[r['record_id'] for r in versions],'usage':'Identity inventory only; historical attributes must be loaded with PIT lookup. Cross-source canonical deduplication remains incomplete.'})+'\n')
    manifest=read(output/'manifest.json');manifest['entity_index']='entity_index.jsonl';write(output/'manifest.json',manifest)
    operating_types={'supplier_of','customer_of','cloud_provider_to','cloud_customer_of','licensor_to','licensee_of'}
    operating_core={eid for k,r in records if k=='relationship' and r['relationship_type'] in operating_types for eid in (r['source_entity_id'],r['target_entity_id'])}&core
    qa['completeness'].update(entities_with_official_field_history=len(read(output/'field_history_ingestion.json')['entities'])/qa['core_candidates'],industry_classification_exposure_fraction=len(industry&core)/qa['core_candidates'],core_entities_with_named_relationships=sum(x['distinct_relationships']>0 for x in read(output/'entity_completeness.json')))
    qa['completeness'].update(core_entities_with_operating_relationships=len(operating_core),entity_index_entries=len(groups),exposure_unique_ids_by_kind={kind:len({r['exposure_id'] for k,r in records if k=='exposure' and r['exposure_kind']==kind}) for kind in ('industry','macro','input_commodity','revenue_driver','regulatory')})
    if (output/'canonical_projection_report.json').exists():
        qa['canonical_projection']=read(output/'canonical_projection_report.json')
    if (output/'canonical_identity_review.json').exists():
        identity=read(output/'canonical_identity_review.json')
        qa['canonical_scope_review']={k:identity[k] for k in ('closed_entity_quarters','distinct_core_entities_with_closed_review','pending_entity_quarters','by_quarter')}
    if (output/'cn_identity_admission.json').exists():
        cn_identity=read(output/'cn_identity_admission.json');cn_review=read(output/'cn_identity_review.json')
        qa['registered_identity_expansion']={k:cn_identity[k] for k in ('admitted_records','distinct_core_entities','candidate_entities','full_canonical_review_complete')}
        qa['registered_identity_expansion'].update(new_closed_entity_quarters=cn_review['closed_entity_quarters'],
            remaining_candidates=len(cn_identity['unresolved']),historical_insertion=read(output/'historical_insertion_report.json'),
            lookup_validation=integration['registered_identity_lookup_checks'])
        catalogs=read(output/'disclosure_collection.json')['catalogs']
        qa['registered_identity_expansion'].update(candidate_field_histories_retained=read(output/'cn_identity_candidate_history.json')['candidate_entities'],
            retained_full_annual_pdf_sources=len({r['source_key'] for c in catalogs for r in c['rows']}),
            candidate_entities_with_full_annual=len({c['entity_id'] for c in catalogs if c['rows']}),
            original_page_reextraction={k:v for k,v in read(output/'cn_identity_page_validation.json').items() if k!='results'})
    if (output/'qdii_mapping_admission.json').exists():
        mapping=read(output/'qdii_mapping_admission.json')
        qa['historical_mapping_expansion']={'admitted_records':mapping['admitted_records'],'new_core_issuers':mapping['new_core_issuers'],
                                           'unresolved_source_rows':len(mapping['unresolved']),'table_audit':mapping['table_audit']}
    if (output/'mapping_lifecycle_admission.json').exists():
        lifecycle=read(output/'mapping_lifecycle_admission.json')
        qa['security_mapping_lifecycle']={'admitted_records':lifecycle['admitted_records'],
            'completed_transfers':len(lifecycle['admissions']),'unresolved_transitions':len(lifecycle['unresolved']),
            'continuous_mapping_history_verified':False,'validation':integration['security_mapping_lifecycle_checks']}
    if (output/'operating_exposure_admission.json').exists():
        enrichment=read(output/'operating_exposure_admission.json');risk=read(output/'eligibility_evidence.json')
        qa['operating_exposure_expansion']={k:enrichment[k] for k in ('admitted_records','unique_exposures','core_entities','by_kind','complete_exposure_review')}
        qa['eligibility_evidence']={'events':len(risk['events']),'catalog_counts':risk['catalog_counts'],'complete_eligibility_screen':False,'mapping_expirations':len(risk['mapping_expirations'])}
        qa['completeness']['core_with_revenue_driver_exposure']=len({r['entity_id'] for k,r in records if k=='exposure' and r['exposure_kind']=='revenue_driver'}&core)
        qa['completeness']['core_with_input_commodity_exposure']=len({r['entity_id'] for k,r in records if k=='exposure' and r['exposure_kind']=='input_commodity'}&core)
    from .completeness import evaluate_gate
    if (output/'principal_activity_admission.json').exists():
        principal=read(output/'principal_activity_admission.json')
        qa['principal_activity_expansion']={k:principal[k] for k in ('admitted_records','distinct_core_entities','unique_exposures','by_reporting_scope','complete_exposure_review','parent_facts_byte_identical')}
        qa['principal_activity_expansion']['validation']=integration['principal_activity_checks']
    if (output/'full_annual_activity_admission.json').exists():
        full=read(output/'full_annual_activity_admission.json')
        qa['full_annual_history_expansion']={k:full[k] for k in ('admitted_records','unique_exposures','distinct_core_entities','by_report_year','by_reporting_scope','complete_exposure_review','parent_facts_byte_identical','screening_counts')}
        qa['full_annual_history_expansion']['validation']=integration['full_annual_history_checks']
        qa['collection_pause']=read(output/'full_annual_collection_pause.json')
    gate=read(output/'completeness_gate.json')
    gate['checks']['integration_and_tests']={'status':'PASS','unit_tests':qa['unit_tests']['count'],'integration':'passed'}
    gate.update(evaluate_gate(gate['checks']));write(output/'completeness_gate.json',gate)
    ready=gate['ready_for_03_production'];qa['completeness_gate']=gate;qa['ready_for_03_production']=ready
    qa['completion_status']='complete' if ready else 'incomplete'
    manifest.update(ready_for_03_production=ready,completion_status=qa['completion_status'])
    write(output/'manifest.json',manifest);write(output/'qa_report.json',qa)
    docs=output/'QA_REPORT.md'
    addition=f"\n## 实际运行结果\n\n{match[1]} 项测试通过；日志见 `unit_test_run.log`。独立重载验证了 40 组季度/记录类型、{len(integration['real_inactivation_boundaries'])} 个法人停用知识边界、{integration['real_relationship_direction_inverse_checks']} 条实际关系的正反方向，以及供应商披露、合同续签和证券类型修订边界。详情见 `integration_validation.json`。\n\n记录文件 SHA-256：`{integration['frozen_bundle_sha256']}`。\n\n完整时间字段已按 schema 保存；未知经济时间边界为 null，具体数量见 `temporal_null_counts`。显式经济到期边界 {qa['expired_record_count']} 条；未提供边界不表示不会到期。\n"
    current=docs.read_text(encoding='utf8')
    if '## 实际运行结果' not in current:docs.write_text(current+addition,encoding='utf8')
    if 'registered_identity_expansion' in qa:
        current=docs.read_text(encoding='utf8');report=qa['registered_identity_expansion']
        if '## v9 境内登记身份历史证据' not in current:
            current+='\n## v9 境内登记身份历史证据\n\n'
            current+=f"本批 {report['candidate_entities']} 家境内候选经过完整历史 GLEIF 登记编号碰撞扫描；核验年报发行人登记段落后，正式新增 {report['admitted_records']} 条 Entity Profile 历史记录，覆盖 {report['distinct_core_entities']} 家核心企业。其余 {report['remaining_candidates']} 家继续 unresolved。原始年报、公告目录和归档均保留来源哈希。\n\n"
            current+=f"新增关闭 {report['new_closed_entity_quarters']} 个 canonical_identity 审查单元。出现后续法律身份或别名变化的主体仍待核对，不把登记身份审查当作证券资格审查。新登记号/LEI 查询同时验证公众可知及实际系统可用时间。\n\n"
            insertion=report['historical_insertion']
            current+=f"旧版 {insertion['source_facts']} 条事实均有逐条哈希对照，其中 {insertion['record_actions'].get('projected',0)} 条因插入新历史证据重建修订链；旧事实的 known_from 和经济时间均未改变。新增记录处理于 2026 年，不回写 available_at。十季度快照和独立重放全部重建并验证。\n"
            docs.write_text(current,encoding='utf8')
    if 'principal_activity_expansion' in qa:
        current=docs.read_text(encoding='utf8');report=qa['principal_activity_expansion']
        if '## v10 主营活动披露范围' not in current:
            current+='\n## v10 主营活动披露范围\n\n'
            current+=f"本批正式增加 {report['admitted_records']} 条收入驱动暴露，覆盖 {report['distinct_core_entities']} 家核心企业、{report['unique_exposures']} 个暴露身份。全部来自留存的 2022 年完整年报财务附注，发行人法律全称、证券代码、原公告发布日期及原始 PDF 页分别核验。父版本 {report['parent_facts_byte_identical']} 条事实逐字节保留。\n\n"
            current+='发行人及子公司的集合披露，与未明确区分直接经营和合并经营的发行人披露使用不同 driver 和 scope。不据此新增子公司、控制或供应链边。许可清单、历史分立、未来布局、过长混合主体语句以及未闭合发行人定义继续 unresolved。主营活动只有定性 structural 暴露；没有推断收入比例、敏感系数或预期收益。\n\n'
            current+=f"公众可知时间取原公告日末与已入库精确法律身份的较晚者；报告年度不作为经济生效时间或公开时间。{report['validation']['original_pdf_pages_reextracted']} 个原始 PDF 页重新提取一致，{report['validation']['pit_boundary_checks']} 项实际知识/系统可用边界检查通过。更新观察保留修订链，缺席不作为经营终止。完整经营暴露审查仍未完成。\n"
            docs.write_text(current,encoding='utf8')
    if 'full_annual_history_expansion' in qa:
        current=docs.read_text(encoding='utf8');report=qa['full_annual_history_expansion'];v=report['validation']
        if '## v11 暂停前交付' not in current:
            current+='\n## v11 暂停前交付\n\n'
            current+=f"650 家境内核心候选的原始年报检索目录逐公司核对计数与分页，共识别 {v['catalog_full_reports']} 份 2022–2025 财年完整报告及修订版。用户要求本轮后暂停，因此冻结本批已留存的 {v['retained_original_reports']} 份原文；{v['not_collected_at_user_pause']} 份明确列为暂停时未获取。目录闭合不等于原文收集或业务审查完成。\n\n"
            current+=f"本轮正式新增 {report['admitted_records']} 条收入驱动暴露，覆盖 {report['distinct_core_entities']} 家核心企业。FY2023、FY2024、FY2025 使用独立期间身份；更正旧年度不能淘汰较新年度证据。记录仍是披露观察，经济起止未知，不证明连续经营。父版本 {report['parent_facts_byte_identical']} 条事实逐字节保留。\n\n"
            current+=f"重提取 {v['original_pdf_pages_reextracted']} 个原始 PDF 页，验证 {v['pit_boundary_checks']} 项知识/实际可得边界和 {v['fiscal_period_api_checks']} 项年度查询。{v['q2_intraperiod_records_excluded_from_opening_snapshot']} 条 2026 年 4 月以后公开的记录从 2026Q2 期初排除，仍可用于季度内历史查询。完整性门槛继续 FAIL，不把暂停标记为完成。\n"
            docs.write_text(current,encoding='utf8')
    if (output/'operating_exposure_admission.json').exists():
        current=docs.read_text(encoding='utf8')
        if '## v5 增量与完整性判定' not in current:
            current+='\n## v5 增量与完整性判定\n\n'
            current+=f"净新增 {enrichment['admitted_records']} 条经营暴露，覆盖 {enrichment['core_entities']} 家核心企业，以及 1 条证券映射到期修订。主营业务不是预期收益或数值弹性；原料没有赋予净影响方向。具名子公司业务不冒充母公司直接业务。\n\n"
            current+='650 家境内候选的两个风险分类目录均完成计数与分页核对，共 9 份公告。资格证据附表保存 9 个实施/撤销/摘牌事实及 2 个年度封面观察，不计入 RC1 admitted 总数；其余长期停牌、破产、期初资格以及美股等市场审查仍未完成。\n\n'
            current+='中泰化学 ST 的有效区间已按公告恢复为 2024-05-21 起、2025-05-20 撤销；撤销只解除该项观察，不提升为资格审查 PASS。中航产融证券映射于 2025-05-27 到期，法人保留。2026 年 4–5 月风险变化可用日内历史查询查看，不进入 2026Q2 期初。\n\n'
            current+=f"完整性清单有 {gate['ledger_rows']} 个实体季度单元，参见 `completeness_ledger.jsonl`。计算结果为 **{gate['status']}**；未通过项："+'、'.join(gate['failed_checks'])+'。即使公开资料字段最终为 unknown，也必须完成有证据可追溯的覆盖审查，不能凭空字段通过。\n'
            docs.write_text(current,encoding='utf8')
    if (WORK/'parent_release.json').exists():
        parent=read(WORK/'parent_release.json')['release_id'];write(output/'history_source_manifest.json',read(BASE/'releases'/parent/'history_source_manifest.json'))
    else:
        field_sources={k for p in (WORK/'field_history').glob('*.json') if p.name!='download_status.json' for k in read(p)['source_keys']}
        write(output/'history_source_manifest.json',[{'source_key':k,**read(BASE/'source_cache'/(k+'.receipt.json'))} for k in sorted(field_sources)])
    if (output/'cn_identity_review.json').exists():
        history_rows={r['source_key']:r for r in read(output/'history_source_manifest.json')}
        for h in read(output/'cn_identity_review.json')['histories']:
            for key in h['source_keys']:history_rows[key]={'source_key':key,**read(BASE/'source_cache'/(key+'.receipt.json'))}
        write(output/'history_source_manifest.json',list(history_rows.values()))
    config_path=ROOT/'config/entity_graph_history_2024q1_2026q2.json';config=read(config_path)
    config.update(status='production_complete' if ready else 'production_incomplete',production_contract_version=VERSION,latest_partial_release=RELEASE,ready_for_03_production=ready)
    config['delivery_status'].update(production_quarterly_snapshots='ten_quarters_40_frozen_manifests_validated_partial_coverage',point_in_time_query_implementation='implemented_unit_and_real_release_replay_validated',production_core_graph_records=str(qa['admitted_core_record_count'])+'_admitted_assertions_business_coverage_incomplete',contract_extensions='official_sources_only_compatible_v2_published_semantic_gaps_unresolved')
    write(config_path,config)
    if 'canonical_projection' in qa:
        report=qa['canonical_projection'];current=docs.read_text(encoding='utf8')
        if 'resolved_source_conflict' in report and '## v8 身份与登记锚点审查' not in current:
            current+='\n## v8 身份与登记锚点审查\n\n'
            current+='三花控股的两份 2021 年原始法律意见书均给出与历史 GLEIF 一致的 18 位登记代码，原页及公告目录日期已核对。旧年报的 19 位原文保留，不作静默改字；新增身份连接仍等待 2023-12-31 的归档证据，不能提前到 2021 年。\n\n'
            current+=f"本批规范化投影 {report['source_facts']} 条旧事实，其中 {report['record_actions']['projected']} 条重新表示，{report['record_actions']['unchanged']} 条字节不变；{report['knowledge_floors_raised']} 条知识时间因身份证据依赖推迟。没有把投影当作新增事实。\n\n"
            if 'canonical_scope_review' in qa:
                review=qa['canonical_scope_review']
                current+=f"全量扫描并独立重验历史 GLEIF 的 2,532,345 行，757 个核心 LEI 原始行均逐字段一致。登记编号按登记机关命名空间比较，两组旧 LEI 已由归档明确标记 DUPLICATE。关闭 {review['closed_entity_quarters']} 个实体季度的 canonical_identity 审查，覆盖 {review['distinct_core_entities_with_closed_review']} 家核心主体的至少一个季度；剩余 {review['pending_entity_quarters']} 个身份审查单元继续 pending。\n\n"
                current+='17 家缺少可用登记编号；部分民企档案尚无当季可见的已入库 LEI 证据；村田的英文法律后缀形成另一组待核对身份。未使用模糊品牌匹配，不把历史 LEI 身份审查当作上市资格、控制权或证券审查通过。逐项证据与原因见 closed_scope_reviews.json 和 canonical_identity_review.json。\n'
            docs.write_text(current,encoding='utf8')
        elif 'resolved_source_conflict' not in report and '## v6 身份规范化' not in current:
            current+='\n## v6 身份规范化\n\n'
            current+=f"解决 {report['identity_resolutions']} 组重复法律身份，尚有 {report['remaining_exact_name_conflicts']} 组同名登记代码冲突待解。{report['ordinary_shareholding_records_normalized']} 条普通股持仓改为 investor_in，方向为投资方至被投资方，股数比例和经济期间保持原值，不增加控制权断言。\n\n"
            current+=f"本版是旧版 {report['source_facts']} 条事实的有审计对照投影；不是新增同等数量的事实。{report['record_actions']['unchanged']} 条原字节保留，{report['record_actions']['projected']} 条在新 release 中重新表示；{report['knowledge_floors_raised']} 条因身份依赖推迟公众可知时间。旧版文件不变，逐记录对照见 record_projection.json。\n\n"
            current+='三花控股两份旧年报原页的登记代码为 19 位，与历史 LEI 记录不一致，未擅自改字或强行合并。精确同名案例已审查不代表整个跨市场 universe 去重审查完成。\n'
            docs.write_text(current,encoding='utf8')
    if 'historical_mapping_expansion' in qa:
        report=qa['historical_mapping_expansion'];current=docs.read_text(encoding='utf8')
        if '## v7 历史证券映射' not in current:
            current+='\n## v7 历史证券映射\n\n'
            current+=f"从南方标普 500 ETF 2023 年中期原始报告净新增 {report['admitted_records']} 条证券映射，覆盖 {report['new_core_issuers']} 家此前无映射的核心候选。报告 499 个发行人行号对应 502 项证券，30 处跨页单元格续接、3 处多份额类别行均核验；持仓金额与美元资产栏逐分闭合。证券计价币种为 USD，人民币仅是披露折算单位。\n\n"
            current+='公众可知时间采用原报告明示的 2023-08-31 送出日期（与原披露 URL 日期相同），并取发行人身份证据时间的较晚者。2023-06-30 是持仓观察日，不虚构为上市生效日。2024 年招募书的历史公告索引仅作额外旁证，不用于补写早期证券状态。\n\n'
            current+=f"{report['unresolved_source_rows']} 项源证券保持未决，包括法律名称无法精确匹配、历史 MIC 待核及后续法人停用需证券生命周期证明。证券清单不是上市合规证明，风险资格仍 pending。明细见 qdii_mapping_admission.json。\n"
            if 'security_mapping_lifecycle' in qa:
                life=qa['security_mapping_lifecycle']
                current+=f"\n另追加 {life['admitted_records']} 条转板记录：Walmart 原 NYSE 映射到期、新 Nasdaq 映射保留同一 security_id，公众可知时间为 2025-12-09 12:00 UTC。{life['unresolved_transitions']} 项已识别转板仍未解决，见 mapping_lifecycle_admission.json；Fiserv 和 Kimberly-Clark 的旧映射暂缓发布，避免延续已知有冲突的状态。其余映射仍是有日期的持仓观察，不代表持续上市历史已经核验。\n"
            docs.write_text(current,encoding='utf8')
    if 'hk_counter_expansion' in qa:
        current=docs.read_text(encoding='utf8')
        if '## v12 港股柜台与候选关系补充' not in current:
            current+='\n## v12 港股柜台与候选关系补充\n\n新增长城汽车 02333（HKD）和 82333（CNY）两条正式柜台映射，共用同一 H 股 security_id，保留不同交易币种和上市／柜台起始日。依据 2023-08-31 披露的半年报原页，未用当前交易所清单回填历史。8992 条父事实原字节保留。\n\ncontext/ 为独立的历史观察与显式候选关系层，包含行业／主营活动、总部、办公地址和制造地。候选竞争与上下游关系不是 RC1 已证实边；地址不推出政府控制或国资持股比例。其数据规模、PIT 测试及逐季度缺口见 context/coverage.json、context/validation.json、context/coverage_gaps.json。\n'
            docs.write_text(current,encoding='utf8')
    sources=list((ROOT/'entity_graph').glob('*.py'))+[ROOT/'schema_validation/validate.py',ROOT/'tests/test_entity_graph_history.py',ROOT/'tests/test_entity_graph_production.py',ROOT/'tests/test_entity_graph_expansion.py',ROOT/'tests/test_entity_graph_scope.py',ROOT/'tests/test_entity_graph_canonical.py',ROOT/'tests/test_entity_graph_mapping.py',ROOT/'tests/test_cn_identity.py',ROOT/'tests/test_principal_activity.py',ROOT/'tests/test_full_annual_history.py',ROOT/'tests/test_context_candidates.py',config_path]
    write(output/'build_code_manifest.json',{p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in sources})
    previous=read(BASE/'releases/index.json');prior=previous.get('prior_immutable_releases',[])
    parent=read(WORK/'parent_release.json')['release_id'] if (WORK/'parent_release.json').exists() else None
    if parent and parent not in {r['release_id'] for r in prior}:
        reason=('Corrected optional industry role matching; all parent RC1 facts byte-identical. Context v1 superseded by v2; customer/application industries are not operating roles.' if 'fact_validation_reuse' in integration else
                'Documented HKD/RMB trading counters and a separately typed context-candidate supplement; all parent facts byte-identical.' if 'hk_counter_expansion' in qa else
                'Full annual-report principal-activity exposures with explicit reporting scopes; all parent facts remain byte-identical through a hashed crosswalk.'
                if 'principal_activity_expansion' in qa else 'Reviewed identity projection and historical registration-authority completeness audit; parent facts preserved with a one-to-one hashed crosswalk.'
                if 'canonical_scope_review' in qa else 'Dated official security mapping expansion and completed venue-transfer history; all prior factual records remain byte-identical.'
                if 'historical_mapping_expansion' in qa else 'Source-backed historical data expansion; prior released files remain immutable.')
        prior.append({'release_id':parent,'superseded_reason':reason})
    write(BASE/'releases/index.json',{'latest_partial_release':RELEASE,'ready_for_03_production':ready,'completion_status':qa['completion_status'],'prior_immutable_releases':prior})
    write(output/'artifact_hashes.json',{p.relative_to(output).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(output.rglob('*')) if p.is_file() and p.name!='artifact_hashes.json'})
    print(json.dumps({'release':RELEASE,'admitted_records':qa['admitted_core_record_count'],'tests':qa['unit_tests']['count'],'ready_for_03_production':ready}))


if __name__=='__main__':main()
