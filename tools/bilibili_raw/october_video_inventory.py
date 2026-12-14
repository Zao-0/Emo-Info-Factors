"""Register October uploads, reconcile them with closed space feeds, and check official publication times."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import argparse
import json
import os

from . import november_sources as source
from . import november_video_inventory as listing
from .collector import SourceError

START = "2026-10-01T00:00:00+08:00"
END = "2026-11-01T00:00:00+08:00"
BASE = Path("data/info_scope_audit/bilibili_202610")
SOURCES = BASE/"sources"
UPLOAD = SOURCES/"observations/video_month_close"
FEED = SOURCES/"observations/monthclose"


def setup():
    os.chdir(source.ROOT)
    listing.START = source.START = START
    listing.END = source.END = END
    listing.UPLOADS = UPLOAD


def earlier_evidence():
    library=Path("data/raw_kol/bilibili")
    previous=Path("data/info_scope_audit/bilibili_20261031/sources/live")
    records={}
    for uid in source.ACCOUNTS:
        feed_files=list((library/uid/"runs").glob("*/responses/feed_*.json"))
        feed_files+=list((previous/uid/"responses").glob("feed_*.json"))
        for folder in Path("data/info_scope_audit/bilibili_202611/sources/observations").glob("*"):
            feed_files.extend((folder/uid/"responses").glob("feed_*.json"))
        cards,_=source.load_pages(uid,feed_files)
        for card,f,observed in cards.values():
            v=source.basic(card,f,observed)
            if v["bvid"]:records.setdefault(v["bvid"],[]).append((v,source.ref(f)))
        for f in (library/uid/"videos").glob("*/content/*/record.json"):
            obj=source.read(f);v=obj.get("metadata",{})
            stamp=v.get("published_at") or ""
            if START<=stamp<END:
                bv=obj["content_id"]
                records.setdefault(bv,[]).append((dict(bvid=bv,uid=uid,title=v["title"],published_at=stamp),source.ref(f)))
        for f in (library/uid/"runs").glob("*/responses/video_inventory.json"):
            rows=source.read(f).get("response",{}).get("data",{}).get("list",{}).get("vlist",[])
            for v in rows:
                stamp=source.timestamp(v["created"])
                if str(v["mid"])==uid and START<=stamp<END:
                    bv=v["bvid"]
                    records.setdefault(bv,[]).append((dict(bvid=bv,uid=uid,title=v["title"],published_at=stamp),source.ref(f)))
    return records


def scan(close):
    setup()
    path = BASE/"media_queue.json"
    if (BASE/"video_inventory_closed.json").exists():
        return
    by_id = {v["bvid"]:v for v in source.read(path)} if path.exists() else {}
    original = UPLOAD/"original_queue.json"
    accounts = []
    feeds = {}
    listings = {}
    for uid in source.ACCOUNTS:
        found, pages = listing.uploads(uid)
        listings.update(found)
        account = dict(uid=uid,official_upload_pages=pages,upload_observed_at=source.read(Path(pages[0]["path"]))["collected_at"])
        for bv,(v,_) in found.items():
            by_id.setdefault(bv,dict(bvid=bv,uid=uid,title=v["title"],author=v["author"],published_at=source.timestamp(v["created"]),dynamic_published_at=None))
        if close:
            refs=sorted((FEED/uid/"responses").glob("feed_*.json"))
            assert refs
            records,lower=source.load_pages(uid,refs)
            last=source.read(refs[-1])["response"]["data"]
            assert (lower and lower<START) or not last.get("has_more"), (uid,lower)
            account.update(space_pages=[source.ref(f) for f in refs],space_lower_bound=lower,
                           space_observed_at=source.read(refs[0])["collected_at"])
            for card,f,observed_at in records.values():
                v=source.basic(card,f,observed_at)
                if v["bvid"]:
                    feeds.setdefault(v["bvid"],[]).append((v,source.ref(f)))
                    by_id.setdefault(v["bvid"],v)
        accounts.append(account)
        source.put(path,list(by_id.values()))
        print("source",uid,len(found),"pending-total",len(by_id),flush=True)
    if not original.exists():
        source.put(original,list(by_id.values()))
    if not close:
        return
    old=earlier_evidence()
    for bv,obs in old.items():
        by_id.setdefault(bv,obs[0][0])
    prior={v["bvid"] for v in source.read(original)}
    def verify(item):
        bv,v=item
        post=sorted(feeds.get(bv,[]),key=lambda p:p[0]["dynamic_published_at"])
        dyn=post[0][0] if post else {}
        try:
            obj,ref=listing.detail(str(v["uid"]),bv)
        except SourceError:
            failure=UPLOAD/str(v["uid"])/"responses"/("view_"+bv+".json")
            raw=source.read(failure)
            if raw["response"].get("code")!=62012:
                raise
            evidence=old.get(bv,[])
            receipt=next(proof for _,proof in evidence if proof["path"].endswith("/responses/video_inventory.json"))
            historical=source.read(Path(receipt["path"]))
            row=next(r for r in historical["response"]["data"]["list"]["vlist"] if r["bvid"]==bv)
            assert str(row["mid"])==str(v["uid"])
            stamp=source.timestamp(row["created"])
            assert START<=stamp<END
            duration=sum(int(t)*60**i for i,t in enumerate(reversed(row["length"].split(":"))))
            row_ref=source.ref(failure)
            verified=dict(bvid=bv,uid=str(row["mid"]),author=row["author"],title=row["title"],
                published_at=stamp,pubdate=int(row["created"]),duration_seconds=duration,duration_text=row["length"],
                pages_count=None,dynamic_published_at=dyn.get("dynamic_published_at"),dynamic_id=dyn.get("dynamic_id"),
                dynamic_ids=[d["dynamic_id"] for d,_ in post],member_only=dyn.get("subscribers_only"),
                prior_queue=bv in prior,material_status="source_unavailable",provider_code=62012,
                listing_status="absent_from_ordinary_upload_list",space_status="present" if post else "absent_from_month_close_space",
                source_refs=dict(video_detail=None,failed_video_detail=row_ref,historical_upload_page=receipt,
                                 upload_page=None,space_pages=[f for _,f in post],historical_snapshots=[f for _,f in evidence]))
            dest=BASE/"videos"/bv/"source_unavailable.json"
            source.put(dest,verified)
            return verified
        stamp=source.timestamp(obj["pubdate"])
        if not START<=stamp<END:
            return dict(bvid=bv,published_at=stamp,reason="official_pubdate_outside_month",source=ref)
        entry,up= listings.get(bv,({},None))
        assert not entry or int(entry["created"])==int(obj["pubdate"]),bv
        duration=obj["duration"]
        return dict(bvid=bv,uid=str(obj["uid"]),title=obj["title"],author=obj["author"],published_at=stamp,
                    pubdate=int(obj["pubdate"]),duration_seconds=duration,
                    duration_text=f"{duration//3600}:{duration//60%60:02}:{duration%60:02}" if duration>=3600 else f"{duration//60:02}:{duration%60:02}",
                    pages_count=obj["pages_count"],dynamic_published_at=dyn.get("dynamic_published_at"),
                    dynamic_id=dyn.get("dynamic_id"),dynamic_ids=[v["dynamic_id"] for v,_ in post],
                    member_only=dyn.get("subscribers_only"),prior_queue=bv in prior,
                    listing_status="present" if up else "absent_from_ordinary_upload_list",
                    space_status="present" if post else "absent_from_month_close_space",
                    source_refs=dict(video_detail=ref,upload_page=up,space_pages=[f for _,f in post],
                                     historical_snapshots=[f for _,f in old.get(bv,[])]))
    with ThreadPoolExecutor(3) as pool:
        results=list(pool.map(verify,by_id.items()))
    items=sorted((r for r in results if "reason" not in r),key=lambda r:(r["published_at"],r["bvid"]))
    ids={r["bvid"] for r in items}
    missing=[r for r in items if r.get("material_status")=="source_unavailable"]
    queue=[r for r in items if r.get("material_status")!="source_unavailable"]
    source.put(path,queue)
    source.put(BASE/"video_inventory_closed.json",dict(timezone="Asia/Shanghai",start=START,end_exclusive=END,
        closed=True,checked_at=source.now(),accounts=accounts,original_queue=source.ref(original),
        month_close_space_snapshot="monthclose",items=items,excluded=[r for r in results if "reason" in r],
        processing_bvids=[r["bvid"] for r in queue],unavailable_videos=missing,
        added_to_first_queue=sorted(ids-prior),absent_from_closed_space=sorted(ids-set(feeds)),
        historical_video_ids=sorted(old),historical_absent_from_both_current_lists=sorted(set(old)-set(feeds)-set(listings))))
    print("closed",len(items),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--close",action="store_true")
    scan(p.parse_args().close)
