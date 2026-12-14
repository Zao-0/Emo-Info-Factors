"""Close only the requested, fully covered CLS milestone after preservation QA.

Run after collect and after workers stop editing. A later collect deliberately
returns the milestone to pending_final_quality_review until this check is rerun.
"""
import hashlib,json,zipfile
from collections import Counter
from datetime import datetime,timezone,timedelta
from cls_event_batch import BASE,load,save,sources
from verify_cls_reviewed_preservation import verify

def finalize():
    qa=load(BASE/'QUALITY_STATUS.json');m=qa['requested_milestone']
    assert m['pending_records']==0 and m['reviewed_records']==m['source_records']
    assert qa['contract_validation']['status']=='passed'
    assert qa['extraction_gap_records']==0 and qa['unresolved_candidates']==0
    manifest=load(BASE/'input_manifest.json')
    days=[d['date'] for d in manifest['days'] if m['start']<=d['date']<=m['end']]
    expected={r['record_id'] for d in days for r in sources(d)}
    rows=load(BASE/'structured_event_reviewed.json')
    def beijing_day(r):
        return datetime.fromisoformat(r['document_meta']['published_at'].replace('Z','+00:00')).astimezone(timezone(timedelta(hours=8))).strftime('%Y%m%d')
    selected=[r for r in rows if m['start']<=beijing_day(r)<=m['end']]
    actual={r['source_document']['record_id'] for r in selected}
    assert actual==expected and len(selected)==len(expected)==m['source_records']
    with zipfile.ZipFile(BASE/'support/reviewed_support.zip') as z:
        gaps=json.loads(z.read('quality_gaps.json'))
    verify()
    report=load(BASE/'support/run_verification.json')
    assert report['integrated_source_preservation']['documents']==qa['reviewed_records']
    assert report['integrated_source_preservation']['events']==qa['events']
    report['worker_state_at_checkpoint']='Assigned January 1–5 work and requested corrections complete; no further packs assigned.'
    report['continuation']='January 1–5 milestone delivered. Resume unreviewed jobs after January 5 only when continuing the larger January–March scope; do not rerun completed packs without a specific correction.'
    save(BASE/'support/run_verification.json',report)
    qa['run_verification']=report
    qa['requested_milestone']['status']='complete_with_disclosed_source_limitations'
    qa['requested_milestone']['completed_at']=datetime.now(timezone.utc).isoformat()
    qa['requested_milestone']['output_sha256']=hashlib.sha256((BASE/'structured_event_reviewed.json').read_bytes()).hexdigest()
    qa['requested_milestone']['completion_definition']='Every saved source revision in this milestone reviewed and assembled; source gaps and temporal contamination remain disclosed, not reconstructed.'
    qa['requested_milestone']['partial_document_ids']=[r['document_id'] for r in selected if r['extraction_meta']['coverage']=='partial']
    gap_by_source={g['source_record_id']:g for g in gaps}
    qa['requested_milestone']['coverage']=dict(Counter(r['extraction_meta']['coverage'] for r in selected))
    qa['requested_milestone']['events']=sum(len(r['events']) for r in selected)
    qa['requested_milestone']['partial_sources']=[dict(document_id=r['document_id'],title=r['document_meta']['title'],
        source_content_gap=gap_by_source[r['source_document']['record_id']]['source_content_gap'])
        for r in selected if r['extraction_meta']['coverage']=='partial']
    qa['requested_milestone']['pit_excluded_document_ids']=[x['document_id'] for x in qa.get('coordinator_review',{}).get('temporal_source_risks',[])]
    save(BASE/'QUALITY_STATUS.json',qa)
    readme=BASE/'README.md';text=readme.read_text(encoding='utf8')
    line=(f"\n**当前里程碑已交付：{m['start']} 至 {m['end']}，{m['source_records']:,} 条原文全部完成审阅与装配。** "
          f"仍有 {len(qa['requested_milestone']['partial_document_ids'])} 条真实来源缺口；"
          "2248134 是后续滚动更新页面，不能视为当日冻结快照，PIT 回测应隔离。"
          "完整原文中的匿名、未给金额或短讯简短本身不是 partial。"
          "源内矛盾、类别/单位表示限制和未统一的跨来源身份详见 QUALITY_STATUS 与支持包。"
          "截至 3 月 30 日的整体任务仍按下文待处理数统计。\n")
    text=text.replace('# 财联社事件提取：进行中','# 财联社事件提取：1 月 1—5 日已交付，后续待处理',1)
    text=text.replace('\n范围：',line+'\n范围：',1)
    readme.write_text(text,encoding='utf8')
    print(json.dumps(qa['requested_milestone'],ensure_ascii=False))

if __name__=='__main__':finalize()
