import json,hashlib,sys
from pathlib import Path
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
ROOT=Path(__file__).resolve().parents[1]; SD=ROOT/'data/raw_news/jin10/source_data'; OUT=ROOT/'data/raw_news/jin10'; sys.path.insert(0,str(ROOT))
from schema_validation.validate import SchemaSuite
START={'flash':datetime.fromisoformat('2026-11-25T05:01:58+00:00'),'news':datetime.fromisoformat('2026-11-25T04:10:46+00:00')}
END=datetime.fromisoformat('2026-11-26T02:05:16+00:00'); NOW=datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z')
CAL=json.loads((ROOT/'config/calendars/xshg-2019-2026.json').read_text(encoding='utf-8')); SESS=set(CAL['sessions'])
REG={k:'1.0.0-rc1' for k in ['vocabulary','event_taxonomy','sources','semantic_channels','economic_directions','relationship_types','linkage_methods','taxonomy_channel_mappings']}
def load(p): return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def atomic(p,x): q=Path(str(p)+'.tmp'); q.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n',encoding='utf-8'); q.replace(p)
def dt(t): return datetime.fromisoformat(t.replace('Z','+00:00'))
def pages(kind):
 out=[]
 for p in sorted(SD.glob(f'_incremental_20261126_{kind}_page_*.json')): out += load(p)['data']['items']
 return out
def rec(kind,x,d=None):
 t=dt(x['time']); pu=t.astimezone(timezone.utc).isoformat().replace('+00:00','Z'); bt=t.astimezone(ZoneInfo('Asia/Shanghai'))
 ident=(x.get('url','').rstrip('/').split('/')[-1] or str(x.get('id')))
 if kind=='flash': head=x.get('title') or x.get('content','')[:120]; body=x.get('content',''); ref=x['url']; rid='rec_jin10_'+ident
 else: head=x.get('title',''); body=(d or {}).get('content') or ''; ref=str(x['id']); rid='rec_jin10_'+str(x['id'])
 retained=bool(body); basis='body_utf8' if retained else 'headline_utf8'; day=bt.date().isoformat()
 r={'schema_version':'1.0.0-rc1','record_id':rid,'recorded_at':NOW,'document_id':'doc_jin10_'+ident,'registry_versions':REG,'source':'jin10','publisher':'金十数据','source_reference':ref,'source_url':x.get('url',''),'headline':head,'language':'zh-CN','full_text_status':'retained' if retained else 'metadata_only','retention_basis':'MCP response content' if retained else 'MCP metadata response','published_at_original':x['time'],'original_timezone':'Asia/Shanghai','published_at_utc':pu,'published_at_et':t.astimezone(ZoneInfo('America/New_York')).isoformat(),'published_at_bjt':bt.isoformat(),'retrieved_at_utc':NOW,'first_received_at':NOW,'availability':{'known_from':NOW,'available_at':NOW},'keywords':[],'mentioned_entities_raw':[],'market_day_labels':[{'market':'cn','calendar_id':'XSHG','calendar_version':CAL['calendar_version'],'timezone':'Asia/Shanghai','local_date':day,'day_type':'trading_day' if day in SESS else 'weekend'}],'content_hash':{'algorithm':'sha256','value':hashlib.sha256((body if retained else head).encode('utf-8')).hexdigest(),'basis':basis},'collection_metadata':{'collector_version':'jin10-mcp-luna-v2','collection_rule_version':'jin10-incremental-20261126-v1','scope_type':'systematic_scope','scope_topics':['macro','company','industry'],'scope_selected_at':NOW,'dataset_version':'jin10-incremental-20261126-v1','collection_phase':'live'}}
 if retained:r['body']=body
 return r
details={}
for p in SD.glob('_incremental_20261126_news_detail_*.json'):
 d=load(p).get('data')
 if isinstance(d,dict) and d.get('id') is not None: details[str(d['id'])]=d
fresh={'flash':{},'news':{}}; observed={}
for kind in ('flash','news'):
 src=[x for x in pages(kind) if START[kind]<=dt(x['time'])<END]; observed[kind]=src
 for x in src:
  r=rec(kind,x,details.get(str(x.get('id')))); fresh[kind].setdefault(r['published_at_bjt'][:10],{})[r['record_id']]=r
