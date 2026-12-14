"""Consolidate saved, reviewed Jin10 outputs without making semantic decisions.

Work partitions follow input filenames. Delivery retains the project's calendar
noon-to-noon windows. Unfinished sources are explicitly pending, never no_events.
"""
try:
    from workspace_paths import workspace_path
except ModuleNotFoundError:
    from _workspace import workspace_path
import json
import hashlib
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import zipfile
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from schema_validation.validate import SchemaSuite

WORK = ROOT / 'data/structured_events/jin10/light_20261019'


def read(p):
    return json.loads(Path(p).read_text(encoding='utf-8-sig'))


def write(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')


def source_key(rid, published):
    return rid + '|' + datetime.fromisoformat(published.replace('Z', '+00:00')).isoformat()


def main():
    raw = {}
    for p in (ROOT / 'data/raw_news/jin10').glob('*.json'):
        if p.name.startswith(('flash_', 'news_')):
            for r in read(p):
                k = source_key(r['record_id'], r['published_at_utc'])
                assert k not in raw
                raw[k] = r
    accounted, records, dependency_paths = {}, {}, set()
    cache = {}
    with zipfile.ZipFile(workspace_path('releases/jin10_completed_events_review_20261013.zip', root=ROOT)) as z:
        for path in sorted(WORK.glob('202*/legacy_reuse_index.json')):
            for entry in read(path):
                rid = source_key(entry['source_record_id'], entry['published_at'])
                assert raw[rid]['content_hash']['value'] == entry['content_hash']
                record = None
                if entry.get('structured_record_id'):
                    if entry.get('origin_zip'):
                        origin = entry['origin_zip'] + '#' + entry['main_entry']
                        if origin not in cache:
                            cache[origin] = {v['record_id']: v for v in json.loads(z.read(entry['main_entry']))}
                        dependency_paths.add(entry['origin_zip'])
                    else:
                        origin = str(Path(entry['origin_directory']) / entry.get('main_filename', 'structured_event.json'))
                        if origin not in cache:
                            cache[origin] = {v['record_id']: v for v in read(ROOT / origin)}
                        dependency_paths.add(entry['origin_directory'])
                    record = cache[origin][entry['structured_record_id']]
                records[rid] = record
                accounted[rid] = dict(entry, decision=('retain' if record and record['events'] else
                    'exclude' if record else 'prior_sidecar'), support_reference=str(path.relative_to(ROOT)))
    # A validated new/direct batch takes precedence over inherited records for
    # exactly the same saved ID. Two distinct new batches cannot silently overlap.
    new_seen = set()
    for p in sorted(WORK.glob('202*/batches/*/manifest.json')):
        manifest = read(p)
        if manifest.get('status') != 'validated':
            continue
        folder = p.parent
        ledger = read(folder / 'source_dispositions.json')
        reconstruction = read(folder / 'support/source_reconstruction.json')
        public_to_original = {v['public_view_record_id']: v['original_record_id'] for v in reconstruction}
        main_by_id = {public_to_original[v['source_document']['record_id']]: v for v in read(folder / 'structured_event.json')}
        dependency_paths.add(str(folder.relative_to(ROOT)))
        for row in ledger:
            original_id = row['source_record_id']
            rid = source_key(original_id, row['published_at'])
            assert rid in raw and rid not in new_seen, 'Overlapping new batches: ' + rid
            assert raw[rid]['content_hash']['value'] == row['content_hash']
            new_seen.add(rid)
            accounted[rid] = dict(row, support_reference=str(folder.relative_to(ROOT)),
                                  held_reference=str((folder / 'held_candidates.json').relative_to(ROOT)))
            records[rid] = main_by_id.get(original_id)
    windows, ledgers = defaultdict(list), defaultdict(list)
    suite = SchemaSuite(ROOT)
    # Exact-content cache only: schema or validator changes invalidate it.
    # This avoids repeatedly validating unchanged inherited releases while
    # independently authored batches are still arriving.
    signature = hashlib.sha256()
    for p in sorted(list((workspace_path('schemas', root=ROOT)).glob('*.json')) +
                    list((workspace_path('ontology/v1/schemas', root=ROOT)).glob('*.json')) +
                    [ROOT / 'schema_validation/validate.py']):
        signature.update(str(p.relative_to(ROOT)).encode())
        signature.update(p.read_bytes())
    contract_hash = signature.hexdigest()
    cache_path = WORK / 'audit/record_validation_cache.json'
    prior_cache = read(cache_path) if cache_path.exists() else {}
    validated_hashes = set(prior_cache.get('record_hashes', [])) if prior_cache.get('contract_hash') == contract_hash else set()
    reused_validation = 0
    checked = set()
    for rid, source in sorted(raw.items(), key=lambda item: (item[1]['published_at_utc'], item[0])):
        pub = datetime.fromisoformat(source['published_at_utc'].replace('Z', '+00:00')).astimezone(ZoneInfo('Asia/Shanghai'))
        window = (pub + timedelta(hours=12)).strftime('%Y%m%d')
        row = accounted.get(rid, {'decision': 'pending', 'review_basis': 'not_yet_processed'})
        record = records.get(rid)
        if record:
            if record['record_id'] not in checked:
                record_hash = hashlib.sha256(json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()).hexdigest()
                if record_hash not in validated_hashes:
                    suite.validate('structured_event', record)
                    validated_hashes.add(record_hash)
                else:
                    reused_validation += 1
                checked.add(record['record_id'])
                windows[window].append(record)
                if len(checked) % 2000 == 0:
                    print(json.dumps({'records_checked': len(checked), 'exact_validation_cache_hits': reused_validation}), flush=True)
            row = dict(row, structured_record_id=record['record_id'], source_event_count=len(record['events']))
        ledgers[window].append({'saved_source_record_id': source['record_id'], 'source_instance_key': rid, 'saved_document_id': source['document_id'],
            'published_at': source['published_at_utc'], 'content_hash': source['content_hash']['value'], **row})
    out = WORK / 'delivery'
    write(cache_path, {'contract_hash': contract_hash, 'record_hashes': sorted(validated_hashes)})
    summaries = []
    decision_totals = Counter()
    for day in sorted(ledgers):
        rows = ledgers[day]
        counts = Counter(r['decision'] for r in rows)
        decision_totals.update(counts)
        write(out / f'structured_event_{day}_v2.json', windows[day])
        write(out / 'support' / f'source_dispositions_{day}.json', rows)
        summaries.append({'delivery_window': day, 'saved_sources': len(rows), 'decisions': dict(counts),
            'main_sources': len(windows[day]), 'source_events': sum(len(r['events']) for r in windows[day]),
            'input_sources_accounted': counts['pending'] == 0})
    write(out / 'manifest.json', {'status': 'complete' if len(accounted) == len(raw) else 'in_progress',
        'built_at': datetime.now(timezone.utc).isoformat(),
        'policy': 'source_faithful_light_edit', 'grouping': 'calendar noon-to-noon Asia/Shanghai, original convention',
        'saved_sources': len(raw), 'accounted_sources': len(accounted), 'pending_sources': len(raw) - len(accounted),
        'latest_saved_publication': max(datetime.fromisoformat(r['published_at_utc'].replace('Z', '+00:00')) for r in raw.values()).isoformat(),
        'source_decision_totals': dict(decision_totals),
        'source_event_total': sum(len(r['events']) for rows in windows.values() for r in rows),
        'missing_input_dates_not_backfilled': read(WORK / 'run_scope.json')['missing_input_dates_not_backfilled'],
        'external_enrichment': False, 'new_semantic_review_of_inherited_records': False,
        'record_schema_validation': 'passed', 'records_checked': len(checked),
        'exact_content_validation_cache_hits': reused_validation,
        'closed_bundle_validation': 'Inherited releases and new batches retain their own validation; this is an indexed view.',
        'dependency_locations': sorted(dependency_paths), 'windows': summaries,
        'held_policy': 'See source disposition and linked candidates; absent RC1 records are not no_events.',
        'collection_completeness': 'Not asserted. Only currently saved raw files are in scope.'})
    print(json.dumps({'saved': len(raw), 'accounted': len(accounted), 'pending': len(raw)-len(accounted),
                      'main_sources': len(checked), 'source_events': sum(len(r['events']) for rows in windows.values() for r in rows)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
