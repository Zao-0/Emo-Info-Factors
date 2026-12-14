"""Capture authorized player media and prepare the October 31 BiliNote packets."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from dataclasses import asdict
from datetime import datetime, timezone, timedelta
from hashlib import sha256
from pathlib import Path
import json
import logging
import math
import os
import subprocess
import sys

import requests

PROJECT = Path(__file__).resolve().parents[2]
BACKEND = Path("C:/works/BiliNote/backend")
BATCH = PROJECT / "data/info_scope_audit/bilibili_20261031"
sys.path[:0] = [str(BACKEND), str(PROJECT)]
os.chdir(BACKEND)
os.environ["PATH"] = str(next((BACKEND/"bin").glob("*/bin"))) + os.pathsep + os.environ["PATH"]
# BiliNote's logging retains its import-time stream until process shutdown.
quiet = open(os.devnull, "w")
with redirect_stdout(quiet):
    from app.downloaders.bilibili_subtitle import BilibiliSubtitleFetcher
    from app.services.cookie_manager import CookieConfigManager
    from app.utils.video_reader import VideoReader
from tools.bilibili_raw.subagent_notes import prepare
from tools.bilibili_raw.video_notes import write_json

T_ZONE = timezone(timedelta(hours=8))
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"


def content_hash(path):
    with path.open("rb") as stream:
        h = sha256()
        for part in iter(lambda: stream.read(1 << 20), b""):
            h.update(part)
        return h.hexdigest()


def download_track(track, path, http):
    if path.is_file():
        return
    tmp = path.with_suffix(path.suffix + ".part")
    urls = [track["baseUrl"], *(track.get("backupUrl") or [])]
    errors = []
    for url in urls:
        try:
            with http.get(url, timeout=(8, 35), stream=True) as resp:
                resp.raise_for_status()
                with tmp.open("wb") as f:
                    for part in resp.iter_content(1024*1024):
                        f.write(part)
                if resp.headers.get("Content-Length") and tmp.stat().st_size != int(resp.headers["Content-Length"]):
                    raise ValueError("incomplete CDN transfer")
            os.replace(tmp, path)
            return
        except Exception as error:
            errors.append(type(error).__name__)
    raise ValueError("CDN media transfer " + "/".join(errors))


def api(session, endpoint, params, credential):
    r = session.get("https://api.bilibili.com"+endpoint, params=params, headers={"Cookie":credential},timeout=(10,30))
    r.raise_for_status()
    data = r.json()
    if data["code"] != 0:
        raise ValueError(f"API {endpoint} {data['code']}")
    return data["data"]


def capture(bvid):
    out = BATCH/"videos"/bvid
    raw = BATCH/"media"/bvid
    raw.mkdir(parents=True,exist_ok=True)
    stage = raw/"notes/oct31"
    stage.mkdir(parents=True,exist_ok=True)
    url = "https://www.bilibili.com/video/"+bvid
    s=requests.Session()
    s.headers.update({"User-Agent":UA,"Referer":url})
    cookie = CookieConfigManager().get("bilibili") or ""
    view = api(s,"/x/web-interface/view",{"bvid":bvid},cookie)
    date = datetime.fromtimestamp(view["pubdate"],T_ZONE)
    if date.date().isoformat() != "2026-10-31" or view["bvid"] != bvid or len(view["pages"]) != 1:
        raise ValueError("Publication date, identity or page count needs review")
    meta = dict(bvid=bvid,uid=view["owner"]["mid"], author=view["owner"]["name"],title=view["title"],
                published_at=date.isoformat(),pubdate=view["pubdate"],cid=view["cid"],duration=view["duration"],url=url,
                observed_at=datetime.now(T_ZONE).isoformat())
    write_json(raw/"video.json",meta)
    play = api(s,"/x/player/playurl",{"bvid":bvid,"cid":view["cid"],"qn":64,"fnval":16,"fourk":1},cookie)
    dash = play.get("dash") or {}
    if play.get("is_preview") or not dash.get("video") or not dash.get("audio"):
        raise ValueError("Full authorized DASH media not available")
    if abs(play["timelength"]/1000-view["duration"])>3:
        raise ValueError("Player supplies partial duration")
    vt=min(dash["video"],key=lambda t:(abs(t["id"]-64),t["codecid"]!=7,t["bandwidth"]))
    at=max(dash["audio"],key=lambda t:t["bandwidth"])
    video, audio = raw/"video.mp4",raw/"audio.m4a"
    download_track(vt,video,s); download_track(at,audio,s)
    def duration(p):
        return float(subprocess.check_output(["ffprobe","-v","error","-of","default=nw=1:nk=1","-show_entries","format=duration",str(p)], text=True))
    av_durations = [duration(p) for p in (video,audio)]
    if any(abs(d-view["duration"])>3 for d in av_durations):
        raise ValueError("Audio/video duration disagrees with publication metadata")
    print("tracks",bvid,av_durations,flush=True)
    text_path=stage/"transcript.json"
    if not text_path.exists():
        t=BilibiliSubtitleFetcher().fetch_subtitles(url)
        if t and t.segments:
            write_json(text_path,asdict(t))
    visual = stage/"visual_evidence"; grid_dir=visual/"grids"
    index = grid_dir/"grid_manifest.json"
    if not index.exists():
        reader=VideoReader(str(video),grid_size=(2,2),frame_interval=6,dedupe_enabled=False,
                     font_path=str(BACKEND/"fonts/arial.ttf"),frame_dir=str(visual/"frames"),grid_dir=str(grid_dir),grid_window_seconds=240)
        reader.run()
    idx=json.loads(index.read_bytes())
    samples=[t for g in idx["grids"] for t in g["frame_timestamps"]]
    if samples!=list(range(0,math.ceil(av_durations[0]),6)):
        raise ValueError("Incomplete frame sampling")
    tag="oct31-"+bvid
    write_json(stage/"request.json",dict(video_url=url,task_id=tag))
    write_json(visual/"evidence.json",dict(task_id=tag,grid_count=len(idx["grids"]),
                 grids=[dict(path="grids/"+g["filename"],sha256=content_hash(grid_dir/g["filename"])) for g in idx["grids"]]))
    receipt=dict(**meta,video_path=str(video),audio_path=str(audio),video_sha256=content_hash(video),audio_sha256=content_hash(audio),
              video_seconds=av_durations[0],audio_seconds=av_durations[1],sampling_interval=6,samples=len(samples),grids=len(idx["grids"]),
              last_sample_seconds=samples[-1],grid_manifest=str(index),play_format="official_authorized_DASH",full_duration_verified=True)
    if text_path.exists():
        prepare(stage,out)
        receipt["timed_text_source"]="bilibili_player_api"
        receipt["transcript_segments"]=len(json.loads(text_path.read_bytes())["segments"])
    else:
        receipt["timed_text_source"]="local_transcription_pending"
    write_json(out/"media.json",receipt)
    print("READY",bvid,receipt["timed_text_source"],len(samples),len(idx["grids"]),flush=True)


def run(bvid):
    try:
        capture(bvid)
    except Exception as error:
        safe = str(error) if isinstance(error,ValueError) and "http" not in str(error).lower() else type(error).__name__
        write_json(BATCH/"media"/bvid/"attempt.json",dict(bvid=bvid,status="incomplete",detail=safe,at=datetime.now(T_ZONE).isoformat()))
        print("INCOMPLETE",bvid,safe,flush=True)


if __name__=="__main__":
    logging.getLogger().setLevel(logging.ERROR)
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(run,sys.argv[1:]))
