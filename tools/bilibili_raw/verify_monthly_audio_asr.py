"""Verify the November local ASR archive against source audio and available subtitle text."""
from collections import Counter
import ctypes
from pathlib import Path
from statistics import median
import subprocess
import time

from rapidfuzz.fuzz import ratio

from .month_local_ctc import BASE, checksum, load, now, publish_asr, save


def normalized(text):
    if not text:
        return ""
    api = ctypes.windll.kernel32.LCMapStringEx
    dst = ctypes.create_unicode_buffer(len(text)*2+2)
    size = api("zh-CN", 0x02000000, text, -1, dst, len(dst), None, None, 0)
    if size == 0:
        raise ctypes.WinError()
    return "".join(char for char in dst.value.casefold() if char.isalnum())


def examine(meta,part,path):
    bv = meta["bvid"]
    local = load(path)
    expected_hash = checksum(Path(part["audio_path"]))
    if expected_hash != part["audio_sha256"] or local["source"]["sha256"] != expected_hash:
        raise ValueError("Audio SHA-256 mismatch")
    if local["bvid"] != bv or local.get("page",1) != part["page"]:
        raise ValueError("BV/page mismatch")
    duration = local["duration"]
    if abs(duration-part["audio_seconds"]) > 0.25:
        raise ValueError("Decoded duration mismatch")
    if "total_decoded_samples" in local and abs(local["total_decoded_samples"]/16000-duration) > .001:
        raise ValueError("Decoded sample count mismatch")
    segments = local["segments"]
    last = -1
    lexical_count = 0
    for segment in segments:
        a,b = segment["start"],segment["end"]
        if not (0 <= a < b <= duration + 0.25 and a >= last):
            raise ValueError(f"Invalid segment bounds {a} to {b} after {last}, audio ends {duration}")
        last = a
        lexical_count += any(c.isalnum() for c in segment["text"])
    if lexical_count == 0 and local.get("reliable_utterance_status") != "no_reliable_words":
        raise ValueError("No lexical content and no independent short-file check")
    summary = dict(bvid=bv, page=part["page"], author=meta["author"], audio_sha256=expected_hash,
                   local_asr_path=str(path), local_asr_sha256=checksum(path), duration_seconds=duration,
                   model=local["engine"], segments=len(segments), lexical_segments=lexical_count,
                   speech_status="words_detected" if lexical_count else "no_reliable_words")
    caption = Path(part["stage"])/"transcript.json"
    if caption.is_file():
        plat = normalized("".join(s["text"] for s in load(caption)["segments"]))
        own = normalized("".join(s["text"] for s in segments))
        summary.update(platform_transcript_sha256=checksum(caption),
                       platform_characters=len(plat), local_characters=len(own),
                       normalized_character_agreement=round(ratio(plat, own)/100,4) if plat else None)
    return summary


def main(base=BASE,final_allowed=True):
    queue = load(base/"media_queue.json")
    inventory=base/"video_inventory_closed.json"
    inventory_exceptions={}
    expected={q["bvid"] for q in queue}
    total=len(queue)
    if inventory.exists():
        closed=load(inventory)
        items={r["bvid"]:r for r in closed["items"]}
        total=len(items)
        approved=set(closed.get("processing_bvids",items))
        assert approved<=set(items)
        final_allowed=final_allowed and closed["closed"] and expected==approved
        inventory_exceptions={k:items[k] for k in items if k not in approved}
    pending, errors, rows = [],{},[]
    if len(queue) != len({q['bvid'] for q in queue}):
        raise ValueError("Duplicate BV in media queue")
    for q in queue:
        bv = q["bvid"]
        receipt = base/"media"/bv/"tracks.json"
        if not receipt.is_file():
            pending.append(bv)
            continue
        meta = load(receipt)
        if meta["pages_count"] != len(meta["parts"]) or meta["pages_count"] != q["pages_count"]:
            errors[bv] = "Incomplete media pages"
            continue
        for part in meta["parts"]:
            folder = base/"videos"/bv
            if len(meta["parts"])>1:
                folder = folder/"parts"/f"p{part['page']:03d}"
            path = folder/"local_asr.json"
            if not path.exists():
                pending.append(f"{bv}/p{part['page']:03d}")
                continue
            try:
                rows.append(examine(meta,part,path))
            except Exception as e:
                errors[f"{bv}/p{part['page']:03d}"] = str(e)
    matches = [(r["normalized_character_agreement"],r["bvid"]) for r in rows
               if r.get("normalized_character_agreement") is not None]
    similarity = None
    if matches:
        similarity = dict(tracks=len(matches),minimum=min(matches)[0],median=median(s for s,_ in matches),
                          lowest_ten=[dict(bvid=bv,ratio=s) for s,bv in sorted(matches)[:10]])
    summary = dict(observed_at=now(),expected_bvids=len(queue),verified_tracks=len(rows),
                   total_inventory_bvids=total,source_exceptions=inventory_exceptions,
                   verified_bvids=len({r["bvid"] for r in rows}),engine_counts=dict(Counter(r["model"] for r in rows)),
                   speech_counts=dict(Counter(r["speech_status"] for r in rows)),
                   total_audio_seconds=round(sum(r["duration_seconds"] for r in rows),3),
                   total_segments=sum(r["segments"] for r in rows),errors=errors,pending=pending,
                   comparison_to_platform=similarity,
                   normalized_character_agreement_metric="Whole-source lexical LCS ratio to platform text after simplified Chinese conversion; corroboration only, not an accuracy estimate.",
                   complete=bool(queue) and final_allowed and not(errors or pending),tracks=rows)
    name = "asr_verification"+("" if summary["complete"] else "_progress")+".json"
    save(base/name,summary)
    print(name,summary["verified_tracks"],len(pending),len(errors),errors)
    return summary


def check_speech(base):
    for path in base.glob("videos/**/empty_asr_for_review.json"):
        dest=path.with_name("local_asr.json")
        if dest.exists():
            continue
        candidate=load(path)
        out=base/"asr_benchmark"/(candidate["bvid"]+f"_p{candidate['page']:03d}_short_audio.json")
        if not out.exists():
            subprocess.run(["C:/works/BiliNote/.venv/Scripts/python.exe","-X","utf8","-m",
                "tools.bilibili_raw.audio_speech_check",str(path),str(out)],check=True)
        decision=load(out)
        assert decision["source_audio_sha256"]==candidate["source"]["sha256"]
        if decision["reliable_utterance_status"]=="no_reliable_words":
            candidate.update(reliable_utterance_status="no_reliable_words",secondary_detection_path=str(out),
                             review=decision["decision"])
            publish_asr(dest,candidate)


def watch(base):
    last=None
    while True:
        check_speech(base)
        final=base/"video_inventory_closed.json"
        if final.exists():
            inv=load(final)
            ids=set(inv.get("processing_bvids",[x["bvid"] for x in inv["items"]]))
            queue=load(base/"media_queue.json")
            if inv["closed"] and set(x["bvid"] for x in queue)==ids and all("pages_count" in x for x in queue):
                audios=sorted(base.glob("videos/**/local_asr.json"))
                packages=sorted(base.glob("videos/*/media.json"))
                sig=(len(audios),len(packages),sum(x.stat().st_mtime_ns for x in audios))
                if sig!=last:
                    last=sig
                    summary=main(base,final_allowed=len(packages)==len(ids))
                    if summary["complete"] and len(packages)==len(ids):
                        return
        time.sleep(30)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", type=Path, default=BASE)
    parser.add_argument("--watch",action="store_true")
    args=parser.parse_args()
    if args.watch:watch(args.base.resolve())
    else:main(args.base.resolve())
