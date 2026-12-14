"""Publish only actually reviewed full packs; report the entire pending balance."""
import json,re,zipfile,hashlib
from collections import Counter
from cls_event_batch import BASE,load,save,validate_bundle
from cls_cross_batch_review import apply_reviews

def collect():
    manifest=load(BASE/'input_manifest.json');queue=load(BASE/'work_queue.json')
    groups={k:[] for k in ['raw_news','entity','structured_event','economic_action','event_cluster']}
    gates=[];channels=[];gaps=[];receipts=[];seen=set();candidates={}
    for folder in sorted((BASE/'work').glob('cls_*')):
        if not re.fullmatch(r'cls_\d{8}_\d{5}',folder.name):continue
        if not (folder/'receipt.json').exists():continue
        receipt=load(folder/'receipt.json')
        for name,digest in receipt.get('artifact_sha256',{}).items():
            assert hashlib.sha256((folder/name).read_bytes()).hexdigest()==digest, 'Batch changed or still being written: '+folder.name+'/'+name
        assert receipt['input_snapshot_sha256']==queue['input_snapshot_sha256']
        assert receipt['scope']=='reviewed_batch' and not receipt['remaining_job_record_ids']
        selected=set(receipt['processed_record_ids']);assert not selected&seen;seen|=selected
        records=load(folder/'structured_event.json')
        assert {r['source_document']['record_id'] for r in records}==selected
        groups['structured_event'].extend(records)
        with zipfile.ZipFile(folder/'support.zip') as z:
            candidates.update({a['source_record_id']:a for a in json.loads(z.read('candidates.json'))})
            for k in groups:
                if k!='structured_event':groups[k].extend(json.loads(z.read(k+'.json')))
        gates.extend(load(folder/'gate_audit.json'));channels.extend(load(folder/'channel_audit.json'));gaps.extend(load(folder/'quality_gaps.json'));receipts.append(receipt)
    assert groups['structured_event'], 'No reviewed complete packs to publish'
    review_path=BASE/'support/cross_batch_reviews.json'
    groups,cross_audit=apply_reviews(groups,candidates,load(review_path) if review_path.exists() else [],channel_audits=channels)
    current_pins={r['source_document']['record_id']:r['record_id'] for r in groups['structured_event']}
    for g in gates:g['structured_record_id']=current_pins[g['source_record_id']]
    result=validate_bundle([(kind,r) for kind,rs in groups.items() for r in rs])
    records=sorted(groups['structured_event'],key=lambda r:(r['document_meta']['published_at'],r['document_id']))
    save(BASE/'structured_event_reviewed.json',records)
    coverage=Counter(r['extraction_meta']['coverage'] for r in records)
    pending=manifest['unique_record_count']-len(seen)
    day_counts=Counter(r['published_at_bjt'][:10].replace('-','') for r in groups['raw_news'])
    complete_days=[d['date'] for d in manifest['days'] if day_counts[d['date']]==d['records']]
    qa=dict(status='in_progress' if pending else 'pending_final_quality_review',scope=dict(start='20260101',end='20260330',source='cls'),
        source_records=manifest['unique_record_count'],reviewed_records=len(seen),pending_records=pending,
        completed_packs=len(receipts),total_packs=len(queue['jobs']),events=sum(len(r['events']) for r in records),coverage=dict(coverage),
        economic_actions=len(groups['economic_action']),event_count_definition='Source-assertion events; repeated source views are retained. Explicit same-action reconciliation is represented by economic_action/event_cluster, not by deleting source views.',
        completed_publication_days=complete_days,total_publication_days=len(manifest['days']),
        contract_validation=result,quality_gap_records=len(gaps),taxonomy_fit_gap_records=sum('taxonomy_fit_gap' in g for g in gaps),unit_gap_records=sum('unit_gaps' in g for g in gaps),
        source_content_gap_records=sum('source_content_gap' in g for g in gaps),
        extraction_gap_records=sum('extraction_gap' in g for g in gaps),unresolved_candidates=sum(len(g.get('unresolved_candidates',[])) for g in gaps),
        cross_document_resolved_actions=sum(a['identity_status']=='resolved' for a in groups['economic_action']),
        unresolved_entity_mentions=sum(p['resolution_status']=='unresolved' for r in records for e in r['events'] for p in e['participants']),
        complete_scope_warning='Only listed source revisions are reviewed. Consult completed_publication_days; the whole range is not complete while pending_records > 0.',
        quality_warning='Contract validation is not an accuracy score. No independent accuracy, hallucination rate, or gold-label certification asserted.',
        cross_batch_identity_review='in_progress; explicit reviewed groups only',cross_batch_groups_applied=sum(x['status']=='applied' and x['kind']=='same_action' for x in cross_audit),
        event_episodes=len(groups.get('event_episode',[])))
    events=[e for r in records for e in r['events']]
    milestone_path=BASE/'support/active_milestone.json'
    milestone=None
    if milestone_path.exists():
        milestone=load(milestone_path)
        target_days=[d for d in manifest['days'] if milestone['start']<=d['date']<=milestone['end']]
        target_total=sum(d['records'] for d in target_days)
        target_seen=sum(day_counts[d['date']] for d in target_days)
        qa['requested_milestone']=dict(**milestone,source_records=target_total,reviewed_records=target_seen,
            pending_records=target_total-target_seen,
            completed_publication_days=[d['date'] for d in target_days if d['date'] in complete_days],
            status='in_progress' if target_seen<target_total else 'pending_final_quality_review')
    measurements=[m for e in events for m in e['quantitative_evidence']]
    effects=[c for e in events for c in e['semantic_channels']]
    qa['diagnostics']=dict(
        taxonomy_counts=dict(sorted(Counter(e['taxonomy']['event_subtype'] for e in events).items())),
        channel_counts=dict(sorted(Counter(c['channel_id'] for c in effects).items())),
        direction_counts=dict(sorted(Counter(c['economic_direction'] for c in effects).items())),
        channel_review_decisions=dict(Counter(d['decision'] for a in channels for d in a['candidate_channels'])),
        measurements=len(measurements),categorical_measurements=sum(m['value_type']=='categorical' for m in measurements),
        generic_metric_names=dict(Counter(m['metric'] for m in measurements if m['metric'].startswith(('reported_','source_')))),
        provisional_actions=sum(a['identity_status']=='provisional' for a in groups['economic_action']),
        independent_gold_review_available=False,
        accuracy_metrics=dict(measurement_accuracy=None,direction_accuracy=None,hallucinated_number_rate=None,unsupported_inference_rate=None),
        accuracy_limit='Counts and passed validation describe the reviewed output, not independently measured extraction accuracy.')
    verification=BASE/'support/run_verification.json'
    if verification.exists():qa['run_verification']=load(verification)
    coordinator_review=BASE/'support/coordinator_review.json'
    if coordinator_review.exists():qa['coordinator_review']=load(coordinator_review)
    save(BASE/'QUALITY_STATUS.json',qa)
    with zipfile.ZipFile(BASE/'support/reviewed_support.zip','w',zipfile.ZIP_DEFLATED) as z:
        for k,rs in groups.items():
            if k!='structured_event':z.writestr(k+'.json',json.dumps(rs,ensure_ascii=False))
        for name,data in [('gate_audit',gates),('channel_audit',channels),('quality_gaps',gaps),('receipts',receipts),('cross_batch_review',cross_audit)]:
            z.writestr(name+'.json',json.dumps(data,ensure_ascii=False,indent=2))
        if coordinator_review.exists():z.writestr('coordinator_review.json',json.dumps(qa['coordinator_review'],ensure_ascii=False,indent=2))
        unit_review=BASE/'support/physical_unit_repair_audit.json'
        if unit_review.exists():z.writestr('physical_unit_repair_audit.json',unit_review.read_text(encoding='utf8'))
    completed={x['job_id'] for x in receipts}
    for job in queue['jobs']:job['status']='reviewed' if job['job_id'] in completed else 'pending'
    save(BASE/'work_queue.json',queue)
    milestone_note=''
    if milestone:
        m=qa['requested_milestone']
        milestone_note=f"\n当前约定里程碑：**{m['start']} 至 {m['end']}**，共{m['source_records']:,}条；已审阅{m['reviewed_records']:,}条，待处理{m['pending_records']:,}条。此里程碑与截至3月30日的全量进度分别统计。\n"
    (BASE/'README.md').write_text(f'''# 财联社事件提取：进行中

范围：北京时间 **2026-01-01 至 2026-03-30（含）**，仅处理本地已保存原文。排除2020年旧测试数据、2025年末数据及2026年3月31日以后数据。原始文件保持不变。
{milestone_note}

- 冻结输入：{manifest['source_file_count']}个文件，{manifest['unique_record_count']:,}条；全部Raw News校验通过。
- 已逐条处理：{len(seen)}条，产出{qa['events']}个事件；{coverage.get('complete',0)}条complete、{coverage.get('partial',0)}条因真实正文或事件表示缺口而partial、{coverage.get('no_events',0)}条经审阅no_events。
- 尚待处理：{pending:,}条，未伪装为no_events或complete；已完整审阅自然日{len(complete_days)}/{len(manifest['days'])}。
- 完成批次：{len(receipts)}/{len(queue['jobs'])}。依赖闭包RC1校验通过。
- 已应用{qa['cross_batch_groups_applied']}组显式跨批同动作复核，保留{qa['event_episodes']}个不同动作组成的事件进程；未审的同题消息不自动合并。

本轮由协调器与三个GPT-6 Sol / High子代理逐批阅读全文与标注，协调器另执行重点语义复核、跨批身份审查及闭包发布。`support/run_verification.json`记录已执行测试和原文件完整性验证。`completed_publication_days`表示该自然日所有来源均已审阅；仍可能有单独披露的正文或表示缺口，不等于全部事件已无损装配。

## 文件

- `structured_event_reviewed.json`：仅含已审阅的原文修订，不代表全量交付。
- `QUALITY_STATUS.json`：进度、校验和当前分类/单位缺口；不宣称独立人工复核准确率。
- `support/reviewed_support.zip`：Raw News、实体、动作/聚类、逐条取舍、通道判断、缺口及处理回执。
- `input_manifest.json`、`support/input_snapshot.zip`：完整输入及原文件哈希。
- `work_queue.json`：可恢复队列；`work/`与`support/initial_review_candidates.json`为工作中间文件。两个带`_subset_`的早期测试目录已被完整批次替代，汇总器明确忽略；自动审批审查阻止删除，故暂时保留。

## 已落实的口径

短讯事实完整即可complete，缺金额、解释、匿名人士姓名不会自动降为partial。no_events必须全文审阅并说明低信息理由。消息、否认、计划与实际动作分开。拆分快讯保留各自原文及公开时间，确属同一行动时合并动作/聚类视图；共同话题不自动合并。首次出现的数量不得回填到较早快讯。known_from使用原文公开时间，available_at为实际生成时间。

首批涉委油运制裁的两条报道归入同一动作；军队不同主体的撤离与否认不合并。CFTC持仓等缺乏精确子类的事实暂以coverage_update承载并明确记录taxonomy_fit_gap，不制造流动性/收益方向。亿立方英尺、亿度、吨及距离等未注册物理单位保留原量和候选数值，标记不能直接用于数值因子；不伪装为count或不明单位。

## 续跑

按队列逐批读取全文及相邻同题原文，形成真实模型审阅候选；`tools/cls_event_batch.py build`只做确定性装配及校验。`tools/cls_initial_review.py`是35条已读原文的可复现标注，**不是通用自动提取器**。完成后运行`tools/collect_cls_structured_events.py`刷新已审阅文件及进度；跨批次合并仅覆盖已明确复核的组，剩余匹配及全量质量复核仍需继续。
''',encoding='utf8')
    print(json.dumps(qa,ensure_ascii=False))

if __name__=='__main__':collect()
