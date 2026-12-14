"""Read back the November video notes, both timed texts, and the full cited still-image sequence."""
import argparse
from collections import Counter
from hashlib import file_digest
from pathlib import Path
import time

from .monthly_note_review import BASE, REVIEW_MODELS, audio_file, clock, read, save


def checksum(path):
    with Path(path).open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def check(condition, message):
    if not condition:
        raise ValueError(message)


def quote(s):
    return s["start"], s["end"], s["text"]


def verify(bvid):
    folder = BASE / "videos" / bvid
    proof = read(folder / "validation_month.json")
    media = read(folder / "media.json")
    refs = read(folder / "evidence_refs.json")
    check(bvid == media["bvid"] == proof["bvid"] == refs["bvid"], "BV identity")
    check(proof["status"] == "verified" and proof["model"] in REVIEW_MODELS and proof["reasoning_effort"] == "high", "producer")
    check(checksum(folder / "reading_note.md") == proof["note_sha256"], "note digest")
    check(checksum(folder / "evidence_refs.json") == proof["refs_sha256"], "claims digest")
    note = (folder / "reading_note.md").read_text("utf-8")
    check(media["published_at"][:10] + " " + media["published_at"][11:19] in note, "publication clock")
    sections = refs["sections"]
    claims = refs["claims"]
    check(len(claims) == proof["cited_claims"] and len(sections) == proof["sections"], "claim/section count")
    check([p["page"] for p in media["parts"]] == [s["page"] for s in proof["source_parts"]], "part identities")
    totals = Counter()
    for part, source in zip(media["parts"], proof["source_parts"]):
        n = part["page"]
        grid_file = Path(part["grid_manifest"])
        check(checksum(grid_file) == source["grid_manifest_sha256"], "grid manifest digest")
        grid = read(grid_file)
        expected_grids = grid["grids"]
        check(len(expected_grids) == part["grids"], "grid count")
        track = Path(part["audio_path"])
        check(checksum(track) == source["audio_sha256"] == part["audio_sha256"], "audio track digest")
        asr = audio_file(bvid, part, len(media["parts"]) > 1)
        check(checksum(asr) == source["local_asr_sha256"], "independent transcript digest")
        speech = read(asr)
        check(speech["source"]["sha256"] == source["audio_sha256"] and speech["bvid"] == bvid, "ASR source")
        subs = Path(part["stage"]) / "transcript.json"
        check((checksum(subs) if subs.is_file() else None) == source["platform_sha256"], "platform transcript digest")
        platform = read(subs)["segments"] if subs.exists() else []
        audio = speech["segments"]
        windows = [w for w in sections if w["page"] == n]
        check(windows and windows[0]["start"] == 0, "first visual window")
        check(abs(windows[-1]["end"] - max(part["video_seconds"],part["audio_seconds"])) <= 1.01, "last visual window")
        check(all(w["end"] == following["start"] for w, following in zip(windows, windows[1:])), "window gap")
        images = [im for w in windows for im in w["images"]]
        check([i["name"] for i in images] == [g["filename"] for g in expected_grids], "ordered full image set")
        check([i["grid"] for i in images] == list(range(1,len(images)+1)), "grid numbers")
        for im in images:
            check(checksum(grid_file.parent/im["name"]) == im["sha256"], "attached image digest")
        for w in windows:
            for key in ("short_audio_check","additional_transcript"):
                if key not in w:continue
                ref=w[key]
                path=BASE/ref["path"]
                check(checksum(path)==ref["sha256"],"additional audio digest")
                alternate=read(path)
                check(alternate["bvid"]==bvid and alternate["source"]["sha256"]==source["audio_sha256"],"additional audio identity")
            for additional in w.get("additional_visual_checks",[]):
                manifest=BASE/additional["manifest"]
                check(checksum(manifest)==additional["sha256"],"extra still manifest digest")
                details=read(manifest)
                check(details["bvid"]==bvid and details["source_video_sha256"]==checksum(part["video_path"]),"extra still source")
                for frame in additional["frames"]:
                    check(w["start"]<=frame.get("seconds",frame.get("time_seconds"))<w["end"],"extra still time")
                    check(frame in details["frames"] and checksum(manifest.parent/frame.get("image_path",frame.get("file")))==frame["sha256"],"extra still digest")
            if "supplemental_visual_check" not in w:
                continue
            additional=w["supplemental_visual_check"]
            manifest=BASE/additional["manifest"]
            check(checksum(manifest)==additional["sha256"],"additional frame manifest digest")
            details=read(manifest)
            check(details["bvid"]==bvid,"additional frame source")
            for frame in additional["frames"]:
                check(frame in details["frames"] and checksum(manifest.parent/frame.get("image_path",frame.get("file")))==frame["sha256"],"additional frame digest")
        for label, segments in (("platform",platform),("audio",audio)):
            reviewed = set()
            for w in windows:
                check(w["model"] == proof["model"] and w["reasoning_effort"] == "high", "window model")
                expected = [i for i,s in enumerate(segments) if s["start"]<w["end"] and s["end"]>w["start"]]
                actual = w[label+"_indices"]
                check(actual == expected, f"{label} window membership")
                reviewed.update(actual)
            check(reviewed == set(range(len(segments))), f"{label} omitted segments")
            totals[label+"_segments"] += len(segments)
        platform_quotes = {quote(s) for s in platform}
        audio_quotes = {quote(s) for s in audio}
        names = {im["name"] for im in images}
        for c in [c for c in claims if c["page"] == n]:
            check(bool(c["claim"].strip()) and bool(c["segments"] or c["audio_check"] or c["grids"]), "unsupported claim")
            check(all(quote(s) in platform_quotes for s in c["segments"]), "invalid platform quote")
            check(all(quote(s) in audio_quotes for s in c["audio_check"]), "invalid ASR quote")
            check(set(c["grids"]) <= names, "invalid frame citation")
        totals.update(grids=len(images), sections=len(windows), pages=1)
    check(totals["grids"] == proof["grid_count"], "overall grid count")
    if proof.get("source_correction_sha256"):
        added=refs["source_check"]
        for name,ref in added.items():
            base=BASE if name=="additional_transcript" else folder
            check(checksum(base/ref["path"])==ref["sha256"], "source correction evidence digest")
        additional=read(BASE/added["additional_transcript"]["path"])
        check(additional["bvid"]==bvid and additional["source"]["sha256"]==proof["source_parts"][0]["audio_sha256"],
              "additional transcript identity")
        linkcheck=read(folder/added["secondary_transcript_check"]["path"])
        check(linkcheck["bvid"]==bvid, "source wording check identity")
        check(proof["source_correction_sha256"]==added["recorded_wording_changes"]["sha256"], "correction digest")
        frame_manifest=folder/added["targeted_visual_manifest"]["path"]
        manifest=read(frame_manifest)
        check(manifest["source_video_sha256"]==checksum(media["parts"][0]["video_path"]), "supplemental frames source")
        for f in manifest["frames"]:
            check(f["sha256"]==checksum(frame_manifest.parent/f["file"]), "supplemental frame digest")
        frames={f"targeted_visual_check/{f['file']}" for f in manifest["frames"]}
        check(all(set(c.get("targeted_frames",[]))<=frames for c in claims), "supplemental frame citation")
        topics={c["topic"] for c in linkcheck["checks"]}
        check(all(set(c.get("source_checks",[]))<=topics for c in claims), "wording check citation")
    return dict(bvid=bvid, note_sha256=proof["note_sha256"], refs_sha256=proof["refs_sha256"],
                validation_sha256=checksum(folder/"validation_month.json"),
                published_at=media["published_at"], claims=len(claims), **totals)


def main():
    cli=argparse.ArgumentParser()
    cli.add_argument("--watch",action="store_true")
    args=cli.parse_args()
    success={};errors={}
    while True:
        queue = [v["bvid"] for v in (read(BASE/"media_queue.json") or [])]
        for bvid in queue:
            cert=BASE/"videos"/bvid/"validation_month.json"
            if not cert.exists():
                success.pop(bvid,None)
                errors.pop(bvid,None)
                continue
            if bvid in success and success[bvid]["validation_sha256"] == checksum(cert):
                continue
            try:
                success[bvid]=verify(bvid)
                errors.pop(bvid,None)
            except (ValueError,KeyError,OSError,TypeError) as exc:
                success.pop(bvid,None)
                errors[bvid]=str(exc)
        save(BASE/"review_verification.json",dict(checked_at=clock(),queue_size=len(queue),verified=len(success),items=success,errors=errors))
        if not args.watch or (queue and (BASE/"video_inventory_closed.json").is_file() and len(success)==len(queue)):
            return
        time.sleep(45)


if __name__=="__main__":
    main()
