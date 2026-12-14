"""Archive public images attached to ranked Bilibili comments and their quoted thread context."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import time
from urllib.parse import urlsplit, urlunsplit

from PIL import Image, ImageDraw, ImageOps
import requests

ROOT=Path(__file__).resolve().parents[2]
RANKS=('top10.jsonl','root_top10.jsonl','global_top10.jsonl')
NOTE='配图及 OCR 引文取自评论附件。截图可能转述第三方发言，不能直接归为评论者或 UP 主的自述。'
TZ=timezone(timedelta(hours=8))

def stamp():return datetime.now(TZ).isoformat(timespec='seconds')
def digest(data):return sha256(data).hexdigest()
def put(path,data):
    path.parent.mkdir(exist_ok=True,parents=True)
    if not isinstance(data,bytes):data=(json.dumps(data,ensure_ascii=False,indent=2)+'\n').encode()
    if path.exists() and path.read_bytes()==data:return
    tmp=path.with_suffix(path.suffix+f'.{os.getpid()}.part')
    tmp.write_bytes(data);os.replace(tmp,path)
def read(path):return json.loads(path.read_bytes())
def ref(path):return dict(path=path.as_posix(),sha256=digest(path.read_bytes()))

def ranks(batch,dest):
    # The comment publisher may still be running. Accept only one complete, checksummed release.
    for i in range(6):
        m=read(batch/'manifest.json')
        sums={Path(f['path']).name:f['sha256'] for f in m['files']}
        files={k:(batch/k).read_bytes() for k in RANKS}
        if all(digest(v)==sums.get(k) for k,v in files.items()):break
        time.sleep(1)
    else:raise RuntimeError('Ranking files changed during read. Retry once their manifest is published.')
    refs={};snap={}
    for name,data in files.items():
        rows=[json.loads(line) for line in data.splitlines()]
        origin=dest/'ranking_inputs'/digest(data)/name
        put(origin,data);snap[name]=dict(**ref(origin),rows=len(rows))
        for row in rows:
            for role,node in [('ranked',row),('root',row.get('root')),('parent',row.get('parent'))]:
                if not node:continue
                for i,pic in enumerate(node.get('pictures') or [],1):
                    url=pic['img_src']
                    refs.setdefault(url,[]).append(dict(ranking=name,bvid=row['bvid'],rank_position=row['position'],
                        ranked_rpid=str(row['rpid']),role=role,rpid=str(node['rpid']),nickname=node['nickname'],
                        comment_url=node['url'],comment_text=node['text'],image_number=i,source_image=pic,
                        ranked_observed_at=row['observed_at'],ranked_source=row['source'],ranked_source_pointer=row['source_pointer']))
    return refs,snap

def fetch(url,dest):
    record=dest/'downloads'/(digest(url.encode())+'.json')
    if record.exists():
        prev=read(record)
        if prev['status']=='ok' and Path(prev['path']).is_file() and ref(Path(prev['path']))['sha256']==prev['sha256']:return prev
    parts=urlsplit('https:'+url if url.startswith('//') else url)
    try:
        if (parts.scheme not in ('http','https') or not (parts.hostname or '').endswith('.hdslb.com') or
                parts.username or parts.password or parts.port not in (None,443,80)):
            raise ValueError('unexpected public image URL')
        fetch_url=urlunsplit(('https',parts.netloc,parts.path,parts.query,''))
        with requests.Session() as client:
            client.trust_env=False
            for attempt in range(3):
                try:
                    response=client.get(fetch_url,headers={'Referer':'https://www.bilibili.com/','User-Agent':'Mozilla/5.0'},
                                        timeout=(8,30),allow_redirects=False)
                    if response.status_code!=200:raise ValueError('HTTP '+str(response.status_code))
                    data=response.content
                    with Image.open(BytesIO(data)) as im:
                        fmt=im.format.lower();w,h=im.size;frames=getattr(im,'n_frames',1)
                        im.verify()
                    break
                except (requests.RequestException,OSError,ValueError):
                    if attempt==2:raise
                    time.sleep(attempt+1)
        ext={'jpeg':'jpg','png':'png','webp':'webp','gif':'gif','avif':'avif'}.get(fmt)
        if not ext:raise ValueError('unsupported image format '+fmt)
        path=dest/'originals'/(digest(data)+'.'+ext)
        # Duplicate images may be returned for different CDN URLs.
        if not path.exists():
            import threading
            path.parent.mkdir(parents=True,exist_ok=True)
            tmp=path.with_name(path.name+f'.{os.getpid()}.{threading.get_ident()}.part')
            tmp.write_bytes(data);os.replace(tmp,path)
        obj=dict(source_url=url,fetch_url=fetch_url,status='ok',error=None,checked_at=stamp(),**ref(path),
                 width=w,height=h,bytes=len(data),format=fmt,frames=frames)
    except (OSError,ValueError,requests.RequestException) as e:
        obj=dict(source_url=url,status='failed',error=str(e)[:250],checked_at=stamp(),path=None,sha256=None)
    put(record,obj);return obj

def contact(records,dest):
    folder=dest/'contact';seen=read(folder/'contact.json') if (folder/'contact.json').is_file() else []
    ids={v['sha256'] for v in seen}
    for v in records:
        if v['status']!='ok' or v['sha256'] in ids:continue
        ids.add(v['sha256']);seen.append(dict(number=len(seen)+1,**{k:v[k] for k in ('sha256','path','width','height')}))
    put(folder/'contact.json',seen)
    for start in range(0,len(seen),12):
        part=seen[start:start+12]
        path=folder/('sheet_%03d.jpg'%(1+start//12))
        bounds=folder/(path.stem+'.json')
        if path.exists() and bounds.exists() and read(bounds)==part:continue
        canvas=Image.new('RGB',(3*365,4*274),'#dddddd');draw=ImageDraw.Draw(canvas)
        for j,item in enumerate(part):
            with Image.open(item['path']) as image:
                thumb=ImageOps.exif_transpose(image).convert('RGB')
                thumb.thumbnail((355,244))
            x=(j%3)*365;y=(j//3)*274
            canvas.paste(thumb,(x+(365-thumb.width)//2,y+20));draw.text((x+5,y+2),f"#{item['number']:03d}  {item['width']} x {item['height']}",fill='black')
        b=BytesIO();canvas.save(b,format='JPEG',quality=90);put(path,b.getvalue())
        put(bounds,part)
    return seen

def ocr(records,dest):
    jobs=[];folder=dest/'ocr';longs=[]
    for item in {v['sha256']:v for v in records if v['status']=='ok'}.values():
        o=folder/(item['sha256']+'.json')
        original=Path(item['path']);source=original
        w,h=item['width'],item['height']
        if h>4000 and w<=4000 and h>4*w:
            if o.is_file() and read(o).get('method')=='vertical_tiles':continue
            # A long screenshot may contain dozens of lines that disappear if
            # squeezed into one 4000-pixel bitmap. OCR at native resolution.
            tiles=[]
            with Image.open(original) as im:
                for y in range(0,h,1800):
                    y0=max(0,y-80);y1=min(h,y+1880)
                    prefix=dest/'ocr_tiles'/item['sha256']/f'{y:06}'
                    tile=prefix.with_suffix('.png');result=prefix.with_suffix('.json')
                    if not tile.exists():
                        b=BytesIO();im.crop((0,y0,w,y1)).convert('RGB').save(b,'PNG');put(tile,b.getvalue())
                    t=ref(tile);tiles.append(dict(y=y,y0=y0,y1=y1,tile=t,result=result.as_posix()))
                    if not result.exists():
                        jobs.append(dict(input=str(tile.resolve()),source_path=tile.as_posix(),sha256=t['sha256'],
                                         output=str(result.resolve())))
            longs.append((item,o,tiles));continue
        if o.is_file():continue
        # Windows OCR has a dimension limit. OCR the preview only when necessary;
        # retain the original and the scaling factors for the coordinates.
        if max(item['width'],item['height'])>4000 or item['format'] not in ('png','jpeg'):
            source=dest/'ocr_inputs'/(item['sha256']+'.png')
            if not source.exists():
                with Image.open(original) as im:
                    px=im.convert('RGB');px.thumbnail((4000,4000))
                    stream=BytesIO();px.save(stream,format='PNG');put(source,stream.getvalue())
        jobs.append(dict(input=str(source.resolve()),source_path=original.as_posix(),sha256=item['sha256'],output=str(o.resolve())))
    if jobs:
        q=folder/'queue.json';put(q,jobs)
        res=subprocess.run(['powershell.exe','-NoProfile','-File',str(Path(__file__).with_name('opus_text_ocr.ps1')),
                            '-QueuePath',str(q)],capture_output=True)
        put(folder/'last_run.json',dict(finished_at=stamp(),returncode=res.returncode,diagnostics=(res.stdout+res.stderr).decode('utf8','replace')[-10000:]))
    for item,path,tiles in longs:
        if not all(Path(t['result']).is_file() for t in tiles):continue
        lines=[]
        for t in tiles:
            result=read(Path(t['result']))
            assert result['image_sha256']==t['tile']['sha256']
            for line in result['lines']:
                words=line['words']
                if not words:continue
                center=t['y0']+sum(word['y']+word['height']/2 for word in words)/len(words)
                if not t['y']<=center<t['y']+1800:continue
                lines.append(dict(text=line['text'],words=[dict(w,y=w['y']+t['y0']) for w in words]))
        put(path,dict(image_sha256=item['sha256'],source_path=item['path'],engine='Windows.Media.Ocr.OcrEngine',
                      language='zh-Hans-CN',width=item['width'],height=item['height'],method='vertical_tiles',
                      tiles=tiles,lines=lines))

def publish(records, refs, snap, dest):
    captions={}
    for f in sorted(dest.glob('visual_part_*.json')):captions.update(read(f))
    # Retain the URL lookup for comments that leave a ranking and later return.
    # The monthly album itself should describe only the currently selected set.
    cache={v['source_url']:v for v in (read(f) for f in (dest/'downloads').glob('*.json'))}
    cache.update({v['source_url']:v for v in records})
    archived={}
    for v in cache.values():
        item=dict(v);h=v['sha256'];item.update(summary=None,summary_method=None,ocr_preview='',ocr_path=None,ocr_status=None)
        if h:
            f=dest/'ocr'/(h+'.json')
            if f.is_file():
                obj=read(f);assert obj['image_sha256']==h
                lines=[s['text'] for s in obj['lines']]
                import re
                lines=[re.sub(r'(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])','',s) for s in lines]
                item.update(ocr_preview='\n'.join(lines)[:800],ocr_path=f.as_posix(),ocr_status='read' if lines else 'no_text_detected',
                            ocr_lines=len(lines),ocr_width=obj['width'],ocr_height=obj['height'])
            else:
                item['ocr_status']='no_ocr_output'
                item['ocr_error']='未生成 OCR 输出，诊断见 ocr/last_run.json'
            if h in captions:
                item.update(summary=captions[h],summary_method='visual_review')
            else:
                item.update(summary='图片文字节选（机器识别）　'+item['ocr_preview'].replace('\n',' ')[:160] if item['ocr_preview'] else None,
                            summary_method='ocr_excerpt' if item['ocr_preview'] else None)
        archived[v['source_url']]=item
    put(dest/'archive_index.json',dict(note=NOTE,images_by_url=archived))
    images={url:archived[url] for url in refs}
    counts=Counter(i['status'] for i in images.values())
    current=dict(built_at=stamp(),note=NOTE,input_rankings=snap,counts=dict(counts),
                 image_references=sum(map(len,refs.values())),unique_originals=len({v['sha256'] for v in records if v['sha256']}),
                 visually_reviewed=len({v['sha256'] for v in images.values() if v['summary_method']=='visual_review'}),
                 references_path=(dest/'references.jsonl').as_posix(),images_by_url=images)
    lines=[json.dumps(dict(source_url=url,**r),ensure_ascii=False,separators=(',',':')) for url,rr in refs.items() for r in rr]
    rfile=dest/'references.jsonl'
    put(rfile,('\n'.join(lines)+'\n').encode());current['references_sha256']=ref(rfile)['sha256']
    current['ocr_counts']=dict(Counter(i['ocr_status'] for i in {v['sha256']:v for v in images.values() if v['sha256']}.values()))
    target=dest/'index.json'
    if target.exists():
        old=read(target)
        if dict(old,built_at=current['built_at'])==current:current['built_at']=old['built_at']
    put(target,current)
    snapshot=dest/'ranking_references'/digest(json.dumps(snap,sort_keys=True).encode())
    put(snapshot/'rankings.json',snap)
    put(snapshot/'references.jsonl',rfile.read_bytes())
    print({k:v for k,v in current.items() if k in ('built_at','counts','image_references','unique_originals','visually_reviewed')},flush=True)

def render(dest):
    index=read(dest/'index.json')
    images=index['images_by_url']
    links=[json.loads(l) for l in (dest/'references.jsonl').read_bytes().splitlines()]
    rows={}
    for link in links:
        v=images[link['source_url']]
        key=v['sha256'] or digest(link['source_url'].encode())
        row=rows.setdefault(key,dict(image=v,contexts={},uses=Counter()))
        row['uses'][link['role']]+=1
        row['contexts'][(link['bvid'],link['rpid'])]=link
    local=lambda path:Path(os.path.relpath(path,dest)).as_posix()
    lines=['# 高赞评论配图','','收录榜单中的评论，以及它们引用的根评论和父评论。'+NOTE,'',
           f"本次榜单有 {index['image_references']} 次图片引用，保存了 {index['unique_originals']} 张不同的原图。"
           f"其中 {index['visually_reviewed']} 张有逐图校读说明。原图保留下载时的字节及文件格式。",'',
           '[按原始图片网址查询](index.json) · [逐次引用与评论关系](references.jsonl) · [历次入选图片](archive_index.json)','']
    for seq,(key,row) in enumerate(rows.items(),1):
        v=row['image']
        lines+=[f'<a id="img-{key}"></a>','',f'## 图 {seq}','']
        if v['status']=='ok':
            lines+=[f"[打开原图 · {v['width']} × {v['height']}](<{local(v['path'])}>)",'']
        else:lines+=[f"下载未成功。{v['error']}",'']
        if v.get('summary'):
            lines+=['画面说明　'+v['summary'],'']
        if v.get('ocr_path'):
            if v['ocr_status']=='read':
                lines+=[f"[完整 OCR（含逐词坐标）](<{local(v['ocr_path'])}>)",'']
            else:lines+=['本地 OCR 未检测出文字。','']
        for c in row['contexts'].values():
            excerpt=' '.join((c['comment_text'] or '').split()).replace('|','｜')
            lines+=[f"- [评论 {c['rpid']}]({c['comment_url']}) · {c['nickname']} · {excerpt or '仅配图'}"]
        lines+=['']
    put(dest/'README.md',('\n'.join(lines)+'\n').encode())

def verify(dest):
    from collections import Counter
    index=read(dest/'index.json')
    images=index['images_by_url']
    assert digest((dest/'references.jsonl').read_bytes())==index['references_sha256']
    refs=[json.loads(l) for l in (dest/'references.jsonl').read_bytes().splitlines()]
    def key(name,bv,rpid,role,owner,num,url):return (name,bv,str(rpid),role,str(owner),num,url)
    expected=Counter()
    for name,record in index['input_rankings'].items():
        p=Path(record['path'])
        assert ref(p)['sha256']==record['sha256']
        rows=[json.loads(l) for l in p.read_bytes().splitlines()]
        assert len(rows)==record['rows']
        for row in rows:
            for role,node in [('ranked',row),('root',row.get('root')),('parent',row.get('parent'))]:
                if not node:continue
                for number,im in enumerate(node.get('pictures',[]),1):
                    expected[key(name,row['bvid'],row['rpid'],role,node['rpid'],number,im['img_src'])]+=1
    actual=Counter(key(x['ranking'],x['bvid'],x['ranked_rpid'],x['role'],x['rpid'],x['image_number'],x['source_url']) for x in refs)
    assert expected==actual and len(refs)==index['image_references'] and set(images)=={x['source_url'] for x in refs}
    hashes=set();no_text=0;no_ocr=0;failures={};reviewed=0
    for url,item in images.items():
        if item['status']!='ok':
            assert item['error'];failures[url]=item['error'];continue
        assert item['source_url']==url
        h=item['sha256']
        if h in hashes:continue
        hashes.add(h); assert ref(Path(item['path']))['sha256']==h
        with Image.open(item['path']) as im:
            assert list(im.size)==[item['width'],item['height']]
        if item['ocr_path']:
            o=read(Path(item['ocr_path']))
            assert o['image_sha256']==h and len(o['lines'])==item['ocr_lines']
            no_text+=not bool(o['lines'])
        else:no_ocr+=1
        if item['summary_method']=='visual_review':
            assert item['summary'].strip()
            reviewed+=1
    assert reviewed==index['visually_reviewed'] and len(hashes)==index['unique_originals']
    receipt=dict(checked_at=stamp(),rankings_verified=True,input_rankings=index['input_rankings'],
                 index=ref(dest/'index.json'),references=ref(dest/'references.jsonl'),album=ref(dest/'README.md'),
                 source_urls=len(images),unique_originals=len(hashes),failed_urls=failures,visually_reviewed=reviewed,
                 unique_comments_with_images=len({(x['bvid'],x['rpid']) for x in refs}),videos_with_images=len({x['bvid'] for x in refs}),
                 reference_role_counts=dict(Counter(x['role'] for x in refs)),missing_ocr=no_ocr,
                 no_detected_text=no_text,bytes=sum((dest/'originals'/p.name).stat().st_size for p in (dest/'originals').glob('*') if p.stem in hashes))
    put(dest/'verification.json',receipt)
    return receipt


def main(batch,dest,workers):
    refs,snap=ranks(batch,dest)
    with ThreadPoolExecutor(max_workers=workers) as pool:records=list(pool.map(lambda u:fetch(u,dest),refs))
    contact(records,dest);publish(records,refs,snap,dest)
    ocr(records,dest);publish(records,refs,snap,dest);render(dest);verify(dest)

if __name__=='__main__':
    os.chdir(ROOT)
    p=argparse.ArgumentParser()
    p.add_argument('--batch',type=Path,default=Path('data/raw_kol/bilibili/batches/comments_20261201_20261209'))
    p.add_argument('--dest',type=Path,default=Path('data/info_scope_audit/bilibili_202612/comment_images'))
    p.add_argument('--workers',type=int,default=4)
    args=p.parse_args();main(args.batch,args.dest,args.workers)
