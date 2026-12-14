"""Run isolated contracts, inspect patch applicability, and recheck protected hashes."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent


def main():
    preparation = json.loads((HERE / "preparation.json").read_text(encoding="utf-8"))
    results = {}
    for source in ("original", "staged"):
        env = {**os.environ, "BILINOTE_TEST_SOURCE": source, "PYTHONDONTWRITEBYTECODE": "1"}
        run = subprocess.run([sys.executable, "-B", "-X", "utf8", str(HERE / "test_transcript_provenance.py"), "-v"],
            env=env, capture_output=True, text=True, encoding="utf-8")
        (HERE / f"{source}_offline_tests.log").write_text(run.stdout + run.stderr, encoding="utf-8")
        results[source] = {"returncode": run.returncode, "log": f"{source}_offline_tests.log"}
    check = subprocess.run(["git", "-C", preparation["source_root"], "apply", "--check",
        str(HERE / "transcript-provenance.patch")], capture_output=True, text=True, encoding="utf-8")
    (HERE / "patch_check.log").write_text(check.stdout + check.stderr, encoding="utf-8")
    changes = []
    for entry in preparation["protected_files"]:
        path = Path(entry["path"])
        actual = hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
        if actual != entry["sha256"]:
            changes.append({"path": str(path), "expected": entry["sha256"], "actual": actual})
    requests = [Path(x["path"]) for x in preparation["protected_files"] if Path(x["path"]).name == "request.json"]
    prefetched = []
    for path in requests:
        data = json.loads(path.read_text(encoding="utf-8"))
        value = data.get("prefetched_transcript")
        if value:
            prefetched.append({"path": str(path), "raw_is_dict": isinstance(value.get("raw"), dict)})
    result = {"checked_at": datetime.now(timezone.utc).isoformat(), "status": "prepared_not_applied",
        "test_runs": results, "git_apply_check_returncode": check.returncode,
        "protected_files_checked": len(preparation["protected_files"]), "protected_hash_changes": changes,
        "finml_current_request_count": len(requests), "finml_current_prefetched_requests": prefetched,
        "finml_roundtrip_with_raw_test": "test_finml_submit_and_archive_preserve_supplied_raw_without_network"}
    (HERE / "validation.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"baseline_exposes_bug": results["original"]["returncode"] != 0,
        "staged_passes": results["staged"]["returncode"] == 0, "git_apply_check": check.returncode,
        "protected_files": len(preparation["protected_files"]), "protected_changes": len(changes),
        "existing_requests": len(requests), "existing_prefetched_requests": len(prefetched)}))
    if results["original"]["returncode"] == 0 or results["staged"]["returncode"] != 0 or check.returncode or changes:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
