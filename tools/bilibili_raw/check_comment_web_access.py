"""Check ordinary video-page and web comment availability from the same account and network."""
from datetime import datetime
from pathlib import Path
import argparse,json,time
from .collect_month_comments import P,read,save,now,vid,api_for
def probe(bv,after,output=P/'comments',inventory=P/'video_inventory_closed.json'):
    from yt_dlp import YoutubeDL
    from yt_dlp.extractor.bilibili import BilibiliSpaceVideoIE
    if after:time.sleep(max(0,datetime.fromisoformat(after).timestamp()-time.time()))
    i=next(i for i in read(inventory)['items'] if i['bvid']==bv)
    folder=output/bv; api=api_for(i,folder);session=api._session()
    url=f'https://www.bilibili.com/video/{bv}/';aid=vid(i)['aid']
    out={'bvid':bv,'aid':aid,'at':now(),'checks':[]};path=output/('web_access_'+str(int(time.time()))+'.json')
    def rec(name,r,**extra):
        out['checks'].append(dict(name=name,at=now(),http=r.status_code,retry_after=r.headers.get('Retry-After'),**extra));save(path,out)
    page=session.get(url,allow_redirects=False,timeout=25)
    rec('canonical_video_page',page,video_shell='__INITIAL_STATE__' in page.text)
    if page.status_code!=200:return out
    time.sleep(2)
    nav=session.get('https://api.bilibili.com/x/web-interface/nav',timeout=25)
    if nav.status_code!=200:
        rec('web_session_nav',nav)
        return out
    navdata=nav.json()
    logged_in=(navdata.get('data') or {}).get('isLogin')
    rec('web_session_nav',nav,api_code=navdata.get('code'),logged_in=logged_in)
    if navdata.get('code')!=0 or not logged_in:return out
    from .video_inventory import _assert_public
    ep="https://api.bilibili.com/x/v2/reply/wbi/main"
    q=dict(oid=aid,type=1,mode=2,pagination_str=json.dumps({'offset':''},separators=(',',':')),plat=1)
    with YoutubeDL({'quiet':True,'proxy':''}) as ydl:
        ie=BilibiliSpaceVideoIE(ydl)
        def supply_nav(url,video_id,**kwargs):
            if url!="https://api.bilibili.com/x/web-interface/nav":raise ValueError("Unexpected endpoint requested")
            return navdata
        ie._download_json=supply_nav
        signed=ie._sign_wbi(dict(q),str(aid))
    time.sleep(2)
    at=now();r=session.get(ep,params=signed,timeout=25);js=r.json() if 'json' in r.headers.get('content-type','') else {}
    rec('web_comments_time',r,api_code=js.get('code'))
    if r.status_code==200 and js.get('code')==0:
        data=js['data']
        _assert_public(js)
        first=folder/'responses'/'web_time_00001.json'
        if not first.exists():
            save(first,dict(requested_at=at,collected_at=now(),endpoint=ep,parameters=q,http_status=r.status_code,response=js))
        out['visible_rows']=len(data.get('replies') or []);out['cursor_end']=(data.get('cursor') or {}).get('is_end');save(path,out)
    return out
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('bvid');p.add_argument('--after')
    p.add_argument('--output',type=Path,default=P/'comments')
    p.add_argument('--inventory',type=Path,default=P/'video_inventory_closed.json')
    a=p.parse_args();print(probe(a.bvid,a.after,a.output,a.inventory))
