import json,hashlib
from pathlib import Path
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
import sys
sys.path.insert(0,str(Path('C:/works/FinML')))
from schema_validation.validate import SchemaSuite
R=Path('C:/works/FinML'); O=R/'data/raw_news/jin10'; S=O/'source_data'; RUN='_incremental_20261209'
st={'flash':datetime.fromisoformat('2026-12-08T06:00:59+00:00'),'news':datetime.fromisoformat('2026-12-08T06:06:48+00:00')}; end=datetime.fromisoformat('2026-12-09T08:56:18+00:00'); now=datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z')
cal=json.loads((R/'config/calendars/xshg-2019-2026.json').read_text(encoding='utf8')); sessions=set(cal['sessions'])
def dt(x): return datetime.fromisoformat(x.replace('Z','+00:00'))
def oldload(p):
 try:return json.loads(p.read_text(encoding='utf8')) if p.exists() and p.stat().st_size else []
 except Exception:return []
def detail(i):
 for p in reversed(sorted(S.glob(f'*news_detail_{i}.json'))):
  try:
   x=json.loads(p.read_text(encoding='utf8')); d=x.get('structuredContent',{}).get('data') or x.get('data') or {}; c=d.get('content','')
   if c:return c,'Jin10 MCP get_news returned text; source response preserved'
  except Exception: pass
 return '','MCP metadata response; body unavailable after archive check'
def make(k,it):
 t=dt(it['time']); u=t.astimezone(timezone.utc)
 if not st[k]<=u<end:return None
 i=str(it.get('id') or it['url'].rstrip('/').split('/')[-1]); body=it.get('content',''); basis='body_utf8'; rb='Jin10 MCP list_flash returned content; source response preserved'
 if k=='news':body,rb=detail(i)
 x=json.loads(next(O.glob(f'{k}_20261208.json')).read_text(encoding='utf8'))[0].copy()
 x.update(record_id=f'rec_jin10_{i}',document_id=f'doc_jin10_{i}',recorded_at=now,retrieved_at_utc=now,first_received_at=now,source_reference=it.get('url') if k=='flash' else i,source_url=it.get('url',''),headline=it.get('title') or (body[:120] or it.get('introduction','')[:120]),published_at_original=it['time'],published_at_utc=u.isoformat(timespec='seconds').replace('+00:00','Z'),published_at_et=u.astimezone(ZoneInfo('America/New_York')).isoformat(),published_at_bjt=u.astimezone(ZoneInfo('Asia/Shanghai')).isoformat(),availability={'known_from':now,'available_at':now},full_text_status='retained' if body else 'metadata_only',retention_basis=rb,collection_metadata={'collector_version':'jin10-mcp-luna-v2','collection_rule_version':'jin10-incremental-20261209-v1','scope_type':'systematic_scope','scope_topics':['macro','company','industry'],'scope_selected_at':now,'dataset_version':'jin10-incremental-20261209-v1','collection_phase':'live'})
 if body:x['body']=body
 else:x.pop('body',None);basis='headline_utf8'
 x['content_hash']['basis']=basis; x['content_hash']['value']=hashlib.sha256(x['headline' if basis[0]=='h' else 'body'].encode()).hexdigest()
 b=u.astimezone(ZoneInfo('Asia/Shanghai')); day=b.date().isoformat(); x['market_day_labels']=[{'market':'cn','calendar_id':'XSHG','calendar_version':cal['calendar_version'],'timezone':'Asia/Shanghai','local_date':day,'day_type':'trading_day' if day in sessions else 'weekend'}]; return x
