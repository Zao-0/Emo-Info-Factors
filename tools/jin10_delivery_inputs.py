"""Join immutable input scopes without changing their receipt bindings."""
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json
import zipfile

import jin10_batch as batch
from jin10_source_overlay import resolve
from prepare_jin10_sept30 import WORK as DELTA_WORK, VERSION as DELTA_VERSION

BASE_WORK = batch.WORK
BASE_VERSION = batch.VERSION


@contextmanager
def scope(work, version):
    """Batch verification is synchronous and process-local; always restore it."""
    previous = batch.WORK, batch.VERSION
    batch.WORK, batch.VERSION = work, version
    try:
        yield
    finally:
        batch.WORK, batch.VERSION = previous


def frozen_scopes():
    result = []
    for work, version in [(BASE_WORK, BASE_VERSION), (DELTA_WORK, DELTA_VERSION)]:
        with scope(work, version):
            result.append((work, batch.read_queue()))
    return result


def window_inputs(day, *, require_accepted=True):
    """Read both parts of Sep30; reject incomplete acceptance or changed pins."""
    result = dict(raw=[], original_raw=[], channels={}, source_revision_bindings=[],
                  source_envelope_revisions=[], original_revision_envelopes=[],
                  candidates=[], receipts=[], old_records=[], scopes=[], jobs=[])
    windows = []
    for work, queue in frozen_scopes():
        jobs = [j for j in queue['jobs'] if j['date'] == day]
        if not jobs:
            continue
        path = work / 'raw' / f'{day}.json'
        assert batch.sha256_file(path) == queue['raw_sha256'][day], 'Frozen daily raw changed'
        original = batch.load(path)
        raw, channels, bindings = resolve(original, queue['origins'])
        assert not set(channels) & set(result['channels']), 'Input scopes overlap'
        result['original_raw'].extend(original)
        result['raw'].extend(raw)
        result['channels'].update(channels)
        result['source_revision_bindings'].extend(bindings)
        result['jobs'].extend(jobs)
        selected_ids = set(channels)
        envelope_bindings = [x for x in queue.get('source_envelope_revisions', [])
                             if x['effective_record_id'] in selected_ids]
        result['source_envelope_revisions'].extend(deepcopy(envelope_bindings))
        if envelope_bindings:
            assert batch.sha256_file(work / 'input_snapshot.zip') == queue['input_snapshot_sha256']
            with zipfile.ZipFile(work / 'input_snapshot.zip') as z:
                for name, pin in queue['original_files'].items():
                    payload = z.read(name.replace('\\', '/'))
                    assert hashlib.sha256(payload).hexdigest() == pin
                    for row in json.loads(payload):
                        for binding in envelope_bindings:
                            digest = hashlib.sha256(json.dumps(row, sort_keys=True, ensure_ascii=False).encode('utf8')).hexdigest()
                            if digest == binding['original_envelope_sha256']:
                                result['original_revision_envelopes'].append(row)
            assert len(result['original_revision_envelopes']) == len(result['source_envelope_revisions'])
        windows.append(deepcopy(next(d for d in queue['days'] if d['date'] == day)))
        result['scopes'].append(dict(version=queue['version'], queue_sha256=batch.sha256_file(work / 'queue.json'),
            input_snapshot_sha256=queue['input_snapshot_sha256'], cutoff_exclusive=queue['cutoff_exclusive'],
            raw_sha256=queue['raw_sha256'][day], sources=len(raw), jobs=len(jobs)))
        if require_accepted:
            acceptance = batch.load(work / 'coordinator_acceptance.json')['jobs']
            with scope(work, queue['version']):
                for job in jobs:
                    decision = acceptance.get(job['job_id'], {})
                    assert decision.get('status') == 'accepted', 'Window semantic review incomplete: ' + job['job_id']
                    rev = decision['revision']
                    folder = work / 'batches' / job['job_id'] if rev == 'v1' else work / 'batch_revisions' / job['job_id'] / rev
                    p = folder / 'receipt.json'
                    assert batch.sha256_file(p) == decision['receipt_sha256'], 'Semantic review receipt changed'
                    result['receipts'].append(batch._verified_receipt(p, queue))
                    with zipfile.ZipFile(folder / 'support.zip') as z:
                        result['candidates'].extend(json.loads(line) for line in z.read('candidates.jsonl').decode('utf8').splitlines() if line.strip())
                    result['old_records'].extend(batch.load(folder / 'structured_event.json'))
    assert windows, 'No frozen sources for this window'
    assert len({r['record_id'] for r in result['raw']}) == len(result['raw'])
    assert len({r['document_id'] for r in result['raw']}) == len(result['raw']), 'Conflicting envelopes in one window'
    window = windows[0]
    assert all(w['window_start'] == window['window_start'] and w['window_end'] == window['window_end'] for w in windows)
    window.update(records=len(result['raw']), jobs=len(result['jobs']),
        first_publication=min(w['first_publication'] for w in windows),
        last_publication=max(w['last_publication'] for w in windows),
        coverage_claim='saved_documents_only; collection gaps and scope cutoff do not imply complete feed coverage')
    result['window'] = window
    result['cutoff_exclusive'] = max(s['cutoff_exclusive'] for s in result['scopes'])
    return result


def context_sources():
    context = {}
    for work, queue in frozen_scopes():
        for day, pin in queue['raw_sha256'].items():
            path = work / 'raw' / f'{day}.json'
            assert batch.sha256_file(path) == pin
            for row in resolve(batch.load(path), queue['origins'])[0]:
                assert row['record_id'] not in context, 'Overlapping context source IDs'
                context[row['record_id']] = row
    return context
