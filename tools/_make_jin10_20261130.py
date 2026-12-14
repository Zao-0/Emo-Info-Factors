import json,glob,hashlib,os
from pathlib import Path
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
ROOT=Path('C:/works/FinML')
out=ROOT/'data/raw_news/jin10'; src=out/'source_data'
now=datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z')
start={'flash':datetime.fromisoformat('2026-11-26T01:51:56+00:00'),'news':datetime.fromisoformat('2026-11-26T01:52:40+00:00')}
end=datetime.fromisoformat('2026-11-30T07:34:15+00:00')
def parse(s): return datetime.fromisoformat(s.replace('Z','+00:00'))
def template(kind):
  p=next(out.glob(f'{kind}_20261126.json'))
  return json.loads(p.read_text(encoding='utf-8'))[0]
def calendar_label(date):
  # verified against bundled XSHG calendar: weekdays in 2026-11-28..30, with 28-29 weekend
  return 'trading_day' if date.weekday()<5 else 'weekend'
def rec(kind,item,body=None):
  ts=parse(item['time']); utc=ts.astimezone(timezone.utc)
  if not (start[kind] <= utc < end): return None
  x=json.loads(json.dumps(template(kind),ensure_ascii=False))
  ident=(item.get('id') or item['url'].rstrip('/').split('/')[-1])
  if kind=='flash': ident=ident
  title=item.get('title') or ''
  content=body if body is not None else item.get('content','')
  x.update({
   'record_id':f'rec_jin10_{ident}','document_id':f'doc_jin10_{ident}',
   'recorded_at':now,'retrieved_at_utc':now,'first_received_at':now,
   'source_reference': item.get('url') if kind=='flash' else str(ident),
   'source_url':item.get('url',''),'headline': title or content[:120],
   'published_at_original':item['time'],'published_at_utc':utc.isoformat(timespec='seconds').replace('+00:00','Z'),
   'published_at_et':utc.astimezone(ZoneInfo('America/New_York')).isoformat(),
   'published_at_bjt':utc.astimezone(ZoneInfo('Asia/Shanghai')).isoformat(),
   'availability':{'known_from':now,'available_at':now},
   'full_text_status':'retained' if content else 'metadata-only',
   'retention_basis':'Jin10 MCP get_news returned text; source response preserved' if kind=='news' else 'Jin10 MCP list_flash returned content; source response preserved',
   'collection_metadata':{
      'collector_version':'jin10-mcp-luna-v2','collection_rule_version':'jin10-incremental-20261130-v1',
      'scope_type':'systematic_scope','scope_topics':['macro','company','industry'],
      'scope_selected_at':now,'dataset_version':'jin10-incremental-20261130-v1','collection_phase':'live'
   }
  })
  if content:
   x['body']=content
  else:
   x.pop('body',None)
   x['full_text_status']='metadata_only'
   x['retention_basis']='MCP metadata response'
   x['content_hash']['basis']='headline_utf8'
  d=x['published_at_bjt'][:10]; x['market_day_labels']=[{'market':'cn','calendar_id':'XSHG','calendar_version':'exchange-calendars-4.13.2-XSHG','timezone':'Asia/Shanghai','local_date':d,'day_type':calendar_label(ts.astimezone(ZoneInfo('Asia/Shanghai')).date())}]
  basis=x['content_hash']['basis'].removesuffix('_utf8'); x['content_hash']['value']=hashlib.sha256(x[basis].encode()).hexdigest()
  return x
new={'flash':[],'news':[]}; obs={}
for kind in ('flash','news'):
  pages=sorted(src.glob(f'_incremental_20261130_{kind}_page_*.json'))
  seen=set()
  for p in pages:
    d=json.loads(p.read_text(encoding='utf8')); obs[kind]=obs.get(kind,[])+d.get('items',[])
    for it in d.get('items',[]):
      r=None
      if kind=='news':
       ident=str(it['id']); detail=src/f'_incremental_20261130_news_detail_{ident}.json'
       dd=json.loads(detail.read_text(encoding='utf8')) if detail.exists() else {}
       body=(dd.get('data') or {}).get('content','') if isinstance(dd,dict) else ''
       if not body: body=None
       r=rec(kind,it,body)
      else:r=rec(kind,it)
      if r and r['record_id'] not in seen: new[kind].append(r); seen.add(r['record_id'])
  print(kind,'observed',len(obs[kind]),'accepted',len(new[kind]))
  # merge daily arrays
  byday={}
  for r in new[kind]: byday.setdefault(r['published_at_bjt'][:10],[]).append(r)
  for d,rs in byday.items():
    fp=out/f'{kind}_{d.replace("-","")}.json'
    old=json.loads(fp.read_text(encoding='utf8')) if fp.exists() else []
    ids={r['record_id'] for r in old}; merged=[r for r in old if r['record_id'] not in {q['record_id'] for q in rs}]+rs
    merged.sort(key=lambda r:r['published_at_utc'])
    fp.write_text(json.dumps(merged,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print(fp.name,len(old),'->',len(merged))
json.dump({'flash':new['flash'],'news':new['news']},open(src/'_incremental_20261130_new_records.json','w',encoding='utf8'),ensure_ascii=False)
