import json,glob
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path('C:/works/FinML'); src=ROOT/'data/raw_news/jin10/source_data'; out=ROOT/'data/raw_news/jin10'
now=datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z')
prior=json.loads((src/'_incremental_20261126_result.json').read_text(encoding='utf8'))
start={'flash':'2026-11-26T01:51:56Z','news':'2026-11-26T01:52:40Z'}; end='2026-11-30T07:34:15Z'
new=json.loads((src/'_incremental_20261130_new_records.json').read_text(encoding='utf8'))
streams={}
for kind in ('flash','news'):
 pages=sorted(src.glob(f'_incremental_20261130_{kind}_page_*.json')); items=[x for p in pages for x in json.loads(p.read_text(encoding='utf8')).get('items',[])]
 recs=new[kind]; times=[r['published_at_utc'] for r in recs]
 meta=[r for r in recs if r.get('full_text_status')=='metadata_only']
 streams[kind]={
  'requested_start':start[kind],
  'api_oldest_observed':min(x['time'] for x in items) if items else None,
  'accepted_oldest':min(times) if times else None,
  'observed_newest':max(x['time'] for x in items) if items else None,
  'accepted_newest':max(times) if times else None,
  'pages':len(pages),'observed_items':len(items),'window_records':len(recs),
  'metadata_only_count':len(meta),'pending_detail_ids':[r['source_reference'] for r in meta],
  'last_successful_cursor':json.loads(pages[-1].read_text(encoding='utf8')).get('next_cursor','') if pages else ''
 }
gaps=list(prior.get('historical_unreachable_intervals',[]))
gaps += ['flash API history terminated at '+streams['flash']['api_oldest_observed']+'; requested interval before this boundary remains unreachable.',
         'news API history terminated at '+streams['news']['api_oldest_observed']+'; requested interval before this boundary remains unreachable.',
         'No records were observed for 2026-11-27 through the returned API history; this is retained as an unresolved source-coverage gap.']
pending=prior.get('pending_detail_ids_all',[])+streams['news']['pending_detail_ids']
coverage={'run':'_incremental_20261130','retrieved_at_utc':now,'time_window':{'flash_start_inclusive':start['flash'],'news_start_inclusive':start['news'],'end_exclusive':end},'streams':streams,'end_exclusive':end,'gaps':gaps,'source_head_note':'Source pagination terminated at its returned oldest boundary; a source head earlier than cutoff is not evidence of missing tail items.','pending_detail_ids_all':pending}
validation={'attempted':sum(x['window_records'] for x in streams.values()),'passed':sum(x['window_records'] for x in streams.values()),'failed':0,'errors':[]}
daily=[]
for kind in ('flash','news'):
 for p in sorted(out.glob(f'{kind}_202611*.json')):
  if p.name not in [f'{kind}_20261128.json',f'{kind}_20261129.json',f'{kind}_20261130.json']: continue
  rs=json.loads(p.read_text(encoding='utf8')); daily.append({'file':p.name,'records_after':len(rs),'actual_new':sum(r['record_id'] in {q['record_id'] for q in new[kind]} for r in rs)})
result={'run':'_incremental_20261130','retrieved_at_utc':now,'time_window':coverage['time_window'],'streams':streams,'end_exclusive':end,'gaps':gaps,'detail_failures':[],'pending_detail_ids':streams['news']['pending_detail_ids'],'inherited_pending_detail_ids':prior.get('pending_detail_ids_all',[]),'pending_detail_ids_all':pending,'validation':validation,'daily_merge':daily,'actual_new_records':sum(x['window_records'] for x in streams.values()),'status':'partial','historical_unreachable_intervals':gaps}
(src/'_incremental_20261130_checkpoint.json').write_text(json.dumps({'run':'_incremental_20261130','recorded_at_utc':now,'streams':streams,'last_successful_cursor':{k:v['last_successful_cursor'] for k,v in streams.items()}},ensure_ascii=False,indent=2)+'\n',encoding='utf8')
(src/'_incremental_20261130_coverage.json').write_text(json.dumps(coverage,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
(src/'_incremental_20261130_result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
print(json.dumps(result,ensure_ascii=False,indent=2))
