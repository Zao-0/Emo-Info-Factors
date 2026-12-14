"""Apply source-checked wording to a completed note without changing its original model receipts."""
import argparse
from pathlib import Path

from .monthly_note_review import BASE, audio_file, clock, digest, read, save


def finish(folder, pending_path, prepared):
    for name in ("reading_note.md", "evidence_refs.json", "validation_month.json"):
        save(folder / name, prepared[name])
    pending_path.unlink(missing_ok=True)


def apply(bvid):
    folder = BASE / "videos" / bvid
    edit_file = folder / "source_checked_edits.json"
    edits = read(edit_file)
    if not edits:
        return
    pending_path = folder / "source_correction_pending.json"
    prepared = read(pending_path)
    if prepared:
        finish(folder, pending_path, prepared)
    cert_path = folder / "validation_month.json"
    cert = read(cert_path)
    note_path = folder / "reading_note.md"
    refs_path = folder / "evidence_refs.json"
    if digest(note_path) != cert["note_sha256"] or digest(refs_path) != cert["refs_sha256"]:
        raise ValueError("incoming note or evidence hash mismatch")
    if cert.get("source_correction_sha256") == digest(edit_file):
        return
    if cert.get("source_correction_sha256"):
        # Reapply the complete revised correction record to the preserved model windows.
        from .monthly_note_review import process
        process(bvid, rebuild=True)
        return
    part = read(folder / "media.json")["parts"][0]
    primary = read(audio_file(bvid, part, False))["segments"]
    platform_path = Path(part["stage"]) / "transcript.json"
    platform = read(platform_path)["segments"] if platform_path.is_file() else []
    check_file = folder / "secondary_transcript_check.json"
    frames_file = folder / "targeted_visual_check" / "manifest.json"
    extra_asr = BASE / "asr_benchmark" / f"{bvid}_secondary_asr.json"
    if read(frames_file)["source_video_sha256"] != digest(part["video_path"]):
        raise ValueError("targeted images belong to a different video")
    checked_frames = read(frames_file)["frames"]
    for frame in checked_frames:
        if digest(frames_file.parent / frame["file"]) != frame["sha256"]:
            raise ValueError(f"targeted image digest: {frame['file']}")
    checks = read(check_file)["checks"]
    refs = read(refs_path)
    note = note_path.read_text("utf-8")
    for update in edits.get("wording", []):
        if note.count(update["old"]) != 1:
            raise ValueError("source wording changed since review")
        note = note.replace(update["old"], update["new"])
    for update in edits["claims"]:
        claim = refs["claims"][update["index"]]
        if claim["subject"] != update["subject"]:
            raise ValueError("source claim changed since review")
        claim["claim"] = update["claim"]
        if "attribution" in update:
            claim["attribution"] = update["attribution"]
        claim["source_checks"] = [checks[i]["topic"] for i in update["checks"]]
        claimed_frames = set(update["frames"])
        if not claimed_frames <= {f["time_seconds"] for f in checked_frames}:
            raise ValueError("unavailable targeted frame")
        claim["targeted_frames"] = [
            f"targeted_visual_check/{f['file']}" for f in checked_frames if f["time_seconds"] in update["frames"]
        ]
        for key, source in (("segments", platform), ("audio_check", primary)):
            for i in update.get("extra_"+key, []):
                if source[i] not in claim[key]:
                    claim[key].append(source[i])
    for addition in edits.get("added_claims", []):
        refs["claims"].append(dict(
            page=1, subject=addition["subject"], attribution=addition["attribution"], claim=addition["claim"],
            segments=[platform[i] for i in addition["segments"]], audio_check=[primary[i] for i in addition["audio_check"]],
            grids=addition["grids"], source_checks=[checks[i]["topic"] for i in addition["checks"]]
        ))
    refs["source_check"] = {
        "secondary_transcript_check": {"path": check_file.name, "sha256": digest(check_file)},
        "additional_transcript": {"path": str(extra_asr.relative_to(BASE)), "sha256": digest(extra_asr)},
        "targeted_visual_manifest": {"path": "targeted_visual_check/manifest.json", "sha256": digest(frames_file)},
        "recorded_wording_changes": {"path": edit_file.name, "sha256": digest(edit_file)},
    }
    note = note.replace("[逐项引文与截图编号](evidence_refs.json)",
                        "[补帧与备用转写复核](secondary_transcript_check.json) · [逐项引文与截图编号](evidence_refs.json)")
    # Stage byte-exact serialization before replacing any public file. The receipt publishes last.
    staging = folder / "source_correction_staging"
    save(staging / note_path.name, note)
    save(staging / refs_path.name, refs)
    cert.update(note_sha256=digest(staging / note_path.name), refs_sha256=digest(staging / refs_path.name),
                cited_claims=len(refs["claims"]),
                source_correction_sha256=digest(edit_file), source_corrected_at=clock())
    prepared = {note_path.name: note, refs_path.name: refs, cert_path.name: cert}
    save(pending_path, prepared)
    finish(folder, pending_path, prepared)
    (staging / note_path.name).unlink(missing_ok=True)
    (staging / refs_path.name).unlink(missing_ok=True)
    staging.rmdir()


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("bvid", nargs="+")
    for bvid in cli.parse_args().bvid:
        apply(bvid)
