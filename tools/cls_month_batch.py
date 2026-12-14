"""Pure-candidate, source-pinned batch assembly under the current CLS standard."""
import argparse,json,hashlib
from pathlib import Path
from cls_event_batch import ROOT,load,save
from cls_revision_core import RevisionAssembly,validate
from cls_information_review import build_information,check_manual

WORK=ROOT/'data/structured_events/cls/_work/20260106_20260131_v1'
VERSION='cls-20260106-20260131-v1'

def jobs():return load(WORK/'queue.json')['jobs']
def job_raw(job):
    selected=set(job['record_ids']);return [r for r in load(WORK/'raw'/f"{job['date']}.json") if r['record_id'] in selected]
def read_candidates(path):
    text=path.read_text(encoding='utf8');return json.loads(text) if text.lstrip().startswith('[') else [json.loads(s) for s in text.splitlines() if s.strip()]
def pending(lane=None):return [j for j in jobs() if (lane is None or j['lane']==lane) and not (WORK/'batches'/j['job_id']/'receipt.json').exists()]
def build(jobid,revision=None):
    job=next(j for j in jobs() if j['job_id']==jobid);raw=job_raw(job);byraw={r['record_id']:r for r in raw}
    candidate_path=WORK/'candidates'/f'{jobid}.jsonl';annotations=read_candidates(candidate_path)
    assert len(annotations)==len(raw) and {a['source_record_id'] for a in annotations}==set(byraw),'Every assigned source requires an explicit reviewed annotation'
    allraw={r['record_id']:r for r in load(WORK/'raw'/f"{job['date']}.json")};manual={};excluded=set()
    for a in annotations:
        assert a.get('whole_source_read') is True
        assert a['content_hash']==byraw[a['source_record_id']]['content_hash']['value']
        check_manual(a['information_review'],byraw[a['source_record_id']],allraw)
        manual[a['source_record_id']]=a['information_review']
        if a.get('pit_exclusion'):excluded.add(byraw[a['source_record_id']]['document_id'])
        if any(e['subtype']=='coverage_update' for e in a['events']):assert a.get('taxonomy_fit_gap'),'Narrative fallback requires explicit fit explanation'
    RevisionAssembly.revision=VERSION;RevisionAssembly.build_time=None;a=RevisionAssembly(raw)
    records=[a.record(byraw[x['source_record_id']],x) for x in annotations];a.finalize_actions(records)
    groups=dict(raw_news=raw,structured_event=records,entity=list(a.entities.values()),economic_action=a.actions,event_cluster=a.clusters)
    validation=validate(groups);information=build_information(raw,annotations,records,manual,excluded)
    if revision:assert revision.isalnum() and revision.startswith('v'),'Revision label must be an alphanumeric vN'
    out=WORK/'batch_revisions'/jobid/revision if revision else WORK/'batches'/jobid
    assert not (out/'receipt.json').exists(),'Completed batch is immutable; request a versioned correction'
    for kind,rows in groups.items():save(out/(kind+'.json'),rows)
    save(out/'information_review.json',information);save(out/'gate_audit.json',a.gate);save(out/'channel_audit.json',a.audits)
    gapkeys=['unit_gaps','taxonomy_fit_gap','source_content_gap','extraction_gap','unresolved_candidates','pit_exclusion','context_review']
    save(out/'quality_gaps.json',[dict(source_record_id=x['source_record_id'],**{k:x[k] for k in gapkeys if k in x}) for x in annotations if any(k in x for k in gapkeys)])
    save(out/'validation.json',validation)
    (out/'candidates.jsonl').write_bytes(candidate_path.read_bytes())
    receipt=dict(job_id=jobid,date=job['date'],sources=len(raw),events=sum(len(r['events']) for r in records),
        no_events=sum(not r['events'] for r in records),processed_record_ids=sorted(byraw),pit_excluded_document_ids=sorted(excluded),
        candidate_sha256=hashlib.sha256(candidate_path.read_bytes()).hexdigest(),validation=validation,
        artifacts={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(out.iterdir()) if p.is_file()},available_at=a.now,
        revision=revision or 'v1')
    save(out/'receipt.json',receipt);print(json.dumps(receipt,ensure_ascii=False))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('command',choices=['show','build','pending','status']);p.add_argument('job_id',nargs='?');p.add_argument('--lane',type=int);p.add_argument('--limit',type=int,default=1);p.add_argument('--revision');args=p.parse_args()
    if args.command=='build':build(args.job_id,args.revision)
    elif args.command=='show':
        j=next(j for j in jobs() if j['job_id']==args.job_id);print(json.dumps(dict(job=j,raw=job_raw(j)),ensure_ascii=False,indent=2))
    elif args.command=='pending':print(json.dumps(pending(args.lane)[:args.limit],ensure_ascii=False,indent=2))
    else:
        receipts=[load(p) for p in (WORK/'batches').glob('*/receipt.json')]
        print(json.dumps(dict(total_sources=load(WORK/'queue.json')['source_records'],completed_sources=sum(r['sources'] for r in receipts),completed_batches=len(receipts),pending_batches=len(pending())),ensure_ascii=False))
