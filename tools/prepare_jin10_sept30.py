"""Freeze the explicitly requested Sept 30 extension without changing old pins."""
from collections import defaultdict
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'data/structured_events/jin10/_work/through_20260929_v1'
WORK = ROOT / 'data/structured_events/jin10/_work/through_20260930_delta_v2'
VERSION = 'jin10-sep30-supplement-v2'
START = '2026-09-30T00:00:00+08:00'
CUTOFF = '2026-10-01T00:00:00+08:00'

def load(p): return json.loads(p.read_text(encoding='utf8'))
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def save(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + '\n', encoding='utf8')

def main():
    assert not (WORK / 'queue.json').exists(), 'Supplement already frozen'
    base = load(BASE / 'queue.json')
    previous = {r['record_id']: r for day in base['raw_sha256']
                for r in load(BASE / 'raw' / f'{day}.json')}
    now = datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')
    files = [ROOT / 'data/raw_news/jin10' / f'{ch}_20260930.json' for ch in ['flash', 'news']]
    originals = {p.relative_to(ROOT).as_posix(): sha(p) for p in files}
    byday = defaultdict(list)
    origins = {}
    revisions = []
    start, end = datetime.fromisoformat(START), datetime.fromisoformat(CUTOFF)
    for p in files:
        for original in load(p):
            pub = datetime.fromisoformat(original['published_at_bjt'])
            assert start <= pub < end, 'Unexpected date in supplemental daily input'
            row = deepcopy(original)
            field = row['content_hash']['basis'].removesuffix('_utf8')
            assert hashlib.sha256(row[field].encode('utf8')).hexdigest() == row['content_hash']['value']
            if row['record_id'] in previous:
                prior = previous[row['record_id']]
                assert prior['document_id'] == row['document_id']
                assert prior['content_hash'] == row['content_hash'], 'Changed content needs explicit review'
                old_id = row['record_id']
                digest = hashlib.sha256(json.dumps(original, sort_keys=True, ensure_ascii=False).encode('utf8')).hexdigest()
                row['record_id'] = 'rec_' + hashlib.sha256((VERSION + digest).encode()).hexdigest()[:24]
                row['recorded_at'] = now
                row['availability']['available_at'] = now
                row['revision_of'] = {'document_id': row['document_id'], 'record_id': old_id}
                row['supersedes_record_id'] = old_id
                revisions.append({'original_record_id': old_id, 'effective_record_id': row['record_id'],
                    'document_id': row['document_id'], 'original_envelope_sha256': digest,
                    'prior_publication': prior['published_at_bjt'], 'saved_publication': original['published_at_bjt'],
                    'content_sha256': row['content_hash']['value'],
                    'reason': 'Same raw record ID reused with a different saved publication/collection envelope. Preserve both; fresh immutable revision ID, no text repair or asserted publication-date correction.',
                    'source_content_gap': not bool(original.get('body'))})
            assert row['record_id'] not in origins
            origins[row['record_id']] = p.name.split('_')[0]
            byday[(pub + timedelta(hours=12)).strftime('%Y%m%d')].append(row)
    assert len(origins) == 1162 and len(revisions) == 1, 'Reconcile changed extension inventory'
    WORK.mkdir(parents=True, exist_ok=True)
    snapshot = WORK / 'input_snapshot.zip'
    with zipfile.ZipFile(snapshot, 'w', zipfile.ZIP_DEFLATED) as z:
        for name in originals: z.write(ROOT / name, name)
        z.write(BASE / 'queue.json', (BASE / 'queue.json').relative_to(ROOT).as_posix())
    n = len(base['jobs'])
    jobs, days, raw_hashes = [], [], {}
    for day, rows in sorted(byday.items()):
        rows.sort(key=lambda r: (r['published_at_utc'], r['document_id']))
        path = WORK / 'raw' / f'{day}.json'
        save(path, rows)
        raw_hashes[day] = sha(path)
        chunks, chunk, size = [], [], 0
        for row in rows:
            count = len(row.get('body') or row['headline'])
            if chunk and (len(chunk) >= 25 or size + count > 11000):
                chunks.append(chunk); chunk, size = [], 0
            chunk.append(row); size += count
        if chunk: chunks.append(chunk)
        for chunk in chunks:
            n += 1
            jobs.append({'job_id': f'jin10_{day}_{n:05d}', 'date': day, 'lane': (n - 1) % 3,
                         'record_ids': [r['record_id'] for r in chunk],
                         'characters': sum(len(r.get('body') or r['headline']) for r in chunk)})
        center = datetime.strptime(day, '%Y%m%d').replace(tzinfo=timezone(timedelta(hours=8)))
        days.append({'date': day, 'records': len(rows), 'jobs': len(chunks),
                     'first_publication': rows[0]['published_at_bjt'], 'last_publication': rows[-1]['published_at_bjt'],
                     'window_start': (center - timedelta(hours=12)).isoformat(),
                     'window_end': (center + timedelta(hours=12)).isoformat(),
                     'coverage_claim': 'saved_documents_only; supplement starts at Sept30 midnight; Oct1-labelled window ends at the Sept30 cutoff'})
    queue = {'version': VERSION, 'created_at': now, 'start_inclusive': START, 'cutoff_exclusive': CUTOFF,
             'source_records': len(origins), 'jobs': jobs, 'days': days, 'origins': origins,
             'raw_sha256': raw_hashes, 'input_snapshot_sha256': sha(snapshot), 'original_files': originals,
             'baselines': [{'file': (BASE / 'queue.json').relative_to(ROOT).as_posix(), 'sha256': sha(BASE / 'queue.json')}],
             'source_hash_anomalies': [], 'source_envelope_revisions': revisions,
             'reviewer_configuration': {'model': 'gpt-6-sol', 'reasoning_effort': 'high'},
             'grouping': 'Same noon-to-noon windows as base scope; Sept30 window requires both scopes; Oct1 is Sept30 afternoon tail only.'}
    save(WORK / 'queue.json', queue)
    save(WORK / 'coordinator_acceptance.json', {'jobs': {}})
    save(WORK / 'status.json', {'source_records': len(origins), 'total_batches': len(jobs),
                              'semantically_accepted_sources': 0, 'delivery_version': 'v2', 'state': 'in_progress'})
    print(json.dumps({'sources': len(origins), 'jobs': len(jobs), 'first_job': jobs[0]['job_id'],
                      'last_job': jobs[-1]['job_id'], 'days': days, 'envelope_revisions': revisions}, ensure_ascii=False))

if __name__ == '__main__': main()
