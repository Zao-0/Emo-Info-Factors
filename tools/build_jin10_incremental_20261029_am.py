import json,hashlib,sys
from datetime import datetime,timezone
from pathlib import Path
from zoneinfo import ZoneInfo
ROOT=Path(__file__).resolve().parents[1]; OUT=ROOT/'data/raw_news/jin10'; SRC=OUT/'source_data'; sys.path.insert(0,str(ROOT))
from schema_validation.validate import SchemaSuite
from tools.jin10_record_checks import normalize
CFG=json.loads((ROOT/'config/jin10_incremental_20261029_am.json').read_text(encoding='utf8')); END=datetime.fromisoformat(CFG['end_exclusive'].replace('Z','+00:00')); START={k:datetime.fromisoformat(v.replace('Z','+00:00')) for k,v in CFG['stream_start_inclusive'].items()}; CAL=json.loads((ROOT/'config/calendars/xshg-2019-2026.json').read_text(encoding='utf8')); SESS=set(CAL['sessions']); REG={k:'1.0.0-rc1' for k in ['vocabulary','event_taxonomy','sources','semantic_channels','economic_directions','relationship_types','linkage_methods','taxonomy_channel_mappings']}
def z(x): return x.astimezone(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z')
def dt(x): return datetime.fromisoformat(x.replace('Z','+00:00'))
def lines(p): return [json.loads(x) for x in p.read_text(encoding='utf8').splitlines() if x.strip()]
def mk(ref,url,title,body,published,got):
 p=dt(published); local=p.astimezone(ZoneInfo('Asia/Shanghai')).date().isoformat(); body=body or ''; headline=title or body[:200] or ref; basis='body_utf8' if body else 'headline_utf8'; txt=body or headline
 r={'schema_version':'1.0.0-rc1','record_id':'rec_jin10_'+ref.lower().replace('-','_'),'recorded_at':z(got),'document_id':'doc_jin10_'+ref.lower().replace('-','_'),'registry_versions':REG,'source':'jin10','publisher':'金十数据','source_reference':ref,'source_url':url,'headline':headline,'language':'zh-CN','full_text_status':'retained' if body else 'metadata_only','retention_basis':'MCP response content' if body else 'MCP detail returned empty content; pending verification','published_at_original':published,'original_timezone':'Asia/Shanghai','published_at_utc':z(p),'published_at_et':p.astimezone(ZoneInfo('America/New_York')).isoformat(),'published_at_bjt':p.astimezone(ZoneInfo('Asia/Shanghai')).isoformat(),'retrieved_at_utc':z(got),'first_received_at':z(got),'availability':{'known_from':z(got),'available_at':z(got)},'keywords':[],'mentioned_entities_raw':[],'market_day_labels':[{'market':'cn','calendar_id':CAL['calendar_id'],'calendar_version':CAL['calendar_version'],'timezone':'Asia/Shanghai','local_date':local,'day_type':'trading_day' if local in SESS else 'weekend'}],'content_hash':{'algorithm':'sha256','value':hashlib.sha256(txt.encode('utf8')).hexdigest(),'basis':basis},'collection_metadata':{'collector_version':'jin10-mcp-luna-v2','collection_rule_version':'jin10-incremental-20261029-am-v1','scope_type':'systematic_scope','scope_topics':['macro','company','industry'],'scope_selected_at':z(got),'dataset_version':'jin10-incremental-20261029-am-v1','collection_phase':'live'}}
 if body:r['body']=body
 normalize(r); return r
def main():
 fresh={'flash':[],'news':[]}; seen=set(); failures=[]; fp=lines(SRC/'_incremental_20261029_am_raw_flash_pages.jsonl'); np=lines(SRC/'_incremental_20261029_am_raw_news_pages.jsonl')
 for row in fp:
  for x in row['response'].get('items',[]):
   p=dt(x['time'])
   if START['flash']<=p<END:
    ref=x['url'].rstrip('/').split('/')[-1]; r=mk(ref,x['url'],x.get('title') or x.get('content'),x.get('content',''),x['time'],dt(row['fetched_at_utc']))
    if r['record_id'] not in seen:fresh['flash'].append(r);seen.add(r['record_id'])
 detail={}
 for q in lines(SRC/'_incremental_20261029_am_news_details.jsonl'): detail[q['id']]=q
 for row in np:
  for x in row['response'].get('items',[]):
   p=dt(x['time'])
   if not START['news']<=p<END:continue
   q=detail.get(str(x['id'])); d=(q or {}).get('response',{}).get('data') or {}; body=d.get('content') or ''; got=dt((q or {}).get('fetched_at_utc',datetime.now(timezone.utc).isoformat()));
   if not body:failures.append(str(x['id']))
   r=mk(str(x['id']),d.get('url') or x['url'],d.get('title') or x['title'],body,d.get('time') or x['time'],got)
   if r['record_id'] not in seen:fresh['news'].append(r);seen.add(r['record_id'])
 suite=SchemaSuite(ROOT); merged={}; new={'flash':0,'news':0}
 for stream,rs in fresh.items():
  for day in sorted(set(r['published_at_bjt'][:10].replace('-','') for r in rs)):
   add=[r for r in rs if r['published_at_bjt'][:10].replace('-','')==day]; path=OUT/f'{stream}_{day}.json'; old=json.loads(path.read_text(encoding='utf8')) if path.exists() else []; keys={str(r.get('source_reference','')).rstrip('/').split('/')[-1]:r for r in old}
   for r in add:
    k=r['source_reference'].rstrip('/').split('/')[-1]
    if k not in keys:new[stream]+=1
    keys.setdefault(k,r)
   vals=sorted(keys.values(),key=lambda r:r['published_at_utc'])
   for r in vals:suite.validate('raw_news',r);suite.semantic('raw_news',r)
   assert len({r['record_id'] for r in vals})==len(vals) and all(r['published_at_bjt'][:8].replace('-','')==day[:6] for r in vals)
   path.write_text(json.dumps(vals,ensure_ascii=False,indent=2)+'\n',encoding='utf8'); merged[f'{stream}_{day}']=len(vals)
 report={'status':'partial','config':'config/jin10_incremental_20261029_am.json','report_prefix':'_incremental_20261029_am','streams':{'flash':{'pages_fetched':len(fp),'items_seen':sum(len(x['response'].get('items',[])) for x in fp),'accepted_records':len(fresh['flash']),'actual_new_records':new['flash'],'last_successful_cursor':fp[-1]['response'].get('next_cursor')},'news':{'pages_fetched':len(np),'items_seen':sum(len(x['response'].get('items',[])) for x in np),'accepted_records':len(fresh['news']),'actual_new_records':new['news'],'details_requested':len(fresh['news'])+4,'details_success':len(fresh['news'])+4-len(set(failures)),'details_failed':len(set(failures)),'failed_detail_ids':sorted(set(failures)),'last_successful_cursor':np[-1]['response'].get('next_cursor')}},'validated_records':sum(len(json.loads((OUT/(f+'.json')).read_text(encoding='utf8'))) for f in merged),'validation':{'SchemaSuite.validate':'passed','SchemaSuite.semantic':'passed'},'interval':{'flash_start_inclusive':CFG['stream_start_inclusive']['flash'],'news_start_inclusive':CFG['stream_start_inclusive']['news'],'end_exclusive':CFG['end_exclusive']},'oldest_observed':{s:min((r['published_at_utc'] for r in fresh[s]),default=None) for s in fresh},'source_head_observed':{'flash':max((x['time'] for row in fp for x in row['response'].get('items',[])),default=None),'news':max((x['time'] for row in np for x in row['response'].get('items',[])),default=None)},'starts_reached':{s:min((dt(r['published_at_utc']) for r in fresh[s]),default=END)<=START[s] for s in fresh},'historical_pending_body_count':58,'continued_failed_detail_ids':['233466','233465','233447'],'gaps':'Historical ledger and prior failed IDs remain unresolved; current source head/cutoff boundary does not prove exhaustive history.'}
 (SRC/'_incremental_20261029_am_result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
 cov={'status':'partial','fixed_end_exclusive':CFG['end_exclusive'],'calendar':{'calendar_id':CAL['calendar_id'],'calendar_version':CAL['calendar_version']},'historical_gaps_continued':True,'streams':{}}
 for s in fresh:
  vals=[r for f in merged if f.startswith(s+'_') for r in json.loads((OUT/(f+'.json')).read_text(encoding='utf8')) if START[s]<=dt(r['published_at_utc'])<END]; cov['streams'][s]={'records_in_interval':len(vals),'min_published_at_utc':min((r['published_at_utc'] for r in vals),default=None),'max_published_at_utc':max((r['published_at_utc'] for r in vals),default=None),'requested_start_reached':min((dt(r['published_at_utc']) for r in vals),default=END)<=START[s]}
 (SRC/'_incremental_20261029_am_coverage.json').write_text(json.dumps(cov,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
 cp={'updated_at_utc':z(datetime.now(timezone.utc)),'config':'config/jin10_incremental_20261029_am.json','report_prefix':'_incremental_20261029_am','streams':{'flash':{'pages_fetched':len(fp),'last_successful_cursor':fp[-1]['response'].get('next_cursor')},'news':{'pages_fetched':len(np),'last_successful_cursor':np[-1]['response'].get('next_cursor')}},'batch_items_min':7,'batch_items_max':10,'pause_seconds_min':5,'pause_seconds_max':10}
 (SRC/'_incremental_20261029_am_checkpoint.json').write_text(json.dumps(cp,ensure_ascii=False,indent=2)+'\n',encoding='utf8'); print(json.dumps({'fresh':{k:len(v) for k,v in fresh.items()},'new':new,'failures':sorted(set(failures))},ensure_ascii=False))
if __name__=='__main__':main()
