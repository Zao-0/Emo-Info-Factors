"""Rebuild and compare the self-contained five-day CLS revision release.

The shipped copy is ``release/tools/rebuild.py``. It reads only artifacts in
that release and writes nothing unless ``--output`` names a separate folder.
It never runs annotation scripts or loads the historical workspace.
"""

import argparse
from collections import Counter
from copy import deepcopy
from datetime import datetime
import hashlib
import json
from pathlib import Path
import sys


TOOLS = Path(__file__).resolve().parent
ENGINE = TOOLS / "engine" if (TOOLS / "engine").is_dir() else TOOLS
for directory in (ENGINE, TOOLS, TOOLS.parent):
    if str(directory) not in sys.path:
        sys.path.insert(0, str(directory))

from cls_revision_core import assemble, partition, validate


KINDS = ("raw_news", "structured_event", "entity", "economic_action", "event_cluster", "event_episode")
SUPPORT_KINDS = ("entity", "economic_action", "event_cluster", "event_episode")


def canonical(value):
    """Canonical object bytes; record-list order is compared separately."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


class ReleaseReader:
    def __init__(self, release, verification_manifest=None):
        self.root = Path(release).resolve()
        if verification_manifest is None:
            manifest_path = self.root / "manifest.json"
            self.manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if self.manifest.get("release_status") != "ready_for_review":
                raise ValueError("Release is not ready_for_review")
        else:
            if verification_manifest.get("release_status") != "validation_only":
                raise ValueError("In-memory verification manifest must be validation_only")
            self.manifest = verification_manifest
        self.files = self.manifest["files"]
        self.verified = set()

    def path(self, relative):
        if not relative or Path(relative).is_absolute():
            raise ValueError(f"Invalid release-relative path: {relative}")
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError(f"Release path escapes root: {relative}")
        return path

    def read(self, relative, *, optional=False, jsonl=False):
        path = self.path(relative)
        if optional and not path.exists() and relative not in self.files:
            return []
        expected = self.files.get(relative)
        if not expected:
            raise ValueError(f"Artifact is not manifest-bound: {relative}")
        content = path.read_bytes()
        if hashlib.sha256(content).hexdigest() != expected:
            raise ValueError(f"Artifact hash mismatch: {relative}")
        self.verified.add(relative)
        text = content.decode("utf-8")
        if jsonl:
            return [json.loads(line) for line in text.splitlines() if line.strip()]
        return json.loads(text)


def compare_by_document(actual, expected, label):
    """Each structured document must be identical, regardless of file order."""
    def index(rows):
        by_document = {}
        for row in rows:
            doc = row["document_id"]
            if doc in by_document:
                raise ValueError(f"Duplicate structured document in {label}: {doc}")
            by_document[doc] = canonical(row)
        return by_document

    rebuilt, released = index(actual), index(expected)
    if rebuilt.keys() != released.keys():
        raise ValueError(
            f"{label} document set mismatch: rebuilt_only={sorted(rebuilt.keys() - released.keys())[:3]}, "
            f"released_only={sorted(released.keys() - rebuilt.keys())[:3]}"
        )
    different = [doc for doc in rebuilt if rebuilt[doc] != released[doc]]
    if different:
        raise ValueError(f"{label} canonical record mismatch: {different[:3]}")
    return len(rebuilt)


def compare_objects(actual, expected, label):
    """Compare every record as an object while ignoring outer array ordering."""
    rebuilt, released = Counter(map(canonical, actual)), Counter(map(canonical, expected))
    if rebuilt != released:
        missing = list((rebuilt - released).elements())[:1]
        extra = list((released - rebuilt).elements())[:1]
        raise ValueError(
            f"{label} canonical object mismatch: rebuilt_only={missing[0][:180] if missing else None}, "
            f"released_only={extra[0][:180] if extra else None}"
        )
    return len(actual)


def _read_source_inputs(reader):
    raw_dir = reader.path("support/raw_news")
    days = sorted(path.stem for path in raw_dir.glob("*.json"))
    if not days or any(len(day) != 8 or not day.isdigit() for day in days):
        raise ValueError("Expected dated support/raw_news/YYYYMMDD.json files")
    published_raw = []
    for day in days:
        rows = reader.read(f"support/raw_news/{day}.json")
        if any(r["published_at_bjt"][:10].replace("-", "") != day for r in rows):
            raise ValueError(f"Source stored under wrong day: {day}")
        published_raw.extend(rows)
    quarantined_raw = reader.read("audit/quarantine/raw_news.json")
    raw = published_raw + quarantined_raw
    if len({r["record_id"] for r in raw}) != len(raw) or len({r["document_id"] for r in raw}) != len(raw):
        raise ValueError("Duplicate source record or document across release partitions")
    return days, published_raw, quarantined_raw, raw


def rebuild(release, verification_manifest=None):
    """Return a compact report and rebuilt groups; do not mutate the release."""
    reader = ReleaseReader(release, verification_manifest=verification_manifest)
    days, published_raw, quarantined_raw, raw = _read_source_inputs(reader)
    settings = reader.read("audit/rebuild_settings.json")
    if settings.get("episode_reviews") != "support/episode_reviews.json":
        raise ValueError("Unexpected episode review path in rebuild settings")
    build_time = settings["build_time"]
    parsed_time = datetime.fromisoformat(build_time.replace("Z", "+00:00"))
    if parsed_time.tzinfo is None:
        raise ValueError("Rebuild build_time requires timezone")
    excluded = set(settings["excluded_document_ids"])
    if len(excluded) != len(settings["excluded_document_ids"]):
        raise ValueError("Duplicate excluded document ID")
    if excluded != {r["document_id"] for r in quarantined_raw}:
        raise ValueError("Rebuild exclusion IDs do not match quarantined raw sources")
    if excluded & {r["document_id"] for r in published_raw}:
        raise ValueError("Published raw source is quarantined")

    annotations = reader.read("support/candidates.jsonl", jsonl=True)
    if len(annotations) != len(raw) or {a["source_record_id"] for a in annotations} != {r["record_id"] for r in raw}:
        raise ValueError("Candidate/source coverage mismatch")
    episodes = reader.read("support/episode_reviews.json")
    full, _, _ = assemble(raw, annotations, episodes, build_time)
    all_validation = validate(full)

    # partition removes cross-partition episode pins from records. Work on
    # independent copies so full validation and the two comparisons stay pure.
    published = partition(deepcopy(full), excluded)
    quarantined = partition(deepcopy(full), {r["document_id"] for r in raw} - excluded)
    published_validation = validate(published)
    quarantine_validation = validate(quarantined)

    published_files = reader.manifest["data_files"]
    expected_files = [f"data/structured_events_{day}.json" for day in days]
    if set(published_files) != set(expected_files) or len(published_files) != len(expected_files):
        raise ValueError("Published data file list does not match raw source days")
    day_by_document = {r["document_id"]: r["published_at_bjt"][:10].replace("-", "") for r in published_raw}
    released_data = []
    for path in published_files:
        day = Path(path).stem.removeprefix("structured_events_")
        rows = reader.read(path)
        if any(day_by_document.get(r["document_id"]) != day for r in rows):
            raise ValueError(f"Structured source stored under wrong day: {path}")
        released_data.extend(rows)
    released_quarantine = reader.read("audit/quarantine/structured_event.json")
    counts = {
        "published_structured": compare_by_document(published["structured_event"], released_data, "published structured"),
        "quarantined_structured": compare_by_document(quarantined["structured_event"], released_quarantine, "quarantined structured"),
    }
    if {r["document_id"] for r in released_data} & {r["document_id"] for r in released_quarantine}:
        raise ValueError("Structured document appears in both published and quarantine partitions")
    if len(released_data) + len(released_quarantine) != len(raw):
        raise ValueError("Published and quarantine structured sources do not cover all raw sources")
    for kind in SUPPORT_KINDS:
        counts[f"published_{kind}"] = compare_objects(
            published.get(kind, []), reader.read(f"support/{kind}.json", optional=kind == "event_episode"), f"published {kind}"
        )
        counts[f"quarantined_{kind}"] = compare_objects(
            quarantined.get(kind, []), reader.read(f"audit/quarantine/{kind}.json", optional=kind == "event_episode"), f"quarantined {kind}"
        )

    report = {
        "status": "match", "release": str(reader.root), "source_days": days,
        "raw_sources": len(raw), "excluded_sources": len(excluded), "candidate_rows": len(annotations),
        "counts": counts, "validation": {
            "all_sources": all_validation, "published": published_validation, "quarantine": quarantine_validation,
        }, "manifest_artifacts_verified": len(reader.verified),
    }
    return report, {"all": full, "published": published, "quarantine": quarantined}


def write_output(output, release, report, groups):
    root = Path(release).resolve()
    target = Path(output).resolve()
    if target.is_relative_to(root):
        raise ValueError("--output must be outside the release directory")
    if target.exists() and any(target.iterdir()):
        raise ValueError("--output directory must be empty")
    target.mkdir(parents=True, exist_ok=True)
    (target / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for partition_name, partition_groups in groups.items():
        folder = target / partition_name
        folder.mkdir()
        for kind, rows in partition_groups.items():
            (folder / f"{kind}.json").write_text(
                json.dumps(sorted(rows, key=canonical), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("release", type=Path, help="Root of the immutable revision release")
    parser.add_argument("--output", type=Path, help="Optional empty directory outside the release for rebuilt artifacts")
    args = parser.parse_args(argv)
    report, groups = rebuild(args.release)
    if args.output is not None:
        write_output(args.output, args.release, report, groups)
    compact = {key: report[key] for key in ("status", "source_days", "raw_sources", "excluded_sources", "candidate_rows", "counts", "manifest_artifacts_verified")}
    print(json.dumps(compact, ensure_ascii=False, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
