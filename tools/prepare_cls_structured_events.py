"""Freeze saved CLS source revisions for source-grounded event extraction.

This prepares input and review work; it does not pretend pending rows are
no_events or fabricate model extraction results.
"""
import argparse
from collections import Counter,defaultdict
from datetime import datetime,timezone
import hashlib,json,re,sys,zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from schema_validation.validate import SchemaSuite

def dump(p,x):
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n',encoding='utf8')

def prepare(start,end,out):
    files=[];records={};locations=defaultdict(list);conflicts=[];excluded=Counter()
    for path in sorted((ROOT/'data/raw_news/cls').glob('*.json')):
        m=re.fullmatch(r'(tele|article)_(\d{8})',path.stem)
        if not m or not start<=m[2]<=end:continue
        data=path.read_bytes();rows=json.loads(data)
        files.append(dict(path=path.relative_to(ROOT).as_posix(),sha256=hashlib.sha256(data).hexdigest(),bytes=len(data),records=len(rows),channel=m[1]))
        for pos,r in enumerate(rows):
            day=r['published_at_bjt'][:10].replace('-','')
            if not start<=day<=end:excluded['publication_outside_window']+=1;continue
            if r['source']!='cls':raise ValueError('Unexpected source '+r['source'])
            rid=r['record_id'];location=dict(path=path.relative_to(ROOT).as_posix(),array_index=pos,channel=m[1])
            locations[rid].append(location)
            if rid in records and records[rid]!=r:conflicts.append(dict(record_id=rid,locations=locations[rid]))
            else:records[rid]=r
    previous=out/'input_manifest.json'
    if previous.exists() and (out/'work').exists():
        prior=json.loads(previous.read_text(encoding='utf8'))
        if prior['start_inclusive']!=start or prior['end_inclusive']!=end or prior['files']!=files:
            raise ValueError('Reviewed work exists. Use a new --out for a changed source window or source revision; frozen input will not be overwritten.')
        frozen=out/'support/input_snapshot.zip'
        if hashlib.sha256(frozen.read_bytes()).hexdigest()!=prior['frozen_input_sha256']:
            raise ValueError('Existing frozen source archive hash mismatch; do not continue extraction.')
        print('Reused unchanged frozen input and preserved reviewed work:',prior['unique_record_count'],flush=True)
        return
    out.mkdir(parents=True,exist_ok=True)
    if conflicts:
        dump(out/'input_conflicts.json',conflicts)
        raise ValueError('Same record ID has conflicting payloads; sources left unchanged')
    ordered=sorted(records.values(),key=lambda r:(r['published_at_utc'],r['document_id'],r['record_id']))
    byday=defaultdict(list)
    for r in ordered:byday[r['published_at_bjt'][:10].replace('-','')].append(r)
    now=datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z')
    document_revisions=Counter(r['document_id'] for r in ordered)
    manifest=dict(status='prepared_not_extracted',source='cls',start_inclusive=start,end_inclusive=end,prepared_at=now,
        date_basis='published_at_bjt',source_file_count=len(files),source_rows=sum(f['records'] for f in files),
        unique_record_count=len(ordered),unique_document_count=len(document_revisions),duplicate_record_copies=sum(len(v)-1 for v in locations.values()),
        multi_revision_document_count=sum(n>1 for n in document_revisions.values()),files=files,
        days=[dict(date=d,records=len(rs),tele=sum(any(l['channel']=='tele' for l in locations[r['record_id']]) for r in rs),article=sum(any(l['channel']=='article' for l in locations[r['record_id']]) for r in rs)) for d,rs in sorted(byday.items())],
        excluded=dict(excluded),known_from_policy='public publication of the exact source revision',
        available_at_policy='actual extraction generation time; no historical processing time invented',
        pending_policy='Keep pending outside production structured_event; never default to no_events',
        source_integrity='Original files read only; frozen source copies in support/input_snapshot.zip')
    archive=out/'support/input_snapshot.zip';archive.parent.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for day,rs in sorted(byday.items()):
            z.writestr('raw/'+day+'.json',json.dumps(rs,ensure_ascii=False,separators=(',',':')))
        z.writestr('source_locations.json',json.dumps(locations,ensure_ascii=False,separators=(',',':')))
    with zipfile.ZipFile(archive) as z:assert z.testzip() is None
    manifest['frozen_input_sha256']=hashlib.sha256(archive.read_bytes()).hexdigest()
    dump(out/'input_manifest.json',manifest)
    jobs=[]
    for day,rs in sorted(byday.items()):
        # Counts alone do not decide chunk boundaries: long articles need smaller packs.
        chunk=[];chars=0
        for r in rs:
            size=len(r.get('body') or r['headline'])
            if chunk and (chars+size>16000 or len(chunk)>=35):
                jobs.append(dict(job_id=f'cls_{day}_{len(jobs):05}',date=day,record_ids=chunk,source_chars=chars,status='pending'))
                chunk=[];chars=0
            chunk.append(r['record_id']);chars+=size
        if chunk:jobs.append(dict(job_id=f'cls_{day}_{len(jobs):05}',date=day,record_ids=chunk,source_chars=chars,status='pending'))
    dump(out/'work_queue.json',dict(input_snapshot_sha256=manifest['frozen_input_sha256'],jobs=jobs))
    print(json.dumps({k:manifest[k] for k in ['source_file_count','source_rows','unique_record_count','unique_document_count','duplicate_record_copies','multi_revision_document_count']},ensure_ascii=False),flush=True)
    print('Review packs:',len(jobs),'source characters:',sum(x['source_chars'] for x in jobs),flush=True)
    suite=SchemaSuite();errors=[]
    for n,r in enumerate(ordered,1):
        try:suite.validate('raw_news',r);suite.semantic('raw_news',r)
        except (ValueError,AssertionError) as exc:errors.append(dict(record_id=r['record_id'],error=str(exc)))
        if n%5000==0:print('Validated',n,'raw records;',len(errors),'errors',flush=True)
    validation=dict(records_checked=len(ordered),passed=not errors,errors=errors)
    dump(out/'raw_validation.json',validation)
    readme=f'''# 财联社 Structured Event 输入准备

范围：北京时间 {start} 至 {end}（含当日），仅使用已保存的原始数据。

- 输入文件：{len(files)}；原记录：{manifest['source_rows']}；唯一记录：{len(ordered)}。
- 已覆盖日期：{len(byday)}；内容审阅批次：{len(jobs)}。
- Raw News校验：{'通过' if not errors else '存在错误，见raw_validation.json'}。
- 当前状态：输入已冻结，内容提取尚未完成。这里没有把待处理记录标成no_events，也没有宣称全量事件已交付。

input_manifest.json记录范围、来源文件哈希及分日数量；support/input_snapshot.zip保存冻结原文及文件位置；work_queue.json保存内容审阅队列。按原文信息增量进行保留/忽略判断，跨快讯联合查看但分别保留来源时间和证据。低价值排除必须有可审计理由。
'''
    (out/'README.md').write_text(readme,encoding='utf8')
    print('Raw validation:',validation['passed'],flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--start',default='20260101');p.add_argument('--end',default='20260330');p.add_argument('--out',default='data/structured_events/cls/through_20260330')
    args=p.parse_args();prepare(args.start,args.end,ROOT/args.out)
