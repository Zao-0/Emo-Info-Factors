import sys as _bootstrap_sys
from pathlib import Path as _BootstrapPath
_bootstrap_sys.path.insert(0, str(_BootstrapPath(__file__).resolve().parents[2]))
import sys, json, hashlib, os
from pathlib import Path
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from schema_validation.validate import SchemaSuite

OUT = ROOT / 'data/raw_news/jin10'
SRC = OUT / 'source_data'
START = {'flash': '2026-09-23T01:05:05Z', 'news': '2026-09-23T01:05:34Z'}
END = '2026-09-24T02:01:57Z'
RUN = '_incremental_20260924_am'
now = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace('+00:00','Z')
start = {k: datetime.fromisoformat(v.replace('Z','+00:00')) for k,v in START.items()}
end = datetime.fromisoformat(END.replace('Z','+00:00'))
cal = json.loads((ROOT/'config/calendars/xshg-2019-2026.json').read_text(encoding='utf-8'))
sessions, cv = set(cal['sessions']), cal['calendar_version']
regs = {k:'1.0.0-rc1' for k in ['vocabulary','event_taxonomy','sources','semantic_channels','economic_directions','relationship_types','linkage_methods','taxonomy_channel_mappings']}

def dt(s): return datetime.fromisoformat(s.replace('Z','+00:00')).astimezone(timezone.utc)
def inwin(s, stream):
    try: return start[stream] <= dt(s) < end
    except Exception: return False
def labels(u):
    d = u.astimezone(ZoneInfo('Asia/Shanghai')).date().isoformat()
    return [{'market':'cn','calendar_id':'XSHG','calendar_version':cv,'timezone':'Asia/Shanghai','local_date':d,'day_type':'trading_day' if d in sessions else 'weekend'}]
def make(ref, url, title, body, published, retrieved, metadata=False):
    u = dt(published); rt = dt(retrieved); text = title if metadata else body
    r = {'schema_version':'1.0.0-rc1','record_id':f'rec_jin10_{ref}','recorded_at':now,
         'document_id':f'doc_jin10_{ref}','registry_versions':regs,'source':'jin10','publisher':'金十数据',
         'source_reference':ref,'source_url':url,'headline':title or '(无标题)','language':'zh-CN',
         'full_text_status':'metadata_only' if metadata else 'retained',
         'retention_basis':'MCP metadata response' if metadata else 'MCP response content',
         'published_at_original':published,'original_timezone':'Asia/Shanghai',
         'published_at_utc':u.isoformat().replace('+00:00','Z'),
         'published_at_et':u.astimezone(ZoneInfo('America/New_York')).isoformat(),
         'published_at_bjt':u.astimezone(ZoneInfo('Asia/Shanghai')).isoformat(),
         'retrieved_at_utc':retrieved,'first_received_at':retrieved,
         'availability':{'known_from':retrieved,'available_at':retrieved},'keywords':[],
         'mentioned_entities_raw':[],'market_day_labels':labels(u),
         'content_hash':{'algorithm':'sha256','value':hashlib.sha256(text.encode('utf-8')).hexdigest(),
                         'basis':'headline_utf8' if metadata else 'body_utf8'},
         'collection_metadata':{'collector_version':'jin10-mcp-luna-v2',
             'collection_rule_version':'jin10-incremental-20260924-am-v1','scope_type':'systematic_scope',
             'scope_topics':['macro','company','industry'],'scope_selected_at':now,
             'dataset_version':'jin10-incremental-20260924-am-v1','collection_phase':'live'}}
    if not metadata: r['body'] = body
    return r

def page_items(kind):
    out=[]
    for p in sorted(SRC.glob(f'{RUN}_{kind}_page_*.json')):
        j=json.loads(p.read_text(encoding='utf-8')); out.extend((j.get('data') or {}).get('items',[]))
    return out

flash=[]
for x in page_items('flash'):
    if inwin(x['time'],'flash'):
        flash.append(make(x['url'].rstrip('/').split('/')[-1],x['url'],x.get('title') or x['content'],x['content'],x['time'],json.loads(next(SRC.glob(f'{RUN}_flash_page_*.json')).read_text(encoding='utf-8')).get('received_at',now)))

