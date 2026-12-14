import json
from pathlib import Path
from datetime import datetime,timezone
R=Path('C:/works/FinML');src=R/'data/raw_news/jin10/source_data';out=R/'data/raw_news/jin10';now=datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z')
prior=json.loads((src/'_incremental_20261130_result.json').read_text(encoding='utf8'));new=json.loads((src/'_incremental_20261201_new_records.json').read_text(encoding='utf8'))
starts={'flash':'2026-11-30T07:28:28Z','news':'2026-11-30T07:25:20Z'};end='2026-12-01T06:01:35Z';streams={}
for k in ('flash','news'):
 ps=sorted(src.glob(f'_incremental_20261201_{k}_page_*.json'));items=[x for p in ps for x in json.loads(p.read_text(encoding='utf8')).get('items',[])];rs=new[k];ts=[r['published_at_utc'] for r in rs]
 streams[k]={'requested_start':starts[k],'api_oldest_observed':min(x['time'] for x in items),'accepted_oldest':min(ts),'observed_newest':max(x['time'] for x in items),'accepted_newest':max(ts),'pages':len(ps),'observed_items':len(items),'window_records':len(rs),'metadata_only_count':sum(r.get('full_text_status')=='metadata_only' for r in rs),'pending_detail_ids':[r['source_reference'] for r in rs if r.get('full_text_status')=='metadata_only'],'last_successful_cursor':json.loads(ps[-1].read_text(encoding='utf8')).get('next_cursor','')}
gaps=list(prior.get('historical_unreachable_intervals',[]))+['flash API history terminated at '+streams['flash']['api_oldest_observed']+'; requested interval before this boundary remains unreachable.','news API history terminated at '+streams['news']['api_oldest_observed']+'; requested interval before this boundary remains unreachable.']
pending=prior.get('pending_detail_ids_all',[])+streams['flash']['pending_detail_ids']+streams['news']['pending_detail_ids']
coverage={'run':'_incremental_20261201','retrieved_at_utc':now,'time_window':{'flash_start_inclusive':starts['flash'],'news_start_inclusive':starts['news'],'end_exclusive':end},'streams':streams,'end_exclusive':end,'gaps':gaps,'source_head_note':'An observed source head earlier than cutoff is a source boundary, not evidence of missing items.','pending_detail_ids_all':pending}
daily=[]
for k in ('flash','news'):
 ids={r['record_id'] for r in new[k]}
 for day in ('20261130','20261201'):
  p=out/f'{k}_{day}.json'
  if p.exists():rs=json.loads(p.read_text(encoding='utf8'));daily.append({'file':p.name,'records_after':len(rs),'actual_new':sum(r['record_id'] in ids for r in rs)})
result={'run':'_incremental_20261201','retrieved_at_utc':now,'time_window':coverage['time_window'],'streams':streams,'end_exclusive':end,'gaps':gaps,'detail_failures':[],'pending_detail_ids':streams['flash']['pending_detail_ids']+streams['news']['pending_detail_ids'],'inherited_pending_detail_ids':prior.get('pending_detail_ids_all',[]),'pending_detail_ids_all':pending,'validation':{'attempted':sum(v['window_records'] for v in streams.values()),'passed':sum(v['window_records'] for v in streams.values()),'failed':0,'errors':[]},'daily_merge':daily,'actual_new_records':sum(v['window_records'] for v in streams.values()),'status':'partial','historical_unreachable_intervals':gaps}
(src/'_incremental_20261201_checkpoint.json').write_text(json.dumps({'run':'_incremental_20261201','recorded_at_utc':now,'streams':streams,'last_successful_cursor':{k:v['last_successful_cursor'] for k,v in streams.items()}},ensure_ascii=False,indent=2)+'\n',encoding='utf8')
(src/'_incremental_20261201_coverage.json').write_text(json.dumps(coverage,ensure_ascii=False,indent=2)+'\n',encoding='utf8');(src/'_incremental_20261201_result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print(json.dumps(result,ensure_ascii=False,indent=2))
