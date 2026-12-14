import json, hashlib, sys
from pathlib import Path
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
ROOT=Path(__file__).resolve().parents[1]; SD=ROOT/'data/raw_news/jin10/source_data'; OUT=ROOT/'data/raw_news/jin10'; sys.path.insert(0,str(ROOT))
from schema_validation.validate import SchemaSuite
START={'flash':datetime.fromisoformat('2026-11-16T01:27:06+00:00'),'news':datetime.fromisoformat('2026-11-13T01:23:44+00:00')}
END=datetime.fromisoformat('2026-11-17T09:36:29+00:00'); NOW=datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z')
CAL=json.loads((ROOT/'config/calendars/xshg-2019-2026.json').read_text(encoding='utf-8')); SESS=set(CAL['sessions'])
REG={k:'1.0.0-rc1' for k in ['vocabulary','event_taxonomy','sources','semantic_channels','economic_directions','relationship_types','linkage_methods','taxonomy_channel_mappings']}
def load(p): return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def unwrap(x):
    if isinstance(x,dict) and isinstance(x.get('structuredContent'),dict) and x['structuredContent'].get('data') is not None:return x['structuredContent']['data']
    if isinstance(x,dict) and x.get('data') is not None:return x['data']
    return x
def atomic(p,x):
    q=Path(str(p)+'.tmp'); q.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n',encoding='utf-8'); q.replace(p)
def dt(t): return datetime.fromisoformat(t.replace('Z','+00:00'))
def rec(kind,x,d=None):
    t=dt(x['time']); pu=t.astimezone(timezone.utc).isoformat().replace('+00:00','Z'); bt=t.astimezone(ZoneInfo('Asia/Shanghai')); ident=(x.get('url','').rstrip('/').split('/')[-1] or str(x.get('id')))
    if kind=='flash': head=x.get('title') or x.get('content','')[:120]; body=x.get('content',''); ref=x['url']; rid='rec_jin10_'+ident
    else: head=x.get('title',''); body=(d or {}).get('content') or ''; ref=str(x['id']); rid='rec_jin10_'+str(x['id'])
    retained=bool(body); basis='body_utf8' if retained else 'headline_utf8'; day=bt.date().isoformat()
    return {'schema_version':'1.0.0-rc1','record_id':rid,'recorded_at':NOW,'document_id':'doc_jin10_'+ident,'registry_versions':REG,'source':'jin10','publisher':'金十数据','source_reference':ref,'source_url':x.get('url',''),'headline':head,'language':'zh-CN','full_text_status':'retained' if retained else 'metadata_only','retention_basis':'MCP response content' if retained else 'MCP metadata response','published_at_original':x['time'],'original_timezone':'Asia/Shanghai','published_at_utc':pu,'published_at_et':t.astimezone(ZoneInfo('America/New_York')).isoformat(),'published_at_bjt':bt.isoformat(),'retrieved_at_utc':NOW,'first_received_at':NOW,'availability':{'known_from':NOW,'available_at':NOW},'keywords':[],'mentioned_entities_raw':[],'market_day_labels':[{'market':'cn','calendar_id':'XSHG','calendar_version':CAL['calendar_version'],'timezone':'Asia/Shanghai','local_date':day,'day_type':'trading_day' if day in SESS else 'weekend'}],'content_hash':{'algorithm':'sha256','value':hashlib.sha256((body if retained else head).encode('utf-8')).hexdigest(),'basis':basis},'collection_metadata':{'collector_version':'jin10-mcp-luna-v2','collection_rule_version':'jin10-incremental-20261117-v1','scope_type':'systematic_scope','scope_topics':['macro','company','industry'],'scope_selected_at':NOW,'dataset_version':'jin10-incremental-20261117-v1','collection_phase':'live'},**({'body':body} if retained else {})}
def items(prefix):
    out=[]
    for p in sorted(SD.glob(prefix)):
        d=unwrap(load(p))
        if isinstance(d,dict): out += d.get('items',[])
    return out
flash={x['url']:x for x in items('_incremental_20261117_flash_page_*.json') if START['flash']<=dt(x['time'])<END}
news={str(x['id']):x for x in items('_incremental_20261117_news_page_*.json') if START['news']<=dt(x['time'])<END}
details={}
for p in SD.glob('_incremental_20261117_news_detail_*.json'):
    d=unwrap(load(p))
    if isinstance(d,dict) and d.get('id') is not None: details[str(d['id'])]=d
fresh_by_day={'flash':{},'news':{}}
for kind,src in [('flash',flash.values()),('news',news.values())]:
    for x in src:
        d=details.get(str(x.get('id'))) if kind=='news' else None; r=rec(kind,x,d); fresh_by_day[kind].setdefault(r['published_at_bjt'][:10],{}).setdefault(r['record_id'],r)
