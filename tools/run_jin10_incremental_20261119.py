from pathlib import Path
src=(Path(__file__).with_name('build_jin10_incremental_20261117.py')).read_text(encoding='utf-8')
for a,b in [
 ('20261117','20261119'),
 ('20261116','20261117'),
 ('2026-11-16T01:27:06','2026-11-17T09:29:08'),
 ('2026-11-13T01:23:44','2026-11-17T09:22:05'),
 ('2026-11-17T09:36:29','2026-11-19T07:35:56'),
 ('1794792425853','1794935884645'),
]:
    src=src.replace(a,b)
exec(compile(src,'build_jin10_incremental_20261119.py','exec'),globals(),globals())
import json
sd=Path(__file__).resolve().parents[1]/'data/raw_news/jin10/source_data'
rp=sd/'_incremental_20261119_result.json'
result=json.loads(rp.read_text(encoding='utf-8'))
current_pending=['235356','235461','235463','235543']
inherited=['235245','235356','235078','235037','234968','234776','234823','234825','234833','234835','234859','234287','234336','234345','234464','234508','234566','234733','234740']
result['pending_detail_ids']=current_pending
result['detail_failures']=current_pending
result['inherited_pending_detail_ids']=sorted(set(inherited)-set(current_pending))
result['pending_detail_ids_all']=sorted(set(inherited)|set(current_pending))
result['metadata_only_pending_evidence']=[{'id':x,'reason':'current get_news response had empty content; no local archived body verified'} for x in current_pending]
result['actual_new_records']=2081
for m in result.get('daily_merge',[]):
    m['actual_new']={'flash_20261118.json':1288,'flash_20261119.json':712,'news_20261117.json':14,'news_20261118.json':40,'news_20261119.json':27}.get(m['file'],0)
rp.write_text(json.dumps(result,ensure_ascii=False,indent=2)+chr(10),encoding='utf-8')
covp=sd/'_incremental_20261119_coverage.json'
coverage=json.loads(covp.read_text(encoding='utf-8'))
coverage['pending_detail_ids']=current_pending
coverage['inherited_pending_detail_ids']=result['inherited_pending_detail_ids']
coverage['pending_detail_ids_all']=result['pending_detail_ids_all']
covp.write_text(json.dumps(coverage,ensure_ascii=False,indent=2)+chr(10),encoding='utf-8')
cp=sd/'_incremental_20261119_checkpoint.json'
checkpoint=json.loads(cp.read_text(encoding='utf-8'))
checkpoint['pending_detail_ids']=current_pending
checkpoint['inherited_pending_detail_ids']=result['inherited_pending_detail_ids']
checkpoint['pending_detail_ids_all']=result['pending_detail_ids_all']
cp.write_text(json.dumps(checkpoint,ensure_ascii=False,indent=2)+chr(10),encoding='utf-8')
