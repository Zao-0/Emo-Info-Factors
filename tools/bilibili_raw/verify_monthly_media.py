"""Read back the monthly archive and publish a verified media manifest."""
from hashlib import sha256
from pathlib import Path
import argparse
import json
import math
import os
import subprocess


PROJECT = Path(__file__).resolve().parents[2]
MONTH=os.environ.get("FINML_BILI_MEDIA_MONTH","2026-11")
if MONTH not in {"2026-10","2026-11","2026-12"}:
    raise ValueError("Unsupported archive month")
BASE = PROJECT / ("data/info_scope_audit/bilibili_"+MONTH.replace("-",""))
PROBE = next(Path("C:/works/BiliNote/backend/bin").glob("*/bin/ffprobe.exe"))


def read(path):
    return json.loads(Path(path).read_bytes())


def digest(path):
    h = sha256()
    with Path(path).open("rb") as stream:
        for piece in iter(lambda:stream.read(1024*1024), b""):
            h.update(piece)
    return h.hexdigest()


def save(path, document):
    tmp = path.with_suffix(".part.json")
    tmp.write_text(json.dumps(document,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    os.replace(tmp,path)


def inspect(part,bvid):
    for name in ("video","audio","playback"):
        if digest(part[name+"_path"]) != part[name+"_sha256"]:
            raise ValueError(name+" SHA mismatch: "+bvid)
    streams=read_streams(part["playback_path"])
    if (set(streams) != {"audio","video"} or any(abs(streams[k]-part[k+"_seconds"])>.2 for k in streams)):
        raise ValueError("Playback invalid: "+bvid)
    index=Path(part["grid_manifest"])
    manifest=read(index)
    sequence=[t for g in manifest["grids"] for t in g["frame_timestamps"]]
    if sequence!=list(range(0, math.ceil(manifest["duration_seconds"]),6)) or len(sequence)!=part["samples"]:
        raise ValueError("Sample sequence incomplete: "+bvid)
    visual=index.parents[1]
    evidence=read(visual/"evidence.json")
    if len(manifest["grids"])!=part["grids"] or len(evidence["grids"])!=part["grids"]:
        raise ValueError("Grid count mismatch: "+bvid)
    for g,claim in zip(manifest["grids"],evidence["grids"]):
        if g["filename"]!=Path(claim["path"]).name or digest(visual/claim["path"])!=claim["sha256"]:
            raise ValueError("Grid hash mismatch: "+bvid)
    for t in sequence:
        if not (visual/"frames"/f"frame_{t//60:02d}_{t%60:02d}.jpg").is_file():
            raise ValueError("Missing original sampled frame: "+bvid)
    transcript=Path(part["stage"])/"transcript.json"
    result=dict(page=part["page"],cid=part["cid"],duration=part["duration"],samples=part["samples"],
                grids=part["grids"],transcript_segments=part["transcript_segments"],timed_text_source=part["timed_text_source"])
    if transcript.exists():
        subs=read(transcript)
        if subs["raw"]["bvid"]!=bvid or int(subs["raw"]["cid"])!=int(part["cid"]) or len(subs["segments"])!=part["transcript_segments"]:
            raise ValueError("Transcript identity mismatch: "+bvid)
        result.update(transcript_sha256=digest(transcript),last_subtitle_end=subs["segments"][-1]["end"])
    return result


def read_streams(file):
    info=json.loads(subprocess.check_output([str(PROBE),"-v","error","-of","json","-show_entries","stream=duration,codec_type",file]))
    if len(info["streams"])!=2:
        raise ValueError("Expected two muxed streams")
    return {x["codec_type"]:float(x["duration"]) for x in info["streams"]}


def packet_check(part):
    """Read every muxed packet, including the gaps between sampled frames."""
    result=subprocess.run([str(PROBE),"-v","error","-show_packets","-show_entries",
        "packet=stream_index,dts_time,duration_time,size,flags","-of","compact=p=0",
        part["playback_path"]],capture_output=True,check=True)
    if result.stderr:
        raise ValueError("Error reading muxed packets")
    streams={}
    for line in result.stdout.decode("utf-8").splitlines():
        row=dict(s.split("=",1) for s in line.split("|") if "=" in s)
        if "stream_index" not in row:
            continue
        if int(row["size"])<1 or "C" in row["flags"]:
            raise ValueError("Empty or corrupt packet")
        t=float(row["dts_time"])
        duration=float(row["duration_time"]) if row["duration_time"]!="N/A" else 0
        state=streams.setdefault(row["stream_index"],dict(packets=0,first_dts=t,end=t,max_gap_seconds=0))
        state["max_gap_seconds"]=max(state["max_gap_seconds"],round(t-state["end"],6))
        state["end"]=t+duration
        state["packets"]+=1
    if len(streams)!=2 or any(s["max_gap_seconds"]>1 or abs(s["end"]-s["first_dts"]-part["duration"])>3
                              for s in streams.values()):
        raise ValueError("Check packet continuity: "+part["playback_path"])
    return dict(playback_sha256=digest(part["playback_path"]),streams=streams)


def main(packets=False):
    queue=read(BASE/"media_queue.json")
    register_path=BASE/"video_inventory_closed.json"
    register=read(register_path) if register_path.is_file() else {}
    closed=bool(register.get("closed"))
    if closed and register.get("processing_bvids") is not None:
        expected=register["processing_bvids"]
        if len(set(expected))!=len(expected) or set(expected)!={r["bvid"] for r in queue} or len(queue)!=len(expected):
            raise ValueError("Media queue does not match the inventory")
    missing=[]
    items=[]
    for v in queue:
        bvid=v["bvid"];folder=BASE/"videos"/bvid; meta=folder/"media.json"
        if not meta.exists():
            missing.append(bvid)
            continue
        item=read(meta)
        detail=(v.get("source_refs") or {}).get("video_detail")
        if detail:
            path=PROJECT/detail["path"]
            if digest(path)!=detail["sha256"]:
                raise ValueError("Video detail hash mismatch: "+bvid)
            native=read(path)["response"]["data"]
            if (native["bvid"]!=bvid or str(native["owner"]["mid"])!=str(item["uid"])
                    or int(native["pubdate"])!=int(item["pubdate"])
                    or v["published_at"]!=item["published_at"]
                    or [(p["page"],p["cid"],p["duration"]) for p in native["pages"]]
                    !=[(p["page"],p["cid"],p["duration"]) for p in item["parts"]]):
                raise ValueError("Publication metadata or page identity mismatch: "+bvid)
        receipt=folder/"media_validation.json"
        source_hash=digest(meta)
        if receipt.exists() and read(receipt)["media_sha256"]==source_hash:
            verified=read(receipt)
        else:
            if item["bvid"]!=bvid or not item["full_duration_verified"] or len(item["parts"])!=item["pages_count"]:
                raise ValueError("Metadata identity mismatch: "+bvid)
            verified=dict(bvid=bvid,author=item["author"],published_at=item["published_at"],media_sha256=source_hash,
                          parts=[inspect(part,bvid) for part in item["parts"]])
            save(receipt,verified)
        items.append(verified)
    totals={k:sum(p[k] for it in items for p in it["parts"]) for k in ("duration","samples","grids","transcript_segments")}
    result=dict(verified=bool(queue) and not missing and closed,read_back_media_and_grid_hashes=True,expected_videos=len(queue),
                verified_videos=len(items),missing=missing,totals=totals,videos=items)
    if register.get("coverage")=="observed_window_only":
        result.update(start=register["start"], end_exclusive=register["end_exclusive"],
                      inventory_sha256=digest(register_path))
    save(BASE/"media_verification_progress.json",result)
    if result["verified"]:
        if packets:
            checks=[]
            for v in queue:
                meta=read(BASE/"videos"/v["bvid"]/"media.json")
                checked=[packet_check(p) for p in meta["parts"]]
                if any(p["playback_sha256"]!=c["playback_sha256"] for p,c in zip(meta["parts"],checked)):
                    raise ValueError("Playback changed: "+v["bvid"])
                checks.append(dict(bvid=v["bvid"],parts=checked))
            save(BASE/"media_packet_verification.json",dict(verified=True,videos=checks))
        save(BASE/"media_verification.json",result)
    print(len(items),"/",len(queue),totals,flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--packets",action="store_true",help="Also check every playback packet and its timing.")
    main(parser.parse_args().packets)
