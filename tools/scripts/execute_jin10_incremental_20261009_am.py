import sys as _bootstrap_sys
from pathlib import Path as _BootstrapPath
_bootstrap_sys.path.insert(0, str(_BootstrapPath(__file__).resolve().parents[2]))
import json, hashlib, os, re, sys
from pathlib import Path
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from schema_validation.validate import SchemaSuite

OUT = ROOT / 'data/raw_news/jin10'
SRC = OUT / 'source_data'
CONFIG_PATH = Path(os.environ.get('JIN10_CONFIG', ROOT / 'config/jin10_incremental_20261011_pm.json'))
CONFIG = json.loads(CONFIG_PATH.read_text(encoding='utf-8'))
RUN = CONFIG['report_prefix']
START = {'flash': CONFIG['stream_start_inclusive']['flash'], 'news': CONFIG['stream_start_inclusive']['news']}
END = CONFIG['end_exclusive']
UTC = timezone.utc
BJ = ZoneInfo('Asia/Shanghai')
ET = ZoneInfo('America/New_York')

def dt(s):
    return datetime.fromisoformat(s.replace('Z', '+00:00')).astimezone(UTC)

starts = {k: dt(v) for k, v in START.items()}
end = dt(END)
cal = json.loads((ROOT / 'config/calendars/xshg-2019-2026.json').read_text(encoding='utf-8'))
sessions = set(cal['sessions'])
calver = cal['calendar_version']
regs = {k: '1.0.0-rc1' for k in ['vocabulary', 'event_taxonomy', 'sources', 'semantic_channels', 'economic_directions', 'relationship_types', 'linkage_methods', 'taxonomy_channel_mappings']}

def response_data(o):
    r = o.get('response', {})
    d = r.get('structuredContent', {}).get('data')
    if d is None:
        for c in r.get('content', []):
            if c.get('type') == 'text':
                try:
                    d = json.loads(c.get('text', '{}')).get('data')
                except Exception:
                    pass
    return d or {}

def in_window(s, stream):
    try:
        u = dt(s)
        return starts[stream] <= u < end
    except Exception:
        return False

def labels(u):
    d = u.astimezone(BJ).date().isoformat()
    return [{'market': 'cn', 'calendar_id': 'XSHG', 'calendar_version': calver, 'timezone': 'Asia/Shanghai', 'local_date': d, 'day_type': 'trading_day' if d in sessions else 'weekend'}]

def make_record(ref, url, title, body, pub, retrieved, metadata_only=False, collection_rule='jin10-incremental-20261009-am-v1'):
    u = dt(pub)
    text = title if metadata_only else body
    r = {
        'schema_version': '1.0.0-rc1', 'record_id': f'rec_jin10_{ref}',
        'recorded_at': recorded, 'document_id': f'doc_jin10_{ref}', 'registry_versions': regs,
        'source': 'jin10', 'publisher': '金十数据', 'source_reference': ref, 'source_url': url,
        'headline': title or '(无标题)', 'language': 'zh-CN',
        'full_text_status': 'metadata_only' if metadata_only else 'retained',
        'retention_basis': 'MCP metadata response' if metadata_only else 'MCP response content',
        'published_at_original': pub, 'original_timezone': 'Asia/Shanghai',
        'published_at_utc': u.isoformat().replace('+00:00', 'Z'),
        'published_at_et': u.astimezone(ET).isoformat(), 'published_at_bjt': u.astimezone(BJ).isoformat(),
        'retrieved_at_utc': retrieved, 'first_received_at': retrieved,
        'availability': {'known_from': retrieved, 'available_at': retrieved},
        'keywords': [], 'mentioned_entities_raw': [], 'market_day_labels': labels(u),
        'content_hash': {'algorithm': 'sha256', 'value': hashlib.sha256(text.encode('utf-8')).hexdigest(), 'basis': 'headline_utf8' if metadata_only else 'body_utf8'},
        'collection_metadata': {'collector_version': 'jin10-mcp-luna-v2', 'collection_rule_version': collection_rule,
          'scope_type': 'systematic_scope', 'scope_topics': ['macro', 'company', 'industry'], 'scope_selected_at': recorded,
          'dataset_version': collection_rule, 'collection_phase': 'live'}
    }
    if not metadata_only:
        r['body'] = body
    return r

recorded = datetime.now(UTC).replace(microsecond=0).isoformat().replace('+00:00', 'Z')
flash_items=[]; news_items=[]; details={}
for p in sorted(SRC.glob(f'{RUN}_flash_page_*.json')):
    d=response_data(json.loads(p.read_text(encoding='utf-8')))
    flash_items.extend(x for x in d.get('items',[]) if in_window(x.get('time',''), 'flash'))
for p in sorted(SRC.glob(f'{RUN}_news_page_*.json')):
    d=response_data(json.loads(p.read_text(encoding='utf-8')))
    news_items.extend(x for x in d.get('items',[]) if in_window(x.get('time',''), 'news'))
for p in SRC.glob(f'{RUN}_news_detail_*.json'):
    o=json.loads(p.read_text(encoding='utf-8')); details[str(o.get('id'))]=o

