"""Normalize the observed Jin10 MCP responses; no network calls."""
import copy
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from schema_validation.validate import SchemaSuite
from tools.cls_detail_scanner import market_day_label, atomic_json
from tools.jin10_record_checks import check

def main():
    base = ROOT / 'data/raw_news/jin10'
    source = base / 'source_data'
    responses = json.loads((source/'backfill_news_20260914_details_complete.json').read_text(encoding='utf-8'))
    template = json.loads((base/'news_20260915.json').read_text(encoding='utf-8'))[0]
    path = base/'news_20260914.json'
    rows = json.loads(path.read_text(encoding='utf-8')) if path.exists() else []
    merged = {r['record_id']:r for r in rows}
    unavailable = []; accepted = []
    now = datetime.now(timezone.utc).isoformat().replace('+00:00','Z')
    suite = SchemaSuite(ROOT)
    for observation in responses:
        response = observation['response']
        if response['status'] != 200 or not response.get('data'):
            raise ValueError(f"Unexpected failed response: {observation['id']}")
        data = response['data']; published = datetime.fromisoformat(data['time'])
        if published.astimezone(ZoneInfo('Asia/Shanghai')).date().isoformat() != '2026-09-14':
            continue
        body = data.get('content') or ''
        usable = any(c.isalnum() for c in body)
        rec = {k:copy.deepcopy(template[k]) for k in ('schema_version','registry_versions')}
        basis = 'body' if usable else 'headline'
        digest = hashlib.sha256((body if usable else data['title']).encode('utf-8')).hexdigest()
        rec.update(record_id=f"rec_jin10_news_{data['id']}_{digest[:12]}", document_id=f"doc_jin10_{data['id']}",
            recorded_at=now, source='jin10', publisher='金十数据', source_reference=data['id'], source_url=data['url'],
            headline=data['title'], language='zh-CN', full_text_status='retained' if usable else 'unavailable',
            retention_basis='Jin10 MCP get_news returned text; source response preserved' if usable else 'Jin10 MCP returned empty or punctuation-only body; metadata retained',
            published_at_original=data['time'], original_timezone='Asia/Shanghai',
            published_at_utc=published.astimezone(timezone.utc).isoformat().replace('+00:00','Z'),
            published_at_et=published.astimezone(ZoneInfo('America/New_York')).isoformat(),
            published_at_bjt=published.astimezone(ZoneInfo('Asia/Shanghai')).isoformat(),
            retrieved_at_utc=observation['retrieved_at'], first_received_at=observation['retrieved_at'],
            availability={'known_from':observation['retrieved_at'],'available_at':observation['retrieved_at']},
            keywords=[], mentioned_entities_raw=[], market_day_labels=[market_day_label(published)],
            content_hash={'algorithm':'sha256','value':digest,'basis':basis+'_utf8'},
            collection_metadata={'collector_version':'jin10-mcp-backfill-v1','collection_rule_version':'jin10-news-20260914-repair-v1',
                'scope_type':'systematic_scope','scope_topics':['news'],'scope_selected_at':now,
                'dataset_version':'jin10-news-20260914-repair-v1','collection_phase':'gap_backfill'})
        if usable: rec['body'] = body
        else: unavailable.append({'id':data['id'],'url':data['url'],'time':data['time'],'reason':'empty_body' if not body else 'punctuation_only_body'})
        suite.validate('raw_news',rec); suite.semantic('raw_news',rec)
        merged.setdefault(rec['record_id'],rec); accepted.append(rec)
    final = sorted(merged.values(),key=lambda r:(r['published_at_bjt'],r['record_id']))
    check(path,final); atomic_json(path,final)
    check(path,json.loads(path.read_text(encoding='utf-8')))
    report = {'status':'partial','date':'2026-09-14','records_saved':len(final),
        'body_retained':sum(r['full_text_status']=='retained' for r in final),
        'body_unavailable':unavailable,'earliest_saved':min(r['published_at_bjt'] for r in final),
        'latest_saved':max(r['published_at_bjt'] for r in final), 'validation':'schema_and_semantic_passed',
        'coverage_limit':'list_news exhausted at 12:58:04 BJT; supplementary keyword searches recovered earlier items but do not establish exhaustive daily coverage',
        'keywords':['2026年9月14日','2026-09-14','美国','黄金','原油','美联储'],
        'generated_at_utc':now}
    atomic_json(source/'backfill_news_20260914_result.json',report)
    print(json.dumps(report,ensure_ascii=False))

if __name__ == '__main__': main()