new={}; merges=[]; val={'attempted':0,'passed':0,'failed':0,'errors':[]}; suite=SchemaSuite(R)
for k in ('flash','news'):
 items=[]
 for p in sorted(S.glob(f'{RUN}_{k}_page_*.json')):
  z=json.loads(p.read_text(encoding='utf8')); items+=(z.get('data') or z).get('items',[])
 seen=set(); new[k]=[r for it in items if (r:=make(k,it)) and r['record_id'] not in seen and not seen.add(r['record_id'])]
 by={}
 for r in new[k]:by.setdefault(r['published_at_bjt'][:10],[]).append(r)
 for day,add in by.items():
  p=O/f'{k}_{day.replace("-","")}.json'; old=oldload(p); ids={r['record_id'] for r in add}; merged=[r for r in old if r['record_id'] not in ids]+add; merged.sort(key=lambda r:r['published_at_utc'])
  for r in merged:
   val['attempted']+=1
   try:suite.validate('raw_news',r);suite.semantic('raw_news',r);val['passed']+=1
   except Exception as e:val['failed']+=1;val['errors'].append({'record_id':r['record_id'],'error':str(e)})
  p.write_text(json.dumps(merged,ensure_ascii=False,indent=2)+'\n',encoding='utf8'); merges.append({'file':p.name,'records_after':len(merged),'actual_new':len([r for r in add if r['record_id'] not in {x['record_id'] for x in old}])})
(S/f'{RUN}_new_records.json').write_text(json.dumps(new,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
prior=json.loads((S/'_incremental_20261208_result.json').read_text(encoding='utf8')); inherited=prior.get('pending_detail_ids_all',[]); streams={}
for k in ('flash','news'):
 items=[]
 for p in sorted(S.glob(f'{RUN}_{k}_page_*.json')):
  z=json.loads(p.read_text(encoding='utf8'));items+=(z.get('data') or z).get('items',[])
 ts=[r['published_at_utc'] for r in new[k]]; obs=[x['time'] for x in items]; pend=[r['source_reference'] for r in new[k] if r['full_text_status']=='metadata_only'] if k=='news' else []
 last=json.loads(sorted(S.glob(f'{RUN}_{k}_page_*.json'))[-1]).get('data',{}).get('next_cursor','') if False else ''
 z=json.loads(sorted(S.glob(f'{RUN}_{k}_page_*.json'))[-1].read_text(encoding='utf8')); last=(z.get('data') or {}).get('next_cursor','')
 streams[k]={'requested_start':st[k].isoformat().replace('+00:00','Z'),'api_oldest_observed':min(obs) if obs else None,'accepted_oldest':min(ts) if ts else None,'observed_newest':max(obs) if obs else None,'accepted_newest':max(ts) if ts else None,'pages':len(list(S.glob(f'{RUN}_{k}_page_*.json'))),'observed_items':len(items),'window_records':len(new[k]),'metadata_only_count':len(pend),'pending_detail_ids':pend,'last_successful_cursor':last}
gaps=list(prior.get('historical_unreachable_intervals',[]))+[f"{k} API history terminated at {streams[k]['api_oldest_observed']}; requested interval before this boundary remains unreachable." for k in ('flash','news')]; allpend=sorted(set(map(str,inherited))|set(sum([v['pending_detail_ids'] for v in streams.values()],[]))); tw={'flash_start_inclusive':'2026-12-08T06:00:59Z','news_start_inclusive':'2026-12-08T06:06:48Z','end_exclusive':'2026-12-09T08:56:18Z'}
cov={'run':RUN,'retrieved_at_utc':now,'time_window':tw,'streams':streams,'end_exclusive':tw['end_exclusive'],'gaps':gaps,'source_head_note':'An observed source head earlier than cutoff is a source boundary, not evidence of missing items.','pending_detail_ids_all':allpend}
res={'run':RUN,'retrieved_at_utc':now,'time_window':tw,'streams':streams,'end_exclusive':tw['end_exclusive'],'gaps':gaps,'detail_failures':[],'pending_detail_ids':sum([v['pending_detail_ids'] for v in streams.values()],[]),'inherited_pending_detail_ids':inherited,'pending_detail_ids_all':allpend,'validation':val,'daily_merge':merges,'actual_new_records':sum(len(x) for x in new.values()),'status':'partial','historical_unreachable_intervals':gaps}
(S/f'{RUN}_checkpoint.json').write_text(json.dumps({'run':RUN,'recorded_at_utc':now,'streams':streams,'last_successful_cursor':{k:v['last_successful_cursor'] for k,v in streams.items()}},ensure_ascii=False,indent=2)+'\n',encoding='utf8');(S/f'{RUN}_coverage.json').write_text(json.dumps(cov,ensure_ascii=False,indent=2)+'\n',encoding='utf8');(S/f'{RUN}_result.json').write_text(json.dumps(res,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print(json.dumps(res,ensure_ascii=False,indent=2))
