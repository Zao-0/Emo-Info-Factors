"""Audit observed collection gaps; recover verified bodies from local MCP archives.

No network requests. A time without observations is not proof of missing news.
Preserve old records and append a validated superseding record on repair.
"""
import argparse
import copy
import hashlib
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from schema_validation.validate import SchemaSuite
from tools.jin10_record_checks import check

BASE = ROOT / 'data/raw_news/jin10'
SOURCE = BASE / 'source_data'


def dt(s):
    return datetime.fromisoformat(s.replace('Z', '+00:00'))


def atomic(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(tmp, path)


def current(records):
    superseded = {r.get('supersedes_record_id') for r in records}
    return [r for r in records if r['record_id'] not in superseded]


def missing(r):
    return r.get('full_text_status') != 'retained' or not r.get('body', '').strip()


def norm(s):
    return re.sub(r'\s+', '', str(s or ''))


def objects(value):
    if isinstance(value, dict):
        yield value
        for k, v in value.items():
            if k == 'text' and isinstance(v, str) and v.lstrip().startswith(('{', '[')):
                try:
                    yield from objects(json.loads(v))
                except (ValueError, RecursionError):
                    pass
            elif isinstance(v, (dict, list)):
                yield from objects(v)
    elif isinstance(value, list):
        for v in value:
            yield from objects(v)


def audit(days):
    result = {'daily': {}, 'pending_bodies': [], 'missing_daily_files': {},
              'observation_gaps': [], 'coverage_report_issues': []}
    for stream in ('flash', 'news'):
        fs = sorted(p for p in days if p.name.startswith(stream + '_'))
        rows = []
        result['daily'][stream] = []
        for f in fs:
            records = current(days[f])
            times = sorted(dt(r['published_at_bjt']) for r in records)
            result['daily'][stream].append({'file': f.name, 'current_records': len(records),
                'all_revisions': len(days[f]), 'first_bjt': times[0].isoformat() if times else None,
                'last_bjt': times[-1].isoformat() if times else None})
            rows.extend(records)
            for r in records:
                if missing(r):
                    result['pending_bodies'].append({'file': f.name, **{k: r.get(k) for k in
                        ('record_id', 'source_reference', 'source_url', 'headline', 'full_text_status', 'published_at_bjt')}})
        rows.sort(key=lambda r: dt(r['published_at_bjt']))
        for a, b in zip(rows, rows[1:]):
            h = (dt(b['published_at_bjt']) - dt(a['published_at_bjt'])).total_seconds() / 3600
            if h >= (3 if stream == 'flash' else 24):
                result['observation_gaps'].append({'stream': stream, 'after_bjt': a['published_at_bjt'],
                    'before_bjt': b['published_at_bjt'], 'hours': round(h, 3),
                    'status': 'unobserved_interval_requires_source_verification',
                    'after_source_reference': a['source_reference'], 'before_source_reference': b['source_reference']})
        if fs:
            start = datetime.strptime(fs[0].stem.split('_')[-1], '%Y%m%d').date()
            end = datetime.strptime(fs[-1].stem.split('_')[-1], '%Y%m%d').date()
            known = {f.stem.split('_')[-1] for f in fs}
            result['missing_daily_files'][stream] = []
            while start <= end:
                if start.strftime('%Y%m%d') not in known:
                    result['missing_daily_files'][stream].append(start.isoformat())
                start += timedelta(days=1)
    for f in sorted(SOURCE.glob('*coverage*.json')):
        try:
            json.loads(f.read_text(encoding='utf-8'))
        except Exception as e:
            result['coverage_report_issues'].append({'file': f.name, 'error': str(e)})
    result['pending_body_count'] = len(result['pending_bodies'])
    result['pending_by_day'] = dict(Counter(x['file'] for x in result['pending_bodies']))
    return result


def local_candidates(pending):
    wanted = {r['source_reference']: r for r in pending}
    candidates = {}
    issues = []
    for f in sorted(SOURCE.rglob('*')):
        if f.suffix not in ('.json', '.jsonl') or '_gap_audit_' in str(f):
            continue
        if not any(s in f.name.lower() for s in ('news', 'detail')):
            continue
        try:
            text = f.read_text(encoding='utf-8-sig')
            values = [json.loads(s) for s in text.splitlines() if s.strip()] if f.suffix == '.jsonl' else [json.loads(text)]
        except (ValueError, OSError) as e:
            issues.append({'file': str(f.relative_to(SOURCE)), 'error': str(e)})
            continue
        file_id = re.search(r'(?:detail_|news_)(\d{5,8})(?:\D|$)', f.name)
        for value in values:
            for x in objects(value):
                body = x.get('content')
                if not isinstance(body, str) or not body.strip():
                    continue
                ident = str(x.get('id') or '')
                if not ident and file_id:
                    ident = file_id[1]
                if ident not in wanted:
                    continue
                target = wanted[ident]
                if norm(x.get('title')) != norm(target['headline']):
                    continue
                try:
                    if dt(x.get('time', '')) != dt(target['published_at_bjt']):
                        continue
                except (ValueError, AttributeError):
                    continue
                key = (ident, hashlib.sha256(body.encode('utf-8')).hexdigest())
                candidates[key] = {'id': ident, 'body': body, 'sha256': key[1],
                    'raw_path': str(f.relative_to(ROOT)), 'title': x['title'], 'time': x['time']}
    return candidates, issues


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--apply-local-bodies', action='store_true')
    ap.add_argument('--output', default='data/raw_news/jin10/source_data/_gap_audit_20261026')
    args = ap.parse_args()
    out = ROOT / args.output
    days = {p: json.loads(p.read_text(encoding='utf-8')) for p in sorted(BASE.glob('*.json'))
            if re.fullmatch(r'(flash|news)_\d{8}\.json', p.name)}
    before = audit(days)
    candidates, parse_issues = local_candidates(before['pending_bodies'])
    by_id = {}
    for c in candidates.values():
        by_id.setdefault(c['id'], []).append(c)
    summary = {ident: [{'raw_path': x['raw_path'], 'characters': len(x['body']), 'sha256': x['sha256']} for x in xs]
               for ident, xs in by_id.items()}
    atomic(out / 'audit_before.json', before)
    atomic(out / 'local_body_candidates.json', {'candidates': summary, 'archive_parse_issues': parse_issues})
    repaired = []
    hash_repairs = []
    errors = []
    staged = {}
    suite = SchemaSuite(ROOT)
    if args.apply_local_bodies:
        now = datetime.now(timezone.utc).isoformat(timespec='microseconds').replace('+00:00', 'Z')
        # Repair only the deterministic digest, never content, of legacy news records.
        # Keep the exact original daily arrays in backups and log every old digest.
        for path, records in days.items():
            if not path.name.startswith('news_'):
                continue
            for i, r in enumerate(records):
                h = r.get('content_hash', {})
                field = h.get('basis', '').removesuffix('_utf8')
                value = r.get(field)
                if not isinstance(value, str):
                    continue
                expected = hashlib.sha256(value.encode('utf-8')).hexdigest()
                if h.get('value') != expected:
                    target = staged.setdefault(path, copy.deepcopy(records))
                    target[i]['content_hash']['value'] = expected
                    hash_repairs.append({'file': path.name, 'record_id': r['record_id'],
                        'basis': h['basis'], 'old_value': h.get('value'), 'new_value': expected})
        for item in before['pending_bodies']:
            xs = by_id.get(item['source_reference'], [])
            if len(xs) != 1:
                continue  # Conflicting full-text versions need an explicit review.
            c = xs[0]
            path = BASE / item['file']
            old = next(r for r in days[path] if r['record_id'] == item['record_id'])
            new = copy.deepcopy(old)
            new.update(record_id='rec_jin10_' + c['id'] + '_body_' + c['sha256'][:12],
                       supersedes_record_id=old['record_id'], recorded_at=now,
                       retrieved_at_utc=now, body=c['body'], full_text_status='retained',
                       retention_basis='Body recovered from archived Jin10 MCP response; retrieved_at_utc is local archive recovery time')
            new['availability'] = {'known_from': now, 'available_at': now}
            new['content_hash'] = {'algorithm': 'sha256', 'value': c['sha256'], 'basis': 'body_utf8'}
            new['collection_metadata'].update(collector_version='jin10-local-archive-recovery-v1',
                collection_rule_version='jin10-gap-audit-20261026-v1', dataset_version='jin10-gap-audit-20261026-v1',
                collection_phase='gap_backfill')
            try:
                suite.validate('raw_news', new)
                suite.semantic('raw_news', new)
            except Exception as e:
                errors.append({'id': c['id'], 'error': str(e)})
                continue
            staged.setdefault(path, copy.deepcopy(days[path])).append(new)
            repaired.append({'id': c['id'], 'old_record_id': old['record_id'], 'new_record_id': new['record_id'],
                'raw_path': c['raw_path'], 'body_sha256': c['sha256'], 'characters': len(c['body']),
                'local_recovered_at_utc': now, 'provenance_policy': 'No backdating full-body availability; preserve publication and old record'})
        # Validate all affected complete daily arrays before changing any daily file.
        for path, records in staged.items():
            check(path, records)
        for path, records in staged.items():
            backup = out / 'backups' / path.name
            if not backup.exists():
                atomic(backup, days[path])
            atomic(path, records)
            days[path] = records
    after = audit(days)
    atomic(out / 'audit_after.json', after)
    report = {'audited_at_utc': datetime.now(timezone.utc).isoformat(), 'apply_local_bodies': args.apply_local_bodies,
              'pending_before': before['pending_body_count'], 'unique_local_candidates': len(by_id),
              'candidate_conflicts': [k for k,v in by_id.items() if len(v)>1], 'repaired_bodies': repaired,
              'legacy_hash_repairs': hash_repairs,
              'pending_after': after['pending_body_count'], 'validation_errors': errors,
              'validation': 'All new records and affected daily arrays passed schema and semantic checks' if staged else 'No daily files changed',
              'observation_gap_count': len(after['observation_gaps']), 'missing_daily_files': after['missing_daily_files']}
    atomic(out / 'result.json', report)
    print(json.dumps({k:v for k,v in report.items() if k != 'repaired_bodies'}, ensure_ascii=True, indent=2))
    print('repaired_count', len(repaired))


if __name__ == '__main__':
    main()
