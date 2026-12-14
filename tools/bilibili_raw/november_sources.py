"""Archive the five accounts' November source records; --refresh rechecks the month-end boundary."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
import json, os, time
from urllib.parse import parse_qs, urlsplit
import requests
from PIL import Image
from io import BytesIO
from .capture_selected import source_metadata
from .collector import ApiClient, timestamp
from .opus_full_text import parse_opus_html
from .storage import RawKolStore

ROOT=Path(__file__).resolve().parents[2]
BASE=Path('data/info_scope_audit/bilibili_202611/sources')
PREVIOUS=Path('data/info_scope_audit/bilibili_20261031/sources/live')
ACCOUNTS=['1039025435','731771','1372241958','2137589551','476737284']
TZ=timezone(timedelta(hours=8))
START='2026-11-01T00:00:00+08:00'
END='2026-12-01T00:00:00+08:00'
COOKIE='C:/works/BiliNote/backend/config/downloader.json'

def now():
    return datetime.now(TZ).isoformat(timespec='seconds')
def put(path, data):
    path.parent.mkdir(parents=True,exist_ok=True)
    value=data if isinstance(data,bytes) else (json.dumps(data,ensure_ascii=False,indent=2)+'\n').encode('utf8')
    if path.exists() and path.read_bytes()==value:return
    tmp=path.with_name(path.name+'.new')
    tmp.write_bytes(value)
    os.replace(tmp,path)
def read(p): return json.loads(p.read_bytes())
def ref(p): return {'path':p.as_posix(),'sha256':sha256(p.read_bytes()).hexdigest()}
def load_pages(uid,files):
    cards={}; lo=None
    for f in files:
        rec=read(f)
        if rec['http_status']!=200 or rec['response'].get('code')!=0:raise ValueError('feed page failed '+str(f))
        for c in rec['response']['data']['items']:
            u=c['modules']['module_author']; stamp=timestamp(u['pub_ts'])
            if str(u['mid'])!=uid:continue
            if not c['modules'].get('module_tag'):lo=min(lo or stamp,stamp)
            if START<=stamp<END:
                cards[c['id_str']]=(c,f,rec['collected_at'])
    return cards,lo
def fetch_feed(uid, folder):
    api=ApiClient(COOKIE,folder/uid,uid);offset='';seen=set();pages=[]
    while True:
        key='feed_'+str(len(pages)+1).zfill(3)
        envelope=api.get(key,'/x/polymer/web-dynamic/v1/feed/space',{'host_mid':uid,'offset':offset,'features':'itemOpusStyle'})
        f=folder/uid/'responses'/(key+'.json');pages.append(f)
        data=envelope['response']['data']; _,lo=load_pages(uid,[f])
        if (lo and lo<START) or not data['has_more']:break
        offset=data['offset']
        if not offset or offset in seen:raise ValueError('repeated cursor')
        seen.add(offset)
    return pages
def basic(c, feed, seen):
    uid=str(c['modules']['module_author']['mid']);u=c['modules']['module_author']
    m=(c['modules']['module_dynamic'].get('major') or {});v=m.get('archive') or {};o=m.get('opus') or {}
    text=(o.get('summary') or c['modules']['module_dynamic'].get('desc') or {}).get('text') or ''
    t=timestamp(u['pub_ts'])
    return dict(uid=uid,author=u['name'],dynamic_id=c['id_str'],dynamic_published_at=t,bvid=v.get('bvid'),published_at=None if v else t,
                kind='video' if v else ('opus' if o else c['type']),dynamic_type=c['type'],
                title=v.get('title') or o.get('title') or text.split('\n')[0][:75],duration_text=v.get('duration_text'),
                feed_file=feed.as_posix(),snapshot_at=seen,subscribers_only=bool(c['basic'].get('is_only_fans') or (v.get('badge') or {}).get('text')=='充电专属'),
                original_dynamic_id=(c.get('orig') or {}).get('id_str'),publisher_role='reposted' if c.get('orig') else 'original')
def image_bytes(url):
    host=urlsplit(url).hostname or ''
    if not (host=='hdslb.com' or host.endswith('.hdslb.com')):raise ValueError('unexpected image host')
    r=requests.get(url.replace('http:','https:',1),headers={'Referer':'https://www.bilibili.com/','User-Agent':'Mozilla/5.0'},timeout=35)
    r.raise_for_status()
    with Image.open(BytesIO(r.content)) as im:
        ext=im.format.lower();im.verify()
    return r.content,'.'+('jpg' if ext=='jpeg' else ext)
def get_card_record(store,meta,body,card,row):
    previous=list((store.root/'dynamics'/row['dynamic_id']/'content').glob('*/record.json'))
    for p in previous:
        record=read(p)
        if record['metadata'].get('published_at')==meta['published_at'] and (p.parent/'original.txt').read_text('utf8')==body:
            return p.relative_to(ROOT)
    result=store.save_content('dynamic',row['dynamic_id'],meta,card,body,row['snapshot_at'])
    return (store.root/result['record_path']).relative_to(ROOT)
def capture(row):
    cid=row['dynamic_id'];uid=row['uid'];bvid=row['bvid']
    out=Path(row['material_directory']);out.mkdir(parents=True,exist_ok=True)
    store=RawKolStore(ROOT/'data/raw_kol/bilibili'/uid)
    result={**row,'content_id':bvid or cid,'actual_body':None,'images':[],'source_issues':[]}
    prior_record=out/'source.json'
    if not prior_record.exists():prior_record=BASE/'items'/cid/'source.json'
    old=read(prior_record) if prior_record.exists() else {}
    if cid:
        card_file=Path(row.get('dynamic_file') or (out/'dynamic.json'));card=read(card_file);meta,body,pictures,archive=source_metadata(card)
        result['dynamic_source']=ref(card_file)
        result['library_dynamic']=ref(get_card_record(store,meta,body,card,row))
        if bvid and body:
            put(out/'dynamic_caption.txt',body.encode()); result['dynamic_caption']=ref(out/'dynamic_caption.txt')
    if bvid:
        if not body:raise ValueError('empty video caption')
        result.update(kind='video_caption',content_id='dynamic:'+cid,published_at=row['dynamic_published_at'],
                      actual_body=ref(out/'dynamic_caption.txt'),completeness='original_dynamic_caption_observed')
    elif row['kind']=='opus':
        session=ApiClient(COOKIE,out,uid)._session();url='https://www.bilibili.com/opus/'+cid
        detail=out/'opus_detail.json'
        if not detail.exists():
            resp=session.get(url,timeout=30,allow_redirects=False);resp.raise_for_status()
            parsed=parse_opus_html(resp.content,cid,uid)
            put(detail,dict(detail=parsed['detail'],title=parsed['title'],text=parsed['text'],pictures=parsed['pictures'],unsupported_elements=parsed['unsupported_elements'],
                completeness=parsed['completeness'],url=url,observed_at=now(),page_sha256=sha256(resp.content).hexdigest()))
        parsed=read(detail)
        author=next(m['module_author'] for m in parsed['detail']['modules'] if m.get('module_author'))
        assert str(author['mid'])==uid and timestamp(author['pub_ts'])==row['dynamic_published_at']
        result.update(published_at=timestamp(author['pub_ts']),native_page_time_label=author['pub_time'],opus_url=url,detail_source=ref(detail),
                      completeness=parsed['completeness'],title=parsed['title'] or row['title'])
        put(out/'body.txt',parsed['text'].encode());result['actual_body']=ref(out/'body.txt')
        if parsed['completeness']=='partial':
            paragraphs=[para for mod in parsed['detail']['modules'] for para in (mod.get('module_content') or {}).get('paragraphs',[])]
            cards=[]
            for issue in parsed['unsupported_elements']:
                paragraph=paragraphs[issue['paragraph']]
                card=(paragraph.get('link_card') or {}).get('card') or {}
                if issue.get('para_type')==6 and card.get('type')=='LINK_CARD_TYPE_RESERVE' and card.get('reserve'):
                    cards.append({'position':issue['paragraph'],'type':card['type'],'card':card['reserve']})
                if issue.get('para_type')==6 and card.get('type')=='LINK_CARD_TYPE_EVA3_VOTE':
                    vote=(card.get('eva3_vote') or {}).get('info') or {}
                    if str(vote.get('dynamic_id'))==cid and str(vote.get('vote_publisher'))==uid and vote.get('options'):
                        cards.append({'position':issue['paragraph'],'type':card['type'],
                                      'card':{k:vote[k] for k in ('vote_id','title','desc','end_time','join_num','options')}})
            if cards and len(cards)==len(parsed['unsupported_elements']):
                reservation=all(c['type']=='LINK_CARD_TYPE_RESERVE' for c in cards)
                attachment=out/('reservation_cards.json' if reservation else 'attachment_cards.json')
                put(attachment,cards);result['platform_attachment']=ref(attachment)
                result['completeness']='full_text_and_reservation_card_observed' if reservation else 'full_text_and_attachment_cards_observed'
        if not result['completeness'].startswith('full_'):
            result['source_issues'].append(result['completeness'])
        pics=parsed['pictures'];result['expected_images']=len(pics)
        for n,pic in enumerate(pics,1):
            try:
                url=pic['url'];prior=next((v for v in old.get('images',[]) if v['source_url']==url and Path(v['path']).is_file()),None)
                if prior and ref(Path(prior['path']))['sha256']==prior['sha256']: result['images'].append(prior);continue
                data,ext=image_bytes(url);x=store.save_image('dynamic',cid,url,data,now(),n,extension=ext,metadata=pic)
                img=(store.root/x['image_path']).relative_to(ROOT)
                result['images'].append(dict(**ref(img),source_url=url,position=n))
            except Exception as exc:result['source_issues'].append(f'image {n}: {type(exc).__name__}')
        if parsed['text']!=body:
            meta={**meta,'source_type':'opus_page_initial_state','content_completeness':parsed['completeness'],'source_images':pics,'title':parsed['title'] or meta.get('title') or ''}
            rev=store.save_content('dynamic',cid,meta,parsed['detail'],parsed['text'],parsed['observed_at']);result['library_full_body']=ref((store.root/rev['record_path']).relative_to(ROOT))
        else:result['library_full_body']=result['library_dynamic']
    else:
        put(out/'body.txt',body.encode());result['actual_body']=ref(out/'body.txt')
        block=card['modules']['module_dynamic'].get('major') or {}
        common=block.get('common') or {}
        qa_id=parse_qs(urlsplit(common.get('jump_url','')).query).get('qa_id',[None])[0]
        if not body and row['subscribers_only']:
            api=ApiClient(COOKIE,out,uid)
            item=api.get('access_detail','/x/polymer/web-dynamic/v1/detail',{'id':cid,'features':'itemOpusStyle'})['response']['data']['item']
            owner=item['modules']['module_author']
            assert item['id_str']==cid and str(owner['mid'])==uid and timestamp(owner['pub_ts'])==row['dynamic_published_at']
            blocked=(item['modules']['module_dynamic'].get('major') or {}).get('blocked') or {}
            if blocked.get('hint_message'):
                result.update(kind='restricted_dynamic',actual_body=None,completeness='higher_tier_dynamic_unavailable',
                              title='充电专属动态',access_hint=blocked['hint_message'],
                              detail_source=ref(out/'responses/access_detail.json'),source_issues=['dynamic_not_visible_to_current_subscription'])
            else:
                raise ValueError('subscriber dynamic lacks visible text or explicit access notice')
        elif qa_id:
            result.update(kind='qa_notice',linked_qa_id=qa_id,title=common.get('title') or row['title'],
                          completeness='qa_notification_text_observed')
        elif body and not block.get('blocked') and not block.get('upower_common'):
            result.update(kind='text_dynamic',completeness='platform_dynamic_text_observed')
        else:
            result['source_issues'].append('unrecognized_dynamic_type_requires_review');result['completeness']='needs_review'
    put(out/'source.json',result)
    return result
def main():
    os.chdir(ROOT);p=argparse.ArgumentParser();p.add_argument('--refresh',action='store_true');p.add_argument('--snapshot',default=None);a=p.parse_args()
    label=a.snapshot or ('refresh_'+datetime.now(TZ).strftime('%Y%m%d_%H%M%S') if a.refresh else 'initial')
    scan=BASE/'observations'/label
    from .november_qa import collect
    items=[];accounts=[];video_card_count=0
    for uid in ACCOUNTS:
        old_files=sorted((PREVIOUS/uid/'responses').glob('feed_*.json'))
        old,oldlo=load_pages(uid,old_files)
        curfiles=fetch_feed(uid,scan) if a.refresh else old_files
        cur,lo=load_pages(uid,curfiles)
        existing={**old,**cur}
        for cid,(c,f,s) in existing.items():
            row=basic(c,f,s)
            if row['bvid']:
                video_card_count+=1
                desc=c['modules']['module_dynamic'].get('desc') or {}
                if not (desc.get('text') or '').strip():continue
            native=BASE/'items'/cid/'dynamic.json'
            material_dir=native.parent
            if native.exists() and read(native)!=c:
                prior=read(native)
                native=scan/'items'/cid/'dynamic.json'
                # Stat counters on the card change between observations. Fetch a new body only
                # when the original title, text, embedded card or image links may have changed.
                if prior['modules']['module_dynamic']!=c['modules']['module_dynamic'] and not row['bvid']:
                    material_dir=native.parent
                if row['bvid'] and (prior['modules']['module_dynamic'].get('desc') or {}).get('text')!=(c['modules']['module_dynamic'].get('desc') or {}).get('text'):
                    material_dir=native.parent
            if a.refresh and s>=END and row['kind']=='opus':
                # A change beyond the feed preview can only be checked on the article page.
                material_dir=scan/'items'/cid
            row['material_directory']=material_dir.as_posix()
            put(native,c);row['dynamic_file']=native.as_posix();items.append(row)
        accounts.append(dict(uid=uid,feed_pages=[ref(f) for f in curfiles],feed_page1_observed_at=read(curfiles[0])['collected_at'],
            lower_bound=lo,missing_in_current_feed=sorted(set(old)-set(cur)),first_observation_after_month_close=read(curfiles[0])['collected_at']>=END))
    def task(row):
        for i in range(3):
            try:return capture(row)
            except (OSError,ValueError,KeyError) as exc:
                if i==2:raise
                time.sleep(1+i)
    with ThreadPoolExecutor(max_workers=3) as ex:results=list(ex.map(task,items))
    results.sort(key=lambda r:r['published_at'])
    manifest=dict(timezone='Asia/Shanghai',start=START,end_exclusive=END,accounts=accounts,items=results,built_at=now(),
                  snapshot_label=label,video_cards_examined_only_for_written_captions=video_card_count)
    put(BASE/'text_manifest.json',manifest);put(scan/'text_manifest.json',manifest)
    print('text items',len(results),[(r['content_id'],r['source_issues']) for r in results if r['source_issues']],flush=True)
    collect(label)
if __name__=='__main__':main()
