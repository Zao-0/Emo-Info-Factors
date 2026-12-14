"""Collect publicly returned comments with disk checkpoints. Run with -m from repo root."""
from pathlib import Path
import re
import argparse, json, time, os
from .collector import ApiClient, now, timestamp, SourceError
P=Path("data/info_scope_audit/bilibili_202612")
COOKIE=r"C:\works\BiliNote\backend\config\downloader.json"
def read(path):
    return json.loads(path.read_text(encoding="utf-8"))
def save(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    t=path.with_suffix(path.suffix+f".{os.getpid()}.tmp")
    t.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8");t.replace(path)
def api_for(i,folder):
    return ApiClient(COOKIE,folder,i['uid'],max_requests=20000)
def vid(i):
    return read(Path(i['source_refs']['video_detail']['path']))['response']['data']
def get_root(api,aid,sort,pn,ps):
    label=f"root_{sort}_{pn:05}" if ps==20 else f"root_{sort}_{ps}_{pn:05}"
    return label, api.get(label,"/x/v2/reply",{"type":1,"oid":aid,"sort":sort,"pn":pn,"ps":ps})
def seed():
    for i in read(P/"video_inventory_closed.json")["items"]:
        folder=P/"comments"/i["bvid"];view=vid(i);api=api_for(i,folder)
        try:
            get_root(api,view["aid"],2,1,20)
            print(now(),i['bvid'],"hot",flush=True)
        except Exception as e:
            print(now(),i["bvid"],type(e).__name__,str(e)[:120],flush=True)
            if any(c in str(e) for c in ("-412","-352","429","http=412")):break
from collections import defaultdict
from datetime import datetime
class Pause(Exception):
    pass
class Reader:
    def __init__(self,i,output=None):
        self.i=i;self.view=vid(i);self.aid=self.view["aid"];self.folder=(output or P/"comments")/i["bvid"]
        self.api=api_for(i,self.folder);self.rows={};self.pages=[];self.threads={};self.errors=[];self.done=False
        self.dedup=0;self.children=defaultdict(set);self.hidden=set();self.counts={};self.seen=set();self.dirty=0
        self.pinned=set()
        self.child_prefix='child';self.delta_check=None
    def fetch(self,label,end,params):
        path=self.folder/"responses"/(label+".json")
        if path.exists():
            e=read(path)
            if e.get('http_status')==200 and e['response'].get('code')==0:return e
            if e.get('http_status') in [412,429,403,502,503,504] or e['response'].get('code') in [-352,-412,-509]:
                age=time.time()-datetime.fromisoformat(e['collected_at']).timestamp()
                if age<COOLDOWN:raise Pause("previous request cooldown")
                errs=self.folder/'attempts';errs.mkdir(exist_ok=True)
                path.replace(errs/(label+"_"+str(int(time.time()))+".json"))
        if not path.exists():time.sleep(DELAY)
        try:return self.api.get(label,end,params)
        except Exception as exc:
            if path.exists():
                raw=read(path)
                self.errors.append(dict(source=path.as_posix(),status=raw["http_status"],api_code=raw["response"].get("code"),observed_at=raw["collected_at"]))
                if raw['http_status'] in [412,429,403] or raw['response'].get('code') in [-352,-412,-509]:
                    raise Pause("rate_or_access_restriction") from exc
            else:self.errors.append(dict(source=label,error=type(exc).__name__,observed_at=now()))
            raise
    def row(self,r,kind,label,at,where):
        if not isinstance(r,dict) or not r.get('rpid'):return
        rid=str(r['rpid']); root=str(r.get('root') or 0);par=str(r.get('parent') or 0)
        c=r.get('content') or {};m=r.get('member') or {};aid=str(r.get('mid') or m.get('mid') or '')
        row=dict(bvid=self.i['bvid'],rpid=rid,root_id=root,parent_id=par,likes=r.get('like'),observed_at=at,
                 published_at=timestamp(r['ctime']),published_at_raw=r['ctime'],text=c.get('message',''),
                 author_id=aid,nickname=m.get('uname'),is_uploader=aid==self.i['uid'],pictures=c.get('pictures') or [],
                 emotes={k:v.get('url') for k,v in (c.get('emote') or {}).items() if isinstance(v,dict)},
                 url=f"https://www.bilibili.com/video/{self.i['bvid']}/#reply{rid}",source=(self.folder/"responses"/(label+".json")).as_posix(),
                 source_pointer=where,source_kind=kind,invisible=r.get('invisible'),platform_state=r.get("state"))
        if kind=='pinned':self.pinned.add(rid)
        if r.get("invisible"):self.hidden.add(rid)
        if root!="0":self.children[root].add(rid)
        else:
            val=(at,int(r.get('rcount') or 0),int(r.get('count') or 0))
            if rid not in self.counts or self.counts[rid][0]<=at:
                self.counts[rid]=val
                t=self.threads.get(rid)
                if t and t.get('exhausted') and max(val[1:])>max(t.get('reported_visible',0),t.get('reported_total',0),len(self.children.get(rid,()))):
                    t.update(exhausted=False,reason='increased_thread_count_after_traversal')
        if rid in self.rows:self.dedup+=1
        if rid not in self.rows or self.rows[rid]['observed_at']<=at:self.rows[rid]=row
        for j,ch in enumerate(r.get('replies') or []):self.row(ch,"preview",label,at,f"{where}/replies/{j}")
    def page(self,label,end,params,kind):
        e=self.fetch(label,end,params);d=e['response']['data'];at=e['collected_at']
        if label in self.seen:return d
        self.seen.add(label)
        def parsepart(part,where,how):
            if isinstance(part,list):
                for j,x in enumerate(part):parsepart(x,where+f"/{j}",how)
            elif isinstance(part,dict):
                if 'rpid' in part:self.row(part,how,label,at,where)
                else:
                    for k,v in part.items():parsepart(v,where+'/'+k,how)
        for k in ['top_replies','top']:parsepart(d.get(k),'/response/data/'+k,'pinned')
        parsepart(d.get('hots'),'/response/data/hots','supplemental_hot')
        parsepart((d.get('upper') or {}).get('top'),'/response/data/upper/top','pinned')
        parsepart(d.get('root'),'/response/data/root','thread_root')
        parsepart(d.get('replies'),'/response/data/replies',kind)
        likes=[r.get('like') for r in d.get('replies') or []]
        self.pages.append(dict(label=label,kind=kind,page=d.get('page') or {},cursor=d.get('cursor') and {k:d['cursor'].get(k) for k in ('is_begin','is_end','all_count','mode')},count_rows=len(likes),observed_at=at,
                               reply_likes_desc=all(type(v) is int for v in likes) and all(a>=b for a,b in zip(likes,likes[1:])),
                               thread=str(params['root']) if 'root' in params else None,
                               folder=d.get('folder'),input_disable=(d.get('control') or {}).get('input_disable'),
                               web_selection=(d.get('control') or {}).get('web_selection'),
                               read_only=(d.get('config') or {}).get('read_only')))
        self.dirty+=1
        return d
    def root_page(self,pn,sort=0,refresh=None):
        label=refresh or f"root_{sort}_{pn:05}"
        return self.page(label,"/x/v2/reply",dict(type=1,oid=self.aid,sort=sort,pn=pn,ps=20),
                         'refresh' if refresh else ('root_time' if sort==0 else 'root_hot'))
    def like_page(self):
        return self.page("root_like_00001","/x/v2/reply",dict(type=1,oid=self.aid,sort=1,pn=1,ps=20,nohot=1),"root_like_request")
    def restore(self):
        """Rebuild current observations from all successful saved pages, without network."""
        for path in sorted([*(self.folder/'attempts').glob('*.json'),*(self.folder/'responses').glob('*.json')]):
            e=read(path)
            if e.get('http_status')!=200 or e.get('response',{}).get('code')!=0:
                self.errors.append(dict(source=path.as_posix(),status=e.get('http_status'),api_code=e.get('response',{}).get('code'),observed_at=e.get('collected_at')))
                continue
            label=path.stem
            child=re.fullmatch(r'(?:child|delta_child_[A-Za-z0-9]+)_(\d+)_20_(\d+)',label)
            if child:params={'root':int(child[1])};kind='child'
            elif label.startswith('refresh_hot_'):params={};kind='refresh'
            elif label.startswith('root_like_'):params={};kind='root_like_request'
            elif label.startswith('web_time_'):params={};kind='web_time'
            elif label.startswith('web_delta_'):params={};kind='web_delta'
            elif label.startswith('web_hot_'):params={};kind='web_hot'
            elif label.startswith('web_refresh_'):params={};kind='refresh'
            elif re.fullmatch(r'root_[02]_\d{5}',label):
                params={};kind='root_time' if label.startswith('root_0_') else 'root_hot'
            else:continue
            self.page(label,"/x/v2/reply",params,kind)
        pn=1
        pages={p['page']['num']:p for p in self.pages if p['kind']=='root_time'}
        while pn in pages:
            if not pages[pn]['count_rows']:self.done=True;break
            pn+=1
        pn=1
        web={p['label']:p for p in self.pages if p['kind']=='web_time'}
        while (label:=f'web_time_{pn:05}') in web:
            if (web[label].get('cursor') or {}).get('is_end'):self.done=True;break
            pn+=1
        old=self.folder/'audit.json'
        if old.exists():
            prev=read(old)
            self.delta_check=prev.get('delta_check')
            for rid,t in prev.get('threads',{}).items():
                if t.get('exhausted') and rid in self.counts and t.get('reported_total',0)>=self.counts[rid][2]:
                    self.threads[rid]=t
    def roots(self):
        pn=1;active=set()
        while True:
            d=self.root_page(pn);rs=d.get('replies') or []
            if not rs:self.done=True;break
            ids={str(r['rpid']) for r in rs}
            if ids<=active:
                self.errors.append(dict(stage="root_time",pn=pn,reason="page_contained_only_repeated_ids"));break
            active.update(ids);pn+=1
            if self.dirty>=12:self.flush()
    def expand(self,should_yield=None):
        for rid in sorted(list(self.counts),key=lambda k:(-(self.rows[k]['likes'] or 0),int(k))):
            _,visible,total=self.counts[rid];pre=len(self.children.get(rid,()))
            if self.threads.get(rid,{}).get('exhausted'):continue
            t=dict(reported_visible=visible,reported_total=total,preview_unique=pre,exhausted=False,reason='pending')
            self.threads[rid]=t
            if pre>=max(visible,total):
                t.update(exhausted=True,reason='preview_accounts_for_count');continue
            pn=1;active=set()
            try:
                while True:
                    if should_yield and should_yield():
                        t.update(reason='pending_resume')
                        return
                    d=self.page(f"{self.child_prefix}_{rid}_20_{pn:05}","/x/v2/reply/reply",dict(type=1,oid=self.aid,root=int(rid),pn=pn,ps=20),'child')
                    rs=d.get('replies') or [];page=d.get('page') or {};size=page.get('size',20)
                    ids={str(r['rpid']) for r in rs}
                    t.update(endpoint_count=page.get('count'),pages=pn,page_prefix=self.child_prefix)
                    if not rs or (isinstance(page.get('count'),int) and len(active|ids)>=page['count']) or (len(rs)<size and page.get('count',0)<=pn*size):
                        t.update(exhausted=True,reason='end_of_reply_page');break
                    if ids<=active:
                        t.update(reason="page_contained_only_repeated_ids");break
                    active.update(ids);pn+=1
            except Pause:raise
            except Exception as exc:t.update(reason=type(exc).__name__)
            if self.dirty>=12:self.flush()
    def flush(self):
        self.folder.mkdir(parents=True,exist_ok=True)
        # Replaying immutable evidence must not temporarily replace a richer release.
        previous=self.folder/'audit.json'
        if previous.exists():
            old=read(previous)
            if len(old.get('pages',[]))>len(self.pages):return
        outfile=self.folder/'observations.jsonl';tmp=outfile.with_suffix(f'.{os.getpid()}.tmp')
        with tmp.open('w',encoding='utf-8',newline='\n') as out:
            for r in self.rows.values():
                r['is_pinned']=r['rpid'] in self.pinned
                out.write(json.dumps(r,ensure_ascii=False,separators=(',',':'))+'\n')
        tmp.replace(outfile)
        known={k for k in self.counts if max(self.counts[k][1:])>len(self.children.get(k,())) and not self.threads.get(k,{}).get('exhausted')}
        dates=[p['observed_at'] for p in self.pages];ps=[p for p in self.pages if p['kind']!='child']
        latest=max(ps,key=lambda p:p['observed_at']) if ps else None
        reported=(latest['page'].get('acount',latest['page'].get('count')) if latest['page'] else (latest.get('cursor') or {}).get('all_count')) if latest else None
        for k,t in self.threads.items():t['observed_unique']=len(self.children.get(k,()))
        gaps={k:max(v[1:])-len(self.children.get(k,())) for k,v in self.counts.items() if max(v[1:])>len(self.children.get(k,()))}
        endpoint_gaps={k:t['endpoint_count']-t['observed_unique'] for k,t in self.threads.items() if (t.get('endpoint_count') or 0)>t['observed_unique']}
        audit=dict(bvid=self.i['bvid'],aid=str(self.aid),updated_at=now(),first_observed_at=min(dates,default=None),last_observed_at=max(dates,default=None),
                   roots_exhausted=self.done,replies_exhausted=bool(self.done and not known),video_reported_total=self.view['stat']['reply'],
                   video_stat_source=self.i['source_refs']['video_detail']['path'],
                   observed_api_total=reported,unique_roots=len(self.counts),unique_replies=len(self.rows)-len(self.counts),
                   remaining_threads=len(known),reported_minus_observed=None if reported is None else reported-len(self.rows),
                   count_reconciled=bool(reported is not None and reported==len(self.rows)),
                   thread_advertised_excess=gaps,thread_page_count_excess=endpoint_gaps,thread_nonterminal_ids=sorted(known),
                   folded_pages=[p['label'] for p in ps if (p.get('folder') or {}).get('has_folded')],selection_pages=[p['label'] for p in ps if p.get('web_selection')],
                   source_duplicates=self.dedup,returned_invisible_ids=sorted(self.hidden),pinned_ids=sorted(self.pinned),
                   root_pages=ps,pages=self.pages,threads=self.threads,errors=self.errors,hot_rechecks=[p['label'] for p in ps if p['kind']=='refresh'],delta_check=self.delta_check,
                   limits="Visible responses from one authorized session across an interval. Removed, filtered and unreturned replies cannot be identified individually.")
        save(self.folder/'audit.json',audit);self.dirty=0
DELAY=0.65
COOLDOWN=120
def main():
    global DELAY
    ap=argparse.ArgumentParser()
    ap.add_argument('--phase',choices=['all','reindex','hot','likes','root','child','refresh'],default='all')
    ap.add_argument('--bv',action='append');ap.add_argument('--delay',type=float,default=DELAY)
    ap.add_argument('--refresh-key',default='00001',type=lambda s: s if s.isalnum() and len(s)<=40 else ap.error('invalid refresh key'))
    a=ap.parse_args();DELAY=max(DELAY,a.delay)
    items=read(P/"video_inventory_closed.json")["items"]
    readers=[Reader(i) for i in items if not a.bv or i['bvid'] in a.bv]
    readers.sort(key=lambda q:q.view['stat']['reply'])
    def run(q,method):
        attempt=0
        while True:
            try:method();q.flush();return True
            except Pause as ex:
                q.flush();attempt+=1
                dur=COOLDOWN*2**(attempt-1)
                print(now(),q.i['bvid'],'backoff',dur,str(ex),flush=True)
                if attempt>=4:raise
                time.sleep(dur+1)
            except Exception as ex:
                print(now(),q.i['bvid'],type(ex).__name__,str(ex)[:110],flush=True)
                q.flush();return False
    for q in readers:q.restore();q.flush()
    if a.phase=='reindex':return
    for q in readers:run(q,lambda:q.root_page(1,2))
    if a.phase=="hot":return
    for q in reversed(readers):
        if q.view['stat']['reply']>=10:run(q,q.like_page)
    if a.phase=='likes':return
    for q in readers:
        run(q,q.roots); print(now(),q.i['bvid'],"roots",len(q.counts),flush=True)
    if a.phase=="root":return
    for q in readers:
        run(q,q.expand);print(now(),q.i['bvid'],"visible",len(q.rows),flush=True)
    if a.phase=="child":return
    for q in readers:
        run(q,lambda:q.root_page(1,2,refresh="refresh_hot_"+a.refresh_key))
        if any(max(v[1:])>len(q.children.get(k,())) and not q.threads.get(k,{}).get('exhausted') for k,v in q.counts.items()):run(q,q.expand)
if __name__=="__main__":main()
