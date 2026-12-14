"""Transcribe the complete archived Mandarin audio, with pause-aligned local SenseVoice windows."""
from __future__ import annotations
import argparse
import hashlib
import json
import msvcrt
import os
from pathlib import Path
import subprocess
import tempfile
import time
from datetime import datetime,timezone
from difflib import SequenceMatcher
import re

import numpy as np
import sherpa_onnx

ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/"data/info_scope_audit/bilibili_202611"
MODEL=ROOT/".tmp/sensevoice-int8"
FFMPEG=next(Path("C:/works/BiliNote/backend/bin").glob("*/bin/ffmpeg.exe"))
RATE=16000


def now():
    return datetime.now(timezone.utc).isoformat()


def load(p):
    return json.loads(p.read_bytes())


def save(p,obj):
    p.parent.mkdir(parents=True,exist_ok=True)
    temp=p.with_name(f".{p.name}.{os.getpid()}.tmp")
    temp.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+"\n","utf8")
    # Windows readers can briefly hold the destination open during status polling.
    for attempt in range(9):
        try:
            os.replace(temp,p)
            return
        except PermissionError:
            if os.name != "nt" or attempt == 8:
                raise
            time.sleep(min(.05 * 2**attempt, 1.))


def publish_asr(path, data):
    """Only publish the first complete transcript if the other local worker just finished."""
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.ready")
    temporary.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    try:
        try:
            os.link(temporary,path)
        except FileExistsError:
            return False
        return True
    finally:
        temporary.unlink()


def checksum(p):
    with p.open('rb') as f:return hashlib.file_digest(f,"sha256").hexdigest()


