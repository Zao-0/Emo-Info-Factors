import json, hashlib, sys
from pathlib import Path
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
ROOT=Path(__file__).resolve().parents[1]; SD=ROOT/'data/raw_news/jin10/source_data'; OUT=ROOT/'data/raw_news/jin10'; sys.path.insert(0,str(ROOT))
from schema_validation.validate import SchemaSuite
START=datetime.fromisoformat('2026-12-09T08:49:21+00:00'); END=datetime.fromisoformat('2026-12-11T11:22:54+00:00'); NOW=datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z')
CAL=json.loads((ROOT/'config/calendars/xshg-2019-2026.json').read_text(encoding='utf-8')); SESS=set(CAL['sessions']); REG={k:'1.0.0-rc1' for k in ['vocabulary','event_taxonomy','sources','semantic_channels','economic_directions','relationship_types','linkage_methods','taxonomy_channel_mappings']}
def load(p): return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def unwrap(x):
    if isinstance(x,dict) and isinstance(x.get('response'),dict): return x['response']
    if isinstance(x,dict) and isinstance(x.get('structuredContent'),dict): return x['structuredContent'].get('data',x)
    if isinstance(x,dict) and x.get('data') is not None:return x['data']
    return x
def atomic(p,x): q=Path(str(p)+'.tmp'); q.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n',encoding='utf-8'); q.replace(p)
def dt(t): return datetime.fromisoformat(t.replace('Z','+00:00'))
def rec(x):
    t=dt(x['time']); pu=t.astimezone(timezone.utc).isoformat().replace('+00:00','Z'); bt=t.astimezone(ZoneInfo('Asia/Shanghai')); ident=x['url'].rstrip('/').split('/')[-1]; body=x.get('content',''); head=x.get('title') or body[:120]; retained=bool(body); basis='body_utf8' if retained else 'headline_utf8'; day=bt.date().isoformat()
    return {'schema_version':'1.0.0-rc1','record_id':'rec_jin10_'+ident,'recorded_at':NOW,'document_id':'doc_jin10_'+ident,'registry_versions':REG,'source':'jin10','publisher':'金十数据','source_reference':ident,'source_url':x['url'],'headline':head,'language':'zh-CN','full_text_status':'retained' if retained else 'metadata_only','retention_basis':'MCP response content' if retained else 'MCP response content empty','published_at_original':x['time'],'original_timezone':'Asia/Shanghai','published_at_utc':pu,'published_at_et':t.astimezone(ZoneInfo('America/New_York')).isoformat(),'published_at_bjt':bt.isoformat(),'retrieved_at_utc':NOW,'first_received_at':NOW,'availability':{'known_from':NOW,'available_at':NOW},'keywords':[],'mentioned_entities_raw':[],'market_day_labels':[{'market':'cn','calendar_id':'XSHG','calendar_version':CAL['calendar_version'],'timezone':'Asia/Shanghai','local_date':day,'day_type':'trading_day' if day in SESS else 'weekend'}],'content_hash':{'algorithm':'sha256','value':hashlib.sha256((body if retained else head).encode()).hexdigest(),'basis':basis},'collection_metadata':{'collector_version':'jin10-mcp-luna-v2','collection_rule_version':'jin10-incremental-20261211-v1','scope_type':'systematic_scope','scope_topics':['macro','company','industry'],'scope_selected_at':NOW,'dataset_version':'jin10-incremental-20261211-v1','collection_phase':'live'},**({'body':body} if retained else {})}
raw=[]
for p in sorted(SD.glob('_incremental_20261211_flash_page_*.json')):
    d=unwrap(load(p)); raw += d.get('items',[]) if isinstance(d,dict) else []
flash={x['url']:x for x in raw if START<=dt(x['time'])<END}
fresh={}
for x in flash.values():
    r=rec(x); fresh.setdefault(r['published_at_bjt'][:10],{})[r['record_id']]=r
merges=[]
for day,rs in sorted(fresh.items()):
    p=OUT/f'flash_{day.replace("-","")}.json'; old=load(p) if p.exists() else []; by={r['record_id']:r for r in old}; before=set(by)
    for rid,r in rs.items():
        if rid not in by or (by[rid].get('full_text_status')=='metadata_only' and r.get('full_text_status')=='retained'): by[rid]=r
    atomic(p,list(by.values())); merges.append({'file':p.name,'records_after':len(by),'actual_new':len(set(by)-before)})
suite=SchemaSuite(ROOT); errors=[]; attempted=passed=0
for m in merges:
    for r in load(OUT/m['file']):
        attempted+=1
        try: suite.validate('raw_news',r); suite.semantic('raw_news',r); passed+=1
        except Exception as e: errors.append({'file':m['file'],'record_id':r.get('record_id'),'error':str(e)})
fo=min((x['time'] for x in flash.values()),default=None); fn=max((x['time'] for x in flash.values()),default=None)
prior=load(SD/'_incremental_20261209_coverage.json'); gaps=list(prior.get('gaps',[])); gaps.append(f'flash historical interval before api_oldest_observed {fo} remains unreachable; requested_start 2026-12-09T08:49:21Z.')
cov={'flash':{'requested_start':'2026-12-09T08:49:21Z','api_oldest_observed':fo,'accepted_oldest':min((r['published_at_utc'] for rs in fresh.values() for r in rs.values()),default=None),'observed_newest':fn,'pages':len(list(SD.glob('_incremental_20261211_flash_page_*.json'))),'observed_items':len(flash),'window_records':sum(map(len,fresh.values()))},'news':{'requested_start':'2026-12-09T08:44:04Z','api_oldest_observed':None,'accepted_oldest':None,'observed_newest':None,'pages':0,'observed_items':0,'window_records':0},'end_exclusive':'2026-12-11T11:22:54Z','gaps':gaps,'source_head_note':'An observed source head earlier than cutoff is a source boundary, not evidence of missing items.'}
result={'run':'_incremental_20261211','retrieved_at_utc':NOW,'time_window':{'flash_start_inclusive':'2026-12-09T08:49:21Z','news_start_inclusive':'2026-12-09T08:44:04Z','end_exclusive':'2026-12-11T11:22:54Z'},'streams':cov,'detail_failures':[],'pending_detail_ids':[],'inherited_pending_detail_ids':prior.get('inherited_pending_detail_ids',[]),'collection_errors':['news list_news transport failed after flash pagination: HTTP request failed while sending request to https://mcp.jin10.com/mcp; no news page was accepted in this run.'],'validation':{'attempted':attempted,'passed':passed,'failed':len(errors),'errors':errors},'daily_merge':merges,'actual_new_records':sum(m['actual_new'] for m in merges),'status':'partial','historical_unreachable_intervals':gaps}
atomic(SD/'_incremental_20261211_coverage.json',cov); atomic(SD/'_incremental_20261211_result.json',result); atomic(SD/'_incremental_20261211_checkpoint.json',{'run':'_incremental_20261211','completed_at_utc':NOW,'last_successful_cursor':{'flash':'','news':None},'pages':{'flash':cov['flash']['pages'],'news':0},'api_oldest_observed':{'flash':fo,'news':None},'accepted_oldest':{'flash':cov['flash']['accepted_oldest'],'news':None},'requested_start':{'flash':cov['flash']['requested_start'],'news':cov['news']['requested_start']},'validation':result['validation']})
print(json.dumps(result,ensure_ascii=False,indent=2))
