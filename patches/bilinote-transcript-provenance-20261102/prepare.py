"""Prepare isolated copies and a patch; never write into the BiliNote checkout."""
from datetime import datetime, timezone
import difflib
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
FINML = HERE.parents[1]
BILINOTE = Path("C:/works/BiliNote")
TARGETS = ["backend/app/services/note.py", "backend/app/routers/note.py"]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError("Patch anchor must occur exactly once: " + old[:100])
    return text.replace(old, new, 1)


def main():
    audit_path = HERE / "preparation.json"
    if audit_path.exists():
        raise SystemExit("Preparation already exists; preserve this evidence instead of overwriting it.")
    changed, patch = [], []
    for relative in TARGETS:
        source = BILINOTE / relative
        original = source.read_bytes()
        before = original.decode("utf-8").replace("\r\n", "\n")
        if relative.endswith("services/note.py"):
            after = replace_once(before,
                '                        segments=segments,\n                    )',
                '                        segments=segments,\n                        raw=data.get("raw") if isinstance(data.get("raw"), dict) else None,\n                    )')
            for language in ('data.get("language")', 'data["language"]'):
                old = f'return TranscriptResult(language={language}, full_text=data["full_text"], segments=segments)'
                new = f'return TranscriptResult(language={language}, full_text=data["full_text"], segments=segments,\n                    raw=data.get("raw") if isinstance(data.get("raw"), dict) else None)'
                after = replace_once(after, old, new)
        else:
            after = replace_once(before,
                '        "segments": cleaned_segments,\n    }\n\n    os.makedirs(NOTE_OUTPUT_DIR, exist_ok=True)',
                '        "segments": cleaned_segments,\n    }\n    # Preserve explicit JSON provenance without inventing a source for older clients.\n    raw = transcript.get("raw")\n    if isinstance(raw, dict):\n        json.dumps(raw, allow_nan=False)  # Validate before opening the cache for writing.\n        payload["raw"] = raw\n\n    os.makedirs(NOTE_OUTPUT_DIR, exist_ok=True)')
        backup = HERE / "original" / relative
        staged = HERE / "staged" / relative
        backup.parent.mkdir(parents=True, exist_ok=True)
        staged.parent.mkdir(parents=True, exist_ok=True)
        backup.write_bytes(original)
        staged.write_bytes(after.encode("utf-8"))
        patch.extend(difflib.unified_diff(before.splitlines(keepends=True), after.splitlines(keepends=True),
            fromfile="a/" + relative, tofile="b/" + relative))
        changed.append({"relative_path": relative, "source_path": str(source),
            "original_sha256": sha(source), "staged_sha256": sha(staged)})
    # Small, dependency-free data classes used by the offline behavioral tests.
    relative = "backend/app/models/transcriber_model.py"
    source = BILINOTE / relative
    support = HERE / "support" / relative
    support.parent.mkdir(parents=True, exist_ok=True)
    support.write_bytes(source.read_bytes())
    protected = set(BILINOTE.glob("backend/config/*.json"))
    protected.update([BILINOTE / ".env", BILINOTE / relative])
    protected.update(BILINOTE / p for p in TARGETS)
    protected.update((BILINOTE / "backend/note_results").glob("*_transcript.json"))
    raw_root = FINML / "data/raw_kol/bilibili"
    for name in ("request.json", "transcript.json"):
        protected.update(raw_root.rglob(name))
    protected.update((raw_root / "batches/seven_20261102_7d").glob("video_comparison*_plan.json"))
    protected.update(FINML / "tools/bilibili_raw" / name for name in ("video_notes.py", "batch_video.py"))
    records = [{"path": str(path), "sha256": sha(path)} for path in sorted(protected) if path.is_file()]
    (HERE / "transcript-provenance.patch").write_text("".join(patch), encoding="utf-8", newline="\n")
    audit_path.write_text(json.dumps({
        "prepared_at": datetime.now(timezone.utc).isoformat(), "status": "prepared_not_applied",
        "source_root": str(BILINOTE), "files": changed, "protected_files": records,
        "support_file": {"path": str(source), "sha256": sha(source)},
        "protections": ["No runtime files modified", "No restart or API request", "No model download",
            "No force_asr or subtitle-priority change", "No existing transcript or LLM input changed",
            "No source inference for records without valid raw metadata"],
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"staged_files": len(changed), "protected_files": len(records), "status": "prepared_not_applied"}))


if __name__ == "__main__":
    main()