def chunks(pcm):
    """Cover every sample; put cuts at low-energy 100ms windows near a 15s target."""
    i=0
    while i<len(pcm):
        if len(pcm)-i<22*RATE:
            yield i,len(pcm)
            break
        after=i+12*RATE
        units=np.asarray(pcm[after:i+18*RATE],dtype=np.float32).reshape(-1,RATE//10)
        energy=(units*units).mean(axis=1)
        penalty=(np.arange(len(energy))/len(energy)-0.5)**2
        best=int(np.argmin(energy+penalty*max(5,float(np.percentile(energy,15))*0.05)))
        end=after+best*(RATE//10)+RATE//20
        yield i,end
        i=end


def transcribe(rec,media,part,key,threads,model_hash,cap=None):
    audio=Path(part["audio_path"])
    if checksum(audio)!=part["audio_sha256"]: raise ValueError("source audio digest mismatch")
    begin=time.monotonic()
    with tempfile.TemporaryDirectory(prefix="finml_pcm_") as tmp:
        pcm_file=Path(tmp)/"mono.s16"
        cmd=[str(FFMPEG),"-v","error","-nostdin","-i",str(audio)]
        if cap:cmd+=["-t",str(cap)]
        subprocess.run(cmd+["-ac","1","-ar",str(RATE),"-f","s16le",str(pcm_file)],check=True)
        pcm=np.memmap(pcm_file,dtype="<i2",mode="r"); seconds=len(pcm)/RATE
        target=min(cap,part["audio_seconds"]) if cap else part["audio_seconds"]
        if abs(seconds-target)>0.25:raise ValueError("decoded audio duration mismatch")
        rows=[];windows=0;prev=0
        try:
            for start,end in chunks(pcm):
                assert start==prev
                stream=rec.create_stream()
                stream.accept_waveform(RATE,np.asarray(pcm[start:end],dtype=np.float32)/32768.0)
                rec.decode_stream(stream)
                txt=stream.result.text.strip()
                if any(char.isalnum() for char in txt):
                    rows.append(dict(start=round(start/RATE,3),end=round(end/RATE,3),text=txt))
                prev=end;windows+=1
            assert prev==len(pcm)
        finally:
            del pcm
    return dict(bvid=media["bvid"],page=part["page"],source=dict(audio_path=str(audio),sha256=part["audio_sha256"]),
                engine="sherpa-onnx-sensevoice-small",model_repository="csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17",
                revision=model_hash,runtime_version=sherpa_onnx.__version__,device="cpu",compute_type="int8",cpu_threads=threads,
                language="zh",timestamps="full-coverage acoustic windows cut at quiet boundaries, not word-level alignments",
                speech_recognition_status="words_detected" if rows else "no_recognized_words",
                total_decoded_samples=int(round(seconds*RATE)),windows_processed=windows,duration=seconds,
                wall_seconds=round(time.monotonic()-begin,3),finished_at=now(),segments=rows)


def norm(s):
    return ''.join(re.findall(r'[\u3400-\u9fff0-9a-z]',s.lower()))


def benchmark(rec,threads,model_hash):
    folder=BASE/"asr_benchmark";outputs=[]
    seen=set()
    for q in load(BASE/"media_queue.json"):
        receipt=BASE/"media"/q["bvid"]/"tracks.json"
        if not receipt.exists():continue
        meta=load(receipt);part=meta["parts"][0]
        if meta["uid"] in seen:continue
        txt=Path(part["stage"])/"transcript.json"
        if not txt.is_file():continue
        seen.add(meta["uid"]);cap=65
        data=transcribe(rec,meta,part,meta["bvid"],threads,model_hash,cap=cap)
        official=load(txt)["segments"];official=[r for r in official if r["start"]<cap]
        own=''.join(s['text'] for s in data['segments'])
        ref=''.join(s['text'] for s in official)
        overlap=SequenceMatcher(None,norm(ref),norm(own),autojunk=False).ratio()
        outputs.append(dict(bvid=meta["bvid"],author=meta["author"],cap=cap,ratio=round(overlap,4),own=own,platform=ref,
                            wall_seconds=data["wall_seconds"]))
        save(folder/"sensevoice_benchmark.json",outputs)
        print(meta["author"],meta["bvid"],data["wall_seconds"],round(overlap,3),flush=True)


def work(rec,threads,model_hash):
    status=BASE/"asr_status.json"
    ran={};errors={};pid=os.getpid()
    while True:
        queue=load(BASE/"media_queue.json")
        if isinstance(queue,dict):queue=queue["items"]
        waiting=[]; completed=set(); durations={};outputs={}
        for q in queue:
            bv=q["bvid"]; receipt=BASE/"media"/bv/"tracks.json"
            if not receipt.exists():continue
            meta=load(receipt)
            for part in meta["parts"]:
                p=BASE/"videos"/bv
                if len(meta["parts"])>1:p=p/"parts"/f"p{part['page']:03d}"
                f=p/"local_asr.json"; key=p.relative_to(BASE/"videos").as_posix()
                if f.exists():
                    old=load(f)
                    if (old["source"]["sha256"]!=part["audio_sha256"] or old["bvid"]!=bv or
                            (not old["segments"] and old.get("speech_recognition_status")!="no_recognized_words")):
                        raise ValueError(f"invalid prior transcript {key}")
                    completed.add(key);durations[key]=old["duration"]
                else:waiting.append((key,meta,part,f))
            outputs[bv]=len(meta["parts"])
        n=sum(outputs.values())
        def report(active,state):
            save(status,dict(pid=pid,observed_at=now(),expected_bvids=len(queue),audio_tracks_seen=n,
                          completed_tracks=len(completed),completed_audio_seconds=round(sum(durations.values()),3),active=active,
                          available_cpu_threads=threads,completed=sorted(completed),errors=errors,state=state))
        if len(outputs)==len(queue) and len(completed)==n:
            report(None,"complete");return
        # Longer recordings need extra note-review time. Keep chronological order within each group.
        waiting.sort(key=lambda job: job[2]["audio_seconds"] <= 6000)
        report(None,"working")
        for key,meta,part,f in waiting:
            if ran.get(key,0)>time.monotonic():continue
            if f.exists():
                completed.add(key)
                durations[key] = load(f)["duration"]
                continue
            report(key,"working")
            try:
                v=transcribe(rec,meta,part,key,threads,model_hash)
                publish_asr(f,v)
                completed.add(key);durations[key]=load(f)["duration"];errors.pop(key,None)
                print(now(),key,part["audio_seconds"],v["wall_seconds"],flush=True)
            except Exception as e:
                errors[key]=repr(e);ran[key]=time.monotonic()+120;print(key,repr(e),flush=True)
            report(None,"working")
        time.sleep(5)


if __name__=="__main__":
    cli=argparse.ArgumentParser();cli.add_argument("--benchmark",action="store_true");cli.add_argument("--threads",type=int,default=3)
    args=cli.parse_args(); h=checksum(MODEL/"model.int8.onnx")
    model=sherpa_onnx.OfflineRecognizer.from_sense_voice(model=str(MODEL/"model.int8.onnx"),tokens=str(MODEL/"tokens.txt"),
              num_threads=args.threads,language="zh",use_itn=True)
    if args.benchmark:benchmark(model,args.threads,h)
    else:
        with (BASE/".asr_worker.lock").open("a+b") as lock:
            lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1);work(model,args.threads,h)
