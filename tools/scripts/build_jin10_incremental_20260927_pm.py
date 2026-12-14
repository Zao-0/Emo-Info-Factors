import sys as _bootstrap_sys
from pathlib import Path as _BootstrapPath
_bootstrap_sys.path.insert(0, str(_BootstrapPath(__file__).resolve().parents[2]))
import sys,json,hashlib,os
from pathlib import Path
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from schema_validation.validate import SchemaSuite
OUT=ROOT/'data/raw_news/jin10'; SRC=OUT/'source_data'; RUN='_incremental_20260927_pm'
START={'flash':'2026-09-24T02:01:18Z','news':'2026-09-24T01:34:38Z'}; END='2026-09-27T13:03:16Z'
now=datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace('+00:00','Z')
st={k:datetime.fromisoformat(v.replace('Z','+00:00')) for k,v in START.items()}; end=datetime.fromisoformat(END.replace('Z','+00:00'))
cal=json.loads((ROOT/'config/calendars/xshg-2019-2026.json').read_text(encoding='utf8')); sessions=set(cal['sessions']); cv=cal['calendar_version']
regs={k:'1.0.0-rc1' for k in ['vocabulary','event_taxonomy','sources','semantic_channels','economic_directions','relationship_types','linkage_methods','taxonomy_channel_mappings']}
def dt(s): return datetime.fromisoformat(s.replace('Z','+00:00')).astimezone(timezone.utc)
def win(s,k):
 try:return st[k]<=dt(s)<end
 except:return False
def labels(u):
 d=u.astimezone(ZoneInfo('Asia/Shanghai')).date().isoformat(); return [{'market':'cn','calendar_id':'XSHG','calendar_version':cv,'timezone':'Asia/Shanghai','local_date':d,'day_type':'trading_day' if d in sessions else 'weekend'}]
def rec(ref,url,title,body,pub,retr,meta=False):
 u=dt(pub); text=title if meta else body
 r={'schema_version':'1.0.0-rc1','record_id':f'rec_jin10_{ref}','recorded_at':now,'document_id':f'doc_jin10_{ref}','registry_versions':regs,'source':'jin10','publisher':'金十数据','source_reference':ref,'source_url':url,'headline':title or '(无标题)','language':'zh-CN','full_text_status':'metadata_only' if meta else 'retained','retention_basis':'MCP metadata response' if meta else 'MCP response content','published_at_original':pub,'original_timezone':'Asia/Shanghai','published_at_utc':u.isoformat().replace('+00:00','Z'),'published_at_et':u.astimezone(ZoneInfo('America/New_York')).isoformat(),'published_at_bjt':u.astimezone(ZoneInfo('Asia/Shanghai')).isoformat(),'retrieved_at_utc':retr,'first_received_at':retr,'availability':{'known_from':retr,'available_at':retr},'keywords':[],'mentioned_entities_raw':[],'market_day_labels':labels(u),'content_hash':{'algorithm':'sha256','value':hashlib.sha256(text.encode()).hexdigest(),'basis':'headline_utf8' if meta else 'body_utf8'},'collection_metadata':{'collector_version':'jin10-mcp-luna-v2','collection_rule_version':'jin10-incremental-20260927-pm-v1','scope_type':'systematic_scope','scope_topics':['macro','company','industry'],'scope_selected_at':now,'dataset_version':'jin10-incremental-20260927-pm-v1','collection_phase':'live'}}
 if not meta:r['body']=body
 return r
def items(kind):
 a=[]
 for p in sorted(SRC.glob(f'{RUN}_{kind}_page_*.json')): a.extend(json.loads(p.read_text(encoding='utf8')).get('data',{}).get('items',[]))
 return a
def received(kind):
 p=next(iter(sorted(SRC.glob(f'{RUN}_{kind}_page_*.json'))),None)
 return json.loads(p.read_text(encoding='utf8')).get('received_at',now) if p else now