merges=[]
for day in sorted(set(fresh_by_day['flash'])|set(fresh_by_day['news'])):
    for kind in ('flash','news'):
        rs=fresh_by_day[kind].get(day,{})
        p=OUT/(f'{kind}_{day.replace("-","")}.json')
        if not p.exists(): continue
        old=load(p); by={r['record_id']:r for r in old}
        for rid,r in rs.items():
            if rid not in by or (by[rid].get('full_text_status')=='metadata_only' and r.get('full_text_status')=='retained'): by[rid]=r
        atomic(p,list(by.values())); merges.append({'file':p.name,'records_after':len(by),'actual_new':sum(1 for rid in rs if rid not in {q['record_id'] for q in old})})
    # add based on source kind when no existing day file
    for kind in ('flash','news'):
        p=OUT/(f'{kind}_{day.replace("-","")}.json')
        if p.exists(): continue
        subset=list(fresh_by_day[kind].get(day,{}).values())
        if subset: atomic(p,subset); merges.append({'file':p.name,'records_after':len(subset),'actual_new':len(subset)})
suite=SchemaSuite(ROOT); errors=[]; attempted=passed=0
for p in sorted(OUT.glob('flash_*.json'))+sorted(OUT.glob('news_*.json')):
    if p.name in {m['file'] for m in merges}:
        for r in load(p):
            attempted+=1
            try: suite.validate('raw_news',r); suite.semantic('raw_news',r); passed+=1
            except Exception as e: errors.append({'file':p.name,'record_id':r.get('record_id'),'error':str(e)})
def obs(src):
    vals=[dt(x['time']) for x in src.values()]
    return min(vals).isoformat() if vals else None, max(vals).isoformat() if vals else None
fo,fn=obs(flash); no,nn=obs(news)
prior=load(SD/'_incremental_20261116_coverage.json')
gaps=list(prior.get('gaps',[]))
if fo and dt(fo)<START['flash']: pass
if not fo or dt(fo)>START['flash']: gaps.append(f'flash historical interval before api_oldest_observed {fo or "null"} remains unreachable; requested_start {START["flash"].isoformat().replace("+00:00","Z")}.')
if not no or dt(no)>START['news']: gaps.append(f'news historical interval before api_oldest_observed {no or "null"} remains unreachable; requested_start {START["news"].isoformat().replace("+00:00","Z")}.')
coverage={'flash':{'requested_start':START['flash'].isoformat().replace('+00:00','Z'),'api_oldest_observed':fo,'accepted_oldest':fo,'observed_newest':fn,'pages':len(list(SD.glob('_incremental_20261117_flash_page_*.json'))),'observed_items':len(flash),'window_records':len(flash)},'news':{'requested_start':START['news'].isoformat().replace('+00:00','Z'),'api_oldest_observed':no,'accepted_oldest':no,'observed_newest':nn,'pages':len(list(SD.glob('_incremental_20261117_news_page_*.json'))),'observed_items':len(news),'window_records':len(news)},'end_exclusive':END.isoformat().replace('+00:00','Z'),'gaps':gaps,'source_head_note':'An observed source head earlier than cutoff is a source boundary, not evidence of missing items.'}
result={'run':'_incremental_20261117','retrieved_at_utc':NOW,'time_window':{'flash_start_inclusive':coverage['flash']['requested_start'],'news_start_inclusive':coverage['news']['requested_start'],'end_exclusive':coverage['end_exclusive']},'streams':coverage,'detail_failures':sorted(set(news)-set(details)),'pending_detail_ids':sorted(set(news)-set(details)),'inherited_pending_detail_ids':prior.get('inherited_pending_detail_ids',[]),'validation':{'attempted':attempted,'passed':passed,'failed':len(errors),'errors':errors},'daily_merge':merges,'actual_new_records':sum(m['actual_new'] for m in merges),'status':'complete' if not errors and not gaps else 'partial','historical_unreachable_intervals':[g for g in gaps if 'historical' in g or 'before api_oldest' in g]}
atomic(SD/'_incremental_20261117_coverage.json',coverage); atomic(SD/'_incremental_20261117_result.json',result); atomic(SD/'_incremental_20261117_checkpoint.json',{'run':'_incremental_20261117','completed_at_utc':NOW,'last_successful_cursor':{'flash':'1794792425853','news':''},'pages':{'flash':coverage['flash']['pages'],'news':coverage['news']['pages']},'api_oldest_observed':{'flash':fo,'news':no},'accepted_oldest':{'flash':fo,'news':no},'requested_start':{'flash':coverage['flash']['requested_start'],'news':coverage['news']['requested_start']},'validation':result['validation'],'pending_detail_ids':result['pending_detail_ids']})
print(json.dumps(result,ensure_ascii=False,indent=2))
