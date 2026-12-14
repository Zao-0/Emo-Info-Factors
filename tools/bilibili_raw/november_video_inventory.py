"""Close the November video inventory using post-month space pages and upload lists."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import json
import os
import time

from .november_sources import ACCOUNTS, BASE as SOURCES, COOKIE, START, END, ROOT, ApiClient, basic, load_pages, now, put, read, ref, timestamp
from .video_inventory import ENDPOINT, _assert_public, _public_query, _sign_query

BASE = SOURCES.parent
UPLOADS = SOURCES/"observations/video_month_close"


def uploads(uid):
    session = ApiClient(COOKIE, UPLOADS, uid)._session()
    found = {}
    pages = []
    page = 1
    while True:
        f = UPLOADS/uid/f"upload_{page:03}.json"
        if not f.is_file():
            query = {**_public_query(uid), "pn":page}
            res = session.get(ENDPOINT,params=_sign_query(session,query,uid),timeout=(12,35))
            res.raise_for_status()
            body = res.json()
            if body["code"]!=0:
                raise RuntimeError(f"Upload listing {uid} page {page} returned {body['code']}")
            _assert_public(body)
            put(f,dict(response=body,parameters=query,collected_at=now(),http_status=res.status_code))
            time.sleep(.4)
        env=read(f)
        assert env["collected_at"]>=END and env["parameters"]["pn"]==page and str(env["parameters"]["mid"])==uid
        data=env["response"]["data"]
        rows=data["list"].get("vlist") or []
        pages.append(ref(f))
        for row in rows:
            stamp=timestamp(row["created"])
            if str(row["mid"])==uid and START<=stamp<END:found[row["bvid"]]=(row,ref(f))
        if not rows or any(timestamp(row["created"])<START for row in rows) or page*30>=data["page"]["count"]:
            break
        page+=1
    return found, pages


def detail(uid,bvid):
    env=ApiClient(COOKIE,UPLOADS/uid,uid).get("view_"+bvid,"/x/web-interface/view",{"bvid":bvid})
    data=env["response"]["data"]
    assert str(data["owner"]["mid"])==uid and data["bvid"]==bvid
    row=dict(bvid=bvid,uid=uid,title=data["title"],author=data["owner"]["name"],pubdate=data["pubdate"],
             duration=data["duration"],pages_count=len(data["pages"]),observed_at=env["collected_at"])
    return row,ref(UPLOADS/uid/"responses"/("view_"+bvid+".json"))


def main():
    os.chdir(ROOT)
    close=read(SOURCES/"text_manifest.json")
    queue_path=BASE/"media_queue.json"
    prior_path=UPLOADS/"original_queue.json"
    if not prior_path.exists():put(prior_path,queue_path.read_bytes())
    old=read(prior_path); prior={v["bvid"]:v for v in old}
    feed=defaultdict(list); upload={}; accounts=[]
    for a in close["accounts"]:
        uid=a["uid"]
        assert uid in ACCOUNTS and a["feed_page1_observed_at"]>=END and a["lower_bound"]<START
        paths=[Path(p["path"]) for p in a["feed_pages"]]
        for path,proof in zip(paths,a["feed_pages"]):assert sha256(path.read_bytes()).hexdigest()==proof["sha256"]
        rows,_=load_pages(uid,paths)
        for card,f,seen in rows.values():
            v=basic(card,f,seen)
            if v["bvid"]:feed[v["bvid"]].append((v,ref(f)))
        listings,up_pages=uploads(uid)
        upload.update(listings)
        accounts.append(dict(uid=uid,space_observed_at=a["feed_page1_observed_at"],space_lower_bound=a["lower_bound"],
                             space_pages=a["feed_pages"],official_upload_pages=up_pages,
                             upload_observed_at=read(Path(up_pages[0]["path"]))["collected_at"]))
        print("checked",uid,len(listings),"uploads",flush=True)
    owners={v["bvid"]:str(v["uid"]) for v in read(SOURCES/"inventory.json")["items"] if v.get("bvid")}
    ids=sorted(set(prior)|set(feed)|set(upload))
    def inspect(bvid):
        dyn=sorted(feed.get(bvid,[]),key=lambda x:x[0]["dynamic_published_at"])
        post=dyn[0][0] if dyn else {}
        listing,proof=upload.get(bvid,({},None))
        uid=str(post.get("uid") or listing.get("mid") or owners[bvid])
        view,view_ref=detail(uid,bvid)
        if listing:assert int(listing["created"])==int(view["pubdate"]),bvid
        published=timestamp(view["pubdate"])
        if not START<=published<END:
            return dict(bvid=bvid,published_at=published,reason="official_pubdate_outside_month",source=view_ref)
        duration=int(view["duration"])
        duration_text=f"{duration//3600}:{duration//60%60:02}:{duration%60:02}" if duration>=3600 else f"{duration//60:02}:{duration%60:02}"
        return dict(bvid=bvid,uid=uid,author=view["author"],title=view["title"],published_at=published,
                        pubdate=int(view["pubdate"]),duration_seconds=duration,duration_text=duration_text,
                        pages_count=view["pages_count"],dynamic_id=post.get("dynamic_id"),
                        dynamic_published_at=post.get("dynamic_published_at"),dynamic_ids=[v["dynamic_id"] for v,_ in dyn],
                        prior_queue=bvid in prior,member_only=post.get("subscribers_only"),
                        listing_status="present" if listing else "absent_from_ordinary_upload_list",
                        space_status="present" if dyn else "absent_from_month_close_space",
                        source_refs=dict(video_detail=view_ref,upload_page=proof,space_pages=[s for _,s in dyn]))
    with ThreadPoolExecutor(3) as pool:
        observed=list(pool.map(inspect,ids))
    result=[r for r in observed if "reason" not in r]
    excluded=[r for r in observed if "reason" in r]
    result.sort(key=lambda r:(r["published_at"],r["bvid"]))
    document=dict(timezone="Asia/Shanghai",start=START,end_exclusive=END,closed=True,checked_at=now(),accounts=accounts,
                  original_queue=ref(prior_path),month_close_space_snapshot=close["snapshot_label"],items=result,excluded=excluded,
                  added_to_first_queue=sorted({r["bvid"] for r in result}-set(prior)),
                  absent_from_closed_space=sorted(set(prior)-set(feed)))
    put(BASE/"video_inventory_closed.json",document)
    put(queue_path,result)
    print("closed",len(result),"added",document["added_to_first_queue"],"excluded",excluded,flush=True)


if __name__=="__main__":main()
