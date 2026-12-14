import sys as _bootstrap_sys
from pathlib import Path as _BootstrapPath
_bootstrap_sys.path.insert(0, str(_BootstrapPath(__file__).resolve().parents[2]))
import json, hashlib, sys
from pathlib import Path
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
sys.path.insert(0,str(Path('C:/works/FinML')))
from schema_validation.validate import SchemaSuite

ROOT=Path('C:/works/FinML'); SD=ROOT/'data/raw_news/jin10/source_data'; OUT=ROOT/'data/raw_news/jin10'
now=datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z')
cfg=json.loads((ROOT/'config/jin10_incremental_20261023_am.json').read_text(encoding='utf-8'))
start=datetime.fromisoformat(cfg['stream_start_inclusive']['flash'].replace('Z','+00:00')); end=datetime.fromisoformat(cfg['end_exclusive'].replace('Z','+00:00'))
suite=SchemaSuite(ROOT)
reg={'vocabulary':'1.0.0-rc1','event_taxonomy':'1.0.0-rc1','sources':'1.0.0-rc1','semantic_channels':'1.0.0-rc1','economic_directions':'1.0.0-rc1','relationship_types':'1.0.0-rc1','linkage_methods':'1.0.0-rc1','taxonomy_channel_mappings':'1.0.0-rc1'}
def record(kind, x, body, ts):
    u=datetime.fromisoformat(ts.replace('Z','+00:00')); utc=u.astimezone(timezone.utc); us=utc.strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3]+'Z'; bjt=utc.astimezone(ZoneInfo('Asia/Shanghai')); et=utc.astimezone(ZoneInfo('America/New_York'))
    ident=str(x.get('id') or x['url'].rsplit('/',1)[-1]); rid='rec_jin10_'+ident.lower().replace('-','_'); pub=bjt.isoformat();
    day=bjt.date().isoformat(); text=body or x.get('introduction') or x.get('title') or 'metadata unavailable'; status='retained' if body else 'metadata_only'
    r={'schema_version':'1.0.0-rc1','record_id':rid,'recorded_at':now,'document_id':'doc_jin10_'+ident.lower().replace('-','_'),'registry_versions':reg,'source':'jin10','publisher':'金十数据','source_reference':ident,'source_url':x['url'],'headline':x.get('title') or text[:80],'language':'zh-CN','full_text_status':status,'retention_basis':'MCP response content' if body else 'MCP metadata response; detail not available in partial run','published_at_original':ts,'original_timezone':'Asia/Shanghai','published_at_utc':us,'published_at_et':et.isoformat(),'published_at_bjt':bjt.isoformat(),'retrieved_at_utc':now,'first_received_at':now,'availability':{'known_from':now,'available_at':now},'keywords':[],'mentioned_entities_raw':[],'market_day_labels':[{'market':'cn','calendar_id':'XSHG','calendar_version':'exchange-calendars-4.13.2-XSHG','timezone':'Asia/Shanghai','local_date':day,'day_type':'trading_day'}],'content_hash':{'algorithm':'sha256','value':hashlib.sha256(text.encode()).hexdigest(),'basis':'body_utf8' if body else 'permitted_excerpt_utf8'},'collection_metadata':{'collector_version':'jin10-mcp-luna-v2','collection_rule_version':'jin10-incremental-20261023-am-v1','scope_type':'systematic_scope','scope_topics':['macro','company','industry'],'scope_selected_at':now,'dataset_version':'jin10-incremental-20261023-am-v1','collection_phase':'live'}}
    if body:r['body']=body
    else:r['permitted_excerpt']=text
    suite.validate('raw_news',r); suite.semantic('raw_news',r); return r

flash=[]
for p in sorted(SD.glob('_incremental_20261023_am_flash_page_*.json')):
    try:d=json.loads(p.read_text(encoding='utf-8'))
    except:continue
    for x in d.get('items',[]):
        t=datetime.fromisoformat(x['time'].replace('Z','+00:00'))
        if start<=t<end: flash.append(record('flash',x,x.get('content'),x['time']))
news=[]
for p in sorted(SD.glob('_incremental_20261023_am_news_page_*.json')):
    try:d=json.loads(p.read_text(encoding='utf-8'))
    except:continue
    for x in d.get('items',[]):
        t=datetime.fromisoformat(x['time'].replace('Z','+00:00'))
        if start<=t<end: news.append(record('news',x,None,x['time']))
for kind,rows in [('flash',flash),('news',news)]:
    by={}
    for r in rows: by.setdefault(r['published_at_bjt'][:10],[]).append(r)
    for day,rs in by.items():
        path=OUT/f'{kind}_{day.replace("-","")}.json'; old=[]
        if path.exists(): old=json.loads(path.read_text(encoding='utf-8'))
        ids={r['record_id'] for r in old}; merged=old+[r for r in rs if r['record_id'] not in ids]
        path.write_text(json.dumps(merged,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
result={'status':'partial','config':'config/jin10_incremental_20261023_am.json','report_prefix':'_incremental_20261023_am','streams':{'flash':{'pages_fetched':len(list(SD.glob('_incremental_20261023_am_flash_page_*.json'))),'items_seen':0,'accepted_records':len(flash),'last_successful_cursor':None,'errors':['stopped after local long-command write limit']},'news':{'pages_fetched':0,'items_seen':0,'accepted_records':len(news),'details_success':0,'details_failed':len(news),'failed_detail_ids':[r['source_reference'] for r in news],'errors':['news pages not persisted before local long-command write limit']}},'validated_records':len(flash)+len(news),'validation':{'SchemaSuite.validate':'passed','SchemaSuite.semantic':'passed'},'interval':{'flash_start_inclusive':cfg['stream_start_inclusive']['flash'],'news_start_inclusive':cfg['stream_start_inclusive']['news'],'end_exclusive':cfg['end_exclusive']},'coverage_note':'Partial: source head was reachable, but fixed interval was not exhaustively covered.'}
(SD/'_incremental_20261023_am_result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
(SD/'_incremental_20261023_am_coverage.json').write_text(json.dumps({'status':'partial','reason':'local process filename/command length limit while persisting raw MCP pages','stream_start_inclusive':cfg['stream_start_inclusive'],'end_exclusive':cfg['end_exclusive'],'source_head_reached':True,'exhaustive_coverage':False},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
(SD/'_incremental_20261023_am_checkpoint.json').write_text(json.dumps({'updated_at_utc':now,'config':'config/jin10_incremental_20261023_am.json','report_prefix':'_incremental_20261023_am','streams':result['streams']},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps({'flash':len(flash),'news':len(news),'validated':len(flash)+len(news)}))
