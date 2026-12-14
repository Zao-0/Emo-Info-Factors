"""Synthetic offline evidence chains and deliberate corruption checks."""

import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from tools.bilibili_raw.storage import RawKolStore, canonical_json, sha256
from tools.bilibili_raw.validate import validate_run

T0 = "2026-10-31T10:00:00+08:00"
T1 = "2026-11-01T00:40:00+08:00"
T2 = "2026-11-01T00:41:00+08:00"
T3 = "2026-11-01T00:42:00+08:00"


class BilibiliRawValidationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = RawKolStore(self.root)
        self.run_id = "offline_test"
        self.run = self.root / "runs" / self.run_id
        self.run.mkdir(parents=True)
        self.fixture()

    def write(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(canonical_json(value))

    def envelope(self, data, collected_at=T1):
        return {"http_status": 200, "collected_at": collected_at, "response": {"code": 0, "data": data}}

    def fixture(self):
        source_image = {"url": "https://example.org/a.png", "width": 1, "height": 1}
        timestamp = int(datetime.fromisoformat(T0).timestamp())
        item = {"id_str": "123", "modules": {
            "module_author": {"mid": "322005137", "pub_ts": timestamp},
            "module_dynamic": {"major": {"opus": {"summary": {"text": "原文\r\n空格  ", "has_more": False}, "pics": [source_image]}}},
            "module_stat": {"like": {"count": 4}, "forward": {"count": 0}, "comment": {"count": 1}},
        }}
        metadata = {"author_uid": "322005137", "author_nickname": "测试作者", "url": "https://t.bilibili.com/123",
                    "published_at": T0, "title": "", "source_images": [source_image]}
        detail = self.envelope({"item": item})
        self.write(self.run / "responses/detail_123.json", detail)
        content = self.store.save_content("dynamic", "123", metadata, item, "原文\r\n空格  ", T1)
        image = self.store.save_image("dynamic", "123", source_image["url"], b"offline image", T1, 1, extension=".png")
        analysis = self.store.save_analysis("dynamic", "123", image,
                    {"image_type": "unknown", "objective_content": {}, "model_inferences": []}, T3)
        self.analysis_index = {"items": [{"dynamic_id": "123", "position": 1, "analysis_path": analysis["analysis_path"]}]}
        self.write(self.run / "image_analysis_index.json", self.analysis_index)
        reply = {"rpid": 987, "mid": 777, "member": {"uname": "读者"}, "ctime": timestamp + 60,
                 "content": {"message": "评论\n原文"}, "like": 2}
        replies = {}
        comments = {}
        for sort, collected_at in (("hot", T1), ("latest", T2)):
            replies[sort] = self.envelope({"replies": [reply]}, collected_at)
            self.write(self.run / f"responses/comments_123_{sort}.json", replies[sort])
            comments[sort] = [{"id": "987", "author_uid": "777", "author_nickname": "读者",
                               "published_at": datetime.fromtimestamp(timestamp + 60, datetime.fromisoformat(T0).tzinfo).isoformat(),
                               "text": reply["content"]["message"], "like_count": 2, "raw": reply, "sampled_at": collected_at}]
        snapshot = self.store.save_snapshot("dynamic", "123", T2,
                    {"like_count": 4, "favorite_count": None, "share_count": 0, "comment_count": 1},
                    comments["hot"], comments["latest"], raw={"engagement_observed_at": T1,
                    "engagement_source": item["modules"]["module_stat"], "comment_responses": replies, "sampling_window_start": T1})
        video = {"bvid": "BVtest", "title": "视频标题", "pubdate": timestamp, "desc": "视频简介"}
        self.write(self.run / "responses/video_BVtest.json", self.envelope(video))
        vm = dict(metadata, title="视频标题", url="https://www.bilibili.com/video/BVtest")
        saved_video = self.store.save_content("video", "BVtest", vm, video, video["desc"], T1)
        inventory = self.envelope({"list": {"vlist": [{"bvid": "BVtest", "created": timestamp}]}, "page": {"count": 1}}, T2)
        self.write(self.run / "responses/video_inventory.json", inventory)
        self.manifest = {"schema_version": "finml.bilibili_run/0.1.0", "run_id": self.run_id,
            "author_uid": "322005137", "status": "complete", "feed_boundary_reached": True,
            "window": {"start": "2026-10-31T00:00:00+08:00", "end": T3},
            "sampling": {"point": "current", "historical_samples": "not_collected"}, "failures": [],
            "records": [{"id": "123", "metadata": metadata, "content": content, "snapshot": snapshot,
                         "images": [image], "comment_counts": {"hot": 1, "latest": 1}}],
            "additional_videos": [{"video_id": "BVtest", "content": saved_video}],
            "video_inventory": {"status": "observed", "response_path": f"runs/{self.run_id}/responses/video_inventory.json",
                                "observed_at": T2, "selected_video_ids": ["BVtest"], "page_size": 1, "boundary_reached": True}}
        self.write(self.run / "run_manifest.json", self.manifest)

    def test_read_only_validation_counts_active_references_and_preserves_files(self):
        before = {str(path): path.read_bytes() for path in self.root.rglob("*") if path.is_file()}
        report = validate_run(self.root, self.run_id, scan_all=True)
        self.assertEqual(report["status"], "passed", report["errors"])
        self.assertEqual(report["counts"]["dynamics"], 1)
        self.assertEqual(report["counts"]["videos"], 1)
        self.assertEqual(report["counts"]["comment_memberships"], 2)
        self.assertEqual(report["counts"]["unique_comments"], 1)
        self.assertEqual(report["counts"]["images"], report["counts"]["image_analyses"])
        after = {str(path): path.read_bytes() for path in self.root.rglob("*") if path.is_file()}
        self.assertEqual(before, after)

    def test_modified_original_is_detected(self):
        path = self.root / self.manifest["records"][0]["content"]["original_text_path"]
        path.write_bytes(b"overwritten")
        report = validate_run(self.root, self.run_id)
        self.assertEqual(report["status"], "failed")
        self.assertTrue(any("SHA-256 mismatch" in x["message"] for x in report["errors"]))

    def test_validly_rehashed_but_wrong_member_time_is_detected(self):
        entry = self.manifest["records"][0]
        old = self.root / entry["snapshot"]["snapshot_path"]
        record = json.loads(old.read_text(encoding="utf-8"))
        record["comment_memberships"][0]["sampled_at"] = T2
        path = old.parent / (sha256(canonical_json(record)) + ".json")
        self.write(path, record)
        entry["snapshot"]["snapshot_path"] = path.relative_to(self.root).as_posix()
        self.write(self.run / "run_manifest.json", self.manifest)
        report = validate_run(self.root, self.run_id)
        self.assertEqual(report["status"], "failed")
        self.assertTrue(any("actual sort response" in x["message"] for x in report["errors"]))

    def test_missing_image_analysis_is_detected(self):
        self.write(self.run / "image_analysis_index.json", {"items": []})
        report = validate_run(self.root, self.run_id)
        self.assertEqual(report["status"], "failed")
        self.assertTrue(any("lack indexed analyses" in x["message"] for x in report["errors"]))

    def test_missing_video_from_manifest_is_detected_against_independent_inventory(self):
        self.manifest["additional_videos"] = []
        self.write(self.run / "run_manifest.json", self.manifest)
        report = validate_run(self.root, self.run_id)
        self.assertEqual(report["status"], "failed")
        self.assertTrue(any("selected video IDs differ" in x["message"] for x in report["errors"]))

    def test_archived_snapshot_is_not_counted_as_another_current_sample(self):
        entry = self.manifest["records"][0]
        snapshot = json.loads((self.root / entry["snapshot"]["snapshot_path"]).read_text(encoding="utf-8"))
        snapshot["notes"] = ["superseded normalization"]
        path = self.root / "dynamics/123/snapshots" / (sha256(canonical_json(snapshot)) + ".json")
        self.write(path, snapshot)
        report = validate_run(self.root, self.run_id, scan_all=True)
        self.assertEqual(report["status"], "passed", report["errors"])
        self.assertEqual(report["counts"]["snapshots"], 1)
        self.assertEqual(report["counts"]["comment_memberships"], 2)
        self.assertGreater(report["archive_scan"]["records_scanned"], report["counts"]["active_records_validated"])


if __name__ == "__main__":
    unittest.main()
