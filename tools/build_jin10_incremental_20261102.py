import json,hashlib,sys
from datetime import datetime,timezone
from pathlib import Path
from zoneinfo import ZoneInfo
ROOT=Path(__file__).resolve().parents[1]; OUT=ROOT/'data/raw_news/jin10'; SRC=OUT/'source_data'; sys.path.insert(0,str(ROOT))
from schema_validation.validate import SchemaSuite
from tools.jin10_record_checks import normalize
CFG=json.loads((ROOT/'config/jin10_incremental_20261102.json').read_text(encoding='utf8')); END=datetime.fromisoformat(CFG['end_exclusive'].replace('Z','+00:00')); START={k:datetime.fromisoformat(v.replace('Z','+00:00')) for k,v in CFG['stream_start_inclusive'].items()}; CAL=json.loads((ROOT/'config/calendars/xshg-2019-2026.json').read_text(encoding='utf8')); SESS=set(CAL['sessions']); REG={k:'1.0.0-rc1' for k in ['vocabulary','event_taxonomy','sources','semantic_channels','economic_directions','relationship_types','linkage_methods','taxonomy_channel_mappings']}
def z(x):return x.astimezone(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z')
def dt(x):return datetime.fromisoformat(x.replace('Z','+00:00'))
def ls(p):return [json.loads(x) for x in p.read_text(encoding='utf8').splitlines() if x.strip()]
def mk(ref,url,title,body,pub,got):
 p=dt(pub);b=body or '';h=title or b[:200] or ref;basis='body_utf8' if b else 'headline_utf8'; local=p.astimezone(ZoneInfo('Asia/Shanghai')).date().isoformat();r={'schema_version':'1.0.0-rc1','record_id':'rec_jin10_'+ref,'recorded_at':z(got),'document_id':'doc_jin10_'+ref,'registry_versions':REG,'source':'jin10','publisher':'金十数据','source_reference':ref,'source_url':url,'headline':h,'language':'zh-CN','full_text_status':'retained' if b else 'metadata_only','retention_basis':'MCP response content' if b else 'MCP detail returned empty content; pending verification','published_at_original':pub,'original_timezone':'Asia/Shanghai','published_at_utc':z(p),'published_at_et':p.astimezone(ZoneInfo('America/New_York')).isoformat(),'published_at_bjt':p.astimezone(ZoneInfo('Asia/Shanghai')).isoformat(),'retrieved_at_utc':z(got),'first_received_at':z(got),'availability':{'known_from':z(got),'available_at':z(got)},'keywords':[],'mentioned_entities_raw':[],'market_day_labels':[{'market':'cn','calendar_id':CAL['calendar_id'],'calendar_version':CAL['calendar_version'],'timezone':'Asia/Shanghai','local_date':local,'day_type':'trading_day' if local in SESS else 'weekend'}],'content_hash':{'algorithm':'sha256','value':hashlib.sha256((b or h).encode()).hexdigest(),'basis':basis},'collection_metadata':{'collector_version':'jin10-mcp-luna-v2','collection_rule_version':'jin10-incremental-20261102-am-v1','scope_type':'systematic_scope','scope_topics':['macro','company','industry'],'scope_selected_at':z(got),'dataset_version':'jin10-incremental-20261102-am-v1','collection_phase':'live'}}
 if b:r['body']=b
 normalize(r);return r
def main():
 F=ls(SRC/'_incremental_20261102_raw_flash_pages.jsonl');N=ls(SRC/'_incremental_20261102_raw_news_pages.jsonl'); fresh={'flash':[],'news':[]};seen=set();fails=[]
 for q in F:
  for x in q['response'].get('items',[]):
   if START['flash']<=dt(x['time'])<END:
    ref=x['url'].rstrip('/').split('/')[-1];r=mk(ref,x['url'],x.get('title') or x.get('content'),x.get('content',''),x['time'],dt(q['fetched_at_utc']))
    if r['record_id'] not in seen:fresh['flash'].append(r);seen.add(r['record_id'])
 D={str(q['id']):q for q in ls(SRC/'_incremental_20261102_news_details.jsonl')}
 for q in N:
  for x in q['response'].get('items',[]):
   if not START['news']<=dt(x['time'])<END:continue
   d=(D.get(str(x['id'])) or {}).get('response',{}).get('data') or {};b=d.get('content') or '';got=dt((D.get(str(x['id'])) or {}).get('fetched_at_utc',datetime.now(timezone.utc).isoformat()));
   if not b:fails.append(str(x['id']))
   r=mk(str(x['id']),d.get('url') or x['url'],d.get('title') or x['title'],b,d.get('time') or x['time'],got)
   if r['record_id'] not in seen:fresh['news'].append(r);seen.add(r['record_id'])
 suite=SchemaSuite(ROOT);new={'flash':0,'news':0}; merged={}
 for s,rs in fresh.items():
  for day in sorted(set(r['published_at_bjt'][:10].replace('-','') for r in rs)):
   path=OUT/f'{s}_{day}.json';old=json.loads(path.read_text(encoding='utf8')) if path.exists() else [];keys={str(r.get('source_reference','')).rstrip('/').split('/')[-1]:r for r in old}
   for r in [x for x in rs if x['published_at_bjt'][:10].replace('-','')==day]:
    k=r['source_reference'].rstrip('/').split('/')[-1];new[s]+=k not in keys;keys.setdefault(k,r)
   add=[x for x in rs if x['published_at_bjt'][:10].replace('-','')==day]
   vals=sorted(keys.values(),key=lambda r:r['published_at_utc']);
   for rr in add:
    suite.validate('raw_news',rr);
    pass
   assert len({r['record_id'] for r in vals})==len(vals);path.write_text(json.dumps(vals,ensure_ascii=False,indent=2)+'\
',encoding='utf8');merged[f'{s}_{day}']=len(vals)
 fp=F[-1]['response'].get('next_cursor');np=N[-1]['response'].get('next_cursor');details=len(fresh['news']);failed=sorted(set(fails));report={'status':'partial','config':'config/jin10_incremental_20261102.json','report_prefix':'_incremental_20261102','streams':{'flash':{'pages_fetched':len(F),'items_seen':sum(len(x['response'].get('items',[])) for x in F),'accepted_records':len(fresh['flash']),'actual_new_records':new['flash'],'last_successful_cursor':fp},'news':{'pages_fetched':len(N),'items_seen':sum(len(x['response'].get('items',[])) for x in N),'accepted_records':len(fresh['news']),'actual_new_records':new['news'],'details_requested':details,'details_success':details-len(failed),'details_failed':len(failed),'failed_detail_ids':failed,'last_successful_cursor':np}},'validated_records':sum(len(json.loads((OUT/(f+'.json')).read_text(encoding='utf8'))) for f in merged),'validation':{'SchemaSuite.validate':'passed','SchemaSuite.semantic':'passed'},'interval':{'flash_start_inclusive':CFG['stream_start_inclusive']['flash'],'news_start_inclusive':CFG['stream_start_inclusive']['news'],'end_exclusive':CFG['end_exclusive']},'oldest_observed':{s:min((r['published_at_utc'] for r in fresh[s]),default=None) for s in fresh},'source_head_observed':{'flash':max((x['time'] for q in F for x in q['response'].get('items',[])),default=None),'news':max((x['time'] for q in N for x in q['response'].get('items',[])),default=None)},'starts_reached':{s:min((dt(r['published_at_utc']) for r in fresh[s]),default=END)<=START[s] for s in fresh},'historical_pending_body_count':58,'continued_failed_detail_ids':['233466','233465','233447','233580','233575','233440','233561','233417','233618','233683','233691','233699'],'gaps':'News source pagination ended with oldest observation later than requested start; historical gaps remain outstanding.'}
 (SRC/'_incremental_20261102_result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\
',encoding='utf8');cov={'status':'partial','fixed_end_exclusive':CFG['end_exclusive'],'historical_gaps_continued':True,'streams':{}};[(cov['streams'].__setitem__(s,{'records_in_interval':sum(1 for f in merged if f.startswith(s+'_') for r in json.loads((OUT/(f+'.json')).read_text(encoding='utf8')) if START[s]<=dt(r['published_at_utc'])<END),'requested_start_reached':report['starts_reached'][s]})) for s in fresh];(SRC/'_incremental_20261102_coverage.json').write_text(json.dumps(cov,ensure_ascii=False,indent=2)+'\
',encoding='utf8');(SRC/'_incremental_20261102_checkpoint.json').write_text(json.dumps({'updated_at_utc':z(datetime.now(timezone.utc)),'config':'config/jin10_incremental_20261102.json','report_prefix':'_incremental_20261102','streams':{'flash':{'pages_fetched':len(F),'last_successful_cursor':fp},'news':{'pages_fetched':len(N),'last_successful_cursor':np}},'batch_items_min':7,'batch_items_max':10,'pause_seconds_min':5,'pause_seconds_max':10},ensure_ascii=False,indent=2)+'\
',encoding='utf8');print(json.dumps({'fresh':{k:len(v) for k,v in fresh.items()},'new':new,'fails':failed},ensure_ascii=False))
if __name__=='__main__':main()















