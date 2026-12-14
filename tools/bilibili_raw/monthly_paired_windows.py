"""Test two adjacent fully sourced lecture windows in a single high-effort model call."""
from pathlib import Path
import argparse
import time
from . import monthly_batch_review as batch
from . import monthly_note_review as note


def select(all_creators=False):
    active,resume=batch.workers()
    if resume>time.time():raise batch.QueuePause(resume-time.time())
    queue=list(reversed(note.read(note.BASE/"media_queue.json")))
    queue.sort(key=lambda v:(str(v["uid"])!="731771",abs(int(v["published_at"][8:10])-16)))
    for v in queue:
        bv=v["bvid"]
        if not all_creators and int(v["uid"])!=731771:continue
        folder=note.BASE/"videos"/bv
        if (folder/"validation_month.json").exists() or (note.BASE/"asr_benchmark"/(bv+"_secondary_asr.json")).exists():continue
        if any((folder/s).exists() for s in ("asr_source_check","targeted_visual_check","source_checked_edits.json")):continue
        m=note.read(folder/"media.json");a=note.read(folder/"local_asr.json")
        if not a or not m or len(m["parts"])!=1:continue
        p=m["parts"][0];sub=note.read(Path(p["stage"])/"transcript.json")
        if not sub:continue
        assert a["bvid"]==sub["raw"]["bvid"]==bv and a["source"]["sha256"]==p["audio_sha256"]
        gp=Path(p["grid_manifest"]); all_grids=note.read(gp)["grids"]
        group=folder/"review/p001"
        reserved=set()
        if bv in active:
            missing=[i+1 for i in range((len(all_grids)+11)//12) if not (group/f"chunk_{i+1:03d}_final.json").exists()]
            # The chronological reader advances from the head, the other reader from the tail.
            reserved.update(missing[:3]+missing[-3:])
            for name in ("supplemental_review_status.json","long_tail_review_status.json"):
                state=note.read(note.BASE/name) or {}
                paths=[Path(t) for t in state.get("active",[]) if bv in t]
                for path in paths:
                    n=int(path.name.split("_")[1])
                    reserved.update([n-1,n,n+1])
        available=[]
        for offset in range(0,len(all_grids),12):
            w=offset//12+1
            target=group/f"chunk_{w:03d}_final.json"
            if target.exists() or w in reserved:available=[];continue
            gs=all_grids[offset:offset+12];start=gs[0]["frame_timestamps"][0]
            end=all_grids[offset+12]["frame_timestamps"][0] if offset+12<len(all_grids) else max(p["audio_seconds"],p["video_seconds"])+1
            pt=note.numbered(sub["segments"],start,end);at=note.numbered(a["segments"],start,end)
            if not pt or not at:available=[];continue
            meta={k:m[k] for k in ("bvid","title","author","duration","published_at")}
            available.append(dict(bvid=bv,key=f"{bv}_p001_w{w:03d}",target=target,
                meta=meta|dict(window_start_seconds=start,window_end_seconds=end,page=1),
                pictures=[(gp.parent/g["filename"],g["frame_timestamps"]) for g in gs],
                grid_ids=list(range(offset+1,offset+len(gs)+1)),platform=list(pt.values()),platform_ids=list(pt),
                audio=list(at.values()),audio_ids=list(at)))
            if len(available)==2:return available
    return []


if __name__=="__main__":
    cli=argparse.ArgumentParser();cli.add_argument("--watch",action="store_true")
    cli.add_argument("--all-creators",action="store_true");args=cli.parse_args()
    if note.BASE.name!="bilibili_202610":raise ValueError("Set FINML_BILI_REVIEW_MONTH=202610")
    while True:
        try:
            pair=select(args.all_creators)
            if not pair:break
            print(note.clock(),"source pair",[s["key"] for s in pair],flush=True)
            status=batch.run(pair)
            print(note.clock(),"validated",[ (k,s["claims"]) for k,s in status.items()],flush=True)
            folder=note.BASE/"videos"/pair[0]["bvid"]
            meta=note.read(folder/"media.json")
            count=(meta["parts"][0]["grids"]+11)//12
            if all((folder/"review/p001"/f"chunk_{i:03d}_final.json").is_file() for i in range(1,count+1)):
                bv=meta["bvid"]
                note.process(bv)
                print(note.clock(),"complete",bv,batch.verify(bv)["claims"],flush=True)
        except batch.QueuePause as ex:
            if args.watch:time.sleep(ex.delay);continue
            break
        except batch.RateLimited as ex:
            print(note.clock(),"rate limited",ex.delay,flush=True)
            batch.cooldown("paired_window_rate_limit.json",ex.delay)
            if args.watch:time.sleep(ex.delay);continue
            break
        if not args.watch:break
