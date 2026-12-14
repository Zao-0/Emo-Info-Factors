"""Apply the prepared single-line compatibility fix and verify it offline."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
from datetime import datetime

HERE = Path(__file__).resolve().parent
REPO = Path(r"C:\works\BiliNote")
SOURCE = REPO / "backend/app/gpt/universal_gpt.py"
PREP = json.loads((HERE / "preparation.json").read_text(encoding="utf-8"))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def now():
    return datetime.now().astimezone().isoformat()


def protected_hashes():
    paths = [REPO / ".env", REPO / "backend/bili_note.db",
             REPO / "backend/app/downloaders/bilibili_downloader.py",
             REPO / "backend/tests/test_bilibili_download_config.py"]
    paths.extend(p for p in (REPO / "backend/config").rglob("*") if p.is_file())
    return {str(p.relative_to(REPO)): sha(p) for p in sorted(set(paths)) if p.is_file()}


def active_tasks():
    result = []
    for p in (REPO / "backend/note_results").glob("*.status.json"):
        if not re.fullmatch(r"[0-9a-f-]{36}\.status\.json", p.name):
            continue
        status = json.loads(p.read_text(encoding="utf-8")).get("status")
        if status not in {"SUCCESS", "FAILED"}:
            result.append({"task_id": p.name[:-12], "status": status})
    return result


audit_path = HERE / "application.json"
if audit_path.exists():
    raise SystemExit("Application audit exists; review rather than applying twice")
if sha(SOURCE) != PREP["source_bytes_sha256"]:
    raise SystemExit("Runtime source differs from tested baseline")
if sha(HERE / "temperature-unsupported.patch") != PREP["patch_sha256"]:
    raise SystemExit("Prepared patch hash mismatch")
active = active_tasks()
if active:
    raise SystemExit("Active backend tasks found; restart window is not idle")
before = protected_hashes()
backup_dir = HERE / "backups"
backup_dir.mkdir(exist_ok=True)
backup = backup_dir / "universal_gpt.before.py"
if backup.exists():
    raise SystemExit("Before backup exists; inspect prior attempt")
shutil.copyfile(SOURCE, backup)
audit = {"started_at": now(), "status": "backed_up", "source_file": str(SOURCE),
         "before_sha256": sha(backup), "backup_file": str(backup),
         "active_tasks_before": active, "protected_files_before": before,
         "model_requests": 0, "service_restarted": False}
audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
patch_path = str(HERE / "temperature-unsupported.patch")
subprocess.run(["git", "apply", "--check", patch_path], cwd=REPO, check=True)
subprocess.run(["git", "apply", patch_path], cwd=REPO, check=True)
if sha(SOURCE) != PREP["staged_source_bytes_sha256"]:
    raise SystemExit("Applied source differs from tested staged source")
shutil.copyfile(SOURCE, backup_dir / "universal_gpt.after.py")
runner = '''import unittest
loader = unittest.TestLoader()
suite = unittest.TestSuite()
suite.addTests(loader.discover("tests", pattern="test_universal_gpt*.py"))
suite.addTests(loader.discover("tests", pattern="test_request_chunker.py"))
result = unittest.TextTestRunner(verbosity=2).run(suite)
raise SystemExit(0 if result.wasSuccessful() else 1)
'''
test = subprocess.run([str(REPO / ".venv/Scripts/python.exe"), "-B", "-X", "utf8", "-c", runner],
                      cwd=REPO / "backend", text=True, encoding="utf-8", capture_output=True)
(HERE / "applied_offline_tests.log").write_text(test.stdout + test.stderr, encoding="utf-8")
after = protected_hashes()
audit.update({"finished_at": now(), "status": "applied_tests_passed" if test.returncode == 0 else "applied_tests_failed",
              "after_sha256": sha(SOURCE), "after_backup_file": str(backup_dir / "universal_gpt.after.py"),
              "new_test_sha256": sha(REPO / "backend/tests/test_universal_gpt_temperature.py"),
              "protected_files_after_patch": after, "protected_files_unchanged": before == after,
              "offline_tests_exit_code": test.returncode, "offline_tests_log": str(HERE / "applied_offline_tests.log"),
              "network_requests": 0})
audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
if before != after:
    raise SystemExit("Protected file hashes changed during patch application")
print(json.dumps({"status": audit["status"], "protected_files_unchanged": before == after,
                  "source_sha256": audit["after_sha256"], "audit": str(audit_path)}, ensure_ascii=False))
raise SystemExit(test.returncode)
