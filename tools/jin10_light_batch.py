"""Mechanical assembly of explicitly authored source-only Jin10 annotations.

No extraction/classification is performed here. Missing channel decisions mean
the light-edit policy declines to publish inferred effects, not a semantic
judgment that a channel is irrelevant. Original records are never modified.
"""
import argparse
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from jin10_review_core import assemble, validate
from cls_event_batch import TAX, MAPS


def read(path):
    path = Path(path)
    s = path.read_text(encoding='utf-8-sig')
    return [json.loads(x) for x in s.splitlines() if x.strip()] if path.suffix == '.jsonl' else json.loads(s)


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')


def input_rows(args):
    if args.raw_file:
        rows = read(args.raw_file)
        channels = read(args.channels_file)
    else:
        rows, channels = [], {}
        for stream in ('flash', 'news'):
            p = ROOT / 'data/raw_news/jin10' / f'{stream}_{args.day}.json'
            if p.exists():
                for r in read(p):
                    rows.append(r)
                    assert r['record_id'] not in channels, 'Duplicate source ID'
                    channels[r['record_id']] = stream
    assert len({r['record_id'] for r in rows}) == len(rows)
    return rows, channels


def build(args):
    rows, channels = input_rows(args)
    byid = {r['record_id']: r for r in rows}
    authored = read(args.candidates)
    assert isinstance(authored, list) and authored
    ids = [a['source_record_id'] for a in authored]
    assert len(ids) == len(set(ids)) and set(ids) <= set(byid)
    selected, annotations, holds, ledger = [], [], [], []
    for original in authored:
        a = deepcopy(original)
        r = byid[a['source_record_id']]
        assert a.get('whole_source_read') is True, 'Explicit source reading required'
        assert a.get('reason') and a['decision'] in ('retain', 'exclude', 'hold')
        digest = r['content_hash']['value']
        if 'content_hash' in a:
            assert a['content_hash'] == digest, 'Annotation/source hash mismatch'
        a['content_hash'] = digest
        a.setdefault('review_meta', {'model': args.model, 'model_version': args.model_version})
        events = a.get('events', [])
        held = a.get('held_candidates', [])
        assert not (a['decision'] == 'exclude' and (events or held)), 'No-events cannot hide held facts'
        assert a['decision'] != 'hold' or (not events and held), 'Hold must preserve explicit candidates'
        for h in held:
            quote = h.get('quote')
            assert quote and (quote in (r.get('body') or '') or quote in r['headline']), 'Held quote mismatch'
        if held:
            holds.append({'source_record_id': r['record_id'], 'document_id': r['document_id'],
                          'content_hash': digest, 'candidates': held, 'reason': a['reason']})
        if a['decision'] != 'hold':
            assert bool(events) == (a['decision'] == 'retain')
            for c in events:
                _, typ = TAX[c['subtype']]
                given = c.get('channel_decisions', [])
                eligible = [m['channel_id'] for m in MAPS if m['event_type'] == typ and c['subtype'] in m['event_subtypes']]
                assert len({d['channel_id'] for d in given}) == len(given)
                assert {d['channel_id'] for d in given} <= set(eligible)
                c['channel_decisions'] = given + [
                    {'channel_id': channel, 'decision': 'reject',
                     'reason': 'Light source-only output policy: no inferred effect requested; not a semantic relevance assessment.'}
                    for channel in eligible if channel not in {d['channel_id'] for d in given}]
            a['events'] = events
            selected.append(r)
            annotations.append(a)
        ledger.append({'source_record_id': r['record_id'], 'document_id': r['document_id'],
                       'content_hash': digest, 'published_at': r['published_at_utc'],
                       'decision': a['decision'], 'event_count': len(events), 'held_count': len(held),
                       'review_basis': a.get('review_basis', 'direct_source_read'), 'reason': a['reason']})
    now = datetime.now(timezone.utc).isoformat(timespec='microseconds').replace('+00:00', 'Z')
    if selected:
        groups, gates, audits, reconstruction = assemble(selected, annotations,
            {r['record_id']: channels[r['record_id']] for r in selected}, build_time=now,
            revision=f'jin10-light-20261019-{args.batch}')
        result = validate(groups)
    else:
        groups, gates, audits, reconstruction = {}, [], [], []
        result = {'status': 'no_rc1_records', 'reason': 'All authored sources are explicit representation holds'}
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for kind, records in groups.items():
        write(out / 'support' / f'{kind}.json', records)
    write(out / 'structured_event.json', groups.get('structured_event', []))
    write(out / 'source_dispositions.json', ledger)
    write(out / 'held_candidates.json', holds)
    write(out / 'support' / 'annotations.json', annotations)
    write(out / 'support' / 'source_reconstruction.json', reconstruction)
    write(out / 'support' / 'gate_audit.json', gates)
    write(out / 'support' / 'channel_audit.json', audits)
    manifest = {'status': 'validated', 'batch': args.batch, 'built_at': now,
        'input_date': args.day, 'source_only_light_edit': True, 'external_enrichment': False,
        'sources_accounted': len(ledger), 'main_sources': len(annotations),
        'source_events': sum(len(a['events']) for a in annotations),
        'held_sources': len(holds), 'whole_source_holds': sum(a['decision'] == 'hold' for a in authored),
        'input_universe_sources': len(rows), 'input_universe_complete': len(ledger) == len(rows),
        'raw_input_ids': ids, 'validation': result,
        'candidate_sha256': hashlib.sha256(Path(args.candidates).read_bytes()).hexdigest(),
        'history_certification': 'not_performed_or_required_for_light_edit',
        'coverage_note': 'Only supplied saved sources; collection completeness is not asserted. Holds are not no-events.'}
    write(out / 'manifest.json', manifest)
    print(json.dumps({k: v for k, v in manifest.items() if k != 'raw_input_ids'}, ensure_ascii=False))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--day', required=True)
    p.add_argument('--raw-file')
    p.add_argument('--channels-file')
    p.add_argument('--candidates', required=True)
    p.add_argument('--batch', required=True)
    p.add_argument('--out', required=True)
    p.add_argument('--model', default='gpt-6.1-sol')
    p.add_argument('--model-version', default='gpt-6.1-sol-high-source-only')
    args = p.parse_args()
    assert bool(args.raw_file) == bool(args.channels_file)
    build(args)


if __name__ == '__main__':
    main()
