import sys as _bootstrap_sys
from pathlib import Path as _BootstrapPath
_bootstrap_sys.path.insert(0, str(_BootstrapPath(__file__).resolve().parents[2]))
import sys,json,hashlib,os
from pathlib import Path
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from schema_validation.validate import SchemaSuite
OUT=ROOT/'data/raw_news/jin10';SRC=OUT/'source_data';cfg=json.loads((ROOT/'config/jin10_incremental_20260922_am.json').read_text());now=datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace('+00:00','Z')
st={k:datetime.fromisoformat(v.replace('Z','+00:00')) for k,v in cfg['stream_start_inclusive'].items()};end=datetime.fromisoformat(cfg['end_exclusive'].replace('Z','+00:00'));cal=json.loads((ROOT/'config/calendars/xshg-2019-2026.json').read_text());sessions=set(cal['sessions']);cv=cal['calendar_version'];regs={k:'1.0.0-rc1' for k in ['vocabulary','event_taxonomy','sources','semantic_channels','economic_directions','relationship_types','linkage_methods','taxonomy_channel_mappings']}
def dt(x):return datetime.fromisoformat(x.replace('Z','+00:00')).astimezone(timezone.utc)
def lab(u):
 d=u.astimezone(ZoneInfo('Asia/Shanghai')).date().isoformat();return [{'market':'cn','calendar_id':'XSHG','calendar_version':cv,'timezone':'Asia/Shanghai','local_date':d,'day_type':'trading_day' if d in sessions else 'weekend'}]
def rec(ref,url,title,body,t,meta=False):
 u=dt(t);b=title if meta else body;return {'schema_version':'1.0.0-rc1','record_id':f'rec_jin10_{ref}','recorded_at':now,'document_id':f'doc_jin10_{ref}','registry_versions':regs,'source':'jin10','publisher':'金十数据','source_reference':ref,'source_url':url,'headline':title or '(无标题)','language':'zh-CN','full_text_status':'metadata_only' if meta else 'retained','retention_basis':'MCP metadata response' if meta else 'MCP response content','published_at_original':t,'original_timezone':'Asia/Shanghai','published_at_utc':u.isoformat().replace('+00:00','Z'),'published_at_et':u.astimezone(ZoneInfo('America/New_York')).isoformat(),'published_at_bjt':u.astimezone(ZoneInfo('Asia/Shanghai')).isoformat(),'retrieved_at_utc':now,'first_received_at':now,'availability':{'known_from':now,'available_at':now},'keywords':[],'mentioned_entities_raw':[],'market_day_labels':lab(u),'content_hash':{'algorithm':'sha256','value':hashlib.sha256(b.encode()).hexdigest(),'basis':'headline_utf8' if meta else 'body_utf8'},'collection_metadata':{'collector_version':'jin10-mcp-luna-v2','collection_rule_version':'jin10-incremental-20260921-am-v1','scope_type':'systematic_scope','scope_topics':['macro','company','industry'],'scope_selected_at':now,'dataset_version':'jin10-incremental-20260921-am-v1','collection_phase':'live'},**({} if meta else {'body':body})}
def pages(kind):
 a=[]
 for p in sorted(SRC.glob(f'_incremental_20260922_am_{kind}_page_*.json')):
  try:a+=json.loads(p.read_text(encoding='utf-8'))['data']['items']
  except:pass
 return a
def inwin(t,k):
 try:return st[k]<=dt(t)<end
 except:return False
def merge(kind,d,a):
 p=OUT/f'{kind}_{d}.json';old=json.loads(p.read_text(encoding='utf-8')) if p.exists() else [];by={x.get('source_reference'):x for x in old if x.get('source_reference') and hashlib.sha256(x.get(x.get('content_hash',{}).get('basis','headline_utf8').removesuffix('_utf8'),'').encode()).hexdigest()==x.get('content_hash',{}).get('value')};add=dup=0
 for x in a:
  if x['source_reference'] in by:dup+=1
  else:by[x['source_reference']]=x;add+=1
 arr=sorted(by.values(),key=lambda x:x.get('published_at_utc',''));tmp=p.with_suffix('.json.tmp');tmp.write_text(json.dumps(arr,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');os.replace(tmp,p);return len(arr),add,dup
flash=[]
for x in pages('flash'):
 if inwin(x['time'],'flash'):flash.append(rec(x['url'].rstrip('/').split('/')[-1],x['url'],x.get('title') or x['content'],x['content'],x['time']))
news=[];pending=[]
for x in pages('news'):
 if not inwin(x['time'],'news'):continue
 d=None
 try:
  w=json.loads((SRC/f"_incremental_20260922_am_news_detail_{x['id']}.json").read_text(encoding='utf-8'));d=w.get('data')
  if not d:d=json.loads(w['content'][0]['text']).get('data')
 except:pass
 if d and d.get('content'):r=rec(x['id'],x['url'],d.get('title') or x['title'],d['content'],d.get('time') or x['time'])
 else:pending.append(x['id']);r=rec(x['id'],x['url'],x['title'],x.get('introduction',''),x['time'],True)
 news.append(r)
suite=SchemaSuite(ROOT);passed=0;errors=[]
for r in flash+news:
 try:suite.validate('raw_news',r);suite.semantic('raw_news',r);passed+=1
 except Exception as e:errors.append({'record_id':r['record_id'],'error':str(e)})
days={}
for r in flash:days.setdefault(('flash',r['published_at_bjt'][:10].replace('-','')),[]).append(r)
for r in news:days.setdefault(('news',r['published_at_bjt'][:10].replace('-','')),[]).append(r)
merges=[(k,d,*merge(k,d,a)) for (k,d),a in days.items()];report={'run':'_incremental_20260922_am','pending_detail_ids':pending,'validation':{'attempted':len(flash)+len(news),'passed':passed,'failed':len(errors),'errors':errors},'streams':{'flash':{'pages':len(list(SRC.glob('_incremental_20260922_am_flash_page_*.json'))),'observed':len(pages('flash')),'window_items':len(flash)},'news':{'pages':len(list(SRC.glob('_incremental_20260922_am_news_page_*.json'))),'observed':len(pages('news')),'window_items':len(news)}},'daily_merge':merges,'time_window':cfg['stream_start_inclusive']|{'end_exclusive':cfg['end_exclusive']},'retrieved_at_utc':now,'status':'partial' if pending else 'complete'}
report['status']='partial'
report['blockers']=['Jin10 current heads stop before configured end_exclusive: flash 2026-09-22T03:13:52Z, news 2026-09-22T03:18:04Z; no later observations were returned.']
for suf,obj in [('coverage',report),('result',report)]:
 p=SRC/f'_incremental_20260922_am_{suf}.json';tmp=p.with_suffix('.json.tmp');tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');os.replace(tmp,p)
p=SRC/'_incremental_20260922_am_checkpoint.json';p.write_text(json.dumps({'run':'_incremental_20260922_am','last_successful_cursor':{'flash':'','news':''},'completed_at':now},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps(report,ensure_ascii=False))
