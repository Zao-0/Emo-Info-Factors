"""Bounded, resumable CnOpenData time-window collection using verified pagination.

Reuses the authenticated client, immutable response store and post normalizer.
Pagination page/pageSize was verified on 2026-10-30; no credentials in config.
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .client import (APIError, CnOpenDataClient, load_token, workspace_root,
                     urllib_transport, direct_urllib_transport)
from .normalize import normalize_run, parse_time
from .store import atomic_json, fingerprint, run_lock, run_plan


def windows(start: datetime, end: datetime, minutes: int):
    if start.utcoffset() is None or end.utcoffset() is None or start >= end or minutes <= 0:
        raise ValueError('invalid_window')
    cursor = start
    while cursor < end:
        next_end = min(cursor + timedelta(minutes=minutes), end)
        yield cursor, next_end
        cursor = next_end


def request_plan(endpoint, start, end, page, size):
    prefix = {'posts': 'post_time', 'replies': 'reply_time', 'xueqiu_posts': 'create_time'}[endpoint]
    return {'endpoint': endpoint, 'records_path': 'data',
        'requests': [{'params': {prefix + '_start': int(start.timestamp() * 1000),
            prefix + '_end': int(end.timestamp() * 1000), 'page': page, 'pageSize': size}}],
        'scope': {'start_date': start.date().isoformat(), 'end_date': end.date().isoformat(),
            'start_iso': start.isoformat(), 'end_iso': end.isoformat(), 'timezone': 'Asia/Shanghai',
            'boundary_policy': 'provider endpoints observed inclusive; deduplicate source IDs',
            'pagination_evidence': 'CnOpenData technical metadata and live comparison 2026-10-30'}}


def assess_rows(rows, endpoint, start, end, size):
    if not isinstance(rows, list) or len(rows) > size:
        raise ValueError('unexpected_page_shape_or_size')
    field, identity = {'posts': ('post_time', 'post_id'), 'replies': ('reply_time', 'reply_id'),
                       'xueqiu_posts': ('create_time', 'id')}[endpoint]
    ids, times = [], []
    for r in rows:
        if (not isinstance(r, dict) or isinstance(r.get(identity), bool)
                or not isinstance(r.get(identity), (str, int)) or not str(r[identity]).strip()):
            raise ValueError('unverified_row_identity')
        value = r.get(field)
        if endpoint == 'xueqiu_posts' and isinstance(value, (int, float)) and not isinstance(value, bool):
            # The official field is an epoch timestamp; the live probe pins milliseconds.
            try:
                ts = datetime.fromtimestamp(value / 1000, timezone.utc)
            except (ValueError, OverflowError, OSError):
                ts = None
        else:
            ts = parse_time(value)
        if ts is None or not start <= ts <= end:
            raise ValueError('row_outside_requested_window_or_unverified_time')
        ids.append(str(r[identity]))
        times.append(ts)
    return {'rows': len(rows), 'ids': ids,
        'first_published_at': min(times).isoformat() if times else None,
        'last_published_at': max(times).isoformat() if times else None,
        'page_signature': fingerprint(ids), 'short_page': len(rows) < size}


def run(args):
    start, end = datetime.fromisoformat(args.start), datetime.fromisoformat(args.end)
    slices = list(windows(start, end, args.slice_minutes))
    if not 1 <= args.page_size <= 1000 or not 1 <= args.max_queries <= 5000:
        raise ValueError('invalid_query_budget')
    base = args.output.resolve()
    job = base / args.job_id
    if not args.job_id or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_' for c in args.job_id):
        raise ValueError('invalid_job_id')
    config = {'start': start.isoformat(), 'end': end.isoformat(), 'timezone': 'Asia/Shanghai',
        'slice_minutes': args.slice_minutes, 'page_size': args.page_size,
        'max_queries': args.max_queries, 'max_page': 1000, 'normalize_posts': args.normalize_posts,
        'source_coverage': 'provider_query_results_only_platform_completeness_unverified'}
    endpoints = tuple(getattr(args, 'endpoints', None) or ('posts', 'replies'))
    if len(set(endpoints)) != len(endpoints) or not set(endpoints) <= {'posts', 'replies', 'xueqiu_posts'}:
        raise ValueError('invalid_endpoints')
    # Preserve the exact configuration identity of pre-extension jobs on resume.
    if endpoints != ('posts', 'replies'):
        config['endpoints'] = list(endpoints)
        config['normalization_policy'] = 'guba_posts_normalized_if_enabled; replies_and_xueqiu_posts_provider_raw'
    if getattr(args, 'direct', False):
        config['transport_mode'] = 'direct_https_tls_verified'
    with run_lock(job):
        cp_path = job / 'checkpoint.json'
        if cp_path.exists():
            cp = json.loads(cp_path.read_text(encoding='utf-8'))
            if cp['config'] != config:
                raise ValueError('job_id_plan_mismatch')
        else:
            cp = {'config': config, 'status': 'pending', 'queries': {}, 'completed_slices': []}
        client = CnOpenDataClient(load_token(), timeout=args.timeout, max_retries=1,
                                  max_response_bytes=20 * 1024 * 1024,
                                  transport=direct_urllib_transport if getattr(args, 'direct', False) else urllib_transport)
        last_request = 0.0
        unique = {ep: set() for ep in endpoints}
        cp.pop('error', None)

        def save(status):
            cp['status'] = status
            cp['updated_at_utc'] = datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')
            cp['rows_saved'] = {ep: sum(q['rows'] for q in cp['queries'].values() if q['endpoint']==ep)
                                for ep in endpoints}
            cp['unique_source_ids'] = {ep: len(unique[ep]) for ep in unique}
            atomic_json(cp_path, cp)

        save('running')
        try:
            # Interleave endpoints by time slice so replies are not deferred until all posts finish.
            for slice_no, (a, b) in enumerate(slices):
                for endpoint in endpoints:
                    signatures = set()
                    page_ids = set()
                    for page in range(1, 1001):
                        key = f'{endpoint}-s{slice_no:04d}-p{page:04d}'
                        cp['active_query'] = {'endpoint': endpoint, 'start': a.isoformat(),
                            'end': b.isoformat(), 'page': page}
                        save('running')
                        if key not in cp['queries'] and len(cp['queries']) >= args.max_queries:
                            raise ValueError('query_budget_exhausted')
                        wait = args.min_interval - (time.monotonic() - last_request)
                        if wait > 0:
                            time.sleep(wait)
                        plan = request_plan(endpoint, a, b, page, args.page_size)
                        manifest = run_plan(client, plan, job/'queries', key, max_requests=1)
                        last_request = time.monotonic()
                        entry = next(iter(manifest['requests'].values()))
                        folder = job/'queries'/key
                        env = json.loads((folder/entry['response_file']).read_text(encoding='utf-8'))
                        payload = env.get('payload', {})
                        if env.get('application_status') != 'api_success' or payload.get('success') is not True:
                            raise ValueError('provider_success_not_verified')
                        stats = assess_rows(payload.get('data'), endpoint, a, b, args.page_size)
                        if stats['rows'] and (stats['page_signature'] in signatures or
                                (page > 1 and not (set(stats['ids']) - page_ids))):
                            raise ValueError('pagination_did_not_advance')
                        signatures.add(stats['page_signature'])
                        page_ids.update(stats['ids'])
                        unique[endpoint].update(stats['ids'])
                        q = {k:v for k,v in stats.items() if k!='ids'}
                        q.update(endpoint=endpoint, start=a.isoformat(), end=b.isoformat(),
                            page=page, manifest=str(folder/'manifest.json'), response=str(folder/entry['response_file']))
                        cp['queries'][key] = q
                        save('running')
                        if endpoint == 'posts' and args.normalize_posts:
                            norm = normalize_run(folder, base/'normalized')
                            q['normalization'] = {'status': norm['status'], 'counts': norm['counts'],
                                                  'record_id': norm['record_id']}
                            save('running')
                        if stats['short_page']:
                            marker = {'endpoint': endpoint, 'start': a.isoformat(), 'end': b.isoformat(),
                                'pages': page, 'status': 'short_page_termination_observed',
                                'pagination_completeness': 'observed_page_protocol_only_not_provider_platform_coverage'}
                            if marker not in cp['completed_slices']:
                                cp['completed_slices'].append(marker)
                            save('running')
                            break
                    else:
                        raise ValueError('provider_max_page_reached_with_full_page')
            cp.pop('active_query', None)
            rejected = sum(q.get('normalization', {}).get('counts', {}).get('rejected_rows', 0)
                           for q in cp['queries'].values())
            cp['normalized_rejected_rows'] = rejected
            cp['coverage_note'] = ('All configured endpoints queried over every declared time slice. '
                'Short pages terminate observed pagination; provider sampling, upstream collection lag, '
                'and full platform coverage remain unverified. Empty replies do not prove no discussion.')
            save('queries_complete_with_normalization_rejections' if rejected else 'queries_complete')
        except APIError as e:
            cp['error'] = e.as_dict()
            save('partial_provider_error')
        except (ValueError, OSError, KeyError, TypeError) as e:
            # Never echo arbitrary provider text or credentials in diagnostics.
            allowed = {'query_budget_exhausted', 'unexpected_page_shape_or_size', 'unverified_row_identity',
                'row_outside_requested_window_or_unverified_time', 'pagination_did_not_advance',
                'provider_max_page_reached_with_full_page', 'provider_success_not_verified'}
            cp['error'] = {'kind': str(e) if str(e) in allowed else 'local_processing_or_integrity_error'}
            save('partial_processing_error')
        atomic_json(job/'result.json', cp)
        print(json.dumps({'status':cp['status'], 'checkpoint':str(cp_path),
                          'queries_saved':len(cp['queries']), 'rows_saved':cp['rows_saved'],
                          'unique_source_ids':cp['unique_source_ids']},ensure_ascii=True),flush=True)
        return 0 if cp['status']=='queries_complete' else 2


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--start',required=True);p.add_argument('--end',required=True)
    p.add_argument('--job-id',required=True)
    p.add_argument('--output',type=Path,default=workspace_root()/'data/raw_retail/cnopendata')
    p.add_argument('--slice-minutes',type=int,default=60)
    p.add_argument('--page-size',type=int,default=1000)
    p.add_argument('--max-queries',type=int,default=1000)
    p.add_argument('--min-interval',type=float,default=2.0)
    p.add_argument('--timeout',type=float,default=45)
    p.add_argument('--normalize-posts',action='store_true')
    p.add_argument('--direct',action='store_true',help='Direct HTTPS in this process; certificate verification remains enabled')
    p.add_argument('--endpoints',nargs='+',choices=('posts','replies','xueqiu_posts'),
                   default=['posts','replies'],help='Xueqiu retains immutable provider raw; Guba posts also support normalization')
    args=p.parse_args()
    try:
        return run(args)
    except (ValueError,OSError,APIError):
        print(json.dumps({'status':'failed','error':'invalid_input_credential_or_storage'}),flush=True)
        return 1


if __name__=='__main__':
    raise SystemExit(main())
