import json,glob,hashlib
from pathlib import Path
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
ROOT=Path('C:/works/FinML'); out=ROOT/'data/raw_news/jin10'; src=out/'source_data'; now=datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z')
starts={'flash':datetime.fromisoformat('2026-11-30T07:28:28+00:00'),'news':datetime.fromisoformat('2026-11-30T07:25:20+00:00')}; end=datetime.fromisoformat('2026-12-01T06:01:35+00:00')
def dt(s): return datetime.fromisoformat(s.replace('Z','+00:00'))
def template(k): return json.loads(next(out.glob(f'{k}_20261130.json')).read_text(encoding='utf8'))[0]
def make(k,it,body=None):
 t=dt(it['time']); u=t.astimezone(timezone.utc)
 if not(starts[k]<=u<end): return None
 x=json.loads(json.dumps(template(k),ensure_ascii=False)); ident=str(it.get('id') or it['url'].rstrip('/').split('/')[-1]); content=body if body is not None else it.get('content','')
 x.update({'record_id':f'rec_jin10_{ident}','document_id':f'doc_jin10_{ident}','recorded_at':now,'retrieved_at_utc':now,'first_received_at':now,'source_reference':it.get('url') if k=='flash' else ident,'source_url':it.get('url',''),'headline':it.get('title') or content[:120],'published_at_original':it['time'],'published_at_utc':u.isoformat(timespec='seconds').replace('+00:00','Z'),'published_at_et':u.astimezone(ZoneInfo('America/New_York')).isoformat(),'published_at_bjt':u.astimezone(ZoneInfo('Asia/Shanghai')).isoformat(),'availability':{'known_from':now,'available_at':now},'retention_basis':'Jin10 MCP get_news returned text; source response preserved' if k=='news' else 'Jin10 MCP list_flash returned content; source response preserved','full_text_status':'retained' if content else 'metadata_only','collection_metadata':{'collector_version':'jin10-mcp-luna-v2','collection_rule_version':'jin10-incremental-20261201-v1','scope_type':'systematic_scope','scope_topics':['macro','company','industry'],'scope_selected_at':now,'dataset_version':'jin10-incremental-20261201-v1','collection_phase':'live'}})
 if content:x['body']=content
 else:x.pop('body',None);x['retention_basis']='MCP metadata response';x['content_hash']['basis']='headline_utf8'
 b=u.astimezone(ZoneInfo('Asia/Shanghai')); x['market_day_labels']=[{'market':'cn','calendar_id':'XSHG','calendar_version':'exchange-calendars-4.13.2-XSHG','timezone':'Asia/Shanghai','local_date':b.date().isoformat(),'day_type':'trading_day' if b.weekday()<5 else 'weekend'}]
 field=x['content_hash']['basis'].removesuffix('_utf8');x['content_hash']['value']=hashlib.sha256(x[field].encode()).hexdigest();return x
new={'flash':[],'news':[]}
for k in ('flash','news'):
 seen=set(); items=[]
 for p in sorted(src.glob(f'_incremental_20261201_{k}_page_*.json')):items += json.loads(p.read_text(encoding='utf8')).get('items',[])
 for it in items:
  if k=='news':
   d=json.loads((src/f'_incremental_20261201_news_detail_{it["id"]}.json').read_text(encoding='utf8')); body=(d.get('data') or {}).get('content','');r=make(k,it,body)
  else:r=make(k,it)
  if r and r['record_id'] not in seen:new[k].append(r);seen.add(r['record_id'])
 print(k,'observed',len(items),'accepted',len(new[k]))
 by={}
 for r in new[k]:by.setdefault(r['published_at_bjt'][:10],[]).append(r)
 for day,rs in by.items():
  p=out/f'{k}_{day.replace("-","")}.json';old=json.loads(p.read_text(encoding='utf8')) if p.exists() else []; ids={r['record_id'] for r in rs}; merged=[r for r in old if r['record_id'] not in ids]+rs;merged.sort(key=lambda r:r['published_at_utc']);p.write_text(json.dumps(merged,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print(p.name,len(merged))
(src/'_incremental_20261201_new_records.json').write_text(json.dumps(new,ensure_ascii=False),encoding='utf8')
