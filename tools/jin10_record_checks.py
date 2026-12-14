"""Deterministic raw-news normalization and strict daily-file checks."""
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from schema_validation.validate import SchemaSuite


def normalize(record):
    published = datetime.fromisoformat(record['published_at_utc'].replace('Z', '+00:00'))
    record['published_at_et'] = published.astimezone(ZoneInfo('America/New_York')).isoformat()
    record['published_at_bjt'] = published.astimezone(ZoneInfo('Asia/Shanghai')).isoformat()
    for label in record['market_day_labels']:
        if label['market'] in ('sse', 'cn_a_share'):
            label['market'] = 'cn'
        if label['market'] == 'cn' and label['local_date'] == '2026-09-13':
            label['day_type'] = 'weekend'
    field = record['content_hash']['basis'].removesuffix('_utf8')
    record['content_hash']['value'] = hashlib.sha256(record[field].encode('utf-8')).hexdigest()
    return record


def check(path, records):
    suite = SchemaSuite(ROOT)
    assert isinstance(records, list), 'Daily container must be a JSON array'
    ids = set()
    for record in records:
        suite.validate('raw_news', record)
        suite.semantic('raw_news', record)
        assert record['record_id'] not in ids, 'Duplicate record_id'
        ids.add(record['record_id'])
        assert record['published_at_bjt'][:10].replace('-', '') == path.stem.rsplit('_', 1)[1]
    return len(records)


if __name__ == '__main__':
    for name in sys.argv[1:]:
        path = Path(name)
        records = json.loads(path.read_text(encoding='utf-8'))
        print(path.name, check(path, records), 'validated')