news=[]; pending=[]; detail_failures=[]
for x in page_items('news'):
    if not inwin(x['time'],'news'): continue
    p = SRC/f'{RUN}_news_detail_{x["id"]}.json'; d=None; received=now
    try:
        w=json.loads(p.read_text(encoding='utf-8')); received=w.get('received_at',now); d=(w.get('response') or {}).get('data')
    except Exception: pass
    if d and d.get('content'):
        r=make(str(x['id']),x['url'],d.get('title') or x['title'],d['content'],d.get('time') or x['time'],received)
    else:
        pending.append(str(x['id'])); detail_failures.append({'id':str(x['id']),'reason':'detail unavailable'})
        r=make(str(x['id']),x['url'],x['title'],x.get('introduction',''),x['time'],received,True)
    news.append(r)

suite=SchemaSuite(ROOT); errors=[]
for r in flash+news:
    try: suite.validate('raw_news',r); suite.semantic('raw_news',r)
    except Exception as e: errors.append({'record_id':r['record_id'],'error':str(e)})

def merge(kind, day, records):
    p=OUT/f'{kind}_{day}.json'; old=json.loads(p.read_text(encoding='utf-8')) if p.exists() else []
    by={r.get('source_reference'):r for r in old if r.get('source_reference')}
    added=dups=0
    for r in records:
        if r['source_reference'] in by: dups+=1
        else: by[r['source_reference']]=r; added+=1
    arr=sorted(by.values(),key=lambda r:r.get('published_at_utc',''))
    tmp=p.with_suffix('.json.tmp'); tmp.write_text(json.dumps(arr,ensure_ascii=False,indent=2)+'\n',encoding='utf-8'); os.replace(tmp,p)
    return {'file':p.name,'records_after':len(arr),'actual_new':added,'duplicates':dups}

merges=[]
for kind, records in [('flash',flash),('news',news)]:
    days={}
    for r in records: days.setdefault(r['published_at_bjt'][:10].replace('-',''),[]).append(r)
    for day, rs in days.items(): merges.append(merge(kind,day,rs))

flash_observed=[x['time'] for x in page_items('flash')]
news_observed=[x['time'] for x in page_items('news')]
report={'run':RUN,'retrieved_at_utc':now,'time_window':{'flash_start_inclusive':START['flash'],'news_start_inclusive':START['news'],'end_exclusive':END},
 'streams':{'flash':{'pages':len(list(SRC.glob(f'{RUN}_flash_page_*.json'))),'observed':len(page_items('flash')),'window_records':len(flash)},
            'news':{'pages':len(list(SRC.glob(f'{RUN}_news_page_*.json'))),'observed':len(page_items('news')),'window_records':len(news)}},
 'detail_failures':detail_failures,'pending_detail_ids':pending,
 'validation':{'attempted':len(flash)+len(news),'passed':len(flash)+len(news)-len(errors),'failed':len(errors),'errors':errors},
 'daily_merge':merges,'coverage_end_observed':{'flash':max(flash_observed,key=dt) if flash_observed else None,'news':max(news_observed,key=dt) if news_observed else None},
 'gaps':['flash boundary page reached older than requested start; requested start is covered.','news boundary page reached older than requested start; requested start is covered.','source heads remain before end_exclusive: flash and news did not reach 2026-09-24T02:01:57Z UTC.'],
 'status':'partial' if pending or errors else 'complete'}
for suffix in ['coverage','result']:
    p=SRC/f'{RUN}_{suffix}.json'; tmp=p.with_suffix('.json.tmp'); tmp.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8'); os.replace(tmp,p)
checkpoint={'run':RUN,'last_successful_cursor':{'flash':'1790096526062','news':'1790077933754'},'completed_at':now,'pages':{'flash':74,'news':3}}
(SRC/f'{RUN}_checkpoint.json').write_text(json.dumps(checkpoint,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps(report,ensure_ascii=False))
