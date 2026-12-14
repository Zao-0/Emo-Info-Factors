"""CLS request-evidence verifier and bounded probe; no guessed request parameters."""
import argparse
import hashlib
import json
import random
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

import requests

ENDPOINT = 'https://www.cls.cn/v1/roll/get_roll_list'


def candidate_sign(params, mode):
    pairs = sorted(params.items())
    query = urlencode(pairs) if mode.startswith('encoded') else '&'.join(f'{k}={v}' for k, v in pairs)
    digest = hashlib.sha1(query.encode('utf-8'))
    payload = digest.digest() if mode.endswith('raw') else digest.hexdigest().encode('ascii')
    return hashlib.md5(payload).hexdigest()


def verify_sample(sample):
    if sample.get('method', '').upper() != 'GET':
        raise ValueError('Expected an observed GET request')
    url = urlsplit(sample['url'])
    if f'{url.scheme}://{url.netloc}{url.path}' != ENDPOINT:
        raise ValueError('Observed endpoint differs from candidate; review before using')
    pairs = parse_qsl(url.query, keep_blank_values=True)
    params = dict(pairs)
    if len(params) != len(pairs):
        raise ValueError('Duplicate query keys need a different canonicalization')
    # Never import cookies, authorization, or arbitrary headers from a capture.
    allowed = {'app', 'appName', 'os', 'sv', 'last_time', 'rn', 'sign'}
    if set(params) - allowed:
        raise ValueError('Additional observed parameters require explicit implementation review')
    observed_sign = params.pop('sign', None)
    if not observed_sign or not params:
        raise ValueError('Missing observed sign or request parameters')
    modes = [m for m in ('plain-hex', 'encoded-hex', 'plain-raw', 'encoded-raw')
             if candidate_sign(params, m) == observed_sign]
    if not modes:
        raise ValueError('No candidate signature matches; do not probe with guessed signatures')
    return params, modes


def extract_items(payload):
    if not isinstance(payload, dict):
        raise ValueError('Response is not an object')
    if 'errno' in payload and payload['errno'] != 0:
        raise ValueError(f"Business errno={payload['errno']}")
    if 'code' in payload and payload['code'] not in (0, 200):
        raise ValueError(f"Business code={payload['code']}")
    data = payload.get('data')
    if not isinstance(data, dict) or not isinstance(data.get('roll_data'), list):
        raise ValueError('Unverified response shape: expected data.roll_data')
    items = data['roll_data']
    for item in items:
        if not isinstance(item, dict) or not item.get('id') or type(item.get('ctime')) is not int:
            raise ValueError('Each item must carry id and integer ctime')
        if not 0 < item['ctime'] < 10_000_000_000:
            raise ValueError('ctime is not a plausible seconds timestamp')
    return items


def fetch_one_page(params, mode, last_time=None):
    query = dict(params)
    if last_time is not None:
        query['last_time'] = str(last_time)
    query['sign'] = candidate_sign(query, mode)
    response = requests.get(ENDPOINT, params=query, timeout=(10, 25), allow_redirects=False,
                            headers={'User-Agent': 'FinML-CLS-Probe/0.1',
                                     'Referer': 'https://www.cls.cn/telegraph'})
    return response


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--sample', type=Path, required=True,
                    help='JSON {method: GET, url: observed complete request URL}; no cookies')
    ap.add_argument('--verify-only', action='store_true')
    ap.add_argument('--pages', type=int, default=1)
    ap.add_argument('--output', type=Path, default=Path('data/cls_probe'))
    args = ap.parse_args()
    if not 1 <= args.pages <= 20:
        ap.error('--pages must be between 1 and 20')
    params, modes = verify_sample(json.loads(args.sample.read_text(encoding='utf-8')))
    print(json.dumps({'signature_matches': modes, 'endpoint': ENDPOINT}))
    if args.verify_only:
        return
    if args.pages > 1 and 'last_time' not in params:
        raise ValueError('Pagination requires a sample from the actual Load more request')
    # Multiple equivalent variants must remain equivalent for changed numeric cursors.
    mode = modes[0]
    run = args.output / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    run.mkdir(parents=True, exist_ok=False)
    report = {'status': 'running', 'pages': [], 'unique_ids': 0,
              'normalized_records': 0, 'scope': 'diagnostic, not full historical coverage'}
    seen = set()
    cursor = None
    previous_oldest = None
    try:
        for page in range(1, args.pages + 1):
            if page > 1:
                time.sleep(random.uniform(5, 10))
            response = fetch_one_page(params, mode, cursor)
            report['last_http_status'] = response.status_code
            if response.status_code != 200:
                raise ValueError(f'HTTP {response.status_code}; stopped without retry')
            payload = response.json()
            (run / f'page_{page:06d}.json').write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
            items = extract_items(payload)
            if not items:
                report['status'] = 'empty_page'
                break
            oldest = min(x['ctime'] for x in items)
            newest = max(x['ctime'] for x in items)
            ids = {str(x['id']) for x in items}
            new = ids - seen
            if previous_oldest is not None and (newest > previous_oldest or oldest >= previous_oldest or not new):
                raise ValueError('Pagination did not advance monotonically; cursor was not altered')
            seen.update(ids)
            report['pages'].append({'page': page, 'count': len(items), 'new_ids': len(new),
                                    'oldest_ctime': oldest, 'newest_ctime': newest,
                                    'retrieved_at': datetime.now(timezone.utc).isoformat()})
            report['unique_ids'] = len(seen)
            cursor = previous_oldest = oldest
            # Raw page is durable before checkpoint advances.
            (run / 'checkpoint.json').write_text(json.dumps({'next_last_time': cursor,
                 'pages': page, 'unique_ids': len(seen)}, indent=2), encoding='utf-8')
        else:
            report['status'] = 'bounded_probe_passed'
    except Exception as exc:
        report['status'] = 'blocked'
        report['error'] = str(exc)
    finally:
        (run / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report))
    if report['status'] == 'blocked':
        raise SystemExit(1)


if __name__ == '__main__':
    main()
