"""Capture a calendar month or a shared mid-month observation for the five research accounts."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from hashlib import sha256
from pathlib import Path
import os
import shutil
import time

from . import november_qa as qa
from . import november_sources as source


def copy_observation(ref, destination):
    path = Path(ref["path"])
    if sha256(path.read_bytes()).hexdigest() != ref["sha256"]:
        raise ValueError(f"changed seed evidence {path}")
    if not destination.exists():
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, destination)


def run(month, seed, snapshot=None):
    os.chdir(source.ROOT)
    begin = datetime.strptime(month, "%Y%m").replace(tzinfo=source.TZ)
    end = begin.replace(year=begin.year + int(begin.month == 12), month=begin.month%12+1)
    base = Path(f"data/info_scope_audit/bilibili_{month}/sources")
    source.BASE = qa.BASE = base
    source.START = qa.START = qa.CUTOFF = begin.isoformat()
    source.END = qa.END = end.isoformat()
    label = snapshot or "monthclose"
    folder = base/"observations"/label
    if snapshot:
        if seed is not None or Path(snapshot).name != snapshot:
            raise ValueError("Use a single observation name without --seed")
        window = source.read(folder/"window.json")
        cutoff = datetime.fromisoformat(window["end_exclusive"])
        if window["start"] != source.START or not begin < cutoff <= end:
            raise ValueError("Snapshot is outside the requested month")
        source.END = qa.END = cutoff.astimezone(source.TZ).isoformat()
    if seed is not None:
        notes = source.read(seed/"text_manifest.json")
        for account in notes["accounts"]:
            if account["feed_page1_observed_at"] < source.END:
                raise ValueError("space seed predates month close")
            for ref in account["feed_pages"]:
                copy_observation(ref,folder/account["uid"]/"responses"/Path(ref["path"]).name)
        for account in source.read(seed/"qa_manifest.json")["accounts"]:
            if account["latest_list_checked_at"] < source.END:
                raise ValueError("Q&A seed predates month close")
            for ref in account["pages"]:
                copy_observation(ref, folder/"charged_qa"/account["uid"]/Path(ref["path"]).name)

    accounts, items = [], []
    for uid in source.ACCOUNTS:
        pages = source.fetch_feed(uid, folder)
        cards, lower = source.load_pages(uid,pages)
        for cid,(card,feed,seen) in cards.items():
            native = (folder if snapshot else base)/"items"/cid/"dynamic.json"
            source.put(native,card)
            items.append(dict(source.basic(card,feed,seen), dynamic_file=str(native.as_posix()),
                              material_directory=native.parent.as_posix()))
        accounts.append(dict(uid=uid,feed_pages=[source.ref(f) for f in pages],lower_bound=lower,
                             feed_page1_observed_at=source.read(pages[0])["collected_at"],
                             exhausted=not source.read(pages[-1])["response"]["data"]["has_more"]))
        print(uid,len(pages),lower,len(cards),flush=True)
    manifest = dict(start=source.START,end_exclusive=source.END,timezone="Asia/Shanghai",accounts=accounts,
                    items=sorted(items,key=lambda r:r["dynamic_published_at"]),built_at=source.now())
    if snapshot:
        manifest["snapshot_label"]=snapshot
    source.put(base/"inventory.json",manifest)
    selected=[]
    for row in items:
        if row["bvid"]:
            c=source.read(Path(row["dynamic_file"]))
            if not ((c["modules"]["module_dynamic"].get("desc") or {}).get("text") or "").strip():
                continue
        selected.append(row)

    def capture(item):
        for attempt in range(3):
            try:
                return source.capture(item)
            except (OSError, KeyError, ValueError) as exc:
                if attempt==2:
                    raise
                time.sleep(2+attempt)
    with ThreadPoolExecutor(max_workers=3) as pool:
        records=list(pool.map(capture,selected))
    detail=dict(manifest,items=sorted(records,key=lambda r:r["published_at"]),
                video_cards_examined_only_for_written_captions=sum(bool(r["bvid"]) for r in items))
    source.put(base/"text_manifest.json",detail)
    group=qa.collect(label)
    for account in group["accounts"]:
        if account["boundary"].startswith("answer_order_crossed_"):
            assert account["earliest_answer_examined"]<source.START
            account["boundary"]="answer_order_crossed_"+begin.date().isoformat()
    group.pop("october_already_archived_ids",None)
    group.pop("corrections_oct31",None)
    if snapshot:
        group.update(start=source.START,end_exclusive=source.END)
        source.put(folder/"inventory.json",manifest)
        source.put(folder/"text_manifest.json",detail)
    source.put(base/"qa_manifest.json",group)
    source.put(folder/"charged_qa/manifest.json",group)
    print("SPACE",len(records),"QA",len(group["items"]),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("month")
    p.add_argument("--seed",type=Path)
    p.add_argument("--snapshot",help="Reuse this space observation and its window.json for a partial month")
    args=p.parse_args()
    run(args.month,args.seed,args.snapshot)
