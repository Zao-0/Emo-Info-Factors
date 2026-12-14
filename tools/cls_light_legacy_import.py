"""Read-only legacy CLS selection and lossless event projection.

Writes only its three exclusive worker artifacts. It does not run extraction or
grant semantic approval. Version selection follows explicit release/accepted
receipts, never modification times or review fragments.
"""
from collections import Counter
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'data/structured_events/cls'
WORK = BASE / '_work/20260106_20260131_v1'
OUT = BASE / 'light_20261020/workers'
MAIN = OUT / 'legacy_import.jsonl'
QUARANTINE = OUT / 'legacy_import_quarantine.jsonl'
MANIFEST = OUT / 'legacy_import_manifest.json'


def read(p):
    return json.loads(p.read_text(encoding='utf-8-sig'))


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def relative(p):
    return p.relative_to(ROOT).as_posix()


def write_json(p, value):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')


def main():
    input_hashes, selections, skipped, selected = {}, [], [], []

    def pinned(path, expected=None):
        actual = digest(path)
        assert expected is None or expected == actual, (str(path), 'receipt hash mismatch')
        input_hashes[relative(path)] = actual
        return read(path)

    def add_records(path, raws, pits, selection):
        byid = {r['record_id']: r for r in raws}
        for record in pinned(path):
            rid = record['source_document']['record_id']
            assert rid in byid, (str(path), rid, 'raw reference missing')
            raw = byid[rid]
            assert raw['document_id'] == record['document_id']
            selected.append((record, raw, path, pits.get(record['document_id']), selection))

    # Authoritative revision, not the superseded through_20260330 export.
    rev = BASE / 'revisions/20260101_20260105_v2'
    manifest = pinned(rev / 'manifest.json')
    for name, h in manifest['files'].items():
        assert digest(rev / name) == h, (name, 'v2 release changed')
    pits = {x['document_id']: x['reason'] for x in pinned(rev / 'audit/pit_exclusions.json')['excluded_sources']}
    for name in manifest['data_files']:
        day = Path(name).stem[-8:]
        add_records(rev / name, pinned(rev / 'support/raw_news' / (day + '.json')), pits, 'jan01_05_revision_v2')
    add_records(rev / 'audit/quarantine/structured_event.json', pinned(rev / 'audit/quarantine/raw_news.json'), pits, 'jan01_05_revision_v2_quarantine')
    selections.append({'selection': 'jan01_05_revision_v2', 'manifest': relative(rev / 'manifest.json'), 'source_scope': manifest['scope']})

    releases = BASE / 'releases/20260106_20260131_v1/days'
    for day in ['20260106', '20260107', '20260108', '20260109', '20260110']:
        folder = releases / day
        receipt = pinned(folder / 'receipt.json')
        assert receipt['source_coverage_complete'] and receipt['validation']['consumer']['status'] == 'passed'
        for name, h in receipt['files'].items():
            assert digest(folder / name) == h, (day, name, 'day release changed')
        pits = {x['document_id']: x['reason'] for x in pinned(folder / 'audit/pit_exclusions.json')}
        add_records(folder / 'data' / f'structured_events_{day}.json', pinned(folder / 'support/raw_news.json'), pits, 'published_day_' + day)
        if pits:
            add_records(folder / 'audit/quarantine/structured_event.json', pinned(folder / 'audit/quarantine/raw_news.json'), pits, 'published_day_' + day + '_quarantine')
        selections.append({'selection': 'published_day_' + day, 'receipt': relative(folder / 'receipt.json'), 'sources': receipt['sources']})

    # A selected revision wins; otherwise the explicitly successful base batch
    # is the default under the existing collect_cls_month selection contract.
    accepted = pinned(WORK / 'accepted_revisions.json')
    queue = pinned(WORK / 'queue.json')
    for job in queue['jobs']:
        if job['date'] not in ['20260111', '20260112']:
            continue
        jid = job['job_id']
        choice = accepted.get(jid)
        folder = WORK / choice['relative_folder'] if choice else WORK / 'batches' / jid
        receipt_path = folder / 'receipt.json'
        if not receipt_path.exists():
            skipped.append({'job_id': jid, 'reason': 'no_successful_selected_receipt; review fragments or draft candidates are not importable'})
            continue
        receipt = pinned(receipt_path, choice.get('receipt_sha256') if choice else None)
        assert receipt['validation']['status'] == 'passed'
        assert set(receipt['processed_record_ids']) == set(job['record_ids'])
        for name, h in receipt['artifacts'].items():
            assert digest(folder / name) == h, (jid, name, 'batch artifact changed')
        candidate = folder / 'candidates.jsonl'
        if not candidate.exists():
            candidate = WORK / 'candidates' / (jid + '.jsonl')
        assert digest(candidate) == receipt['candidate_sha256']
        input_hashes[relative(candidate)] = digest(candidate)
        annotations = [json.loads(s) for s in candidate.read_text(encoding='utf-8-sig').splitlines() if s.strip()]
        raws = pinned(folder / 'raw_news.json')
        byid = {r['record_id']: r for r in raws}
        pits = {byid[a['source_record_id']]['document_id']: a['pit_exclusion'] for a in annotations if a.get('pit_exclusion')}
        assert set(pits) == set(receipt.get('pit_excluded_document_ids', []))
        add_records(folder / 'structured_event.json', raws, pits, 'selected_batch_' + jid)
        selections.append({'selection': jid, 'receipt': relative(receipt_path), 'selector': 'accepted_revisions.json' if choice else 'successful_base_receipt_per_existing_selection_contract', 'candidate': relative(candidate), 'sources': receipt['sources']})

    source_ids = [raw['record_id'] for _, raw, _, _, _ in selected]
    assert len(source_ids) == len(set(source_ids)), 'Selected sources overlap'
    # Verify against the local saved corpus as well as each origin's frozen raw.
    wanted = set(source_ids)
    native = {}
    for kind in ['article', 'tele']:
        for day in range(1, 13):
            path = ROOT / 'data/raw_news/cls' / f'{kind}_202601{day:02d}.json'
            if path.exists():
                for row in pinned(path):
                    if row['record_id'] in wanted:
                        native.setdefault(row['record_id'], []).append((row, path))

    counts = Counter()
    mismatches, main_rows, quarantine_rows = [], [], []
    for original, raw, path, pit_reason, selection in selected:
        rid = raw['record_id']
        h = raw['content_hash']['value']
        assert hashlib.sha256((raw.get('body') or '').encode('utf-8')).hexdigest() == h
        matched = [(x, p) for x, p in native.get(rid, []) if x['document_id'] == raw['document_id'] and x['content_hash']['value'] == h and hashlib.sha256((x.get('body') or '').encode('utf-8')).hexdigest() == h]
        if not matched:
            mismatches.append({'source_record_id': rid, 'source_document_id': raw['document_id'], 'expected_content_hash': h, 'available_content_hashes': sorted({x['content_hash']['value'] for x, _ in native.get(rid, [])}), 'reason': 'No exact record_id+document_id+saved-body hash match in local article/tele files'})
        events = original['events']
        row = {
            'source_record_id': rid, 'source_document_id': raw['document_id'], 'content_hash': h,
            'review_basis': 'legacy_reuse_not_reread', 'legacy_unreviewed': True,
            'origin_file': relative(path), 'original_record_id': original['record_id'],
            'events': events, 'evidence': original.get('evidence', []),
            'known_pit_exclusion': pit_reason is not None, 'pit_reason': pit_reason,
            'source_published_at': raw['published_at_utc'],
            'source_first_received_at': raw.get('first_received_at'),
            'revision_observed_at': raw.get('retrieved_at_utc'),
            'original_availability': original.get('availability'),
            'decision': 'retain' if events else 'hold',
            'reason': 'legacy_reuse_not_reread' if events else 'historical_no_events_not_rereviewed',
        }
        counts['selected_sources'] += 1
        counts['original_events'] += len(events)
        counts[selection.split('_quarantine')[0] + '_sources'] += 1
        if pit_reason is not None or not matched:
            held = dict(row, decision='hold', reason='known_pit_exclusion' if pit_reason is not None else 'legacy_raw_hash_mismatch', raw_source_record=raw)
            quarantine_rows.append(held)
            row = dict(row, events=[], evidence=[], decision='hold', reason=held['reason'], quarantine_pointer={'path': relative(QUARANTINE), 'source_record_id': rid})
            counts['quarantined_sources'] += 1
            counts['quarantined_events'] += len(events)
            if pit_reason is not None:
                counts['known_pit_sources'] += 1
        elif events:
            counts['retained_sources'] += 1
            counts['default_events'] += len(events)
        else:
            counts['historical_no_events_holds'] += 1
        main_rows.append(row)

    base_manifest = {
        'status': 'planned_verified_selection', 'review_basis': 'legacy_reuse_not_reread',
        'scope': ['20260101', '20260112'], 'counts': dict(counts),
        'selected_origins': selections, 'not_imported_jobs': skipped, 'raw_hash_mismatches': mismatches,
        'selection_policy': 'v2 Jan1–5; published Jan6–10; explicit accepted revision or successful base receipt Jan11–12. No mtime inference and no reviews fragments.',
        'semantic_policy': 'Every reused row remains legacy_unreviewed. Original no_events become holds; they are not certified negatives. Events are projected intact with original IDs, participants, action, status, measurements, channels and evidence.',
        'pit_policy': 'Main file holds only empty-event pointers for known PIT/mismatched sources. Their complete original events/evidence and raw source records are physically in the quarantine file; no quarantine events are default events.',
        'paths': {'default_candidates': relative(MAIN), 'quarantine': relative(QUARANTINE)},
        'input_sha256': input_hashes,
    }
    write_json(MANIFEST, base_manifest)
    print(json.dumps({'stage': 'manifest_selection_written', 'counts': dict(counts), 'raw_hash_mismatches': len(mismatches)}, ensure_ascii=False), flush=True)
    MAIN.write_text(''.join(json.dumps(r, ensure_ascii=False, separators=(',', ':'), allow_nan=False) + '\n' for r in main_rows), encoding='utf-8')
    QUARANTINE.write_text(''.join(json.dumps(r, ensure_ascii=False, separators=(',', ':'), allow_nan=False) + '\n' for r in quarantine_rows), encoding='utf-8')
    assert all(digest(ROOT / p) == h for p, h in input_hashes.items()), 'An origin changed during projection'
    base_manifest.update(status='built_verified', output_sha256={relative(MAIN): digest(MAIN), relative(QUARANTINE): digest(QUARANTINE)})
    write_json(MANIFEST, base_manifest)
    print(json.dumps({'stage': 'built_verified', 'sources': len(main_rows), 'quarantined_sources': len(quarantine_rows), 'default_events': counts['default_events']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
