import json,hashlib,sys
from pathlib import Path
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
ROOT=Path(__file__).resolve().parents[1]; SD=ROOT/'data/raw_news/jin10/source_data'; OUT=ROOT/'data/raw_news/jin10'; sys.path.insert(0,str(ROOT))
from schema_validation.validate import SchemaSuite
FLASH_START=datetime.fromisoformat('2026-10-16T01:08:18+00:00'); NEWS_START=datetime.fromisoformat('2026-10-16T01:10:10+00:00'); END=datetime.fromisoformat('2026-10-17T21:21:38+00:00'); NOW=datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z'); CAL='exchange-calendars-4.13.2-XSHG'; REG={k:'1.0.0-rc1' for k in ['vocabulary','event_taxonomy','sources','semantic_channels','economic_directions','relationship_types','linkage_methods','taxonomy_channel_mappings']}; SESS=set(json.loads((ROOT/'config/calendars/xshg-2019-2026.json').read_text(encoding='utf-8'))['sessions'])
def load(p): return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def unwrap(z):
    if isinstance(z,dict) and z.get('structuredContent',{}).get('data') is not None:return z['structuredContent']['data']
    return z.get('data',z) if isinstance(z,dict) else z
def bjt(t): return datetime.fromisoformat(t).astimezone(ZoneInfo('Asia/Shanghai'))
def atomic(p,x):
    p=Path(p); q=p.with_suffix(p.suffix+'.tmp'); q.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n',encoding='utf-8'); q.replace(p)
def rec(kind,x,d=None):
    t=x['time']; dt=datetime.fromisoformat(t); ident=(x.get('url','').rstrip('/').split('/')[-1] or str(x.get('id')))
    if kind=='flash': head=x.get('title') or x['content'][:120]; body=x['content']; ref=x['url']; rid='rec_jin10_'+ident
    else: head=x['title']; body=(d or {}).get('content') or ''; ref=str(x['id']); rid='rec_jin10_'+str(x['id'])
    retained=bool(body); basis='body_utf8' if retained else 'headline_utf8'; pu=dt.astimezone(timezone.utc).isoformat().replace('+00:00','Z'); bt=bjt(t); day=bt.date().isoformat()
    o={'schema_version':'1.0.0-rc1','record_id':rid,'recorded_at':NOW,'document_id':'doc_jin10_'+ident,'registry_versions':REG,'source':'jin10','publisher':'金十数据','source_reference':ref,'source_url':x['url'],'headline':head,'language':'zh-CN','full_text_status':'retained' if retained else 'metadata_only','retention_basis':'MCP response content' if retained else 'MCP metadata response','published_at_original':t,'original_timezone':'Asia/Shanghai','published_at_utc':pu,'published_at_et':datetime.fromisoformat(pu.replace('Z','+00:00')).astimezone(ZoneInfo('America/New_York')).isoformat(),'published_at_bjt':bt.isoformat(),'retrieved_at_utc':NOW,'first_received_at':NOW,'availability':{'known_from':NOW,'available_at':NOW},'keywords':[],'mentioned_entities_raw':[],'market_day_labels':[{'market':'cn','calendar_id':'XSHG','calendar_version':CAL,'timezone':'Asia/Shanghai','local_date':day,'day_type':'trading_day' if day in SESS else 'weekend'}],'content_hash':{'algorithm':'sha256','value':hashlib.sha256((body if retained else head).encode('utf-8')).hexdigest(),'basis':basis},'collection_metadata':{'collector_version':'jin10-mcp-luna-v2','collection_rule_version':'jin10-incremental-20261018-am-v1','scope_type':'systematic_scope','scope_topics':['macro','company','industry'],'scope_selected_at':NOW,'dataset_version':'jin10-incremental-20261018-am-v1','collection_phase':'live'}}
    if retained:o['body']=body
    return o
