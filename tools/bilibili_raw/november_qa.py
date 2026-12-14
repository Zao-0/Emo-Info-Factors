"""Read the Bilibili subscriber-facing answered Q&A list and preserve per-role messages."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from datetime import datetime
from hashlib import sha256
import json, time, os
from .november_sources import ApiClient, BASE, COOKIE, START, END, ROOT, put, read, ref, timestamp, now, image_bytes

CUTOFF='2026-10-31T00:00:00+08:00'
MEMBERSHIPS={'1039025435','731771'}
UIDS=('1039025435','731771','1372241958','2137589551','476737284')

def qa_api(session, route, params):
    r=session.get('https://api.bilibili.com/x/upower/qa/'+route,params=params,timeout=25)
    r.raise_for_status(); value=r.json()
    if value.get('code')!=0:raise ValueError('QA endpoint code '+str(value.get('code')))
    return value['data']
def get_index(uid,folder):
    api=ApiClient(COOKIE,folder,uid);s=api._session()
    anchor=0;order=None;pages=[];matches={};seen=set()
    while True:
        p=folder/uid/('qa_list_%03d.json'%(len(pages)+1))
        query={'up_mid':uid,'anchor':anchor,'ps':20,'privilege_type':0,'fans_filter':0,'up_filter':0}
        if not p.exists():
            d=qa_api(s,'list',query)
            safe={k:d.get(k) for k in ('list','anchor','is_all','identity_state','level_type','all_qa_count','private_num','server_time','up_info','up_qa_state','up_open_state')}
            put(p,dict(query=query,collected_at=now(),data=safe))
            time.sleep(.45)
        env=read(p); d=env['data']; pages.append(ref(p))
        assert str(d['up_info']['mid'])==uid
        answers=[]
        for q in d['list'] or []:
            a=q.get('answer') or {}
            if not a.get('answer_time'):continue
            stamp=timestamp(a['answer_time']);answers.append(stamp)
            if CUTOFF<=stamp<END:matches[str(q['qa_id'])]=(q,env['collected_at'],p)
        if answers!=sorted(answers,reverse=True) or (order and answers and answers[0]>order):
            raise ValueError('QA list unexpectedly not sorted by answer_time')
        order=answers[-1] if answers else order
        empty=not (d['list'] or []) and not d.get('anchor')
        if empty or d.get('is_all') or (order and order<CUTOFF):break
        anchor=d.get('anchor')
        if not anchor or anchor in seen:raise ValueError('QA pagination stopped without lower boundary')
        seen.add(anchor)
    return matches,dict(uid=uid,account_level=d['level_type'],identity_state=d['identity_state'],pages=pages,
                        latest_list_checked_at=read(Path(pages[0]['path']))['collected_at'],earliest_answer_examined=order,
                        boundary='empty_visible_list_no_cursor' if empty else ('exhausted' if d.get('is_all') else 'answer_order_crossed_2026_10_31'),
                        membership_expected=uid in MEMBERSHIPS,up_qa_state=d.get('up_qa_state'),up_open_state=d.get('up_open_state'),
                        private_questions_scope='account-visible list only')
def extract(uid,qid,card,folder,page):
    out=BASE/'charged_qa'/uid/qid
    detail=folder/uid/'qa_details'/(qid+'.json')
    if not detail.exists():
        api=ApiClient(COOKIE,folder,uid)
        data=qa_api(api._session(),'info',{'qa_id':qid,'mid':uid})
        put(detail,dict(collected_at=now(),account_level=data.get('level_type'),qa=data['qa']))
    record=read(detail);q=record['qa']
    assert str(q['qa_id'])==qid and q['answer']['user']['mid']==int(uid)
    assert q['answer']['answer_time']==card['answer']['answer_time']
    assert q['question']['question_time']==card['question']['question_time']
    qtime=timestamp(q['question']['question_time']);atime=timestamp(q['answer']['answer_time'])
    statement=dict(uid=uid,author=q['answer']['user']['nickname'],kind='charged_qa',qa_id=qid,content_id='qa:'+qid,dynamic_id=None,
                   published_at=atime,question_published_at=qtime,question_author=q['question']['user']['nickname'],
                   question_body=None,actual_body=None,source_issues=[],images=[],authored_messages=[],messages=[],detail_source=ref(detail),
                   list_source=ref(page),source_url='https://member.bilibili.com/mall/upower-manage/qa/detail?mid='+uid+'&qa_id='+qid,
                   qa_identity_state=q.get('qa_identity_state'),account_level=record['account_level'],required_tier=q.get('upower_level'),subscriber_only=True)
    for n,m in enumerate(q.get('content_list') or []):
        role='author' if str((m.get('user') or {}).get('mid'))==uid else 'reader'
        if m.get('state')!=2:continue
        message=dict(role=role,platform_type=m['type'],native_id=m.get('id'),published_at=timestamp(m['ptime']),body=None,images=[])
        if m.get('text'):
            path=out/('message_'+str(m['id'])+'.txt')
            data=m['text'].encode()
            if path.exists() and path.read_bytes()!=data:
                path=out/'revisions'/(sha256(data).hexdigest()+'.txt')
            put(path,data);message['body']=ref(path)
        raw=m.get('image') or []
        pics=json.loads(raw) if isinstance(raw,str) else raw
        for i,img in enumerate(pics):
            url=img if isinstance(img,str) else (img.get('url') or img.get('src') or img.get('img_src') or img['image'])
            if url.startswith('//'):url='https:'+url
            imgdir=out/'images';exists=list(imgdir.glob(f'{m["id"]}_{i+1}.*')) if imgdir.exists() else []
            if exists: path=exists[0]
            else:
                data,ext=image_bytes(url);path=imgdir/(str(m['id'])+'_'+str(i+1)+ext);put(path,data)
            imref=dict(**ref(path),source_url=url,role=role);message['images'].append(imref);statement['images'].append(imref)
        statement['messages'].append(message)
        if role=='author':
            statement['authored_messages'].append(message)
            if message['published_at']==atime:statement['actual_body']=message['body']
        elif message['published_at']==qtime:statement['question_body']=message['body']
    if statement['actual_body']:statement['completeness']='full_member_answer'
    elif statement['qa_identity_state']==-1:
        statement['completeness']='higher_tier_answer_unavailable';statement['source_issues'].append('answer_time_observed_answer_text_not_visible_to_current_subscription')
    elif any(m['images'] for m in statement['authored_messages']):
        statement['completeness']='image_only_answer'
    else:
        statement['completeness']='answer_body_not_provided';statement['source_issues'].append('native_detail_missing_answer_body')
    if statement['question_body']:
        statement['title']=Path(statement['question_body']['path']).read_text(encoding='utf8').strip().split('\n')[0][:75]
    else:statement['title']='充电专属问答 '+qid
    put(out/'record.json',statement);return statement
def collect(label):
    folder=BASE/'observations'/label/'charged_qa'
    tasks=[];accounts=[]
    for uid in UIDS:
        matches,coverage=get_index(uid,folder);accounts.append(coverage)
        tasks.extend([(uid,qid,c,folder,p) for qid,(c,_,p) in matches.items()])
    def one(t):
        for i in range(3):
            try:return extract(*t)
            except (OSError,ValueError,KeyError) as e:
                if i==2:raise
                time.sleep(1+i)
    with ThreadPoolExecutor(max_workers=3) as ex: results=list(ex.map(one,tasks))
    results.sort(key=lambda r:(r['published_at'],r['qa_id']))
    snap=dict(accounts=accounts,items=[r for r in results if START<=r['published_at']<END],
              corrections_oct31=[r for r in results if CUTOFF<=r['published_at']<START and r['qa_id']!='431093'],built_at=now(),snapshot_label=label,
              october_already_archived_ids=[r['qa_id'] for r in results if r['qa_id']=='431093'])
    initial=BASE/'observations/initial/charged_qa/manifest.json'
    if label!='initial' and initial.exists():
        before={r['qa_id']:r for r in read(initial)['items']}
        after={r['qa_id']:r for r in snap['items']}
        snap['previously_observed_now_absent_ids']=sorted(set(before)-set(after))
        snap['items'].extend(dict(before[key],current_list_status='absent_in_latest_list') for key in snap['previously_observed_now_absent_ids'])
        for row in snap['items']:
            previous=before.get(row['qa_id'],{})
            if previous.get('actual_body') and not row.get('actual_body'):
                row['current_detail_completeness']=row['completeness']
                row.update(actual_body=previous['actual_body'],authored_messages=previous['authored_messages'],
                           original_detail_source=previous['detail_source'],completeness='previously_archived_member_answer')
        snap['items'].sort(key=lambda r:(r['published_at'],r['qa_id']))
    put(BASE/'qa_manifest.json',snap);put(folder/'manifest.json',snap)
    print('QA',len(snap['items']),len(snap['corrections_oct31']),Counter((j['author'],j['completeness']) for j in snap['items']),flush=True)
    return snap
if __name__=='__main__':
    import sys
    os.chdir(ROOT);collect(sys.argv[1] if len(sys.argv)>1 else 'initial')
