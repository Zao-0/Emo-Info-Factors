"""Read-only evidence checks for a Bilibili pilot's active manifest references.

Only the derived validation.json report may be replaced. Superseded revisions
and snapshots remain evidence but are never counted as extra sampling rounds.
No network, Cookie configuration, BiliNote service or model is accessed.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

from .storage import SCHEMA_PATH, SCHEMA_VERSION, canonical_json, sha256, timestamp, validate_record


class EvidenceError(ValueError):
    pass


def dt(value: str) -> datetime:
    timestamp(value)
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def epoch(value: Any) -> datetime:
    return datetime.fromtimestamp(int(value), timezone.utc)


class RunValidator:
    def __init__(self, root: Path, run_id: str):
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", run_id):
            raise ValueError("unsafe run identifier")
        self.root = root.resolve()
        self.run_id = run_id
        self.run = Path("runs") / run_id
        schema = Path(__file__).resolve().parents[2] / SCHEMA_PATH
        self.schema = Draft202012Validator(json.loads(schema.read_text(encoding="utf-8")),
                                          format_checker=FormatChecker())
        self.errors: list[dict] = []
        self.warnings: list[dict] = []
        self.checked_records: set[str] = set()
        self.checked_hashes: set[str] = set()
        self.unique_comments: set[tuple[str, str]] = set()
        self.comment_revisions: set[str] = set()
        self.active_snapshots: set[str] = set()
        self.counts = Counter(dynamics=0, videos=0, snapshots=0, images=0,
                              image_analyses=0, hot_memberships=0, latest_memberships=0)
        self.per_dynamic: list[dict] = []
        self.expected_images: dict[tuple[str, int], dict] = {}
        self.videos: dict[str, dict] = {}
        self.window = None
        self.author_uid = None

    def path(self, relative: str | Path) -> Path:
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root):
            raise EvidenceError("reference escapes the author data root")
        return path

    def load(self, relative: str | Path) -> Any:
        try:
            return json.loads(self.path(relative).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise EvidenceError(f"cannot read JSON {relative}: {type(exc).__name__}") from exc

    def require(self, condition: bool, message: str) -> None:
        if not condition:
            raise EvidenceError(message)

    def guard(self, scope: str, function, *args):
        try:
            return function(*args)
        except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
            self.errors.append({"scope": scope, "message": str(exc)})
            return None

    def hashed_bytes(self, relative: str, expected_hash: str) -> bytes:
        data = self.path(relative).read_bytes()
        self.require(sha256(data) == expected_hash, f"SHA-256 mismatch: {relative}")
        self.checked_hashes.add(relative)
        return data

    def raw(self, relative: str | None) -> Any:
        self.require(bool(relative), "required original raw reference is absent")
        self.hashed_bytes(relative, Path(relative).stem)
        return self.load(relative)

    def record(self, relative: str, expected_type: str | None = None) -> dict:
        record = self.load(relative)
        validate_record(record)
        errors = list(self.schema.iter_errors(record))
        self.require(not errors, f"JSON Schema validation failed: {relative}; " +
                     (errors[0].message[:180] if errors else ""))
        if expected_type:
            self.require(record["record_type"] == expected_type, f"record type differs: {relative}")
        self.checked_records.add(relative)
        # Most observations are named by their entire normalized JSON hash.
        if record["record_type"] in {"content_observation", "snapshot", "image", "image_analysis"}:
            self.hashed_bytes(relative, Path(relative).stem)
        if record.get("raw_path"):
            self.raw(record["raw_path"])
        return record

    def content(self, saved: dict, kind: str, identifier: str) -> tuple[dict, Any]:
        record = self.record(saved["record_path"], "content")
        self.require((record["content_kind"], record["content_id"]) == (kind, identifier),
                     "content identity does not match manifest")
        self.require(record["content_revision_id"] == saved["content_revision_id"], "manifest revision differs")
        self.require(str(record["metadata"]["author_uid"]) == self.author_uid, "content author UID differs")
        published = dt(record["metadata"]["published_at"])
        self.require(self.window[0] <= published <= self.window[1], "content publication is outside the run window")
        original = self.hashed_bytes(record["original_text_path"], record["content_sha256"])
        revision = sha256(canonical_json({"metadata": record["metadata"], "text": original.decode("utf-8")}))
        self.require(revision == record["content_revision_id"], "content revision hash mismatch")
        self.require(saved["original_text_path"] == record["original_text_path"], "manifest original text differs")
        observed = self.record(saved["observation_path"], "content_observation")
        self.require(observed["record_path"] == saved["record_path"], "observation references a different revision")
        self.require(observed["content_revision_id"] == revision, "observation revision differs")
        self.require(dt(record["first_seen_at"]) <= dt(observed["observed_at"]), "first_seen follows observation")
        self.require(dt(record["available_at"]) <= dt(observed["observed_at"]), "raw available_at follows observation")
        self.require(published <= dt(observed["observed_at"]), "publication follows collection")
        raw = self.raw(saved["raw_path"])
        self.require(observed["raw_path"] == saved["raw_path"], "observation raw evidence differs")
        if kind == "dynamic":
            envelope = self.load(self.run / "responses" / f"detail_{identifier}.json")
            item = envelope["response"]["data"]["item"]
            dynamic = item["modules"].get("module_dynamic") or {}
            major = dynamic.get("major") or {}
            opus = major.get("opus") or {}
            summary = opus.get("summary") or {}
            desc = dynamic.get("desc") or {}
            source_text = summary["text"] if "text" in summary else desc.get("text", "")
            pictures = opus.get("pics") or (major.get("draw") or {}).get("items") or []
            self.require(record["metadata"].get("source_images") == pictures, "image source list differs from detail")
            self.require(raw == item, "saved dynamic raw differs from detail response")
            self.require(str(item["id_str"]) == identifier, "detail dynamic ID differs")
            self.require(str(item["modules"]["module_author"]["mid"]) == self.author_uid, "detail author UID differs")
            self.require(published == epoch(item["modules"]["module_author"]["pub_ts"]), "publication differs from detail")
            if summary.get("has_more"):
                self.warnings.append({"scope": identifier, "message": "source declares truncated content"})
        else:
            envelope = self.load(self.run / "responses" / f"video_{identifier}.json")
            item = envelope["response"]["data"]
            source_text = item.get("desc", "")
            self.require(raw == item, "saved video raw differs from video response")
            self.require(item["bvid"] == identifier, "video response BV ID differs")
            self.require(record["metadata"]["title"] == item["title"], "video title differs from source")
            self.require(published == epoch(item["pubdate"]), "video publication differs from source")
        self.require(original == source_text.encode("utf-8"), "original text bytes differ from source detail")
        self.require(observed["observed_at"] == envelope["collected_at"], "collection timestamp differs from response")
        self.require(envelope["http_status"] == 200 and envelope["response"].get("code") == 0,
                     "content source response was not successful")
        return record, envelope

    def snapshot(self, entry: dict, detail: dict) -> None:
        identifier = entry["id"]
        path = entry["snapshot"]["snapshot_path"]
        self.require(path not in self.active_snapshots, "same snapshot is referenced more than once")
        self.active_snapshots.add(path)
        snapshot = self.record(path, "snapshot")
        self.require(snapshot["content_id"] == identifier, "snapshot content ID differs")
        raw = self.raw(snapshot["raw_path"])
        self.require(raw["engagement_observed_at"] == detail["collected_at"], "engagement observation time differs from detail")
        stat = detail["response"]["data"]["item"]["modules"].get("module_stat") or {}
        self.require(raw["engagement_source"] == stat, "engagement raw differs from detail")
        for key, source_key in [("like_count", "like"), ("favorite_count", "favorite"),
                                ("share_count", "forward"), ("comment_count", "comment")]:
            value = (stat.get(source_key) or {}).get("count")
            metric = snapshot["metrics"][key]
            self.require(metric["value"] == value, f"{key} differs from source metric")
            self.require((metric["status"] == "observed") == (value is not None), f"{key} missing status differs")
        members = snapshot["comment_memberships"]
        unique = len({m["comment_id"] for m in members})
        self.require(unique == snapshot["unique_comment_count"] == entry["snapshot"]["unique_comment_count"],
                     "snapshot unique-comment count differs")
        self.require(len(members) == entry["snapshot"]["membership_count"], "snapshot membership count differs")
        times = [dt(detail["collected_at"])]
        for sort, limit in (("hot", 5), ("latest", 3)):
            selected = [m for m in members if m["sort"] == sort]
            self.require(len(selected) == entry["comment_counts"][sort], "manifest comment count differs")
            self.require(len(selected) <= limit, "comment budget exceeded")
            self.require(len({m["comment_id"] for m in selected}) == len(selected), "duplicate within one sort")
            self.counts[f"{sort}_memberships"] += len(selected)
            source = raw["comment_responses"].get(sort)
            if snapshot["comment_status"][sort] != "observed":
                self.warnings.append({"scope": identifier, "message": f"{sort} sampling is {snapshot['comment_status'][sort]}"})
                continue
            self.require(source is not None, f"missing {sort} source response")
            envelope = self.load(self.run / "responses" / f"comments_{identifier}_{sort}.json")
            self.require(source == envelope, "snapshot comment source differs from run response")
            self.require(source["http_status"] == 200 and source["response"].get("code") == 0,
                         "comment source response failed")
            replies = source["response"]["data"].get("replies") or []
            times.append(dt(source["collected_at"]))
            self.require(len(selected) == min(limit, len(replies)), "stored comments differ from source returned sample")
            if len(selected) < limit:
                self.warnings.append({"scope": identifier, "message": f"{sort}: source returned {len(selected)} of requested {limit}"})
            if sort == "latest":
                self.require(all(int(a["ctime"]) >= int(b["ctime"]) for a, b in zip(replies, replies[1:])),
                             "latest source replies are not sorted by descending time")
            for rank, (member, reply) in enumerate(zip(selected, replies), 1):
                cid = str(reply.get("rpid_str") or reply["rpid"])
                self.require(member["comment_id"] == cid and member["rank"] == rank, "comment ID or source rank differs")
                self.require(member["sampled_at"] == source["collected_at"], "member time differs from actual sort response")
                self.require(member["like_count"]["value"] == reply.get("like"), "comment likes differ from source")
                self.require(self.raw(member["raw_path"]) == reply, "comment raw differs from sampled source reply")
                comment = self.record(member["comment_record_path"], "comment")
                self.require(comment["content_id"] == identifier and comment["comment_id"] == cid, "comment identity differs")
                self.require(comment["text"] == reply["content"]["message"], "comment original text differs")
                uid = reply.get("mid") or (reply.get("member") or {}).get("mid")
                self.require(comment["author_uid"] == (str(uid) if uid is not None else None), "comment author UID differs")
                self.require(dt(comment["published_at"]) == epoch(reply["ctime"]), "comment publication differs")
                identity = {key: comment[key] for key in ("comment_id", "author_uid", "author_nickname", "published_at", "published_at_raw", "text")}
                self.require(sha256(canonical_json(identity)) == comment["comment_revision_id"] == member["comment_revision_id"],
                             "comment revision hash differs")
                self.require(dt(comment["published_at"]) <= dt(member["sampled_at"]), "comment was sampled before publication")
                self.unique_comments.add((identifier, cid))
                self.comment_revisions.add(member["comment_record_path"])
        self.require(dt(snapshot["sampled_at"]) == max(times), "snapshot cutoff differs from actual response completion")
        self.require(dt(raw["sampling_window_start"]) == min(times), "snapshot start differs from actual response start")
        self.counts["snapshots"] += 1

    def dynamic(self, entry: dict) -> None:
        identifier = entry["id"]
        content, detail = self.content(entry["content"], "dynamic", identifier)
        self.require(entry["metadata"] == content["metadata"], "manifest metadata differs from saved content")
        self.snapshot(entry, detail)
        pictures = content["metadata"]["source_images"]
        self.require(len(entry["images"]) == len(pictures), "downloaded image count differs from source image list")
        for position, (saved, source) in enumerate(zip(entry["images"], pictures), 1):
            image = self.record(saved["record_path"], "image")
            self.require(image["content_id"] == identifier and image["position"] == position, "image position or content ID differs")
            self.require(image["source_url"] == (source.get("url") or source.get("src")), "image source URL differs")
            self.require(image["image_path"] == saved["image_path"] and image["image_sha256"] == saved["image_sha256"],
                         "manifest image differs from image observation")
            self.hashed_bytes(saved["image_path"], saved["image_sha256"])
            self.expected_images[(identifier, position)] = saved
            self.counts["images"] += 1
        if entry.get("video_id"):
            self.require(entry["video_id"] not in self.videos, "duplicate video in current manifest")
            self.videos[entry["video_id"]] = entry["video"]
        self.counts["dynamics"] += 1
        self.per_dynamic.append({"dynamic_id": identifier, "published_at": content["metadata"]["published_at"],
                                 "snapshot_path": entry["snapshot"]["snapshot_path"],
                                 "comment_counts": entry["comment_counts"], "unique_comments": entry["snapshot"]["unique_comment_count"],
                                 "image_count": len(entry["images"])})

    def images(self) -> None:
        index_path = self.run / "image_analysis_index.json"
        if not self.expected_images and not self.path(index_path).exists():
            return
        index = self.load(index_path)
        seen = set()
        for item in index["items"]:
            key = (item["dynamic_id"], item["position"])
            self.require(key not in seen, "image has multiple active analyses in the run index")
            seen.add(key)
            self.require(key in self.expected_images, "analysis index points to an image outside the active manifest")
            record = self.record(item["analysis_path"], "image_analysis")
            saved = self.expected_images[key]
            self.require(record["content_id"] == key[0], "image analysis content ID differs")
            self.require(record["image_ref"]["image_sha256"] == saved["image_sha256"] and
                         record["image_ref"]["image_path"] == saved["image_path"], "analysis references a different original image")
            self.require(record["image_ref"].get("record_path") == saved["record_path"], "analysis image observation differs")
            image = self.record(saved["record_path"], "image")
            self.require(dt(record["analyzed_at"]) >= dt(image["collected_at"]), "analysis predates original image collection")
            self.counts["image_analyses"] += 1
        self.require(seen == set(self.expected_images), "some active images lack indexed analyses")

    def inventory(self, manifest: dict) -> None:
        for extra in manifest.get("additional_videos", []):
            identifier = extra["video_id"]
            self.require(identifier not in self.videos, "duplicate independent video reference")
            self.videos[identifier] = extra["content"]
        inventory = manifest["video_inventory"]
        self.require(inventory["status"] == "observed", "independent video inventory was not observed")
        source = self.load(inventory["response_path"])
        self.require(source["http_status"] == 200 and source["response"].get("code") == 0, "video inventory request failed")
        self.require(source["collected_at"] == inventory["observed_at"], "video inventory timestamp differs")
        videos = source["response"]["data"]["list"]["vlist"]
        selected = {v["bvid"] for v in videos if self.window[0] <= epoch(v["created"]) <= self.window[1]}
        self.require(selected == set(inventory["selected_video_ids"]) == set(self.videos), "selected video IDs differ from filtered inventory")
        self.require(len(selected) == len(inventory["selected_video_ids"]), "duplicate video inventory selection")
        self.require(len(videos) == inventory["page_size"], "video inventory page count differs")
        boundary = (bool(videos) and min(epoch(v["created"]) for v in videos) < self.window[0]) or len(videos) >= int(source["response"]["data"]["page"]["count"])
        self.require(boundary == inventory["boundary_reached"], "video inventory boundary claim differs")
        if not boundary:
            self.warnings.append({"scope": "inventory", "message": "video inventory did not reach the window boundary"})
        for identifier, saved in self.videos.items():
            if self.guard(f"video:{identifier}", self.content, saved, "video", identifier):
                self.counts["videos"] += 1

    def scan_all(self) -> dict:
        """Optional audit of old files; never add these to active sample counts."""
        record_count = raw_count = 0
        for path in self.root.rglob("*.json"):
            relative = path.relative_to(self.root).as_posix()
            if "raw" in path.parts:
                self.guard(f"archive:{relative}", self.hashed_bytes, relative, path.stem)
                raw_count += 1
                continue
            if "responses" in path.parts or "manifest_history" in path.parts:
                continue
            value = self.guard(f"archive:{relative}", self.load, relative)
            if not isinstance(value, dict) or value.get("schema_version") != SCHEMA_VERSION or not value.get("record_type"):
                continue
            self.guard(f"archive:{relative}", self.record, relative)
            record_count += 1
            if value["record_type"] == "content":
                self.guard(f"archive:{relative}", self.hashed_bytes, value["original_text_path"], value["content_sha256"])
            if value["record_type"] == "image":
                self.guard(f"archive:{relative}", self.hashed_bytes, value["image_path"], value["image_sha256"])
        return {"records_scanned": record_count, "raw_files_scanned": raw_count,
                "counting_policy": "excluded_from_current_manifest_sample_counts"}

    def run_validation(self, scan_all: bool = False) -> dict:
        relative = self.run / "run_manifest.json"
        manifest = self.load(relative)
        self.require(manifest["schema_version"] == "finml.bilibili_run/0.1.0", "unexpected run manifest version")
        self.require(manifest["run_id"] == self.run_id, "run ID differs from manifest")
        self.window = (dt(manifest["window"]["start"]), dt(manifest["window"]["end"]))
        self.require(self.window[0] < self.window[1], "invalid manifest time window")
        self.author_uid = str(manifest["author_uid"])
        self.require(manifest["sampling"]["point"] == "current" and manifest["sampling"]["historical_samples"] == "not_collected",
                     "test run incorrectly claims historical sampling")
        if not manifest.get("feed_boundary_reached"):
            self.warnings.append({"scope": "manifest", "message": "dynamic feed window boundary was not reached"})
        if manifest.get("failures"):
            self.warnings.append({"scope": "manifest", "message": "collector reported failures", "failures": manifest["failures"]})
        seen = set()
        for entry in manifest["records"]:
            if entry["id"] in seen:
                self.errors.append({"scope": entry["id"], "message": "duplicate dynamic in active manifest"})
                continue
            seen.add(entry["id"])
            self.guard(f"dynamic:{entry['id']}", self.dynamic, entry)
        self.guard("image_analysis_index", self.images)
        self.guard("video_inventory", self.inventory, manifest)
        active_records = len(self.checked_records)
        active_hashes = len(self.checked_hashes)
        archive = self.scan_all() if scan_all else None
        counts = dict(self.counts)
        counts.update(comment_memberships=counts["hot_memberships"] + counts["latest_memberships"],
                      unique_comments=len(self.unique_comments), comment_revisions=len(self.comment_revisions),
                      active_records_validated=active_records, active_files_hash_checked=active_hashes)
        return {"schema_version": "finml.bilibili_validation/0.1.0", "run_id": self.run_id,
                "validated_at": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds"),
                "status": "passed" if not self.errors else "failed", "run_status": manifest["status"],
                "manifest_path": relative.as_posix(), "manifest_sha256": sha256(self.path(relative).read_bytes()),
                "window": manifest["window"], "counting_policy": "current_manifest_references_only; superseded revisions and snapshots excluded",
                "counts": counts, "per_dynamic": self.per_dynamic, "archive_scan": archive,
                "errors": self.errors, "warnings": self.warnings,
                "limitations": ["Integrity and source consistency checks do not verify the truth of author claims or image market data.",
                                "Video notes are a separate BiliNote workflow and are not certified by these raw-data checks."]}


def validate_run(root: str | Path, run_id: str, *, scan_all: bool = False) -> dict:
    return RunValidator(Path(root), run_id).run_validation(scan_all)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default="data/raw_kol/bilibili/322005137")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--scan-all", action="store_true")
    parser.add_argument("--no-write", action="store_true", help="Print results without replacing the derived validation.json")
    args = parser.parse_args()
    report = validate_run(args.root, args.run_id, scan_all=args.scan_all)
    if not args.no_write:
        path = Path(args.root) / "runs" / args.run_id / "validation.json"
        path.write_bytes(canonical_json(report))
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
