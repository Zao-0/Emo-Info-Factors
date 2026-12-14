"""Remove high-confidence promotional records from CLS daily files, reversibly."""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from cls_content_filter import classify_promotional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
DATA = ROOT / "data/raw_news/cls"
RAW_DIRS = [
    ROOT / "data/cls_detail_scanner_2026_articles/source",
    ROOT / "data/cls_detail_scanner_2026/source",
]
QUARANTINE = DATA / "quarantine/promotional_20260917"


def atomic_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


def raw_article(record: dict) -> dict | None:
    reference = record.get("source_reference", "")
    if not reference.startswith("detail:"):
        return None
    idx = reference.split(":", 1)[1]
    for directory in RAW_DIRS:
        path = directory / f"{idx}.json"
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8")).get("articleDetail")
    return None


def main():
    from schema_validation.validate import SchemaSuite

    suite = SchemaSuite(ROOT)
    removed = []
    changed_files = []
    validation_issues = []
    for path in sorted(DATA.glob("*_2026*.json")):
        if not path.name.startswith(("tele_", "article_")):
            continue
        original_bytes = path.read_bytes()
        records = json.loads(original_bytes.decode("utf-8"))
        kept = []
        file_removed = []
        for record in records:
            article = raw_article(record)
            category = classify_promotional(article) if article else None
            if category:
                file_removed.append({"category": category, "record": record})
            else:
                suite.validate("raw_news", record)
                try:
                    suite.semantic("raw_news", record)
                except Exception as exc:
                    # Keep pre-existing records unchanged and expose their issue in the audit.
                    validation_issues.append({"file":path.name,"record_id":record.get("record_id"),"error":str(exc)})
                kept.append(record)
        if file_removed:
            quarantine_path = QUARANTINE / path.name
            prior = json.loads(quarantine_path.read_text(encoding="utf-8")) if quarantine_path.exists() else []
            quarantined = {r["record_id"]:r for r in prior}
            quarantined.update({item["record"]["record_id"]:item["record"] for item in file_removed})
            atomic_json(quarantine_path, list(quarantined.values()))
            atomic_json(path, kept)
    # Build the final audit from the recoverable quarantine so reruns are idempotent.
    for path in sorted(QUARANTINE.glob("*_2026*.json")):
        if not path.name.startswith(("tele_", "article_")):
            continue
        quarantined = json.loads(path.read_text(encoding="utf-8"))
        current_path = DATA / path.name
        current = json.loads(current_path.read_text(encoding="utf-8")) if current_path.exists() else []
        changed_files.append({
            "file": path.name,
            "before": len(current) + len(quarantined),
            "removed": len(quarantined),
            "after": len(current),
            "after_sha256": hashlib.sha256(current_path.read_bytes()).hexdigest(),
        })
        for record in quarantined:
            article = raw_article(record)
            removed.append({"source_file":path.name,"category":classify_promotional(article) or "previously_quarantined","record":record})
    categories = {}
    for item in removed:
        categories[item["category"]] = categories.get(item["category"], 0) + 1
    report = {
        "status": "complete",
        "policy": "high_precision_promotional_filter_v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "removed_records": len(removed),
        "categories": categories,
        "changed_files": changed_files,
        "preexisting_validation_issues": validation_issues,
        "removed_index": [
            {
                "source_file": item["source_file"],
                "category": item["category"],
                "record_id": item["record"]["record_id"],
                "source_reference": item["record"]["source_reference"],
                "headline": item["record"]["headline"],
            }
            for item in removed
        ],
        "recovery": "Quarantined records are stored by original daily filename in this directory.",
    }
    atomic_json(QUARANTINE / "report.json", report)
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
