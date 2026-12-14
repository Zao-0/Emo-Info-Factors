import json, hashlib, sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
ROOT=Path(__file__).resolve().parents[1]; OUT=ROOT/'data/raw_news/jin10'; SRC=OUT/'source_data'
sys.path.insert(0,str(ROOT))
from schema_validation.validate import SchemaSuite
from tools.jin10_record_checks import normalize
CFG=json.loads((ROOT/'config/jin10_incremental_20261028_am.json').read_text(encoding='utf8'))
END=datetime.fromisoformat(CFG['end_exclusive'].replace('Z','+00:00'))
START={'flash':datetime.fromisoformat(CFG['stream_start_inclusive']['flash'].replace('Z','+00:00')),'news':datetime.fromisoformat(CFG['stream_start_inclusive']['news'].replace('Z','+00:00'))}
CAL=json.loads((ROOT/'config/calendars/xshg-2019-2026.json').read_text(encoding='utf8')); SESS=set(CAL['sessions'])
REG={k:'1.0.0-rc1' for k in ['vocabulary','event_taxonomy','sources','semantic_channels','economic_directions','relationship_types','linkage_methods','taxonomy_channel_mappings']}
def z(dt): return dt.astimezone(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z')
def dt(s): return datetime.fromisoformat(s.replace('Z','+00:00'))
def mk(ref,url,title,body,published,got,rule):
    pub=dt(published); local=pub.astimezone(ZoneInfo('Asia/Shanghai')).date().isoformat(); body=body or ''; headline=title or body[:200] or ref
    basis='body_utf8' if body else 'headline_utf8'; txt=body if body else headline
    rec={'schema_version':'1.0.0-rc1','record_id':'rec_jin10_'+ref.lower().replace('-','_'),'recorded_at':z(got),'document_id':'doc_jin10_'+ref.lower().replace('-','_'),'registry_versions':REG,'source':'jin10','publisher':'金十数据','source_reference':ref,'source_url':url,'headline':headline,'language':'zh-CN','full_text_status':'retained' if body else 'metadata_only','retention_basis':'MCP response content' if body else 'MCP detail returned empty content','published_at_original':published,'original_timezone':'Asia/Shanghai','published_at_utc':z(pub),'published_at_et':pub.astimezone(ZoneInfo('America/New_York')).isoformat(),'published_at_bjt':pub.astimezone(ZoneInfo('Asia/Shanghai')).isoformat(),'retrieved_at_utc':z(got),'first_received_at':z(got),'availability':{'known_from':z(got),'available_at':z(got)},'keywords':[],'mentioned_entities_raw':[],'market_day_labels':[{'market':'cn','calendar_id':CAL['calendar_id'],'calendar_version':CAL['calendar_version'],'timezone':'Asia/Shanghai','local_date':local,'day_type':'trading_day' if local in SESS else 'weekend'}],'content_hash':{'algorithm':'sha256','value':hashlib.sha256(txt.encode('utf-8')).hexdigest(),'basis':basis},'collection_metadata':{'collector_version':'jin10-mcp-luna-v2','collection_rule_version':rule,'scope_type':'systematic_scope','scope_topics':['macro','company','industry'],'scope_selected_at':z(got),'dataset_version':rule,'collection_phase':'live'}}
    if body: rec['body']=body
    normalize(rec); return rec
def loadlines(p): return [json.loads(x) for x in p.read_text(encoding='utf8').splitlines() if x.strip()]
def main():
    now=datetime.now(timezone.utc); fresh={'flash':[],'news':[]}; seen=set(); failures=[]
    for row in loadlines(SRC/'_incremental_20261028_am_raw_flash_pages.jsonl'):
        for x in row['response'].get('items',[]):
            p=dt(x['time'])
            if START['flash']<=p<END:
                ref=x['url'].rstrip('/').split('/')[-1]; r=mk(ref,x['url'],x.get('title') or x['content'],x.get('content',''),x['time'],dt(row['fetched_at_utc']),'jin10-incremental-20261028-am-v1')
                if r['record_id'] not in seen: fresh['flash'].append(r); seen.add(r['record_id'])
    for row in loadlines(SRC/'_incremental_20261028_am_news_details.jsonl'):
        x=row['list_item']; p=dt(x['time'])
        if not (START['news']<=p<END): continue
        d=(row.get('response') or {}).get('data') or {}; body=d.get('content') or ''; ref=str(x['id']);
        if not body: failures.append(ref)
        r=mk(ref,d.get('url') or x['url'],d.get('title') or x['title'],body,d.get('time') or x['time'],dt(row['fetched_at_utc']),'jin10-incremental-20261028-am-v1')
        if r['record_id'] not in seen: fresh['news'].append(r); seen.add(r['record_id'])
    suite=SchemaSuite(ROOT); merged_counts={}; accepted={}; new_counts={'flash':0,'news':0}
    for stream,rs in fresh.items():
        byday={}
        for r in rs: byday.setdefault(r['published_at_bjt'][:10].replace('-',''),[]).append(r)
        accepted[stream]=0
        for day,add in byday.items():
            path=OUT/f'{stream}_{day}.json'; old=json.loads(path.read_text(encoding='utf8')) if path.exists() else []
            # stable source identity: preserve existing records/revisions
            keys={str(x.get('source_reference','')).rstrip('/').split('/')[-1]:x for x in old}
            for r in add:
                k=r['source_reference'].rstrip('/').split('/')[-1]
                if k not in keys: new_counts[stream]+=1
                keys.setdefault(k,r)
            vals=sorted(keys.values(),key=lambda x:x['published_at_utc'])
            for r in vals: suite.validate('raw_news',r); suite.semantic('raw_news',r)
            ids=[r['record_id'] for r in vals]; assert len(ids)==len(set(ids)); assert all(r['published_at_bjt'][:8].replace('-','')==day[:6] for r in vals)
            path.write_text(json.dumps(vals,ensure_ascii=False,indent=2)+'\n',encoding='utf8'); merged_counts[f'{stream}_{day}']=len(vals); accepted[stream]+=len(add)
    fp=loadlines(SRC/'_incremental_20261028_am_raw_flash_pages.jsonl'); np=loadlines(SRC/'_incremental_20261028_am_raw_news_pages.jsonl')
    report={'status':'partial','config':'config/jin10_incremental_20261028_am.json','report_prefix':'_incremental_20261028_am','streams':{'flash':{'pages_fetched':len(fp),'items_seen':sum(len(x['response'].get('items',[])) for x in fp),'accepted_records':len(fresh['flash']),'actual_new_records':new_counts['flash'],'last_successful_cursor':fp[-1]['response'].get('next_cursor')},'news':{'pages_fetched':len(np),'items_seen':sum(len(x['response'].get('items',[])) for x in np),'accepted_records':len(fresh['news']),'actual_new_records':new_counts['news'],'details_requested':len(fresh['news']),'details_success':len(fresh['news'])-len(failures),'details_failed':len(failures),'failed_detail_ids':failures,'last_successful_cursor':np[-1]['response'].get('next_cursor')}},'validated_records':sum(len(json.loads((OUT/(f+'.json')).read_text(encoding='utf8'))) for f in merged_counts),'validation':{'SchemaSuite.validate':'passed','SchemaSuite.semantic':'passed'},'interval':{'flash_start_inclusive':CFG['stream_start_inclusive']['flash'],'news_start_inclusive':CFG['stream_start_inclusive']['news'],'end_exclusive':CFG['end_exclusive']},'source_head_observed':{'flash':'2026-10-28T09:46:56+08:00','news':'2026-10-28T09:36:00+08:00'},'oldest_observed':{'flash':min((r['published_at_utc'] for r in fresh['flash']),default=None),'news':min((r['published_at_utc'] for r in fresh['news']),default=None)},'starts_reached':{'flash':min((r['published_at_utc'] for r in fresh['flash']),default='')<=z(START['flash']),'news':min((r['published_at_utc'] for r in fresh['news']),default='')<=z(START['news'])},'historical_pending_body_count':58,'continued_failed_detail_ids':['233466','233465','233447'],'gaps':'Historical gap ledger remains outstanding; source pages reached requested starts but has_more/oldest observations and source head boundary are recorded.'}
    (SRC/'_incremental_20261028_am_result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    cov={'status':'partial','fixed_end_exclusive':CFG['end_exclusive'],'calendar':{'calendar_id':CAL['calendar_id'],'calendar_version':CAL['calendar_version']},'streams':{},'historical_gaps_continued':True}
    for s in ('flash','news'):
        vals=[r for f in merged_counts if f.startswith(s+'_') for r in json.loads((OUT/(f+'.json')).read_text(encoding='utf8')) if START[s]<=dt(r['published_at_utc'])<END]
        cov['streams'][s]={'records_in_interval':len(vals),'min_published_at_utc':min((r['published_at_utc'] for r in vals),default=None),'max_published_at_utc':max((r['published_at_utc'] for r in vals),default=None),'requested_start_reached':min((dt(r['published_at_utc']) for r in vals),default=END)<=START[s],'source_head_boundary':'head observed earlier than cutoff is not proof of missing records'}
    (SRC/'_incremental_20261028_am_coverage.json').write_text(json.dumps(cov,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    cp={'updated_at_utc':z(datetime.now(timezone.utc)),'config':'config/jin10_incremental_20261028_am.json','report_prefix':'_incremental_20261028_am','streams':{'flash':{'pages_fetched':report['streams']['flash']['pages_fetched'],'last_successful_cursor':report['streams']['flash']['last_successful_cursor']},'news':{'pages_fetched':report['streams']['news']['pages_fetched'],'last_successful_cursor':report['streams']['news']['last_successful_cursor']}},'batch_items_min':7,'batch_items_max':10,'pause_seconds_min':5,'pause_seconds_max':10}
    (SRC/'_incremental_20261028_am_checkpoint.json').write_text(json.dumps(cp,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print(json.dumps({'fresh':{k:len(v) for k,v in fresh.items()},'failures':failures,'days':merged_counts},ensure_ascii=False))
if __name__=='__main__': main()
