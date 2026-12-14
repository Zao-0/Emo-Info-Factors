"""Read-only post-restart hash verification, including an open SQLite file."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
application = json.loads((HERE / "application.json").read_text(encoding="utf-8"))
after = {name: hashlib.sha256(Path(name).read_bytes()).hexdigest()
         for name in application["protected_files_before"]}
changed = [name for name, before in application["protected_files_before"].items() if after[name] != before]
source_changed = [entry["source_path"] for entry in application["source_files"]
    if hashlib.sha256(Path(entry["source_path"]).read_bytes()).hexdigest() != entry["applied_sha256"]]
result = {"checked_at": datetime.now(timezone.utc).isoformat(), "protected_files_after_restart": after,
    "protected_files_changed": changed, "applied_sources_changed": source_changed,
    "protected_files_unchanged": not changed and not source_changed}
(HERE / "protected_files_after_restart.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps({"protected_files": len(after), "protected_files_unchanged": result["protected_files_unchanged"],
    "changed_count": len(changed), "source_changed_count": len(source_changed)}))
raise SystemExit(0 if result["protected_files_unchanged"] else 1)
