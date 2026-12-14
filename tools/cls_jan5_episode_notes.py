"""Explicit source-pinned stages; an application is not its later hearing result."""
import re
from cls_event_batch import BASE,load,save,ident,sources

def update():
    raw={r['document_id']:r for r in sources('20260105')}
    anns={a['source_record_id']:a for p in (BASE/'support/candidates').glob('cls_20260105_*.json')
          if re.fullmatch(r'cls_\d{8}_\d{5}',p.stem) and (BASE/'work'/p.stem/'receipt.json').exists() for a in load(p)}
    members=[]
    for number,needle in [(2248267,'递港股申请'),(2248401,'IPO通过聆讯')]:
        r=raw['doc_cls_detail_'+str(number)];a=anns[r['record_id']]
        es=[e for e in a['events'] if needle in e['summary']];assert len(es)==1
        e=es[0]
        members.append(dict(document_id=r['document_id'],content_hash=a['content_hash'],event_id=ident('evt_',[r['record_id'],e['subtype'],e['verb'],e['summary'],e['quote']])))
    review=dict(kind='episode',group='montage_hong_kong_listing_application_and_hearing',
        title='澜起科技港股申请与通过聆讯的不同进度',
        reason='2248267回顾2025年申请及备案，2248401披露通过聆讯。两个阶段相关但不等同，均未证明正式挂牌；保留各来源公开时间，不把后来聆讯结果回填早文。',
        members=members,transitions=[dict(from_member=0,to_member=1,relation='related_to')])
    path=BASE/'support/cross_batch_reviews.json';old=load(path)
    save(path,[r for r in old if r['group']!=review['group']]+[review])
    print('Updated explicit Montage application/hearing episode')

if __name__=='__main__':update()
