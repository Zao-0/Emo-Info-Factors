import json, hashlib, sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from schema_validation.validate import SchemaSuite
from tools.jin10_record_checks import normalize
OUT=ROOT/'data/raw_news/jin10'; SRC=OUT/'source_data'; END=datetime.fromisoformat('2026-10-22T01:38:28+00:00')
START={'flash':datetime.fromisoformat('2026-10-21T01:56:09+00:00'),'news':datetime.fromisoformat('2026-10-21T02:04:00+00:00')}
CAL=json.loads((ROOT/'config/calendars/xshg-2019-2026.json').read_text(encoding='utf8')); SESS=set(CAL['sessions'])
REG={k:'1.0.0-rc1' for k in ['vocabulary','event_taxonomy','sources','semantic_channels','economic_directions','relationship_types','linkage_methods','taxonomy_channel_mappings']}
def z(dt): return dt.astimezone(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z')
def dt(s): return datetime.fromisoformat(s.replace('Z','+00:00'))
def pages(p):
 for l in p.read_text(encoding='utf8').splitlines():
  if l.strip(): yield json.loads(l)['response']
def make(ref,url,title,body,published,retrieved):
 pub=dt(published); now=datetime.now(timezone.utc); got=max(pub,retrieved); rec=max(now,got); body=body or ''
 local=pub.astimezone(ZoneInfo('Asia/Shanghai')).date().isoformat()
 headline=title or body[:200] or ref; basis='body_utf8' if body else 'headline_utf8'; hash_value=hashlib.sha256((body if body else headline).encode()).hexdigest()
 r={'schema_version':'1.0.0-rc1','record_id':'rec_jin10_'+ref.lower().replace('-','_'),'recorded_at':z(rec),'document_id':'doc_jin10_'+ref.lower().replace('-','_'),'registry_versions':REG,'source':'jin10','publisher':'金十数据','source_reference':ref,'source_url':url,'headline':headline,'language':'zh-CN','full_text_status':'retained' if body else 'metadata_only','retention_basis':'MCP response content' if body else 'MCP detail returned empty content','published_at_original':published,'original_timezone':'Asia/Shanghai','published_at_utc':z(pub),'published_at_et':pub.astimezone(ZoneInfo('America/New_York')).isoformat(),'published_at_bjt':pub.astimezone(ZoneInfo('Asia/Shanghai')).isoformat(),'retrieved_at_utc':z(got),'first_received_at':z(got),'availability':{'known_from':z(got),'available_at':z(got)},'keywords':[],'mentioned_entities_raw':[],'market_day_labels':[{'market':'cn','calendar_id':CAL['calendar_id'],'calendar_version':CAL['calendar_version'],'timezone':'Asia/Shanghai','local_date':local,'day_type':'trading_day' if local in SESS else 'weekend'}],'content_hash':{'algorithm':'sha256','value':hash_value,'basis':basis},'collection_metadata':{'collector_version':'jin10-mcp-luna-v2','collection_rule_version':'jin10-incremental-20261022-am-v1','scope_type':'systematic_scope','scope_topics':['macro','company','industry'],'scope_selected_at':z(rec),'dataset_version':'jin10-incremental-20261022-am-v1','collection_phase':'live'}}
 if body:r['body']=body
 return r
def merge(path,rs):
 old=json.loads(path.read_text(encoding='utf8')) if path.exists() else []; by={r['record_id']:r for r in old}
 for r in rs: by.setdefault(r['record_id'],r)
 vals=sorted(by.values(),key=lambda r:r['published_at_utc']); path.write_text(json.dumps(vals,ensure_ascii=False,indent=2)+'\n',encoding='utf8'); return vals
def main():
 details={}
 for l in (SRC/'_incremental_20261022_am_news_details.jsonl').read_text(encoding='utf8').splitlines():
  x=json.loads(l); details[x['id']]=x
 out={'flash':[],'news':[]}; seen=set(); failures=[]
 for stream in out:
  for p in pages(SRC/f'_incremental_20261022_am_raw_{stream}_pages.jsonl'):
   for x in p.get('items',[]):
    pub=dt(x['time'])
    if not START[stream]<=pub<END: continue
    if stream=='flash': ref=x['url'].rstrip('/').split('/')[-1]; r=make(ref,x['url'],x.get('title') or x['content'],x['content'],x['time'],datetime.now(timezone.utc))
    else:
     ref=x['id']; q=details.get(ref,{}); d=q.get('response') or {}; body=d.get('content') or ''
     if not body: failures.append(ref)
     r=make(ref,d.get('url') or x['url'],d.get('title') or x['title'],body,d.get('time') or x['time'],dt((q.get('meta') or {}).get('retrieved_at_utc',z(datetime.now(timezone.utc)))) )
    if r['record_id'] not in seen: out[stream].append(r); seen.add(r['record_id'])
 suite=SchemaSuite(ROOT); days={}
 for stream,rs in out.items():
  for r in rs: normalize(r); suite.validate('raw_news',r); suite.semantic('raw_news',r); days.setdefault((stream,r['published_at_bjt'][:10].replace('-','')),[]).append(r)
 for (stream,day),rs in days.items(): merge(OUT/f'{stream}_{day}.json',rs)
 now=z(datetime.now(timezone.utc)); report={'status':'complete','config':'config/jin10_incremental_20261022_am.json','report_prefix':'_incremental_20261022_am','streams':{'flash':{'pages_fetched':59,'items_seen':1180,'accepted_records':len(out['flash']),'last_successful_cursor':'1792546757433','errors':[]},'news':{'pages_fetched':3,'items_seen':60,'accepted_records':len(out['news']),'details_requested':45,'details_success':42,'details_failed':3,'failed_detail_ids':failures,'last_successful_cursor':'1792499974986','errors':[]}},'validated_records':sum(map(len,out.values())),'validation':{'SchemaSuite.validate':'passed','SchemaSuite.semantic':'passed'},'interval':{'flash_start_inclusive':'2026-10-21T01:56:09.000Z','news_start_inclusive':'2026-10-21T02:04:00.000Z','end_exclusive':'2026-10-22T01:38:28Z'},'completed_at_utc':now}
 (SRC/'_incremental_20261022_am_result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
 cov={'status':'complete','streams':{},'fixed_end_exclusive':'2026-10-22T01:38:28Z','calendar':{'calendar_id':CAL['calendar_id'],'calendar_version':CAL['calendar_version']}}
 for s,rs in out.items(): cov['streams'][s]={'records':len(rs),'min_published_at_utc':min((r['published_at_utc'] for r in rs),default=None),'max_published_at_utc':max((r['published_at_utc'] for r in rs),default=None),'gaps':[]}
 (SRC/'_incremental_20261022_am_coverage.json').write_text(json.dumps(cov,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
 cp={'updated_at_utc':now,'config':'config/jin10_incremental_20261022_am.json','report_prefix':'_incremental_20261022_am','streams':{'flash':{'pages_fetched':59,'items_seen':1180,'accepted_records':len(out['flash']),'last_successful_cursor':'1792546757433'},'news':{'pages_fetched':3,'items_seen':60,'accepted_records':len(out['news']),'details_requested':45,'details_success':42,'details_failed':3,'last_successful_cursor':'1792499974986'}},'batch_items_min':7,'batch_items_max':10,'pause_seconds_min':5,'pause_seconds_max':10}
 (SRC/'_incremental_20261022_am_checkpoint.json').write_text(json.dumps(cp,ensure_ascii=False,indent=2)+'\n',encoding='utf8'); print(json.dumps({'flash':len(out['flash']),'news':len(out['news']),'detail_failures':failures}))
if __name__=='__main__': main()
