"""Reconcile the five Bilibili space feeds and upload lists up to an observed cutoff.

Run from the repository root. Without --snapshot, collect a new observation.
With --snapshot YYYYMMDD_HHMMSS, resume the same immutable response set.
The text collector shares observations/<snapshot>/<uid>/responses/feed_*.json.
"""
import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
import re

from . import november_sources as src, november_video_inventory as listing


def collect(snapshot=None):
    if snapshot is None:
        cutoff = src.now()
        snapshot = datetime.fromisoformat(cutoff).strftime("%Y%m%d_%H%M%S")
    elif not re.fullmatch(r"[0-9]{8}_[0-9]{6}", snapshot):
        raise ValueError("Invalid observation name")
    else:
        cutoff = None
    base = Path("data/info_scope_audit") / ("bilibili_" + snapshot[:6])
    folder = base / "sources/observations" / snapshot
    window = folder / "window.json"
    if cutoff:
        src.put(window, dict(start=cutoff[:7]+"-01T00:00:00+08:00", end_exclusive=cutoff))
    limits = src.read(window)
    end = datetime.fromisoformat(limits["end_exclusive"])
    if (end.tzinfo != src.TZ or end.strftime("%Y%m%d_%H%M%S") != snapshot
            or limits["start"] != end.strftime("%Y-%m-01T00:00:00+08:00")):
        raise ValueError("Observation folder and declared time window disagree")
    src.START = listing.START = limits["start"]
    src.END = listing.END = limits["end_exclusive"]
    listing.UPLOADS = folder / "video_uploads"
    print(folder, src.END, flush=True)
    register = base / "video_inventory_closed.json"
    previous = src.read(register) if register.exists() else {}
    if previous.get("end_exclusive", "") > src.END:
        raise ValueError("Refusing to roll back a newer inventory")
    old = {r["bvid"]: r for r in previous.get("items", [])}
    feeds, uploads, accounts, owners = defaultdict(list), {}, [], {}

    def account(uid):
        pages = src.fetch_feed(uid, folder)
        records, lower = src.load_pages(uid, pages)
        if not (lower and lower < src.START) and src.read(pages[-1])["response"]["data"].get("has_more"):
            raise ValueError("Space feed did not cross start date for " + uid)
        items, refs = listing.uploads(uid)
        feed_seen = src.read(pages[0])["collected_at"]
        upload_seen = src.read(Path(refs[0]["path"]))["collected_at"]
        if min(feed_seen, upload_seen) < src.END:
            raise ValueError("Observation precedes the declared cutoff")
        return (dict(uid=uid, official_upload_pages=refs, upload_observed_at=upload_seen,
                     space_pages=[src.ref(f) for f in pages], space_lower_bound=lower,
                     space_observed_at=feed_seen), items, records)

    with ThreadPoolExecutor(2) as pool:
        for info, items, records in pool.map(account, src.ACCOUNTS):
            accounts.append(info)
            uploads.update(items)
            owners.update({bv: info["uid"] for bv in items})
            for card, page, seen in records.values():
                row = src.basic(card, page, seen)
                bv = row["bvid"]
                if bv:
                    feeds[bv].append((row, src.ref(page)))
                    owners[bv] = info["uid"]
    for bv, row in old.items():
        owners.setdefault(bv, row["uid"])

    original = base / "sources/observations/first_video_queue.json"
    if not original.exists():
        src.put(original, [dict(bvid=bv, uid=uid) for bv, uid in owners.items()])
    first = {r["bvid"] for r in src.read(original)}

    def verify(pair):
        bv, uid = pair
        obj, detail = listing.detail(uid, bv)
        if obj["observed_at"] < src.END:
            raise ValueError("Video detail predates the declared cutoff: " + bv)
        stamp = src.timestamp(obj["pubdate"])
        if not src.START <= stamp < src.END:
            return dict(bvid=bv, published_at=stamp, reason="official_pubdate_outside_window", source=detail)
        listing_row, upload = uploads.get(bv, ({}, None))
        if listing_row and int(listing_row["created"]) != int(obj["pubdate"]):
            raise ValueError("Upload and detail disagree on publication " + bv)
        posts = sorted(feeds.get(bv, []), key=lambda p: p[0]["dynamic_published_at"])
        dyn = posts[0][0] if posts else {}
        duration = obj["duration"]
        prefix = f"{duration//3600}:" if duration >= 3600 else ""
        history = []
        if bv in old and not posts:
            history = old[bv]["source_refs"]["space_pages"] or old[bv]["source_refs"]["historical_snapshots"]
            dyn = old[bv]
        return dict(bvid=bv, uid=uid, title=obj["title"], author=obj["author"],
                    published_at=stamp, pubdate=int(obj["pubdate"]), duration_seconds=duration,
                    duration_text=prefix+f"{duration//60%60:02}:{duration%60:02}",
                    pages_count=obj["pages_count"], dynamic_published_at=dyn.get("dynamic_published_at"),
                    dynamic_id=dyn.get("dynamic_id"), dynamic_ids=[p["dynamic_id"] for p,_ in posts] or dyn.get("dynamic_ids",[]),
                    member_only=dyn.get("subscribers_only",dyn.get("member_only")), prior_queue=bv in first,
                    listing_status="present" if upload else "absent_from_ordinary_upload_list",
                    space_status="present" if posts else "absent_from_current_space",
                    source_refs=dict(video_detail=detail, upload_page=upload,
                                     space_pages=[ref for _,ref in posts] or history, historical_snapshots=history))

    with ThreadPoolExecutor(3) as pool:
        rows = list(pool.map(verify, owners.items()))
    items = sorted((r for r in rows if "reason" not in r), key=lambda r: (r["published_at"], r["bvid"]))
    ids = {r["bvid"] for r in items}
    result = dict(timezone="Asia/Shanghai", **limits, closed=True, coverage="observed_window_only",
                  checked_at=src.now(), accounts=accounts, original_queue=src.ref(original),
                  month_close_space_snapshot=snapshot, items=items,
                  excluded=[r for r in rows if "reason" in r], processing_bvids=[r["bvid"] for r in items],
                  unavailable_videos=[], added_to_first_queue=sorted(ids-first),
                  absent_from_closed_space=sorted(ids-set(feeds)), historical_video_ids=sorted(old),
                  historical_absent_from_both_current_lists=sorted(set(old)-set(feeds)-set(uploads)))
    src.put(folder/"video_inventory.json", result)
    src.put(base/"media_queue.json", items)
    src.put(register, result)
    print(len(items), "videos,", len(ids-set(uploads)), "outside ordinary listings", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--snapshot")
    collect(parser.parse_args().snapshot)
