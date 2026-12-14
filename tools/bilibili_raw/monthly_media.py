"""Download and verify Bilibili player materials for the monthly publication register."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
import argparse
import hashlib
import json
import logging
import math
import os
import re
import shutil
import subprocess
import time

import av
import requests

from .oct31_media import (BACKEND, PROJECT, T_ZONE, UA, BilibiliSubtitleFetcher,
                          CookieConfigManager, VideoReader, api, content_hash,
                          download_track, prepare, write_json)


MONTH = os.environ.get("FINML_BILI_MEDIA_MONTH","2026-11")
MONTH_NAMES = {"2026-10":"october", "2026-11":"november", "2026-12":"december"}
if MONTH not in MONTH_NAMES:
    raise ValueError("Unsupported archive month")
BASE = PROJECT / ("data/info_scope_audit/bilibili_"+MONTH.replace("-",""))
ALLOWED_UIDS = {1039025435,731771,1372241958,2137589551,476737284}


def probe(file):
    return json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-show_format",
        "-of", "json", str(file)], encoding="utf-8"))


def resume_large_video(track, path, session, workers):
    """Use authorized CDN ranges only when a whole-object checksum is available."""
    partial = path.with_suffix(path.suffix+".part")
    if path.exists() or workers < 2:
        return
    mirrors = []
    for url in [track["baseUrl"], *(track.get("backupUrl") or [])]:
        try:
            with session.get(url, headers={"Range":"bytes=0-0"}, timeout=(6,12), stream=True) as r:
                match = re.fullmatch(r"bytes 0-0/(\d+)", r.headers.get("Content-Range",""))
                tag = r.headers.get("ETag","").strip('"').lower()
                if r.status_code == 206 and match and re.fullmatch("[0-9a-f]{32}",tag):
                    mirrors.append((url, int(match[1]), tag))
        except requests.RequestException:
            continue
    if not mirrors:
        return
    _, size, digest = mirrors[0]
    if size < 96*1024*1024:
        return
    urls = [url for url,n,h in mirrors if (n,h)==(size,digest)]
    staged = partial.with_suffix(".ranged")
    start = partial.stat().st_size if partial.exists() else 0
    if start > size:
        return
    if start:
        shutil.copyfile(partial,staged)
    else:
        staged.write_bytes(b"")
    step = 12*1024*1024

    def fetch(offset):
        end = min(offset+step,size)-1
        for attempt in range(4):
            url = urls[(offset//step+attempt)%len(urls)]
            try:
                with requests.get(url,headers={**session.headers,"Range":f"bytes={offset}-{end}"},
                                  stream=True,timeout=(10,35)) as response:
                    if (response.status_code!=206
                            or response.headers.get("Content-Range")!=f"bytes {offset}-{end}/{size}"
                            or response.headers.get("ETag","").strip('"').lower()!=digest):
                        continue
                    with staged.open("r+b") as out:
                        out.seek(offset)
                        for data in response.iter_content(1024*1024):
                            out.write(data)
                        if out.tell()==end+1:
                            return
            except requests.RequestException:
                continue
        raise ValueError("Incomplete CDN range")

    with ThreadPoolExecutor(min(workers,6)) as pool:
        list(pool.map(fetch,range(start,size,step)))
    with staged.open("rb") as data:
        # An ETag is not guaranteed to be MD5. Only promote if the bytes prove it.
        if staged.stat().st_size!=size or hashlib.file_digest(data,"md5").hexdigest()!=digest:
            return
    os.replace(staged,partial)
    os.replace(partial,path)


def grab_subtitles(session, cookie, bvid, cid, page, dest):
    if dest.exists():
        return
    tracks = api(session,"/x/player/wbi/v2",{"bvid":bvid,"cid":cid},cookie)
    fetcher = BilibiliSubtitleFetcher()
    track = fetcher._pick((tracks.get("subtitle") or {}).get("subtitles",[]))
    if not track or not track.get("subtitle_url"):
        return
    response = session.get(fetcher._normalize_url(track["subtitle_url"]), timeout=(10,35))
    response.raise_for_status()
    body = response.json()["body"]
    segs = [dict(start=float(s["from"]),end=float(s["to"]),text=s["content"].strip()) for s in body
            if s.get("content","").strip() and float(s["to"])>float(s["from"])]
    if not segs:
        return
    language = track["lan"]
    write_json(dest,dict(language=language,full_text=" ".join(s["text"] for s in segs),segments=segs,
         raw=dict(source="bilibili_player_api",bvid=bvid,cid=cid,p=page,lan=language,ai_type=track.get("ai_type"))))


def tracks(bvid):
    raw = BASE/"media"/bvid
    manifest = raw/"tracks.json"
    if manifest.exists():
        return json.loads(manifest.read_bytes())
    session = requests.Session()
    url = "https://www.bilibili.com/video/"+bvid
    session.headers.update({"User-Agent":UA,"Referer":url})
    cookie = CookieConfigManager().get("bilibili") or ""
    view = api(session,"/x/web-interface/view",{"bvid":bvid},cookie)
    dt = datetime.fromtimestamp(view["pubdate"],T_ZONE)
    if dt.strftime("%Y-%m")!=MONTH or view["bvid"]!=bvid or int(view["owner"]["mid"]) not in ALLOWED_UIDS:
        raise ValueError("Video identity, owner or date mismatch")
    pages = view["pages"]
    if not pages:
        raise ValueError("Empty page list")
    info = dict(bvid=bvid,uid=view["owner"]["mid"],author=view["owner"]["name"],title=view["title"],
          url=url,pubdate=view["pubdate"],published_at=dt.isoformat(),duration=view["duration"],
          pages_count=len(pages),observed_at=datetime.now(T_ZONE).isoformat())
    write_json(raw/"video.json",info)
    all_parts=[]
    for pg in pages:
        n,cid,duration = pg["page"],pg["cid"],pg["duration"]
        folder=raw if len(pages)==1 else raw/"parts"/f"p{n:03d}"
        stage=folder/"notes/month"
        stage.mkdir(parents=True,exist_ok=True)
        play=api(session,"/x/player/playurl",{"bvid":bvid,"cid":cid,"qn":64,"fnval":16,"fourk":1},cookie)
        dash=play.get("dash") or {}
        if play.get("is_preview") or not dash.get("video") or not dash.get("audio"):
            raise ValueError("Full authorized DASH unavailable")
        if abs(play["timelength"]/1000-duration)>3:
            raise ValueError("Player returned partial duration")
        video,audio=folder/"video.mp4",folder/"audio.m4a"
        download_track(max(dash["audio"],key=lambda x:x["bandwidth"]),audio,session)
        selected=min(dash["video"],key=lambda x:(abs(x["id"]-64),x["codecid"]!=7,x["bandwidth"]))
        workers=int(os.environ.get("FINML_BILI_RANGE_WORKERS","1"))
        if duration>=1800 and workers>1:
            try:
                resume_large_video(selected,video,session,workers)
            except (ValueError,requests.RequestException):
                pass
        download_track(selected,video,session)
        mux=folder/"playback.mp4"
        if not mux.exists():
            temp=folder/"playback.part.mp4"
            subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-nostdin","-y","-i",str(video),"-i",str(audio),
                            "-map","0:v:0","-map","1:a:0","-c","copy","-movflags","+faststart",str(temp)],check=True)
            os.replace(temp,mux)
        streams=probe(mux)["streams"]
        timed={s["codec_type"]:float(s["duration"]) for s in streams}
        if len(streams)!=2 or set(timed)!={"video","audio"} or any(abs(x-duration)>3 for x in timed.values()):
            raise ValueError("Mux stream validation failed")
        grab_subtitles(session,cookie,bvid,cid,n,stage/"transcript.json")
        part=dict(page=n,cid=cid,part=pg.get("part"),duration=duration,video_path=str(video),
            video_sha256=content_hash(video),audio_path=str(audio),audio_sha256=content_hash(audio),
            playback_path=str(mux),playback_sha256=content_hash(mux),audio_seconds=timed["audio"],
            video_seconds=timed["video"],stage=str(stage))
        all_parts.append(part)
    receipt=dict(**info,parts=all_parts)
    write_json(manifest,receipt)
    return receipt


def grids(video,stage):
    visual=stage/"visual_evidence"
    folder=visual/"grids"
    index=folder/"grid_manifest.json"
    if index.exists():
        return json.loads(index.read_bytes())
    frames=visual/"frames"
    frames.mkdir(parents=True,exist_ok=True)
    reader=VideoReader(str(video),grid_size=(2,2),frame_interval=6,dedupe_enabled=False,
          font_path=str(BACKEND/"fonts/arial.ttf"),frame_dir=str(frames),grid_dir=str(folder),grid_window_seconds=240)
    duration=float(probe(video)["format"]["duration"])
    stamps=list(range(0,math.ceil(duration),6))
    with av.open(str(video)) as container:
        stream=container.streams.video[0]
        stream.codec_context.thread_count=2
        width,height=stream.codec_context.width,stream.codec_context.height
        reader.preserve_aspect_ratio=height>width
        if reader.preserve_aspect_ratio:
            reader.unit_width,reader.unit_height=reader.unit_height,reader.unit_width
        for ts in stamps:
            target=frames/("frame_"+reader.format_time(ts)+".jpg")
            if target.is_file():
                continue
            container.seek(int(ts/stream.time_base),stream=stream,backward=True)
            frame=None
            for frame in container.decode(stream):
                if frame.time is not None and frame.time+1e-5>=ts:
                    break
            if frame is None or abs(frame.time-ts)>0.25:
                raise ValueError(f"Missing frame at {ts}")
            temp=target.with_suffix(".part.jpg")
            frame.to_image().convert("RGB").save(temp,quality=95)
            os.replace(temp,target)
    entries=[]
    for n,paths in enumerate(reader.group_images(),1):
        path=reader.concat_images(paths,f"grid_{n}")
        times=[int(reader.extract_time_from_filename(Path(p).name)) for p in paths]
        entries.append(dict(filename=Path(path).name,start=times[0],end=times[-1],frame_timestamps=times))
    if [t for g in entries for t in g["frame_timestamps"]]!=stamps:
        raise ValueError("Sampling gaps")
    report=dict(schema_version=1,status="complete",duration_seconds=duration,frame_interval_seconds=6,
       grid_window_seconds=240,grid_size=[2,2],unit_size=[reader.unit_width,reader.unit_height],
       source_video_size=[width,height],aspect_ratio_preserved=reader.preserve_aspect_ratio,
       dedupe_enabled=False,sampling_timestamps=stamps,deduplicated_timestamps=[],grids=entries)
    write_json(index,report)
    return report


def visual_packet(bvid):
    raw=BASE/"media"/bvid
    out=BASE/"videos"/bvid
    track=json.loads((raw/"tracks.json").read_bytes())
    parts=[]
    for part in track["parts"]:
        stage=Path(part["stage"])
        visual=stage/"visual_evidence"; index=visual/"grids/grid_manifest.json"
        grid=grids(Path(part["video_path"]),stage)
        tag=f"{MONTH_NAMES[MONTH]}-{bvid}-p{part['page']}"
        write_json(stage/"request.json",dict(video_url=track["url"],task_id=tag))
        write_json(visual/"evidence.json",dict(task_id=tag,grid_count=len(grid["grids"]),grids=[
           dict(path="grids/"+g["filename"],sha256=content_hash(visual/"grids"/g["filename"])) for g in grid["grids"]]))
        package=out if track["pages_count"]==1 else out/"parts"/f"p{part['page']:03d}"
        text=stage/"transcript.json"
        if text.exists() and track["pages_count"]==1:
            prepare(stage,package)
        file_info=dict(**part,sampling_interval=6,samples=len(grid["sampling_timestamps"]),
          grids=len(grid["grids"]),last_sample_seconds=grid["sampling_timestamps"][-1],grid_manifest=str(index),
          timed_text_source=("bilibili_player_api" if text.exists() else "platform_subtitle_unavailable"),
          transcript_segments=(len(json.loads(text.read_bytes())["segments"]) if text.exists() else 0))
        parts.append(file_info)
    common={k:v for k,v in track.items() if k!="parts"}
    if len(parts)==1:
        common.update(parts[0])
    write_json(out/"media.json",dict(**common,parts=parts,full_duration_verified=True,play_format="official_authorized_DASH"))


def work(stage,bvid):
    root=BASE/"media"/bvid
    target=root/"tracks.json" if stage=="tracks" else BASE/"videos"/bvid/"media.json"
    if target.exists():
        return
    try:
        (tracks if stage=="tracks" else visual_packet)(bvid)
        print("READY",stage,bvid,flush=True)
    except Exception as e:
        reason=str(e) if isinstance(e,ValueError) and "http" not in str(e).lower() else type(e).__name__
        write_json(root/(stage+"_attempt.json"),dict(bvid=bvid,stage=stage,detail=reason,at=datetime.now(T_ZONE).isoformat()))
        print("INCOMPLETE",stage,bvid,reason,flush=True)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("stage",choices=["tracks","visual"])
    parser.add_argument("--workers",type=int,default=2)
    parser.add_argument("--watch",action="store_true")
    args=parser.parse_args()
    logging.disable(logging.INFO)
    with ThreadPoolExecutor(args.workers) as pool:
        pending={}
        while True:
            ids=[v["bvid"] for v in json.loads((BASE/"media_queue.json").read_bytes())]
            for b,future in list(pending.items()):
                if future.done():
                    future.result()
                    del pending[b]
            def complete(b):
                return (BASE/"media"/b/"tracks.json" if args.stage=="tracks" else BASE/"videos"/b/"media.json").exists()
            for b in ids:
                if b in pending or complete(b):
                    continue
                if args.stage=="visual" and not (BASE/"media"/b/"tracks.json").exists():
                    continue
                pending[b]=pool.submit(work,args.stage,b)
            if not args.watch or ((BASE/"video_inventory_closed.json").exists() and all(complete(b) for b in ids)):
                for future in pending.values():
                    future.result()
                return
            time.sleep(15)


if __name__=="__main__":
    main()
