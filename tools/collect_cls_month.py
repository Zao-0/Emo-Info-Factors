"""Verified incremental inventory; publish only fully covered publication days."""
import argparse,hashlib,json
from collections import Counter
from datetime import datetime,timezone
from pathlib import Path
from cls_month_batch import WORK,VERSION,jobs,read_candidates
from cls_event_batch import ROOT,load,save
from cls_revision_core import RevisionAssembly,assemble,partition,validate,reconcile
from cls_information_review import build_information

OUT=ROOT/'data/structured_events/cls/releases/20260106_20260131_v1'
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def verified_batches():
    accepted=load(WORK/'accepted_revisions.json') if (WORK/'accepted_revisions.json').exists() else {};out=[];seen=set()
    for job in jobs():
        change=accepted.get(job['job_id']);folder=WORK/change['relative_folder'] if change else WORK/'batches'/job['job_id']
        assert folder.resolve().is_relative_to(WORK.resolve())
        if not (folder/'receipt.json').exists():
            assert not change, 'Accepted revision is missing its receipt'
            continue
        if change:assert digest(folder/'receipt.json')==change['receipt_sha256']
        r=load(folder/'receipt.json');assert r['job_id']==job['job_id'] and r['validation']['status']=='passed'
        assert set(r['processed_record_ids'])==set(job['record_ids']) and r['sources']==len(job['record_ids'])
        assert not set(r['processed_record_ids'])&seen;seen.update(r['processed_record_ids'])
        for name,h in r['artifacts'].items():
            assert (folder/name).resolve().is_relative_to(folder.resolve()), 'Artifact escapes batch directory'
            assert digest(folder/name)==h,(job['job_id'],name)
        candidate=folder/'candidates.jsonl'
        if not candidate.exists():candidate=WORK/'candidates'/f"{job['job_id']}.jsonl"
        assert digest(candidate)==r['candidate_sha256'],'Candidate changed after receipt; use versioned correction'
        out.append((job,folder,r,candidate))
    return out

