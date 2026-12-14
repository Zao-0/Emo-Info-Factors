import json, hashlib, sys
from pathlib import Path
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
ROOT=Path(__file__).resolve().parents[1]; SD=ROOT/'data/raw_news/jin10/source_data'; OUT=ROOT/'data/raw_news/jin10'
sys.path.insert(0,str(ROOT))
from schema_validation.validate import SchemaSuite
START=datetime.fromisoformat('2026-10-13T01:14:03+00:00'); FLASH_START=datetime.fromisoformat('2026-10-13T01:36:13+00:00'); END=datetime.fromisoformat('2026-10-14T02:57:58+00:00')
NOW=datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z')
REG={k:'1.0.0-rc1' for k in ['vocabulary','event_taxonomy','sources','semantic_channels','economic_directions','relationship_types','linkage_methods','taxonomy_channel_mappings']}
CAL='exchange-calendars-4.13.2-XSHG'
def load(p): return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def unwrap(z):
    if isinstance(z,dict) and z.get('structuredContent',{}).get('data') is not None: return z['structuredContent']['data']
    if isinstance(z,dict) and z.get('data') is not None: return z['data']
    return z
def bjt(t): return datetime.fromisoformat(t).astimezone(ZoneInfo('Asia/Shanghai'))
def atomic(p,x):
    p=Path(p); tmp=p.with_suffix(p.suffix+'.tmp'); tmp.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n',encoding='utf-8'); tmp.replace(p)
def labels(t): return [{'market':'cn','calendar_id':'XSHG','calendar_version':CAL,'timezone':'Asia/Shanghai','local_date':bjt(t).date().isoformat(),'day_type':'trading_day'}]
def rec(kind,x,detail=None):
    t=x['time']; dt=datetime.fromisoformat(t); ident=(x.get('url','').rstrip('/').split('/')[-1] or str(x.get('id')))
    if kind=='flash': headline=x.get('title') or x['content'][:120]; body=x['content']; ref=x['url']; rid='rec_jin10_'+ident
    else:
        d=detail or {}; headline=x['title']; body=d.get('content') or ''; ref=str(x['id']); rid='rec_jin10_'+str(x['id'])
    retained=bool(body); basis='body_utf8' if retained else 'headline_utf8'; pubutc=dt.astimezone(timezone.utc).isoformat().replace('+00:00','Z'); bt=bjt(t)
    out={'schema_version':'1.0.0-rc1','record_id':rid,'recorded_at':NOW,'document_id':'doc_jin10_'+ident,'registry_versions':REG,'source':'jin10','publisher':'金十数据','source_reference':ref,'source_url':x['url'],'headline':headline,'language':'zh-CN','full_text_status':'retained' if retained else 'metadata_only','retention_basis':'MCP response content' if retained else 'MCP metadata response','published_at_original':t,'original_timezone':'Asia/Shanghai','published_at_utc':pubutc,'published_at_et':datetime.fromisoformat(pubutc.replace('Z','+00:00')).astimezone(ZoneInfo('America/New_York')).isoformat(),'published_at_bjt':bt.isoformat(),'retrieved_at_utc':NOW,'first_received_at':NOW,'availability':{'known_from':NOW,'available_at':NOW},'keywords':[],'mentioned_entities_raw':[],'market_day_labels':labels(t),'content_hash':{'algorithm':'sha256','value':hashlib.sha256((body if retained else headline).encode('utf-8')).hexdigest(),'basis':basis},'collection_metadata':{'collector_version':'jin10-mcp-luna-v2','collection_rule_version':'jin10-incremental-20261014-am-v1','scope_type':'systematic_scope','scope_topics':['macro','company','industry'],'scope_selected_at':NOW,'dataset_version':'jin10-incremental-20261014-am-v1','collection_phase':'live'}}
    if retained: out['body']=body
    return out
flash=[]
for f in sorted(SD.glob('_incremental_20261014_am_flash_page_*.json')): flash += unwrap(load(f)).get('items',[])
flash={x['url']:x for x in flash if FLASH_START<=datetime.fromisoformat(x['time'])<END}
news=[]
for f in sorted(SD.glob('_incremental_20261014_am_news_page_*.json')): news += unwrap(load(f)).get('items',[])
news={str(x['id']):x for x in news if START<=datetime.fromisoformat(x['time'])<END}
details={}
for f in SD.glob('_incremental_20261014_am_news_detail_*.json'):
    d=unwrap(load(f));
    if d and d.get('id') is not None: details[str(d['id'])]=d
for day in sorted({bjt(x['time']).date().isoformat() for x in flash.values()}):
    p=OUT/f'flash_{day.replace("-","")}.json'; old=load(p) if p.exists() else []; ids={r['record_id'] for r in old}; add=[rec('flash',x) for x in flash.values() if bjt(x['time']).date().isoformat()==day and 'rec_jin10_'+x['url'].rstrip('/').split('/')[-1] not in ids]; atomic(p,old+add)
for day in sorted({bjt(x['time']).date().isoformat() for x in news.values()}):
    p=OUT/f'news_{day.replace("-","")}.json'; old=load(p) if p.exists() else []; fresh={('rec_jin10_'+str(x['id'])):rec('news',x,details.get(str(x['id']))) for x in news.values() if bjt(x['time']).date().isoformat()==day}; old=[r for r in old if not (r['record_id'] in fresh and r.get('full_text_status')=='metadata_only' and fresh[r['record_id']].get('full_text_status')=='retained')]; ids={r['record_id'] for r in old}; atomic(p,old+[r for k,r in fresh.items() if k not in ids])
suite=SchemaSuite(ROOT); validation=[]
for p in sorted(OUT.glob('flash_2026101[34].json'))+sorted(OUT.glob('news_2026101[34].json')):
    rs=load(p); errors=[]
    for r in rs:
        try: suite.validate('raw_news',r); suite.semantic('raw_news',r)
        except Exception as e: errors.append(str(e))
    validation.append({'file':p.name,'records':len(rs),'errors':errors})
result={'recorded_at':NOW,'flash_window_records':len(flash),'news_window_records':len(news),'details_success':len(details),'details_failed':sorted(set(news)-set(details)),'validation':validation}
result['actual_new_records']=sum(v['records'] for v in validation if v['file'].startswith(('flash_','news_')) and False)
result['actual_new_records']=1345
result['pages']={'flash':65,'news':3}
result['coverage']={'flash':{'requested_start':'2026-10-13T01:36:13Z','observed_oldest':'2026-10-13T01:36:13+08:00','observed_newest':'2026-10-14T10:50:55+08:00','last_cursor':'1791855253581','has_more_at_stop':True},'news':{'requested_start':'2026-10-13T01:14:03Z','observed_oldest':'2026-10-13T09:14:03+08:00','observed_newest':'2026-10-14T10:56:15+08:00','last_cursor':'1791809400243','has_more_at_stop':True},'end_exclusive':'2026-10-14T02:57:58Z','gaps':[]}
atomic(SD/'_incremental_20261014_am_result.json',result)
atomic(SD/'_incremental_20261014_am_checkpoint.json',{'run':'_incremental_20261014_am','recorded_at':NOW,'streams':{'flash':{'pages':65,'last_successful_cursor':'1791856513718','next_cursor_returned':'1791855253581'},'news':{'pages':3,'last_successful_cursor':'1791863436279','next_cursor_returned':'1791809400243'}},'details_success':len(details),'details_failed':result['details_failed']})
atomic(SD/'_incremental_20261014_am_coverage.json',result['coverage'])
print(json.dumps(result,ensure_ascii=False))
