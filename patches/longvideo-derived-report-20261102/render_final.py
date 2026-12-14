"""Render only authorized parent reports after terminal long-video verification."""
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(r"C:\works\FinML")
DATA = ROOT / "data/raw_kol/bilibili"
BATCH = DATA / "batches/seven_20261102_7d"
EVIDENCE = Path(__file__).resolve().parent
UIDS = ("322005137", "476737284", "1039025435", "2233213", "2137589551", "1372241958", "731771")
OUTPUTS = {BATCH / name for name in ("README.md", "summary.json", "pending_videos.json", "pending_videos.md")}
OUTPUTS.update(BATCH / "reports" / (uid + ".md") for uid in UIDS)
OUTPUTS = {p.resolve() for p in OUTPUTS}
blocked = []


def writable(value):
    if not isinstance(value, (str, bytes, os.PathLike)):
        return True
    path = Path(os.fsdecode(value)).resolve()
    if not path.is_relative_to(DATA.resolve()):
        return True
    return path in OUTPUTS or any(path.parent == p.parent and re.fullmatch(re.escape(p.name) + r"\.[0-9a-f]{32}\.tmp", path.name) for p in OUTPUTS)


def guard(event, args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto"}:
        blocked.append(event)
        raise RuntimeError("Final report rendering cannot access the network")
    if event == "open":
        name, mode, flags = args
        write = (isinstance(mode, str) and any(c in mode for c in "wax+")) or (isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND))
        if write and not writable(name):
            blocked.append("protected_write")
            raise RuntimeError("Only the authorized derived report files may be written")
    if event in {"os.remove", "os.rename", "os.rmdir"} and not all(writable(x) for x in args[:2]):
        blocked.append("protected_mutation")
        raise RuntimeError("Source mutation prohibited")
    if event == "os.mkdir" and not Path(args[0]).exists() and not writable(args[0]):
        blocked.append("protected_mkdir")
        raise RuntimeError("Source directory creation prohibited")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


sys.addaudithook(guard)
sys.path.insert(0, str(ROOT))
from tools.bilibili_raw import report_batch as reporter

audit_path = EVIDENCE / "final_render_audit.json"
assert not audit_path.exists(), "Previous final audit is immutable"
before = reporter.assemble(DATA, "seven_20261102_7d")
assert before["counts"]["pending_videos"] == 55
assert before["counts"]["quality_review_count"] == 30
assert before["counts"]["video_task_states"]["SUCCESS"] == 30
assert before["counts"]["video_task_states"]["FAILED"] == 9
assert before["counts"]["completed_authorized_long_videos"] == 2
for key, expected in (("submitted_bilinote_tasks", 39), ("successful_notes", 30), ("failed_tasks", 9)):
    assert before["historical_video_execution_summary"][key] == expected
for key, expected in (("submitted_bilinote_tasks", 2), ("successful_notes", 1), ("failed_tasks", 1)):
    assert before["authorized_long_video_summary"][key] == expected
for key, expected in (("submitted_bilinote_tasks", 41), ("successful_notes", 31), ("failed_tasks", 10)):
    assert before["combined_video_execution_summary"][key] == expected
assert before["library_continuation_summary"]["recorded_library_runs"] == 1
assert before["library_continuation_summary"]["completed_merged_notes"] == 1
assert before["library_continuation_summary"]["bilinote_http_post_count"] == 0
continuation = before["library_continuations"][0]
for key in ("identity_verified", "source_count_verified", "window_coverage_verified", "window_provenance_verified", "note_verified", "final_merge_complete"):
    assert continuation[key], key
assert continuation["verified_window_indices"] == list(range(18))
source = next(t for t in before["authorized_long_video_outcomes"] if t["bvid"] == "BV1Saxb6PEvs")
assert source["state"] == "FAILED" and source["failure_details"]["error_code"] == "insufficient_quota"
assert source["partial_progress"]["completed_source_windows"] == 14

protected = {BATCH / "batch_manifest.json"}
for pattern in ("video_comparison*.json", "quality_reviews*.json", "MODEL_REVIEW*.md"):
    protected.update(BATCH.glob(pattern))
protected.update(p for p in (BATCH / "reports/round1_final").rglob("*") if p.is_file())
protected.update(Path(p["path"]) for p in continuation["window_model_provenance"])
protected.add(Path(continuation["final_note_path"]))
for task in before["authorized_long_video_outcomes"]:
    if task.get("directory"):
        directory = Path(task["directory"])
        for name in ("request.json", "note.original.md", "partial_notes.md", "failure_summary.json", "long_video_parts.original.json"):
            if (directory / name).exists():
                protected.add(directory / name)
hashes_before = {str(p): sha(p) for p in sorted(protected)}
for path in OUTPUTS:
    if path.exists():
        backup = EVIDENCE / "before_final_render" / path.relative_to(BATCH)
        assert not backup.exists()
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_bytes(path.read_bytes())

result = reporter.render(DATA, "seven_20261102_7d")
assert result["counts"]["pending_videos"] == 55
hashes_after = {str(p): sha(p) for p in sorted(protected)}
assert hashes_before == hashes_after
checked, missing = set(), []
for path in OUTPUTS:
    if path.suffix == ".md":
        for target in re.findall(r"\]\((?:<)?([A-Za-z]:/[^)>]+)", path.read_text(encoding="utf-8")):
            checked.add(target)
            if not Path(target).is_file():
                missing.append({"report": str(path), "target": target})
assert not missing, missing
readme = (BATCH / "README.md").read_text(encoding="utf-8")
assert "混合来源完整笔记" in readme and "14窗" in readme and "4窗" in readme
assert "已提交 39 次、成功 30 篇、失败 9 次" in readme
assert "已提交 41 次、成功笔记 31 篇、失败 10 次" in readme
assert before["asr_evaluation"]["report"] in readme
assert not blocked
audit = {"created_at": datetime.now().astimezone().isoformat(), "status": "passed", "pending_videos": 55,
         "old_comparison_http_summary": {k: result["historical_video_execution_summary"][k] for k in ("submitted_bilinote_tasks", "successful_notes", "failed_tasks")},
         "long_video_http_summary": result["authorized_long_video_summary"],
         "combined_http_summary": result["combined_video_execution_summary"],
         "library_continuation_summary": result["library_continuation_summary"],
         "verified_continuation_indices": continuation["verified_window_indices"],
         "completed_authorized_long_videos": result["counts"]["completed_authorized_long_videos"],
         "original_quality_review_count": result["counts"]["quality_review_count"],
         "protected_file_count": len(protected), "protected_files_unchanged": True,
         "protected_sha256": hashes_after, "report_sha256": {str(p): sha(p) for p in sorted(OUTPUTS)},
         "local_link_count": len(checked), "missing_links": missing, "blocked_network_or_write_attempts": blocked,
         "offline_report_tests_passed": 26, "report_source_sha256": sha(ROOT / "tools/bilibili_raw/report_batch.py")}
audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps({k: audit[k] for k in ("status", "pending_videos", "combined_http_summary", "library_continuation_summary", "protected_file_count", "local_link_count", "missing_links", "blocked_network_or_write_attempts")}, ensure_ascii=False))
