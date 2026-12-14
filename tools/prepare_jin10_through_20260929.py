"""Freeze saved, uncovered Jin10 documents; no semantic extraction is performed."""
from collections import defaultdict, Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
import hashlib, json, zipfile

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'data/structured_events/jin10/_work/through_20260929_v1'
CUTOFF = '2026-09-30T00:00:00+08:00'
BASELINES = ['20260915/structured_event_20260915_v2.json',
             '20260916/structured_event_20260916_v3.json']

def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def save(p, value):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', encoding='utf8')
def load(p): return json.loads(p.read_text(encoding='utf8'))

def main():
    assert not (WORK/'queue.json').exists(), 'Scope already frozen; do not overwrite'
    covered = {}; baseline = []
    for name in BASELINES:
        p=ROOT/'data/structured_events/jin10'/name
        records=load(p)
        baseline.append(dict(file=str(p.relative_to(ROOT)),sha256=sha(p),records=len(records)))
        for r in records:
            assert r['document_id'] not in covered
            covered[r['document_id']]=r['source_document']['record_id']
    cutoff=datetime.fromisoformat(CUTOFF)
    originals={}; origins={}; allrows={}; after=[]; byday=defaultdict(list); old_pin_differences=[]; hash_anomalies=[]
    for p in sorted((ROOT/'data/raw_news/jin10').glob('*.json')):
        if p.name.split('_')[0] not in {'flash','news'}: continue
        originals[str(p.relative_to(ROOT))]=sha(p)
        for r in load(p):
            pub=datetime.fromisoformat(r['published_at_bjt'])
            if pub>=cutoff:
                after.append(r['record_id']); continue
            assert r['record_id'] not in allrows, ('duplicate record',r['record_id'])
            allrows[r['record_id']]=r
            if r['document_id'] in covered:
                if covered[r['document_id']]!=r['record_id']:
                    old_pin_differences.append(dict(document_id=r['document_id'],old_source_record_id=covered[r['document_id']],current_source_record_id=r['record_id'],current_content_hash=r['content_hash']['value']))
                continue
            field='body' if r['content_hash']['basis']=='body_utf8' else 'headline'
            actual=hashlib.sha256(r[field].encode('utf8')).hexdigest()
            if actual!=r['content_hash']['value']:
                hash_anomalies.append(dict(source_record_id=r['record_id'],field=field,declared=r['content_hash']['value'],computed=actual,status='source_integrity_review_required'))
            label=(pub+timedelta(hours=12)).strftime('%Y%m%d')
            byday[label].append(r)
            origins[r['record_id']]=p.name.split('_')[0]
    assert len(origins)==9996, 'Inventory changed; reconcile before freezing'
    WORK.mkdir(parents=True,exist_ok=True)
    snapshot=WORK/'input_snapshot.zip'
    with zipfile.ZipFile(snapshot,'w',zipfile.ZIP_DEFLATED) as z:
        for name in originals:z.write(ROOT/name,name)
        for b in baseline:z.write(ROOT/b['file'],b['file'])
    jobs=[]; days=[]; raw_hashes={}; n=0
    for day,rows in sorted(byday.items()):
        rows.sort(key=lambda r:(r['published_at_utc'],r['document_id']))
        path=WORK/'raw'/f'{day}.json';save(path,rows);raw_hashes[day]=sha(path)
        chunks=[]; chunk=[]; size=0
        for r in rows:
            chars=len(r.get('body') or r['headline'])
            if chunk and (len(chunk)>=25 or size+chars>11000):
                chunks.append(chunk);chunk=[];size=0
            chunk.append(r);size+=chars
        if chunk:chunks.append(chunk)
        for chunk in chunks:
            n+=1
            jobs.append(dict(job_id=f'jin10_{day}_{n:05d}',date=day,lane=(n-1)%3,
                record_ids=[r['record_id'] for r in chunk],characters=sum(len(r.get('body') or r['headline']) for r in chunk)))
        days.append(dict(date=day,records=len(rows),jobs=len(chunks),first_publication=rows[0]['published_at_bjt'],last_publication=rows[-1]['published_at_bjt'],
            window_start=(datetime.strptime(day,'%Y%m%d').replace(tzinfo=timezone(timedelta(hours=8))) - timedelta(hours=12)).isoformat(),
            window_end=(datetime.strptime(day,'%Y%m%d').replace(tzinfo=timezone(timedelta(hours=8)))+timedelta(hours=12)).isoformat(),
            coverage_claim='saved_documents_only; collection gaps and cutoff do not imply complete feed coverage'))
    queue=dict(version='jin10-through-20260929-v1',created_at=datetime.now(timezone.utc).isoformat(),cutoff_exclusive=CUTOFF,
        grouping='calendar noon-to-noon windows, as original Jin10 tests; market_day_labels retained separately',
        source_records=len(origins),jobs=jobs,days=days,origins=origins,raw_sha256=raw_hashes,input_snapshot_sha256=sha(snapshot),
        original_files=originals,baselines=baseline,baseline_document_ids=sorted(covered),baseline_pin_differences=old_pin_differences,source_hash_anomalies=hash_anomalies,
        excluded_after_cutoff_records=len(after),reviewer_configuration=dict(model='gpt-5.6-sol',reasoning_effort='high'),
        time_policy='original snapshot preserved; separate publication-time reconstruction does not verify historical body availability')
    save(WORK/'queue.json',queue)
    save(WORK/'status.json',dict(source_records=len(origins),reviewed_sources=0,completed_batches=0,total_batches=len(jobs),state='in_progress'))
    print(json.dumps(dict(sources=len(origins),jobs=len(jobs),days=days),ensure_ascii=False))

if __name__=='__main__':main()
