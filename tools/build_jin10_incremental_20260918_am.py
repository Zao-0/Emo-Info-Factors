import json, hashlib, re
from pathlib import Path
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
ROOT=Path(__file__).resolve().parents[1]; SD=ROOT/'data/raw_news/jin10/source_data'; OUT=ROOT/'data/raw_news/jin10'
START=datetime.fromisoformat('2026-09-16T09:50:22+08:00'); END=datetime.fromisoformat('2026-09-18T10:01:37+08:00')
NOW=datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace('+00:00','Z')
REG={k:'1.0.0-rc1' for k in ['vocabulary','event_taxonomy','sources','semantic_channels','economic_directions','relationship_types','linkage_methods','taxonomy_channel_mappings']}
CAL='exchange-calendars-4.13.2-XSHG'
def bjt(t): return datetime.fromisoformat(t).astimezone(ZoneInfo('Asia/Shanghai'))
def load(p): return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def write_atomic(p,x):
 p=Path(p); tmp=p.with_suffix(p.suffix+'.tmp'); tmp.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n',encoding='utf-8'); tmp.replace(p)
def labels(t):
 d=bjt(t).date().isoformat(); return [{'market':'cn','calendar_id':'XSHG','calendar_version':CAL,'timezone':'Asia/Shanghai','local_date':d,'day_type':'trading_day'}]
def rec(kind,x,detail=None):
 t=x['time']; dt=datetime.fromisoformat(t); ident=(x.get('url','').rstrip('/').split('/')[-1] or x.get('id'))
 if kind=='flash': headline=x.get('title') or x['content'][:120]; body=x['content']; ref=x['url']; rid='rec_jin10_'+ident
 else:
  d=(detail or {}).get('data') or {}; headline=x['title']; body=d.get('content') or ''; ref=x['id']; rid='rec_jin10_'+x['id']
 retained=bool(body); basis='body_utf8' if retained else 'headline_utf8'; pubutc=dt.astimezone(timezone.utc).isoformat().replace('+00:00','Z'); bt=bjt(t)
 out={'schema_version':'1.0.0-rc1','record_id':rid,'recorded_at':NOW,'document_id':'doc_jin10_'+ident,'registry_versions':REG,'source':'jin10','publisher':'金十数据','source_reference':ref,'source_url':x['url'],'headline':headline,'language':'zh-CN','full_text_status':'retained' if retained else 'metadata_only','retention_basis':'MCP response content' if retained else 'MCP metadata response','published_at_original':t,'original_timezone':'Asia/Shanghai','published_at_utc':pubutc,'published_at_et':datetime.fromisoformat(pubutc.replace('Z','+00:00')).astimezone(ZoneInfo('America/New_York')).isoformat(),'published_at_bjt':bt.isoformat(),'retrieved_at_utc':NOW,'first_received_at':NOW,'availability':{'known_from':NOW,'available_at':NOW},'keywords':[],'mentioned_entities_raw':[],'market_day_labels':labels(t),'content_hash':{'algorithm':'sha256','value':hashlib.sha256((body if retained else headline).encode()).hexdigest(),'basis':basis},'collection_metadata':{'collector_version':'jin10-mcp-luna-v2','collection_rule_version':'cn-news-incremental-20260918-am-v1','scope_type':'systematic_scope','scope_topics':['macro','company','industry'],'scope_selected_at':NOW,'dataset_version':'cn-news-incremental-20260918-am-v1','collection_phase':'live'}}
 if retained: out['body']=body
 return out
flash=[]
for f in SD.glob('_incremental_20260917_am_flash_page_*.json'): flash += load(f)
for f in SD.glob('_incremental_20260918_am_flash_page_*.json'): flash += load(f)
seen={}
for x in flash:
 t=datetime.fromisoformat(x['time'])
 if START<=t<END: seen[x['url']]=x
details={}
for f in SD.glob('_incremental_20260918_am_news_detail_*.json'):
 z=load(f); d=z.get('data') if isinstance(z,dict) else None
 if d and d.get('id'): details[str(d['id'])]=d
news=[]
for f in SD.glob('_incremental_20260917_am_news_page_*.json'):
 for x in load(f):
  t=datetime.fromisoformat(x['time'])
  if START<=t<END: news.append(x)
for f in SD.glob('_incremental_20260918_am_news_page_*.json'):
 for x in load(f):
  t=datetime.fromisoformat(x['time'])
  if START<=t<END: news.append(x)
news={x['id']:x for x in news}
for day in sorted({bjt(x['time']).date().isoformat() for x in seen.values()}):
 p=OUT/f'flash_{day.replace("-","")}.json'; old=load(p) if p.exists() else []; ids={r['record_id'] for r in old}; add=[rec('flash',x) for x in seen.values() if bjt(x['time']).date().isoformat()==day and 'rec_jin10_'+x['url'].rstrip('/').split('/')[-1] not in ids]; write_atomic(p,old+add)
for day in sorted({bjt(x['time']).date().isoformat() for x in news.values()}):
 p=OUT/f'news_{day.replace("-","")}.json'; old=load(p) if p.exists() else []; fresh={('rec_jin10_'+str(x['id'])):rec('news',x,details.get(str(x['id']))) for x in news.values() if bjt(x['time']).date().isoformat()==day}; old=[r for r in old if not (r['record_id'] in fresh and r.get('full_text_status')=='metadata_only' and fresh[r['record_id']].get('full_text_status')=='retained')]; ids={r['record_id'] for r in old}; add=[r for k,r in fresh.items() if k not in ids]; write_atomic(p,old+add)
print(json.dumps({'flash_observed':len(seen),'news_observed':len(news),'detail_success':len(details),'now':NOW},ensure_ascii=False))
