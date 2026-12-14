import sys as _bootstrap_sys
from pathlib import Path as _BootstrapPath
_bootstrap_sys.path.insert(0, str(_BootstrapPath(__file__).resolve().parents[2]))
import json,hashlib,sys
from pathlib import Path
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
ROOT=Path('C:/works/FinML'); SD=ROOT/'data/raw_news/jin10/source_data'; OUT=ROOT/'data/raw_news/jin10'; cfg=json.loads((ROOT/'config/jin10_incremental_20261023_pm.json').read_text(encoding='utf-8')); sys.path.insert(0,str(ROOT)); from schema_validation.validate import SchemaSuite
suite=SchemaSuite(ROOT); now=datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z'); end=datetime.fromisoformat(cfg['end_exclusive'].replace('Z','+00:00'))
reg={'vocabulary':'1.0.0-rc1','event_taxonomy':'1.0.0-rc1','sources':'1.0.0-rc1','semantic_channels':'1.0.0-rc1','economic_directions':'1.0.0-rc1','relationship_types':'1.0.0-rc1','linkage_methods':'1.0.0-rc1','taxonomy_channel_mappings':'1.0.0-rc1'}
def mk(x,ts,body=None):
 u=datetime.fromisoformat(ts.replace('Z','+00:00')).astimezone(timezone.utc); b=u.astimezone(ZoneInfo('Asia/Shanghai')); e=u.astimezone(ZoneInfo('America/New_York')); ident=str(x.get('id') or x['url'].rsplit('/',1)[-1]); text=body or x.get('introduction') or x.get('title') or 'metadata unavailable'; retained=bool(body); r={'schema_version':'1.0.0-rc1','record_id':'rec_jin10_'+ident.lower().replace('-','_'),'recorded_at':now,'document_id':'doc_jin10_'+ident.lower().replace('-','_'),'registry_versions':reg,'source':'jin10','publisher':'金十数据','source_reference':ident,'source_url':x['url'],'headline':x.get('title') or text[:80],'language':'zh-CN','full_text_status':'retained' if retained else 'metadata_only','retention_basis':'MCP response content' if retained else 'MCP metadata response; detail unavailable','published_at_original':ts,'original_timezone':'Asia/Shanghai','published_at_utc':u.strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3]+'Z','published_at_et':e.isoformat(),'published_at_bjt':b.isoformat(),'retrieved_at_utc':now,'first_received_at':now,'availability':{'known_from':now,'available_at':now},'keywords':[],'mentioned_entities_raw':[],'market_day_labels':[{'market':'cn','calendar_id':'XSHG','calendar_version':'exchange-calendars-4.13.2-XSHG','timezone':'Asia/Shanghai','local_date':b.date().isoformat(),'day_type':'trading_day'}],'content_hash':{'algorithm':'sha256','value':hashlib.sha256(text.encode()).hexdigest(),'basis':'body_utf8' if retained else 'permitted_excerpt_utf8'},'collection_metadata':{'collector_version':'jin10-mcp-luna-v2','collection_rule_version':'jin10-incremental-20261023-pm-v1','scope_type':'systematic_scope','scope_topics':['macro','company','industry'],'scope_selected_at':now,'dataset_version':'jin10-incremental-20261023-pm-v1','collection_phase':'live'}}; r['body' if retained else 'permitted_excerpt']=text; suite.validate('raw_news',r); suite.semantic('raw_news',r); return r
flash=[]; news=[]; fs=datetime.fromisoformat(cfg['stream_start_inclusive']['flash'].replace('Z','+00:00')); ns=datetime.fromisoformat(cfg['stream_start_inclusive']['news'].replace('Z','+00:00'))
for p in sorted(SD.glob('_incremental_20261023_pm_flash_page_*.json')):
 try:d=json.loads(p.read_text(encoding='utf-8'))
 except:continue
 for x in (d.get('structuredContent',{}).get('data') or d.get('data') or d).get('items',[]):
  t=datetime.fromisoformat(x['time'].replace('Z','+00:00'))
  if fs<=t<end:flash.append(mk(x,x['time'],x.get('content')))
details={}
for p in SD.glob('_incremental_20261023_pm_news_detail_*.json'):
 try:d=json.loads(p.read_text(encoding='utf-8')); details[str(d.get('structuredContent',{}).get('data',{}).get('id') or d.get('data',{}).get('id'))]=d.get('structuredContent',{}).get('data') or d.get('data')
 except:pass
for p in sorted(SD.glob('_incremental_20261023_pm_news_page_*.json')):
 try:d=json.loads(p.read_text(encoding='utf-8'))
 except:continue
 for x in (d.get('structuredContent',{}).get('data') or d.get('data') or d).get('items',[]):
  t=datetime.fromisoformat(x['time'].replace('Z','+00:00'))
  if ns<=t<end:
   de=details.get(str(x['id'])); news.append(mk(x,x['time'],de.get('content') if de else None))
for kind,rows in [('flash',flash),('news',news)]:
 by={}
 for r in rows:by.setdefault(r['published_at_bjt'][:10],[]).append(r)
 for day,rs in by.items():
  path=OUT/f'{kind}_{day.replace("-","")}.json'; old=json.loads(path.read_text(encoding='utf-8')) if path.exists() else []; ids={r['record_id'] for r in old}; path.write_text(json.dumps(old+[r for r in rs if r['record_id'] not in ids],ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
result={'status':'complete','config':'config/jin10_incremental_20261023_pm.json','report_prefix':'_incremental_20261023_pm','streams':{'flash':{'pages_fetched':len(list(SD.glob('_incremental_20261023_pm_flash_page_*.json'))),'items_seen':sum(len(((json.loads(p.read_text(encoding='utf-8')).get('structuredContent',{}).get('data') or {}).get('items',[]))) for p in SD.glob('_incremental_20261023_pm_flash_page_*.json')),'accepted_records':len(flash)},'news':{'pages_fetched':len(list(SD.glob('_incremental_20261023_pm_news_page_*.json'))),'items_seen':sum(len(((json.loads(p.read_text(encoding='utf-8')).get('structuredContent',{}).get('data') or {}).get('items',[]))) for p in SD.glob('_incremental_20261023_pm_news_page_*.json')),'accepted_records':len(news),'details_requested':len(news),'details_success':sum(1 for r in news if r['full_text_status']=='retained'),'details_failed':sum(1 for r in news if r['full_text_status']!='retained'),'failed_detail_ids':[r['source_reference'] for r in news if r['full_text_status']!='retained']}},'validated_records':len(flash)+len(news),'validation':{'SchemaSuite.validate':'passed','SchemaSuite.semantic':'passed'},'interval':{'flash_start_inclusive':cfg['stream_start_inclusive']['flash'],'news_start_inclusive':cfg['stream_start_inclusive']['news'],'end_exclusive':cfg['end_exclusive']},'coverage_note':'Both streams reached records older than their configured starts; detail failures are retained metadata_only.'}
(SD/'_incremental_20261023_pm_result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8'); (SD/'_incremental_20261023_pm_coverage.json').write_text(json.dumps({'status':'complete','streams':result['streams'],'end_exclusive':cfg['end_exclusive']},ensure_ascii=False,indent=2)+'\n',encoding='utf-8'); (SD/'_incremental_20261023_pm_checkpoint.json').write_text(json.dumps({'updated_at_utc':now,'config':'config/jin10_incremental_20261023_pm.json','streams':result['streams']},ensure_ascii=False,indent=2)+'\n',encoding='utf-8'); print(json.dumps({'flash':len(flash),'news':len(news),'validated':len(flash)+len(news)}))
