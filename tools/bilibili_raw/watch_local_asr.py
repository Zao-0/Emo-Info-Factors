"""Continue a monthly ASR batch while the video inventory and original tracks are arriving."""
import argparse
from contextlib import contextmanager
import msvcrt
import os
from pathlib import Path
import time

from . import month_local_ctc as ctc
from .verify_monthly_audio_asr import examine


@contextmanager
def claim(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as fp:
        fp.seek(0)
        try:
            msvcrt.locking(fp.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            yield False
        else:
            try:
                yield True
            finally:
                fp.seek(0)
                msvcrt.locking(fp.fileno(), msvcrt.LK_UNLCK, 1)


def init(engine, threads):
    if engine == "gpu":
        from . import month_local_whisper_gpu as gpu
        model = gpu.genai.WhisperPipeline(str(gpu.MODEL),"GPU",CACHE_DIR=str(ctc.ROOT/".tmp/ov-asr-kernel-cache"))
        return lambda meta,part: gpu.generate(model,part,meta)
    revision = ctc.checksum(ctc.MODEL/"model.int8.onnx")
    model = ctc.sherpa_onnx.OfflineRecognizer.from_sense_voice(
        model=str(ctc.MODEL/"model.int8.onnx"), tokens=str(ctc.MODEL/"tokens.txt"),
        num_threads=threads, language="zh", use_itn=True)
    return lambda meta,part: ctc.transcribe(model,meta,part,meta["bvid"],threads,revision)


def jobs(base, reuse):
    closed = base/"video_inventory_closed.json"
    final_ids = None
    if closed.exists():
        inv = ctc.load(closed)
        if inv["closed"]:
            all_ids={r["bvid"] for r in inv["items"]}
            final_ids=set(inv.get("processing_bvids",all_ids))
            assert final_ids<=all_ids
    ready = set()
    pending = []
    for receipt in sorted((base/"media").glob("*/tracks.json")):
        meta = ctc.load(receipt)
        bv = meta["bvid"]
        if final_ids is not None and bv not in final_ids:
            continue
        complete = True
        for part in meta["parts"]:
            sub = Path(bv) if len(meta["parts"]) == 1 else Path(bv)/"parts"/f"p{part['page']:03d}"
            out = base/"videos"/sub/"local_asr.json"
            if not out.exists() and reuse:
                prior = reuse/"videos"/sub/"local_asr.json"
                if prior.exists() and ctc.load(prior)["source"]["sha256"] == part["audio_sha256"]:
                    examine(meta,part,prior)
                    out.parent.mkdir(parents=True,exist_ok=True)
                    try:
                        os.link(prior,out)
                    except FileExistsError:
                        pass
            if not out.exists():
                complete=False
                pending.append((meta,part,out))
        if complete:
            ready.add(bv)
    return pending,ready,final_ids


def run(base,engine,threads,reuse,short_first=False):
    model = None
    cooldown = {}
    errors = {}
    worker = engine + ("_short" if short_first else "")
    state = base/f"asr_{worker}_status.json"
    while True:
        pending,ready,closed = jobs(base,reuse)
        def status(active=None):
            ctc.save(state,dict(pid=os.getpid(),observed_at=ctc.now(),active=active,
                                completed_bvids=len(ready),expected=None if closed is None else len(closed),
                                errors={k:v for k,v in errors.items() if k.partition("/")[0] not in ready}))
        status()
        if closed and ready == closed:
            return
        if engine=="gpu":
            pending=[job for job in pending if 25<job[1]["audio_seconds"]<3000]
            pending.sort(key=lambda job:job[1]["audio_seconds"])
        else:
            pending.sort(key=lambda job:job[1]["audio_seconds"], reverse=not short_first)
        progressed = False
        for meta,part,out in pending:
            key = f"{meta['bvid']}/p{part['page']:03d}"
            if cooldown.get(key,0)>time.monotonic():
                continue
            with claim(out.with_name(".asr_track.lock")) as acquired:
                if not acquired or out.exists():continue
                status(key)
                try:
                    if model is None:model=init(engine,threads)
                    result=model(meta,part)
                    if not result["segments"]:
                        ctc.save(out.with_name("empty_asr_for_review.json"),result)
                        raise ValueError("no lexical output; independent review needed")
                    ctc.publish_asr(out,result)
                    errors.pop(key,None)
                    print(ctc.now(),key,len(result["segments"]),result["wall_seconds"],flush=True)
                except Exception as exc:
                    errors[key]=repr(exc)
                    cooldown[key]=time.monotonic()+240
                    print(key,repr(exc),flush=True)
                progressed=True
                break
        if not progressed:time.sleep(8)


def crosscheck(base,threads):
    report=ctc.load(base/"asr_verification.json")
    if not report["complete"]:
        raise ValueError("Complete read-back verification is required for ranking")
    ordered=sorted((r for r in report["tracks"] if r.get("normalized_character_agreement") is not None),
                   key=lambda r:r["normalized_character_agreement"])[:2]
    engines={}
    for row in ordered:
        bv=row["bvid"];n=row["page"]
        meta=ctc.load(base/"media"/bv/"tracks.json")
        part=next(p for p in meta["parts"] if p["page"]==n)
        stem=bv if len(meta["parts"])==1 else f"{bv}_p{n:03d}"
        path=base/"asr_benchmark"/f"{stem}_secondary_asr.json"
        engine="gpu" if "sensevoice" in row["model"] else "ctc"
        if path.exists():
            old=ctc.load(path)
            if old["source"]["sha256"]==row["audio_sha256"] and old["bvid"]==bv:
                continue
            raise ValueError(f"Different secondary recording exists for {bv}")
        if engine not in engines:engines[engine]=init(engine,threads)
        result=engines[engine](meta,part)
        result["primary_asr_sha256"]=row["local_asr_sha256"]
        result["primary_platform_agreement"]=row["normalized_character_agreement"]
        ctc.save(path,result)
        check=examine(meta,part,path)
        print(bv,"primary",row["normalized_character_agreement"],"secondary",check["normalized_character_agreement"],flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("base",type=Path)
    parser.add_argument("--engine",choices=("ctc","gpu","crosscheck"),required=True)
    parser.add_argument("--reuse",type=Path)
    parser.add_argument("--threads",type=int,default=3)
    parser.add_argument("--short-first",action="store_true",
                        help="Run a separate CPU worker starting with the shortest unclaimed tracks.")
    args=parser.parse_args()
    if args.short_first and args.engine!="ctc":
        parser.error("--short-first requires --engine ctc")
    base=args.base.resolve()
    base.mkdir(parents=True,exist_ok=True)
    if args.engine=="crosscheck":
        crosscheck(base,args.threads)
        raise SystemExit()
    worker=args.engine + ("_short" if args.short_first else "")
    with claim(base/f".asr_{worker}_worker.lock") as acquired:
        if not acquired:raise SystemExit("worker already active")
        run(base,args.engine,args.threads,args.reuse.resolve() if args.reuse else None,args.short_first)
