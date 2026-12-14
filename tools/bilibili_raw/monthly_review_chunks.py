"""Review late windows alongside the chronological reviewer, publishing each new window once."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import argparse
import os
import threading
import time
from datetime import datetime

from .monthly_note_review import BASE, audio_file, clock, numbered, process, read, review_call, save, write_schema


def windows(meta):
    bvid=meta["bvid"]
    folder=BASE/"videos"/bvid
    for part in meta["parts"]:
        page=part["page"]
        gridpath=Path(part["grid_manifest"])
        af=audio_file(bvid,part,len(meta["parts"])>1)
        pf=Path(part["stage"])/"transcript.json"
        if not (af.is_file() or pf.is_file()):
            continue
        count=part["grids"]
        for i in range(0,count,12):
            prefix=folder/"review"/f"p{page:03d}"/f"chunk_{i//12+1:03d}"
            first=prefix.with_name(prefix.name+"_platform.json")
            final=prefix.with_name(prefix.name+"_final.json")
            yield dict(bvid=bvid,part=part,meta=meta,af=af,pf=pf,i=i,gridpath=gridpath,
                       first=first,target=final if af.is_file() else first,is_final=af.is_file())


def run_window(w):
    if w["target"].exists():
        return
    meta=w["meta"];part=w["part"];i=w["i"]
    gj=read(w["gridpath"])["grids"]
    section=[dict(number=k+1,name=g["filename"],file=w["gridpath"].parent/g["filename"],times=g["frame_timestamps"])
             for k,g in enumerate(gj[i:i+12],i)]
    start=section[0]["times"][0]
    end=gj[i+12]["frame_timestamps"][0] if i+12<len(gj) else max(part["audio_seconds"],part["video_seconds"])+1
    pt=read(w["pf"]);at=read(w["af"]) if w["is_final"] else None
    if at and (at["bvid"]!=meta["bvid"] or at["source"]["sha256"]!=part["audio_sha256"]):
        raise ValueError("inconsistent audio identity")
    prompt_meta={k:meta[k] for k in ("bvid","author","title","published_at")}
    prompt_meta.update(page=part["page"],start=start,end=end)
    if at and at.get("reliable_utterance_status")=="no_reliable_words":
        prompt_meta["audio_evidence_status"]="已处理全轨，双转写和语音活动检测未能确认可辨认的口述。保留可见画面事实，勿从画面推断金融观点。"
    platform=numbered(pt["segments"] if pt else [],start,end)
    audio=numbered(at["segments"] if at else [],start,end)
    pending=w["target"].with_suffix(f".{os.getpid()}.{threading.get_ident()}.supplemental.tmp")
    try:
        review_call(prompt_meta,section,platform,audio,read(w["first"]) if at else None,pending)
        try:
            # Do not overwrite an already returned foreground response.
            os.link(pending,w["target"])
        except FileExistsError:
            pass
    finally:
        pending.unlink(missing_ok=True)


def main():
    cli=argparse.ArgumentParser()
    cli.add_argument("--workers",type=int,default=3)
    cli.add_argument("--final-only",action="store_true",help="Wait for the independent audio transcript before reviewing each window")
    cli.add_argument("--resume-at",type=datetime.fromisoformat,help="Earliest time to submit model requests, including time zone")
    cli.add_argument("--foreground-tails",action="store_true",
                     help="Review only later final windows of long recordings already active in the chronological worker")
    args=cli.parse_args()
    write_schema()
    status_file="long_tail_review_status.json" if args.foreground_tails else "supplemental_review_status.json"
    active={};retry={};errors={};done=0;global_wait=args.resume_at.timestamp() if args.resume_at else 0
    with ThreadPoolExecutor(args.workers) as pool:
        while True:
            for fut,key in list(active.items()):
                if not fut.done():continue
                try:
                    fut.result();done+=1;errors.pop(key,None)
                except Exception as exc:
                    reason=str(exc)[:220]
                    errors[key]=reason;retry[key]=time.time()+180
                    if "usage limit" in reason or "rate limit" in reason:global_wait=time.time()+900
                del active[fut]
            queue=read(BASE/"media_queue.json") or []
            foreground=set((read(BASE/"review_status.json") or {}).get("active",[]))
            reserved=set(active.values())
            for other in ("middle_review_status.json","supplemental_review_status.json","long_tail_review_status.json"):
                if other!=status_file:
                    reserved.update((read(BASE/other) or {}).get("active",[]))
            choices=[]
            not_ready=0
            for order,item in enumerate(queue):
                bvid=item["bvid"];folder=BASE/"videos"/bvid
                if (folder/"validation_month.json").exists():continue
                not_ready+=1
                if (bvid in foreground)!=args.foreground_tails:continue
                meta=read(folder/"media.json")
                if not meta:continue
                if args.foreground_tails and meta["duration"]<1800:continue
                wins=list(windows(meta))
                if not wins:continue
                if (all(w["is_final"] and w["target"].is_file() for w in wins) and
                        len({w["part"]["page"] for w in wins})==len(meta["parts"])):
                    if not args.foreground_tails:process(bvid)
                    continue
                if args.foreground_tails:
                    wins=[w for w in wins if w["is_final"] and not w["target"].exists()][2:]
                for w in wins:
                    if args.final_only and not w["is_final"]:continue
                    key=str(w["target"])
                    if w["target"].exists() or key in reserved or retry.get(key,0)>time.time():continue
                    # Chronological worker consumes early videos and each part's early windows.
                    short_silent=w["is_final"] and meta["duration"]<30 and meta["parts"][0]["transcript_segments"]==0
                    choices.append(((not short_silent,not w["is_final"],-int(meta["duration"]>1800),
                                     -order,-w["i"]),w))
            for _,w in sorted(choices,key=lambda s:s[0])[:max(0,args.workers-len(active))]:
                if time.time()<global_wait:break
                active[pool.submit(run_window,w)]=str(w["target"])
            save(BASE/status_file,dict(pid=os.getpid(),updated_at=clock(),workers=args.workers,
                 active=list(active.values()),returned_windows=done,errors=errors,eligible_pending=len(choices),
                 resume_epoch=global_wait if time.time()<global_wait else None))
            if queue and not not_ready and (BASE/"video_inventory_closed.json").is_file():return
            time.sleep(8)


if __name__=="__main__":
    main()