def status(batches):
    expected=Counter();done=Counter()
    for j in jobs():expected[j['date']]+=len(j['record_ids'])
    for j,_,r,_ in batches:done[j['date']]+=r['sources']
    published=[]
    current_receipts={j['job_id']:digest(folder/'receipt.json') for j,folder,_,_ in batches}
    for day in sorted(expected):
        folder=OUT/'days'/day
        if not (folder/'receipt.json').exists():continue
        receipt=load(folder/'receipt.json')
        assert receipt['date']==day and receipt['sources']==expected[day]==done[day]
        for name,h in receipt['files'].items():
            assert (folder/name).resolve().is_relative_to(folder.resolve())
            assert digest(folder/name)==h, 'Published day changed after receipt'
        for item in load(folder/'support/batch_lineage.json'):
            assert current_receipts[item['job_id']]==item['receipt_sha256'], 'Published day requires a new revision after batch corrections'
        published.append(day)
    complete=bool(expected) and len(published)==len(expected)
    result=dict(revision=VERSION,status='complete' if complete else 'in_progress',scope=['20260106','20260131'],source_records=sum(expected.values()),
        reviewed_sources=sum(done.values()),pending_sources=sum(expected.values())-sum(done.values()),completed_batches=len(batches),total_batches=len(jobs()),
        events_in_verified_batches=sum(r['events'] for _,_,r,_ in batches),
        completed_source_days=[d for d in expected if expected[d]==done[d]],
        published_days=published,
        days=[dict(date=d,source_records=expected[d],reviewed_sources=done[d],pending_sources=expected[d]-done[d]) for d in sorted(expected)],
        completion_definition='Only source-pinned complete batch receipts count. Pending documents are neither no_events nor complete.',
        standards='01C 20260929 facts-first calibration; RC1 frozen; information functions and downstream selection separate.',
        updated_at=datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z'))
    save(OUT/'STATUS.json',result)
    (OUT/'README.md').write_text(f'''# 财联社 2026-01-06—01-31：{'已完成' if complete else '生成中'}

固定范围 {result['source_records']:,} 篇；已逐篇处理并通过批次校验 {result['reviewed_sources']:,} 篇，剩余 {result['pending_sources']:,} 篇。已完成 {len(batches)}/{len(jobs())} 个批次。完整覆盖自然日见 STATUS.json，未完成日期不冒充正式逐日交付。

已正式发布日期：{'、'.join(published) if published else '暂无'}。主数据位于 days/YYYYMMDD/data/structured_events_YYYYMMDD.json；配套的 support 和 audit 用于来源追溯、同动作关联、缺口与隔离记录核验。

原始来源与1月1—5日历史发布保持不变。工作候选和回执位于 ../../_work/20260106_20260131_v1/；这里只发布覆盖完整并通过闭包校验的逐日版本。源内损坏、表示缺口与滚动修订风险分别披露；来源事件数不等于独立经济冲击数。
''',encoding='utf8')
    return result

def publish_day(day,batches):
    selected=[x for x in batches if x[0]['date']==day];source=load(WORK/'raw'/f'{day}.json')
    assert sum(r['sources'] for _,_,r,_ in selected)==len(source),'Cannot publish an incomplete day'
    target=OUT/'days'/day;assert not (target/'receipt.json').exists(),'Published day is immutable'
    annotations=[a for _,_,_,p in selected for a in read_candidates(p)];old=json.loads(json.dumps(annotations))
    by_source={r['record_id']:r for r in source}
    assert len(annotations)==len(source) and {a['source_record_id'] for a in annotations}==set(by_source), 'Daily source identity coverage mismatch'
    assert all(a['content_hash']==by_source[a['source_record_id']]['content_hash']['value'] for a in annotations), 'Daily raw snapshot hash mismatch'
    reviews_path=WORK/'reviews'/f'{day}_cross_source.json';reviews=load(reviews_path) if reviews_path.exists() else []
    annotations,episodes,review_audit=reconcile(annotations,source,old,reviews)
    assert all(r['status']=='applied' for r in review_audit),'Stale cross-source review requires repair'
    now=datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z');RevisionAssembly.revision=VERSION
    groups,gates,channels=assemble(source,annotations,episodes,now)
    event_lookup={e['event_id']:e for record in groups['structured_event'] for e in record['events']}
    for review in review_audit:
        if review['kind']=='same_action':
            action_ids={event_lookup[m['event_id']]['economic_action_id'] for m in review['members']}
            assert len(action_ids)==1, 'Reviewed same-action members still differ in actor/object/type'
            review['economic_action_id']=next(iter(action_ids))
    byraw={r['record_id']:r for r in source};excluded={byraw[a['source_record_id']]['document_id'] for a in annotations if a.get('pit_exclusion')}
    validations={'all':validate(groups)};safe=partition(groups,excluded);validations['consumer']=validate(safe)
    quarantine=partition(groups,{r['document_id'] for r in source}-excluded) if excluded else None
    if quarantine:validations['quarantine']=validate(quarantine)
    info=build_information(source,annotations,groups['structured_event'],{a['source_record_id']:a['information_review'] for a in annotations},excluded)
    save(target/'data'/f'structured_events_{day}.json',safe['structured_event'])
    for k,rows in safe.items():
        if k!='structured_event':save(target/'support'/(k+'.json'),rows)
    if quarantine:
        for k,rows in quarantine.items():save(target/'audit/quarantine'/(k+'.json'),rows)
    save(target/'support/candidates.json',annotations);save(target/'support/information_review.json',info)
    save(target/'audit/gate_audit.json',gates);save(target/'audit/channel_audit.json',channels)
    save(target/'audit/cross_source_review.json',review_audit);save(target/'audit/validation.json',validations)
    gapkeys=['unit_gaps','taxonomy_fit_gap','source_content_gap','extraction_gap','unresolved_candidates','pit_exclusion','context_review']
    save(target/'audit/quality_gaps.json',[dict(source_record_id=a['source_record_id'],**{k:a[k] for k in gapkeys if k in a}) for a in annotations if any(k in a for k in gapkeys)])
    save(target/'support/cross_source_review_input.json',reviews)
    save(target/'support/batch_lineage.json',[dict(job_id=j['job_id'],receipt_sha256=digest(folder/'receipt.json'),candidate_sha256=digest(candidate),revision=r.get('revision','v1')) for j,folder,r,candidate in selected])
    save(target/'audit/pit_exclusions.json',[dict(document_id=byraw[a['source_record_id']]['document_id'],source_record_id=a['source_record_id'],reason=a['pit_exclusion']) for a in annotations if a.get('pit_exclusion')])
    (target/'README.md').write_text(f'''# 财联社 {day} structured events

按北京时间自然发布日归档，共核对 {len(source)} 条保存来源。主数据保留 {len(safe['structured_event'])} 条来源记录、{sum(len(r['events']) for r in safe['structured_event'])} 条来源事件；另有 {len(excluded)} 条来源因时点完整性问题隔离于 audit/quarantine。

主文件：data/structured_events_{day}.json。相同动作的多条来源通过 economic_action_id 关联，不删除原文证据或改写较早来源的已知时间。不同动作组成的相关报道保留 event_episode；未审定关系仍为暂定身份。

support 保存原始来源、实体、动作、候选和逐来源信息复核；audit 保存渠道判断、缺口、跨来源审定、隔离理由和校验结果。complete 指已提取保存文本中的完整信息，不代表外部事实已获独立认证。正文不可读但标题含明确事实的记录保留 partial；无事件和待处理来源分别计数。
''',encoding='utf8')
    save(target/'receipt.json',dict(date=day,sources=len(source),published_sources=len(safe['structured_event']),events=sum(len(r['events']) for r in safe['structured_event']),
        quarantined_sources=len(excluded),no_events=sum(not r['events'] for r in safe['structured_event']),
        coverage_counts=dict(Counter(a.get('coverage','complete' if a['events'] else 'no_events') for a in annotations)),
        source_coverage_complete=True,cross_source_review='explicit reviewed links only; unlinked identities remain provisional',available_at=now,validation=validations,
        files={p.relative_to(target).as_posix():digest(p) for p in target.rglob('*') if p.is_file()}))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--publish-day');args=p.parse_args();batches=verified_batches()
    if args.publish_day:publish_day(args.publish_day,batches)
    result=status(batches);print(json.dumps({k:v for k,v in result.items() if k!='days'},ensure_ascii=False))