merges=[]
for day in sorted(set(fresh['flash'])|set(fresh['news'])):
 for kind in ('flash','news'):
  rs=fresh[kind].get(day,{})
  if not rs: continue
  p=OUT/f'{kind}_{day.replace("-","")}.json'; old=load(p) if p.exists() else []; oldids={q['record_id'] for q in old}; by={q['record_id']:q for q in old}
  for rid,r in rs.items():
   if rid not in by or (by[rid].get('full_text_status')=='metadata_only' and r.get('full_text_status')=='retained'): by[rid]=r
  atomic(p,list(by.values())); merges.append({'file':p.name,'records_after':len(by),'actual_new':sum(rid not in oldids for rid in rs)})
suite=SchemaSuite(ROOT); errors=[]; attempted=passed=0
for m in merges:
 p=OUT/m['file']
 for r in load(p):
  attempted+=1
  try: suite.validate('raw_news',r); suite.semantic('raw_news',r); passed+=1
  except Exception as e: errors.append({'file':p.name,'record_id':r.get('record_id'),'error':str(e)})
def obs(kind,which):
 vals=[dt(x['time']) for x in observed[kind]]
 return (min(vals) if vals else None, max(vals) if vals else None)[which]
fo,fn=obs('flash',0),obs('flash',1); no,nn=obs('news',0),obs('news',1)
prior=load(SD/'_incremental_20261125_result.json'); inherited=prior.get('pending_detail_ids_all',[])
gaps=list(prior.get('historical_unreachable_intervals',[]))
for k,o in [('flash',fo),('news',no)]:
 if not o or o>START[k]: gaps.append(f'{k} historical interval before api_oldest_observed {o.isoformat() if o else "null"} remains unreachable; requested_start {START[k].isoformat().replace("+00:00","Z")}.')
coverage={'flash':{'requested_start':START['flash'].isoformat().replace('+00:00','Z'),'api_oldest_observed':fo.isoformat() if fo else None,'accepted_oldest':fo.isoformat() if fo else None,'observed_newest':fn.isoformat() if fn else None,'pages':len(list(SD.glob('_incremental_20261126_flash_page_*.json'))),'observed_items':len(observed['flash']),'window_records':len(observed['flash'])},'news':{'requested_start':START['news'].isoformat().replace('+00:00','Z'),'api_oldest_observed':no.isoformat() if no else None,'accepted_oldest':no.isoformat() if no else None,'observed_newest':nn.isoformat() if nn else None,'pages':len(list(SD.glob('_incremental_20261126_news_page_*.json'))),'observed_items':len(observed['news']),'window_records':len(observed['news'])},'end_exclusive':END.isoformat().replace('+00:00','Z'),'gaps':gaps,'source_head_note':'An observed source head earlier than cutoff is a source boundary, not evidence of missing items.'}
pending=[str(x) for x in observed['news'] if not details.get(str(x.get('id')))]
result={'run':'_incremental_20261126','retrieved_at_utc':NOW,'time_window':{'flash_start_inclusive':coverage['flash']['requested_start'],'news_start_inclusive':coverage['news']['requested_start'],'end_exclusive':coverage['end_exclusive']},'streams':coverage,'detail_failures':pending,'pending_detail_ids':pending,'inherited_pending_detail_ids':inherited,'pending_detail_ids_all':sorted(set(inherited)|set(pending)),'validation':{'attempted':attempted,'passed':passed,'failed':len(errors),'errors':errors},'daily_merge':merges,'actual_new_records':sum(m['actual_new'] for m in merges),'status':'complete' if not errors and not gaps else 'partial','historical_unreachable_intervals':gaps}
checkpoint={'run':'_incremental_20261126','completed_at_utc':NOW,'last_successful_cursor':{'flash':load(sorted(SD.glob('_incremental_20261126_flash_page_*.json'))[-1])['data'].get('next_cursor',''),'news':load(sorted(SD.glob('_incremental_20261126_news_page_*.json'))[-1])['data'].get('next_cursor','')},'pages':{'flash':coverage['flash']['pages'],'news':coverage['news']['pages']},'api_oldest_observed':{'flash':coverage['flash']['api_oldest_observed'],'news':coverage['news']['api_oldest_observed']},'accepted_oldest':{'flash':coverage['flash']['accepted_oldest'],'news':coverage['news']['accepted_oldest']},'requested_start':{'flash':coverage['flash']['requested_start'],'news':coverage['news']['requested_start']},'validation':result['validation'],'pending_detail_ids':pending,'inherited_pending_detail_ids':inherited,'pending_detail_ids_all':result['pending_detail_ids_all']}
atomic(SD/'_incremental_20261126_coverage.json',coverage); atomic(SD/'_incremental_20261126_result.json',result); atomic(SD/'_incremental_20261126_checkpoint.json',checkpoint)
print(json.dumps(result,ensure_ascii=False,indent=2))


