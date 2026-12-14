"""Apply the explicitly authorized prepared patch; do not restart or call the service."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
REPO = Path("C:/works/BiliNote")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


def active_tasks():
    active = []
    for path in (REPO / "backend/note_results").glob("*.status.json"):
        if re.fullmatch(r"[0-9a-f-]{36}\.status\.json", path.name):
            status = json.loads(path.read_text(encoding="utf-8")).get("status")
            if status not in {"SUCCESS", "FAILED"}:
                active.append({"task_id": path.name[:-12], "status": status})
    return active


def main():
    audit_path = HERE / "application.json"
    if audit_path.exists():
        raise SystemExit("Application already recorded; review instead of applying twice")
    preparation = json.loads((HERE / "preparation.json").read_text(encoding="utf-8"))
    for entry in preparation["files"]:
        if sha(entry["source_path"]) != entry["original_sha256"]:
            raise SystemExit("Runtime source differs from tested baseline: " + entry["relative_path"])
        if sha(HERE / "staged" / entry["relative_path"]) != entry["staged_sha256"]:
            raise SystemExit("Staged source changed after preparation")
    active = active_tasks()
    if active:
        raise SystemExit("Backend is not idle; application aborted")
    status_before = subprocess.check_output(["git", "status", "--porcelain=v1"], cwd=REPO, text=True)
    modified = subprocess.check_output(["git", "diff", "--name-only"], cwd=REPO, text=True).splitlines()
    untracked = subprocess.check_output(["git", "ls-files", "--others", "--exclude-standard"], cwd=REPO, text=True).splitlines()
    targets = {str(Path(entry["source_path"]).resolve()) for entry in preparation["files"]}
    protected = {Path(entry["path"]) for entry in preparation["protected_files"] if str(Path(entry["path"]).resolve()) not in targets}
    protected.update(REPO / name for name in modified + untracked)
    protected.update((REPO / "backend/config").rglob("*"))
    protected.update((REPO / "backend").glob("bili_note.db*"))
    protected.update((REPO / "backend/note_results").glob("*_transcript.json"))
    protected.update([REPO / ".env", REPO / "local-start.ps1"])
    before = {str(path.resolve()): sha(path) for path in sorted(protected) if path.is_file()}
    for entry in preparation["files"]:
        backup = HERE / "backups" / "before" / entry["relative_path"]
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(entry["source_path"], backup)
    audit = {"started_at": now(), "status": "verified_and_backed_up", "active_tasks_before": active,
        "source_files": preparation["files"], "git_status_before": status_before,
        "protected_files_before": before, "patch_sha256": sha(HERE / "transcript-provenance.patch"),
        "network_requests": 0, "model_requests": 0, "service_restarted": False}
    def save():
        audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    save()
    try:
        patch = str(HERE / "transcript-provenance.patch")
        subprocess.run(["git", "apply", "--check", patch], cwd=REPO, check=True)
        subprocess.run(["git", "apply", patch], cwd=REPO, check=True)
        for entry in audit["source_files"]:
            source = Path(entry["source_path"])
            staged = HERE / "staged" / entry["relative_path"]
            if source.read_bytes().replace(b"\r\n", b"\n") != staged.read_bytes().replace(b"\r\n", b"\n"):
                raise RuntimeError("Applied code differs from tested staged code")
            entry["applied_sha256"] = sha(source)
            backup = HERE / "backups" / "after" / entry["relative_path"]
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, backup)
        env = {**os.environ, "BILINOTE_TEST_SOURCE": str(REPO), "PYTHONDONTWRITEBYTECODE": "1"}
        run = subprocess.run([sys.executable, "-B", "-X", "utf8", str(HERE / "test_transcript_provenance.py"), "-v"],
            env=env, capture_output=True, text=True, encoding="utf-8")
        (HERE / "applied_offline_tests.log").write_text(run.stdout + run.stderr, encoding="utf-8")
        after = {name: sha(name) for name in before}
        audit.update({"finished_at": now(), "offline_tests_returncode": run.returncode,
            "protected_files_after_patch": after, "protected_files_unchanged": before == after,
            "git_status_after": subprocess.check_output(["git", "status", "--porcelain=v1"], cwd=REPO, text=True),
            "status": "applied_tests_passed" if run.returncode == 0 and before == after else "verification_failed"})
        save()
        if run.returncode or before != after:
            raise RuntimeError("Offline tests or protected hashes failed; do not restart")
    except Exception as exc:
        audit.update(status="failed", error=str(exc), finished_at=now())
        save()
        raise
    print(json.dumps({"status": audit["status"], "protected_files": len(before),
        "protected_files_unchanged": audit["protected_files_unchanged"], "source_files": len(audit["source_files"])}))


if __name__ == "__main__":
    main()
