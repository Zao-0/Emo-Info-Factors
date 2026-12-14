"""Follow the website's visible reply cursors with the existing authorized session."""
import argparse,json,time
from pathlib import Path
from datetime import datetime
from . import collect_month_comments as cm
from .collect_month_comments import P,Reader,read,save,now,Pause
from .video_inventory import _assert_public
def main():
    from yt_dlp import YoutubeDL
    from yt_dlp.extractor.bilibili import BilibiliSpaceVideoIE
    ap=argparse.ArgumentParser()
    ap.add_argument('--inventory',type=Path,default=P/'video_inventory_closed.json')
    ap.add_argument('--output',type=Path,default=P/'comments')
    ap.add_argument('--after');ap.add_argument('--bv',action='append');ap.add_argument('--delay',type=float,default=1.5)
    ap.add_argument('--delta',action='store_true',help="Recheck newest roots through an overlap with the original verified timeline")
    ap.add_argument('--roots-only',action='store_true',help="Stop after the initial hot and chronological root pages")
    ap.add_argument('--replies-only',action='store_true',help="Expand saved, fully enumerated main threads for the specified videos")
    ap.add_argument('--confirm-short-pages',action='store_true',help="Check the next page when a final thread count exceeds returned unique IDs")
    ap.add_argument('--yield-before',nargs=2,metavar=('PRECEDING_VIDEO','REMAINING_THREADS'),
                    help='End a helper pass before a primary worker reaches this video')
    ap.add_argument('--refresh-key',default='00001',type=lambda s:s if s.isalnum() and len(s)<=40 else ap.error('invalid refresh key'))
    a=ap.parse_args()
    if a.roots_only and (a.delta or a.replies_only or a.confirm_short_pages):
        ap.error('--roots-only cannot be combined with other phase selectors')
    if a.after:time.sleep(max(0,datetime.fromisoformat(a.after).timestamp()-time.time()))
    qs=[Reader(i,a.output) for i in read(a.inventory)['items'] if not a.bv or i['bvid'] in a.bv]
    qs.sort(key=lambda q:q.view['stat']['reply'])
    for q in qs:q.restore();q.flush()
    cm.DELAY=max(0.65,a.delay-0.6)
    session=qs[0].api._session()
    for q in qs:q.api.session=session
    ie=BilibiliSpaceVideoIE(YoutubeDL({'quiet':True,'proxy':''}))
    def nav(url,vid,**kwargs):
        if url!='https://api.bilibili.com/x/web-interface/nav':raise ValueError('unexpected signing endpoint')
        res=session.get(url,timeout=30)
        if res.status_code in [403,412,429]:raise Pause('web navigation restricted')
        res.raise_for_status();return res.json()
    ie._download_json=nav
    def web(q,mode,offset,label,kind):
        path=q.folder/'responses'/(label+'.json')
        ep='https://api.bilibili.com/x/v2/reply/wbi/main'
        params=dict(oid=q.aid,type=1,mode=mode,pagination_str=json.dumps({'offset':offset},separators=(',',':')),plat=1)
        if not path.exists():
            time.sleep(max(1.5,a.delay));at=now()
            signed=ie._sign_wbi(dict(params),str(q.aid))
            r=session.get(ep,params=signed,timeout=30)
            body=r.json() if 'json' in r.headers.get('content-type','') else {}
            e=dict(endpoint=ep,parameters=params,requested_at=at,collected_at=now(),http_status=r.status_code,response=body)
            if r.status_code!=200 or body.get('code')!=0:
                e['retry_after']=r.headers.get('Retry-After')
                errpath=q.folder/'attempts'/(label+'_'+str(int(time.time()))+'.json')
                save(errpath,e);q.errors.append(dict(source=errpath.as_posix(),status=r.status_code,api_code=body.get('code'),observed_at=e['collected_at']))
                if r.status_code in [403,412,429] or body.get('code') in [-352,-412,-509]:raise Pause(f'web restriction HTTP {r.status_code} / API {body.get("code")}')
                raise RuntimeError(f'web HTTP {r.status_code} / API {body.get("code")}')
            _assert_public(body);save(path,e)
        cached=read(path)
        if cached.get('parameters',{}).get('pagination_str',params['pagination_str'])!=params['pagination_str']:raise ValueError('cached cursor mismatch')
        return q.page(label,ep,params,kind)
    def roots(q):
        off='';n=1;offsets=set()
        while True:
            d=web(q,2,off,f'web_time_{n:05}','web_time');cur=d.get('cursor') or {}
            if cur.get('is_end') is True:q.done=True;return
            off=(cur.get('pagination_reply') or {}).get('next_offset')
            if not off or off in offsets:
                q.errors.append(dict(stage='web_time',reason='missing_or_repeated_cursor',page=n));return
            offsets.add(off);n+=1
            if q.dirty>=8:q.flush()
    def run(q,name,fn):
        for i in range(4):
            try:fn();q.flush();return
            except (Pause,TimeoutError,ConnectionError) as ex:
                q.flush();print(now(),q.i['bvid'],name,'backoff',str(ex),flush=True)
                if i==3:raise
                time.sleep(2**i*120+1)
            except Exception as ex:
                q.errors.append(dict(stage=name,error=type(ex).__name__,message=str(ex)[:100] if isinstance(ex,(ValueError,RuntimeError)) else None,at=now()));q.flush()
                print(now(),q.i['bvid'],name,type(ex).__name__,flush=True);return
    if a.confirm_short_pages:
        def check_short_pages(q):
            for rid,t in q.threads.items():
                if t.get('explicit_empty_page') or t.get('endpoint_count',0)<=len(q.children.get(rid,())):
                    continue
                n=t['pages']
                prefix=t.get('page_prefix','child')
                while True:
                    n+=1
                    page=q.page(f"{prefix}_{rid}_20_{n:05}",'/x/v2/reply/reply',
                                dict(type=1,oid=q.aid,root=int(rid),pn=n,ps=20),'child')
                    t.update(pages=n,endpoint_count=page['page']['count'])
                    if not page.get('replies'):
                        t.update(reason='explicit_empty_next_page',explicit_empty_page=n,exhausted=True)
                        break
                    if n>2+max(1,page['page']['count']//20):
                        t.update(reason='unexpected_repeated_page',exhausted=False)
                        q.errors.append(dict(stage='confirm_short_pages',root_id=rid,page=n))
                        break
        for q in qs:
            run(q,'confirm_short_pages',lambda:check_short_pages(q))
        return
    if a.replies_only:
        if a.delta or not a.bv:
            ap.error('--replies-only requires explicit --bv selectors and cannot be combined with --delta')
        for q in qs:
            if not q.done:
                raise RuntimeError(f"Main comment traversal is incomplete for {q.i['bvid']}")
            def should_yield():
                if not a.yield_before:
                    return False
                preceding,remaining=a.yield_before
                status=read(a.output/preceding/'audit.json')
                return status['roots_exhausted'] and status['remaining_threads']<=int(remaining)
            run(q,'replies',lambda:q.expand(should_yield))
            print(now(),q.i['bvid'],'visible',len(q.rows),flush=True)
        return
    if a.delta:
        def delta(q):
            if not q.done:raise ValueError('Primary timeline must reach its endpoint before incremental check')
            first=read(q.folder/'responses'/'web_time_00001.json')['response']['data']
            anchors={str(r['rpid']) for r in (first.get('replies') or [])[:8]}
            before=len(q.counts);overlap=set();offs=set();off='';n=0;ordered=True;prev=float('inf');reason=''
            while True:
                n+=1
                d=web(q,2,off,f'web_delta_{a.refresh_key}_{n:05}','web_delta')
                for r in d.get('replies') or []:
                    ordered=ordered and r['ctime']<=prev;prev=r['ctime']
                    if str(r['rpid']) in anchors:overlap.add(str(r['rpid']))
                cur=d.get('cursor') or {}
                if cur.get('is_end') is True:reason='cursor_end';break
                if ordered and len(overlap)>=min(3,max(1,len(anchors))):reason='chronological_overlap_with_original_first_page';break
                off=(cur.get('pagination_reply') or {}).get('next_offset')
                if not off or off in offs:reason='missing_or_repeated_cursor';break
                offs.add(off)
            q.delta_check=dict(observation_key=a.refresh_key,pages=n,endpoint_or_overlap=reason,chronological=ordered,
                               first_page_anchor_matches=sorted(overlap),new_roots_ingested=len(q.counts)-before,
                               checked_at=q.pages[-1]['observed_at'] if q.pages else None)
            q.child_prefix='delta_child_'+a.refresh_key;q.expand()
        for q in reversed(qs):
            run(q,'delta',lambda:delta(q))
            print(now(),q.i['bvid'],'delta',q.delta_check,flush=True)
        return
    for q in reversed(qs):run(q,'hot',lambda:web(q,3,'','web_hot_00001','web_hot'))
    for q in qs:
        run(q,'roots',lambda:roots(q));print(now(),q.i['bvid'],'roots',q.done,len(q.counts),flush=True)
    if a.roots_only:return
    for q in qs:
        run(q,'replies',q.expand);print(now(),q.i['bvid'],'visible',len(q.rows),flush=True)
    for q in qs:
        run(q,'refresh',lambda:web(q,3,'','web_refresh_'+a.refresh_key,'refresh'))
        q.child_prefix='delta_child_hot'+a.refresh_key
        if any(max(v[1:])>len(q.children.get(k,())) and not q.threads.get(k,{}).get('exhausted') for k,v in q.counts.items()):run(q,'additional_replies',q.expand)
if __name__=='__main__':main()