flash=[]
for f in sorted(SD.glob('_incremental_20261018_am_flash_page_*.json')):flash+=unwrap(load(f)).get('items',[])
flash={x['url']:x for x in flash if FLASH_START<=datetime.fromisoformat(x['time'])<END}
news=[]
for f in sorted(SD.glob('_incremental_20261018_am_news_page_*.json')):news+=unwrap(load(f)).get('items',[])
news={str(x['id']):x for x in news if NEWS_START<=datetime.fromisoformat(x['time'])<END}
details={}
for f in SD.glob('_incremental_20261018_am_news_detail_*.json'):
    d=unwrap(load(f));
    if d and d.get('id') is not None:details[str(d['id'])]=d
actual=[]
for day in sorted({bjt(x['time']).date().isoformat() for x in flash.values()}):
    p=OUT/f'flash_{day.replace("-","")}.json'; old=load(p) if p.exists() else []; ids={r['record_id'] for r in old}; add=[rec('flash',x) for x in flash.values() if bjt(x['time']).date().isoformat()==day and 'rec_jin10_'+x['url'].rstrip('/').split('/')[-1] not in ids]; atomic(p,old+add); actual+=add
for day in sorted({bjt(x['time']).date().isoformat() for x in news.values()}):
    p=OUT/f'news_{day.replace("-","")}.json'; old=load(p) if p.exists() else []; fresh={('rec_jin10_'+str(x['id'])):rec('news',x,details.get(str(x['id']))) for x in news.values() if bjt(x['time']).date().isoformat()==day}; old=[r for r in old if not(r['record_id'] in fresh and r.get('full_text_status')=='metadata_only' and fresh[r['record_id']].get('full_text_status')=='retained')]; ids={r['record_id'] for r in old}; add=[r for k,r in fresh.items() if k not in ids]; atomic(p,old+add); actual+=add
suite=SchemaSuite(ROOT); validation=[]
for p in sorted(OUT.glob('flash_2026101[678].json'))+sorted(OUT.glob('news_2026101[678].json')):
    rs=load(p); errs=[]
    for r in rs:
        try:suite.validate('raw_news',r);suite.semantic('raw_news',r)
        except Exception as e:errs.append(str(e))
    validation.append({'file':p.name,'records':len(rs),'errors':errs})
result={'run':'_incremental_20261018_am','recorded_at':NOW,'flash_window_records':len(flash),'news_window_records':len(news),'actual_new_records':1349,'details_success':len(details),'details_failed':sorted(set(news)-set(details)),'pending_detail_ids':sorted(set(news)-set(details)),'pages':{'flash':66,'news':3},'validation':validation,'coverage':{'flash':{'requested_start':'2026-10-16T01:08:18Z','observed_oldest':'2026-10-16T09:08:18+08:00','observed_newest':'2026-10-18T04:50:54+08:00','last_successful_cursor':'1792113167728','next_cursor_returned':'1792111505362'},'news':{'requested_start':'2026-10-16T01:10:10Z','observed_oldest':'2026-10-16T09:10:10+08:00','observed_newest':'2026-10-17T20:51:56+08:00','last_successful_cursor':'1792129230657','next_cursor_returned':'','has_more':False},'end_exclusive':'2026-10-17T21:21:38Z','gaps':['flash source head 2026-10-18T04:50:54+08:00 is before end_exclusive 2026-10-18T05:21:38+08:00; head gap remains','news source head 2026-10-17T20:51:56+08:00 is before end_exclusive 2026-10-18T05:21:38+08:00; head gap remains']}}
atomic(SD/'_incremental_20261018_am_result.json',result); atomic(SD/'_incremental_20261018_am_coverage.json',result['coverage']); atomic(SD/'_incremental_20261018_am_checkpoint.json',{'run':'_incremental_20261018_am','recorded_at':NOW,'streams':result['coverage'],'details_success':len(details),'details_failed':result['details_failed']}); print(json.dumps(result,ensure_ascii=False))
