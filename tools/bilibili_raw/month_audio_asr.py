"""Resume a local Whisper transcription batch as complete audio tracks become available."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
import msvcrt
import os
from pathlib import Path
import time

from faster_whisper import WhisperModel


def read(path):
    return json.loads(path.read_bytes())


def publish(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp, path)


def stamp():
    return datetime.now(timezone.utc).isoformat()


def digest(path):
    h = sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def transcribe(model, audio, output, revision, key, threads):
    before = audio.stat()
    audio_hash = digest(audio)
    if output.exists():
        old = read(output)
        if old["source"]["sha256"] == audio_hash and old["bvid"] == key.parts[0] and old["segments"]:
            return old
        raise ValueError(f"Published transcript and audio disagree for {key}")
    started = time.monotonic()
    rows, info = model.transcribe(str(audio), language="zh", task="transcribe", beam_size=1,
                                  temperature=0.0, condition_on_previous_text=True)
    segments = [dict(start=r.start, end=r.end, text=r.text) for r in rows if r.text.strip()]
    if not segments or any(not (0 <= r["start"] < r["end"] <= info.duration + 1) for r in segments):
        raise ValueError("Local ASR produced empty or invalid time intervals")
    after = audio.stat()
    if (after.st_size, after.st_mtime_ns) != (before.st_size, before.st_mtime_ns):
        raise ValueError("Audio file changed during transcription")
    result = dict(bvid=key.parts[0], source=dict(audio_path=str(audio),sha256=audio_hash),
                  engine="faster-whisper-medium",revision=revision,device="cpu",compute_type="int8",
                  beam_size=1,language="zh",duration=info.duration,finished_at=stamp(),
                  wall_seconds=round(time.monotonic()-started, 2), cpu_threads=threads,
                  segments=segments)
    if len(key.parts)>1:
        result["part_id"] = key.name
    publish(output, result)
    return result


def run(base, args):
    cache = Path("C:/works/BiliNote/backend/models/whisper/models--Systran--faster-whisper-medium")
    revision = (cache/"refs/main").read_text().strip()
    model = WhisperModel(str(cache/"snapshots"/revision),device="cpu",compute_type="int8",
                         cpu_threads=args.threads,local_files_only=True)
    status_path = base/"asr_status.json"
    seen = {}
    errors = {}
    attempts = {}
    while True:
        queue = read(base/"media_queue.json")
        ids = [row["bvid"] for row in queue]
        rank = {b:i for i,b in enumerate(ids)}
        paths = [*base.glob("media/*/audio.m4a"), *base.glob("media/*/parts/*/audio.m4a")]
        paths.sort(key=lambda p:rank.get(p.relative_to(base/"media").parts[0],len(rank)))
        def state(active=None):
            publish(status_path,dict(pid=os.getpid(),observed_at=stamp(),expected_bvids=len(ids),
                                     audio_tracks_seen=len(paths),completed_tracks=len(seen),
                                     completed_audio_seconds=round(sum(seen.values()),2),active=active,
                                     available_cpu_threads=args.threads,completed=sorted(seen),errors=errors))
        for audio in paths:
            key = audio.parent.relative_to(base/"media"); name = key.as_posix()
            if key.parts[0] not in rank or name in seen or attempts.get(name,0)>time.monotonic():
                continue
            state(name)
            try:
                data=transcribe(model,audio,base/"videos"/key/"local_asr.json",revision,key,args.threads)
                seen[name]=data["duration"]
                errors.pop(name,None)
                print(stamp(),name,"seconds",round(data["duration"],1),"segments",len(data["segments"]),flush=True)
            except Exception as exc:
                errors[name]=f"{type(exc).__name__}: {str(exc)[:350]}"
                attempts[name]=time.monotonic()+120
                print(stamp(),name,errors[name],flush=True)
            state()
        state()
        if args.once:
            return
        time.sleep(8)


if __name__ == "__main__":
    p=argparse.ArgumentParser()
    p.add_argument("batch",type=Path)
    p.add_argument("--threads",type=int,default=4)
    p.add_argument("--once",action="store_true")
    args=p.parse_args()
    base=args.batch.resolve()
    base.mkdir(parents=True,exist_ok=True)
    with (base/".asr_worker.lock").open("a+b") as guard:
        guard.seek(0)
        msvcrt.locking(guard.fileno(),msvcrt.LK_NBLCK,1)
        run(base,args)
