"""Read-only integrity validation for selected captures and reused observations."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .collector import now, write_json
from .capture_selected import source_metadata
from .opus_full_text import parse_opus_html
from .storage import canonical_json, sha256
from .validate import RunValidator, dt


class SelectedValidator(RunValidator):
    def source_run(self, entry):
        source = Path("runs") / self.run_id
        if entry.get("reused_from_manifest"):
            source = Path(entry["reused_from_manifest"]).parent
        # Follow the actual source pointer, retaining the current time window.
        visited = set()
        while not self.path(source / "responses" / f"detail_{entry['id']}.json").exists():
            self.require(str(source) not in visited, "cyclic reused manifest reference")
            visited.add(str(source))
            manifest_paths = [source / "capture_manifest.json", source / "run_manifest.json"]
            path = next((p for p in manifest_paths if self.path(p).exists()), None)
            self.require(path is not None, "source manifest is unavailable")
            previous = next((x for x in self.load(path)["records"] if x["id"] == entry["id"]), None)
            self.require(previous and previous.get("reused_from_manifest"), "source detail response is unavailable")
            source = Path(previous["reused_from_manifest"]).parent
        return source

    def image_refs(self, identifier, saved_images, source_images):
        seen = set()
        for fallback_position, saved in enumerate(saved_images, 1):
            position = saved.get("position", fallback_position)
            self.require(position not in seen and 1 <= position <= len(source_images), "invalid or duplicate image position")
            seen.add(position)
            source = source_images[position - 1]
            image = self.record(saved["record_path"], "image")
            self.require(image["content_id"] == identifier and image["position"] == position, "image identity differs")
            self.require(image["source_url"] == (source.get("url") or source.get("src")), "image source URL differs")
            self.require(image["image_path"] == saved["image_path"] and image["image_sha256"] == saved["image_sha256"], "image reference differs")
            self.hashed_bytes(saved["image_path"], saved["image_sha256"])
            key = (identifier, position)
            if key not in self.expected_images:
                self.expected_images[key] = saved
                self.counts["images"] += 1
            else:
                self.require(self.expected_images[key]["image_sha256"] == saved["image_sha256"], "summary/full-body image position disagrees")
        if len(saved_images) != len(source_images):
            self.warnings.append({"scope": identifier, "message": "some source images were not downloaded", "expected": len(source_images), "saved": len(saved_images)})

    def full_body(self, entry):
        full = entry["full_body"]
        saved = full["content"]
        record = self.record(saved["record_path"], "content")
        metadata = record["metadata"]
        self.require(record["content_id"] == entry["id"] and metadata == full["metadata"], "full-body identity/metadata differs")
        original = self.hashed_bytes(record["original_text_path"], record["content_sha256"])
        self.require(sha256(canonical_json({"metadata": metadata, "text": original.decode("utf-8")})) == record["content_revision_id"], "full-body revision hash differs")
        html = self.hashed_bytes(metadata["source_html_path"], metadata["source_html_sha256"])
        parsed = parse_opus_html(html, entry["id"], self.author_uid)
        self.require(original == parsed["text"].encode("utf-8"), "full-body text differs from literal source word nodes")
        self.require(self.raw(saved["raw_path"]) == parsed["detail"], "full-body source JSON differs from preserved HTML")
        self.require(metadata["source_images"] == parsed["pictures"], "full-body source images differ")
        self.require(metadata["content_completeness"] == parsed["completeness"], "full-body completeness claim differs")
        observation = self.record(saved["observation_path"], "content_observation")
        self.require(observation["record_path"] == saved["record_path"] and observation["observed_at"] == full["http_source"]["collected_at"], "full-body observation differs")
        self.require(dt(metadata["published_at"]) <= dt(observation["observed_at"]), "full-body publication follows collection")
        self.image_refs(entry["id"], full["images"], parsed["pictures"])
        self.counts["full_bodies"] += 1

    def feed_content(self, entry):
        saved, identifier = entry["content"], entry["id"]
        reference = entry["source_observation"]
        self.require(reference["kind"] == "dynamic_feed", "unsupported alternate source kind")
        envelope = self.load(reference["response_path"])
        self.require(envelope["http_status"] == 200 and envelope["response"].get("code") == 0, "fallback feed was not successful")
        item = envelope["response"]["data"]["items"][reference["item_index"]]
        self.require(str(item["id_str"]) == identifier, "feed item identity differs")
        record = self.record(saved["record_path"], "content")
        self.require(record["content_kind"] == "dynamic" and record["content_id"] == identifier, "fallback content identity differs")
        self.require(str(record["metadata"]["author_uid"]) == self.author_uid, "fallback author UID differs")
        expected_metadata, text, _, _ = source_metadata(item)
        self.require(record["metadata"] == expected_metadata, "fallback metadata differs from original feed")
        published = dt(record["metadata"]["published_at"])
        self.require(self.window[0] <= published <= self.window[1], "fallback publication outside requested window")
        original = self.hashed_bytes(record["original_text_path"], record["content_sha256"])
        self.require(original == text.encode("utf-8"), "fallback text differs from original feed")
        revision = sha256(canonical_json({"metadata": record["metadata"], "text": text}))
        self.require(revision == record["content_revision_id"] == saved["content_revision_id"], "fallback revision hash differs")
        self.require(self.raw(saved["raw_path"]) == item, "fallback raw differs from original feed")
        observation = self.record(saved["observation_path"], "content_observation")
        self.require(observation["record_path"] == saved["record_path"] and observation["observed_at"] == envelope["collected_at"], "fallback observation time differs from original feed")
        self.require(published <= dt(observation["observed_at"]), "fallback publication follows collection")
        # Snapshot validation expects the same raw item shape regardless of
        # whether that item came from a feed or a dedicated detail response.
        return record, {"collected_at": envelope["collected_at"], "response": {"data": {"item": item}}}

    def selected_dynamic(self, entry):
        identifier = entry["id"]
        self.run = self.source_run(entry)
        content, detail = self.feed_content(entry) if entry.get("source_observation") else self.content(entry["content"], "dynamic", identifier)
        self.require(entry["metadata"] == content["metadata"], "manifest metadata differs from saved content")
        self.snapshot(entry, detail)
        self.image_refs(identifier, entry["images"], content["metadata"]["source_images"])
        if entry.get("full_body"):
            self.guard(f"full_body:{identifier}", self.full_body, entry)
        if entry.get("video_id"):
            bvid = entry["video_id"]
            if bvid not in self.videos:
                self.videos[bvid] = entry["video"]
                if self.guard(f"video:{bvid}", self.content, entry["video"], "video", bvid):
                    self.counts["videos"] += 1
        if entry.get("capture_issues"):
            self.warnings.append({"scope": identifier, "message": "capture has explicitly recorded gaps", "issues": entry["capture_issues"]})
        self.counts["dynamics"] += 1
        self.per_dynamic.append({"dynamic_id": identifier, "source_run": self.run.as_posix(), "capture_state": entry["capture_state"],
                                 "comment_counts": entry["comment_counts"], "snapshot_path": entry["snapshot"]["snapshot_path"]})

    def inventory_video(self, entry):
        saved, bvid = entry["content"], entry["video_id"]
        self.require(bvid not in self.videos, "duplicate independent inventory video")
        reference = entry["source_observation"]
        self.require(reference["kind"] == "video_inventory", "independent source kind differs")
        envelope = self.load(reference["response_path"])
        self.require(envelope["http_status"] == 200 and envelope["response"].get("code") == 0, "video inventory source failed")
        raw = envelope["response"]["data"]["list"]["vlist"][reference["item_index"]]
        self.require(raw["bvid"] == bvid and str(raw["mid"]) == self.author_uid, "independent source identity differs")
        record = self.record(saved["record_path"], "content")
        self.require(record["content_id"] == bvid and record["content_kind"] == "video", "independent content identity differs")
        metadata = record["metadata"]
        self.require(metadata == entry["metadata"] and metadata["title"] == raw["title"], "independent metadata/title differs")
        self.require(metadata["linked_dynamic_id"] is None, "independent video incorrectly claims a dynamic relation")
        self.require(self.window[0] <= dt(metadata["published_at"]) <= self.window[1], "independent video outside time window")
        original = self.hashed_bytes(record["original_text_path"], record["content_sha256"])
        self.require(original == raw.get("description", "").encode("utf-8"), "independent original description differs")
        self.require(sha256(canonical_json({"metadata": metadata, "text": original.decode("utf-8")})) == record["content_revision_id"] == saved["content_revision_id"], "independent revision hash differs")
        self.require(self.raw(saved["raw_path"]) == raw, "independent raw source differs")
        observation = self.record(saved["observation_path"], "content_observation")
        self.require(observation["record_path"] == saved["record_path"] and observation["observed_at"] == envelope["collected_at"], "independent observation differs")
        self.require(dt(metadata["published_at"]) <= dt(observation["observed_at"]), "independent publication follows collection")
        self.videos[bvid] = saved
        self.counts["videos"] += 1
        self.counts["independent_inventory_videos"] += 1

    def run_selected(self):
        path = Path("runs") / self.run_id / "capture_manifest.json"
        manifest = self.load(path)
        self.require(manifest["schema_version"] == "finml.bilibili_selected_capture/0.1.0", "unexpected selected manifest version")
        self.require(manifest["run_id"] == self.run_id, "run ID mismatch")
        self.author_uid = str(manifest["author_uid"])
        self.window = (dt(manifest["window"]["start"]), dt(manifest["window"]["end"]))
        self.require(manifest["historical_comment_sampling"] == "not_attempted", "selected run claims historical samples")
        ids = set()
        for entry in manifest["records"]:
            if entry["id"] in ids:
                self.errors.append({"scope": entry["id"], "message": "duplicate dynamic in active manifest"})
                continue
            ids.add(entry["id"])
            self.guard(f"dynamic:{entry['id']}", self.selected_dynamic, entry)
        self.run = Path("runs") / self.run_id
        for entry in manifest.get("additional_videos", []):
            self.guard(f"inventory_video:{entry['video_id']}", self.inventory_video, entry)
        if self.path(self.run / "image_analysis_index.json").exists():
            self.guard("image_analysis_index", self.images)
        elif self.expected_images:
            self.warnings.append({"scope": "image_analysis", "message": "image analysis index has not yet been supplied"})
        if manifest.get("failures") or manifest.get("pending_review") or manifest.get("unreviewed_ids"):
            self.warnings.append({"scope": "manifest", "message": "capture or relevance decisions remain incomplete"})
        counts = dict(self.counts)
        counts.update(comment_memberships=counts["hot_memberships"] + counts["latest_memberships"], unique_comments=len(self.unique_comments),
                      active_records_validated=len(self.checked_records), active_files_hash_checked=len(self.checked_hashes))
        return {"schema_version": "finml.bilibili_selected_validation/0.1.0", "run_id": self.run_id, "author_uid": self.author_uid,
                "validated_at": now(), "status": "passed" if not self.errors else "failed", "run_status": manifest["status"],
                "manifest_path": path.as_posix(), "manifest_sha256": sha256(self.path(path).read_bytes()), "counts": counts,
                "counting_policy": "active references only; reused original timestamps retained; explicit source gaps are warnings",
                "errors": self.errors, "warnings": self.warnings, "per_dynamic": self.per_dynamic,
                "limitations": ["Integrity validation does not certify author claims or note accuracy.", "Missing comments and pending image analysis remain explicit gaps."]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True)
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
    result = SelectedValidator(Path(args.root), args.run_id).run_selected()
    write_json(Path(args.root) / "runs" / args.run_id / "validation_selected.json", result)
    print(json.dumps({"status": result["status"], "counts": result["counts"], "errors": result["errors"], "warning_count": len(result["warnings"])}, ensure_ascii=False))
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