flash=[]
for x in flash_items:
    ref=x['url'].rstrip('/').split('/')[-1]
    page_received=recorded
    for p in SRC.glob(f'{RUN}_flash_page_*.json'):
        d=json.loads(p.read_text(encoding='utf-8'))
        if any(y.get('url')==x.get('url') for y in response_data(d).get('items',[])):
            page_received=d.get('received_at_utc',recorded); break
    flash.append(make_record(ref,x.get('url',''),x.get('title') or x.get('content',''),x.get('content',''),x['time'],page_received))

news=[]; failures=[]; pending=[]
for x in news_items:
    ref=str(x['id']); o=details.get(ref,{}); d=response_data(o); retrieved=o.get('received_at_utc',recorded)
    if d.get('content'):
        news.append(make_record(ref,d.get('url') or x.get('url',''),d.get('title') or x.get('title',''),d['content'],d.get('time') or x['time'],retrieved))
    else:
        pending.append(ref); failures.append({'id':ref,'reason':'detail unavailable or empty content'})
        news.append(make_record(ref,x.get('url',''),x.get('title',''),x.get('introduction',''),x['time'],retrieved,True))

suite=SchemaSuite(ROOT); errors=[]
for r in flash+news:
    try:
        suite.validate('raw_news', r); suite.semantic('raw_news', r)
    except Exception as e:
        errors.append({'record_id':r['record_id'],'error':str(e)})

def merge(stream, day, records):
    path=OUT/f'{stream}_{day}.json'; old=json.loads(path.read_text(encoding='utf-8')) if path.exists() else []
    by={r.get('source_reference'):r for r in old if r.get('source_reference')}
    added=dups=0
    for r in records:
        if r['source_reference'] in by: dups += 1
        else: by[r['source_reference']]=r; added += 1
    arr=sorted(by.values(),key=lambda r:r.get('published_at_utc',''))
    tmp=path.with_suffix('.json.tmp'); tmp.write_text(json.dumps(arr,ensure_ascii=False,indent=2)+'\n',encoding='utf-8'); os.replace(tmp,path)
    return {'file':path.name,'records_after':len(arr),'actual_new':added,'duplicates':dups}

merges=[]
for stream, records in [('flash',flash),('news',news)]:
    days={}
    for r in records: days.setdefault(r['published_at_bjt'][:10].replace('-',''),[]).append(r)
    for day, rs in days.items(): merges.append(merge(stream,day,rs))

def all_times(stream):
    vals=[]
    for p in sorted(SRC.glob(f'{RUN}_{stream}_page_*.json')):
        vals += [x.get('time') for x in response_data(json.loads(p.read_text(encoding='utf-8'))).get('items',[]) if x.get('time')]
    return vals
ft,nt=all_times('flash'),all_times('news')
def extrema(vals, fn): return fn(vals,key=dt) if vals else None
coverage={
 'flash': {'requested_start':START['flash'],'observed_oldest':extrema(ft,min),'observed_newest':extrema(ft,max),'pages':len(list(SRC.glob(f'{RUN}_flash_page_*.json'))),'observed_items':len(ft),'window_records':len(flash)},
 'news': {'requested_start':START['news'],'observed_oldest':extrema(nt,min),'observed_newest':extrema(nt,max),'pages':len(list(SRC.glob(f'{RUN}_news_page_*.json'))),'observed_items':len(nt),'window_records':len(news)}
}
gaps=[]
for s,v in coverage.items():
    if not v['observed_oldest'] or dt(v['observed_oldest'])>starts[s]: gaps.append(f'{s} oldest observed {v["observed_oldest"]} is newer than requested start {START[s]}')
    if not v['observed_newest'] or dt(v['observed_newest'])<end: gaps.append(f'{s} source head {v["observed_newest"]} is before end_exclusive {END}; head gap remains')
coverage['gaps']=gaps; coverage['end_exclusive']=END; coverage['retrieved_at_utc']=recorded
result={'run':RUN,'retrieved_at_utc':recorded,'time_window':{'flash_start_inclusive':START['flash'],'news_start_inclusive':START['news'],'end_exclusive':END},'streams':coverage,'detail_failures':failures,'pending_detail_ids':pending,'validation':{'attempted':len(flash)+len(news),'passed':len(flash)+len(news)-len(errors),'failed':len(errors),'errors':errors},'daily_merge':merges,'actual_new_records':sum(x['actual_new'] for x in merges),'status':'complete' if not gaps and not errors and not pending else 'partial'}
for kind,obj in [('coverage',coverage),('result',result)]: (SRC/f'{RUN}_{kind}.json').write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
checkpoint={'run':RUN,'completed_at_utc':datetime.now(UTC).replace(microsecond=0).isoformat().replace('+00:00','Z'),'last_successful_cursor':{'flash':'','news':''},'pages':{'flash':coverage['flash']['pages'],'news':coverage['news']['pages']},'oldest_observed':{'flash':coverage['flash']['observed_oldest'],'news':coverage['news']['observed_oldest']},'validation':result['validation']}
(SRC/f'{RUN}_checkpoint.json').write_text(json.dumps(checkpoint,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps(result,ensure_ascii=False))
