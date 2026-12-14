"""Save the manually inspected web-image pilot and archived missing flash items."""
import copy
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.audit_jin10_gaps import BASE, atomic, audit, current, missing, dt
from tools.jin10_record_checks import check

OUT = BASE / 'source_data/_gap_audit_20261026'


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec='microseconds').replace('+00:00', 'Z')


def repair_metadata(r, now, basis):
    r.update(recorded_at=now, retrieved_at_utc=now, full_text_status='retained', retention_basis=basis)
    r['availability'] = {'known_from': now, 'available_at': now}
    r['collection_metadata'].update(collector_version='jin10-gap-recovery-v1',
        collection_rule_version='jin10-gap-audit-20261026-v1', collection_phase='gap_backfill',
        dataset_version='jin10-gap-audit-20261026-v1')
    r['content_hash'] = {'algorithm': 'sha256', 'value': hashlib.sha256(r['body'].encode('utf-8')).hexdigest(),
                         'basis': 'body_utf8'}


def main():
    paths = sorted(BASE.glob('news_*.json')) + sorted(BASE.glob('flash_*.json'))
    days = {p: json.loads(p.read_text(encoding='utf-8')) for p in paths}
    staged = {}
    manifest = []
    now = stamp()
    # These image URLs were read from the rendered DOM of the corresponding pages.
    for ident, image_url in (
        ('233299', 'https://img.jin10.com/news/26/10/MtNl6rkQx_88e3asM2pEE.jpg'),
        ('233303', 'https://img.jin10.com/news/26/10/Y-kgDxMOm1h2tl7hjoq1k.jpg'),
    ):
        path = BASE / 'news_20261023.json'
        existing = [r for r in current(days[path]) if r['source_reference'] == ident]
        if len(existing) != 1 or not missing(existing[0]):
            continue
        old = existing[0]
        image_path = OUT / (ident + '_image_1.jpg')
        text_path = OUT / (ident + '_image_transcription.txt')
        transcript = text_path.read_text(encoding='utf-8')
        body = '![原文图表](' + image_url + ')\n\n' + transcript
        r = copy.deepcopy(old)
        r['body'] = body
        repair_metadata(r, now,
            'Public Jin10 webpage image retained locally; body is Markdown image reference plus visual transcription of visible text; continuous chart curves are retained in the original image, not digitized')
        r['record_id'] = 'rec_jin10_' + ident + '_web_' + r['content_hash']['value'][:12]
        r['supersedes_record_id'] = old['record_id']
        staged.setdefault(path, list(days[path])).append(r)
        manifest.append({'type': 'web_image_recovery', 'source_reference': ident,
            'source_url': old['source_url'], 'original_published_at': old['published_at_original'],
            'webpage_displayed_time': old['published_at_bjt'][:16], 'observed_time_precision': 'minute',
            'image_url': image_url, 'local_image_path': str(image_path.relative_to(ROOT)),
            'image_sha256': hashlib.sha256(image_path.read_bytes()).hexdigest(),
            'transcription_path': str(text_path.relative_to(ROOT)),
            'transcription_method': 'assistant visual transcription',
            'transcription_scope': 'Visible article text and chart labels; original curve retained as image; no inferred numeric timeseries',
            'old_record_id': old['record_id'], 'new_record_id': r['record_id'],
            'available_at_utc': now})
    candidates = json.loads((OUT / 'flash_gap_local_candidates.json').read_text(encoding='utf-8'))
    seen = {r['source_reference'].rstrip('/').rsplit('/', 1)[-1] for p,a in days.items()
            if p.name.startswith('flash_') for r in a}
    calendar = json.loads((ROOT/'config/calendars/xshg-2019-2026.json').read_text(encoding='utf-8'))
    sessions = set(calendar['sessions'])
    for ident, candidate in candidates.items():
        if ident in seen:
            continue
        x = candidate['data']
        pub = dt(x['time'])
        local = pub.astimezone(ZoneInfo('Asia/Shanghai'))
        path = BASE / ('flash_' + local.strftime('%Y%m%d') + '.json')
        # Both candidate days already exist, so preserve their exact calendar label.
        if path not in days:
            raise ValueError('Review new-day calendar handling before creating ' + str(path))
        r = copy.deepcopy(current(days[path])[0])
        for k in ('supersedes_record_id', 'revision_of', 'permitted_excerpt'):
            r.pop(k, None)
        r.update(record_id='rec_jin10_' + ident, document_id='doc_jin10_' + ident,
            source_reference=ident, source_url=x['url'], headline=x.get('title') or x['content'],
            body=x['content'], published_at_original=x['time'],
            published_at_utc=pub.astimezone(timezone.utc).isoformat().replace('+00:00','Z'),
            published_at_bjt=local.isoformat(), published_at_et=pub.astimezone(ZoneInfo('America/New_York')).isoformat(),
            first_received_at=now, keywords=[], mentioned_entities_raw=[])
        repair_metadata(r, now, 'Recovered exact content from archived MCP list_flash response; retrieved_at_utc is local archive recovery time')
        staged.setdefault(path, list(days[path])).append(r)
        manifest.append({'type': 'local_flash_recovery', 'source_reference': ident,
            'source_file': candidate['source_file'], 'source_time': x['time'],
            'new_record_id': r['record_id'], 'body_sha256': r['content_hash']['value'], 'available_at_utc': now})
        seen.add(ident)
    for path, records in staged.items():
        check(path, records)
    for path, records in staged.items():
        backup = OUT / 'backups' / path.name
        if not backup.exists():
            atomic(backup, days[path])
        atomic(path, records)
        days[path] = records
    final = audit(days)
    atomic(OUT / 'audit_final.json', final)
    report = {'recorded_at_utc': now, 'recovered_web_images': sum(x['type']=='web_image_recovery' for x in manifest),
        'recovered_local_flashes': sum(x['type']=='local_flash_recovery' for x in manifest),
        'pending_bodies_remaining': final['pending_body_count'], 'affected_daily_files': [p.name for p in staged],
        'validation': 'All affected complete daily arrays passed schema, semantic, record_id uniqueness and date checks',
        'manifest': manifest,
        'web_history_test': {'source_url': 'https://xnews.jin10.com/details/229978',
            'published_at_bjt': '2026-09-14T09:06:52+08:00',
            'result': 'Full public text readable in browser on 2026-10-26; source text saved as 229978_web_body.txt; formal body already recovered from local archive'},
        'web_flash_history_test': {'source_url':'https://www.jin10.com/',
            'result':'Unauthenticated page shows login requirement for further flash history; date-control click did not return a usable result before browser timeout. Historical date paging remains unverified.'}}
    atomic(OUT / 'web_and_flash_recovery_result.json', report)
    print(json.dumps({k:v for k,v in report.items() if k!='manifest'},ensure_ascii=True,indent=2))


if __name__ == '__main__':
    main()
