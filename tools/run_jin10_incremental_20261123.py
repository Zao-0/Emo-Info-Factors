from pathlib import Path
src=(Path(__file__).with_name('build_jin10_incremental_20261117.py')).read_text(encoding='utf-8')
for a,b in [
 ('20261117','20261123'),
 ('20261116','20261119'),
 ('2026-11-16T01:27:06','2026-11-19T07:24:44'),
 ('2026-11-13T01:23:44','2026-11-19T06:52:41'),
 ('2026-11-17T09:36:29','2026-11-23T02:33:47'),
 ('1794792425853',''),
]:
    src=src.replace(a,b)
exec(compile(src,'build_jin10_incremental_20261123.py','exec'),globals(),globals())
import json
sd=Path(__file__).resolve().parents[1]/'data/raw_news/jin10/source_data'
rp=sd/'_incremental_20261123_result.json'
result=json.loads(rp.read_text(encoding='utf-8'))
prior=json.loads((sd/'_incremental_20261119_result.json').read_text(encoding='utf-8'))
result['inherited_pending_detail_ids']=prior.get('pending_detail_ids_all',[])
result['pending_detail_ids_all']=sorted(set(result.get('pending_detail_ids',[]))|set(result['inherited_pending_detail_ids']))
result['actual_new_records']=result.get('actual_new_records',0)
rp.write_text(json.dumps(result,ensure_ascii=False,indent=2)+chr(10),encoding='utf-8')
covp=sd/'_incremental_20261123_coverage.json'
coverage=json.loads(covp.read_text(encoding='utf-8'))
coverage['pending_detail_ids']=result.get('pending_detail_ids',[])
coverage['inherited_pending_detail_ids']=result['inherited_pending_detail_ids']
coverage['pending_detail_ids_all']=result['pending_detail_ids_all']
covp.write_text(json.dumps(coverage,ensure_ascii=False,indent=2)+chr(10),encoding='utf-8')
cp=sd/'_incremental_20261123_checkpoint.json'
checkpoint=json.loads(cp.read_text(encoding='utf-8'))
checkpoint['inherited_pending_detail_ids']=result['inherited_pending_detail_ids']
checkpoint['pending_detail_ids_all']=result['pending_detail_ids_all']
cp.write_text(json.dumps(checkpoint,ensure_ascii=False,indent=2)+chr(10),encoding='utf-8')