flash=[rec(x['url'].rstrip('/').split('/')[-1],x['url'],x.get('title') or x['content'],x['content'],x['time'],received('flash')) for x in items('flash') if win(x['time'],'flash')]
news=[];pending=[];detail_failures=[]
for x in items('news'):
 if not win(x['time'],'news'):continue
 p=SRC/f'{RUN}_news_detail_{x["id"]}.json'; d=None; retr=now
 try:
  w=json.loads(p.read_text(encoding='utf8'));retr=w.get('received_at',now);d=w.get('response',{}).get('data')
 except:pass
 if d and d.get('content'): news.append(rec(str(x['id']),x['url'],d.get('title') or x['title'],d['content'],d.get('time') or x['time'],retr))
 else:
  pending.append(str(x['id']));detail_failures.append({'id':str(x['id']),'reason':'detail unavailable'});news.append(rec(str(x['id']),x['url'],x['title'],x.get('introduction',''),x['time'],retr,True))
suite=SchemaSuite(ROOT);errors=[]
for r in flash+news:
 try:suite.validate('raw_news',r);suite.semantic('raw_news',r)
 except Exception as e:errors.append({'record_id':r['record_id'],'error':str(e)})
def merge(kind,day,rs):
 p=OUT/f'{kind}_{day}.json'; old=json.loads(p.read_text(encoding='utf8')) if p.exists() else []; by={r.get('source_reference'):r for r in old if r.get('source_reference')};add=dup=0
 for r in rs:
  if r['source_reference'] in by:dup+=1
  else:by[r['source_reference']]=r;add+=1
 arr=sorted(by.values(),key=lambda r:r.get('published_at_utc',''));tmp=p.with_suffix('.json.tmp');tmp.write_text(json.dumps(arr,ensure_ascii=False,indent=2)+'\n',encoding='utf8');os.replace(tmp,p);return {'file':p.name,'records_after':len(arr),'actual_new':add,'duplicates':dup}
merges=[]
for k,rs in [('flash',flash),('news',news)]:
 days={}
 for r in rs:days.setdefault(r['published_at_bjt'][:10].replace('-',''),[]).append(r)
 for d,rows in days.items():merges.append(merge(k,d,rows))
fo=[x['time'] for x in items('flash')];no=[x['time'] for x in items('news')]
report={'run':RUN,'retrieved_at_utc':now,'time_window':{'flash_start_inclusive':START['flash'],'news_start_inclusive':START['news'],'end_exclusive':END},'streams':{'flash':{'pages':len(list(SRC.glob(f'{RUN}_flash_page_*.json'))),'observed':len(items('flash')),'window_records':len(flash)},'news':{'pages':len(list(SRC.glob(f'{RUN}_news_page_*.json'))),'observed':len(items('news')),'window_records':len(news)},},'detail_failures':detail_failures,'pending_detail_ids':pending,'validation':{'attempted':len(flash)+len(news),'passed':len(flash)+len(news)-len(errors),'failed':len(errors),'errors':errors},'daily_merge':merges,'coverage_end_observed':{'flash':max(fo,key=dt) if fo else None,'news':max(no,key=dt) if no else None},'coverage_start_observed':{'flash':min(fo,key=dt) if fo else None,'news':min(no,key=dt) if no else None},'gaps':['Both streams stopped before configured start: flash oldest available is 2026-09-25T20:57:36+08:00 and news oldest is 2026-09-25T21:27:25+08:00; requested starts 2026-09-24T02:01:18Z and 2026-09-24T01:34:38Z are not covered.','Both streams returned has_more=false before the configured start; prior head gap cannot be recovered in this run.'],'status':'partial'}
for s in ['coverage','result']:(SRC/f'{RUN}_{s}.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
(SRC/f'{RUN}_checkpoint.json').write_text(json.dumps({'run':RUN,'last_successful_cursor':{'flash':'','news':''},'completed_at':now,'pages':{'flash':len(list(SRC.glob(f'{RUN}_flash_page_*.json'))),'news':len(list(SRC.glob(f'{RUN}_news_page_*.json')))},'oldest_observed':report['coverage_start_observed']},ensure_ascii=False,indent=2)+'\n',encoding='utf8')
print(json.dumps(report,ensure_ascii=False))
