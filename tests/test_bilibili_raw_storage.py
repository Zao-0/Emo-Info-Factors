"""Offline tests for evidence preservation, sampling semantics and new contracts."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from tools.bilibili_raw.storage import RawKolStore, SCHEMA_VERSION, timestamp, validate_record


T0 = "2026-10-31T10:00:00+08:00"
T1 = "2026-11-01T00:37:00+08:00"
T2 = "2026-11-01T00:42:00+08:00"


class BilibiliRawStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = RawKolStore(self.root)
        self.metadata = {"author_uid": "322005137", "author_nickname": "史诗级韭菜",
                         "url": "https://t.bilibili.com/123", "title": None,
                         "published_at": T0, "published_at_raw": 1793412000,
                         "publication_relation": "original"}

    def read(self, path):
        return json.loads((self.root / path).read_text(encoding="utf-8"))

    def content(self, text="原文\r\n第二行　\n\n[微笑]  ", collected_at=T1, raw=None):
        return self.store.save_content("dynamic", "123", self.metadata,
                                       raw or {"desc": text, "likes": 10}, text, collected_at)

    @staticmethod
    def comment(comment_id="456", likes=3, text="评论原文\n不改写"):
        return {"id": comment_id, "author_uid": "777", "author_nickname": "读者",
                "published_at": "2026-10-31T11:00:00+08:00", "text": text,
                "like_count": likes, "raw": {"rpid": comment_id, "like": likes, "text": text}}

    def snapshot(self, sampled_at=T1, hot=None, latest=None, **kwargs):
        return self.store.save_snapshot("dynamic", "123", sampled_at,
                                        {"like_count": 12, "favorite_count": None,
                                         "share_count": 0, "comment_count": 10},
                                        hot or [], latest or [], **kwargs)

    def test_original_whitespace_bytes_and_fields_are_preserved(self):
        text = "标题以外的正文\r\n  保留空格\n\n🙂 #话题#\t"
        result = self.content(text=text)
        self.assertEqual((self.root / result["original_text_path"]).read_bytes(), text.encode("utf-8"))
        self.assertEqual(self.read(result["record_path"])["metadata"], self.metadata)
        self.assertEqual(self.read(result["raw_path"])["desc"], text)

    def test_same_content_deduplicates_but_later_observation_does_not_replace_first(self):
        first = self.content()
        original_bytes = (self.root / first["record_path"]).read_bytes()
        replay = self.content()
        self.assertEqual(first, replay)
        later = self.content(collected_at=T2, raw={"desc": "provider object", "likes": 25})
        self.assertEqual(first["content_revision_id"], later["content_revision_id"])
        self.assertNotEqual(first["raw_path"], later["raw_path"])
        self.assertEqual(later["first_seen_at"], T1)
        self.assertEqual((self.root / first["record_path"]).read_bytes(), original_bytes)
        self.assertEqual(len(list((self.root / "dynamics/123/observations").glob("*.json"))), 2)
        self.assertEqual(len(list((self.root / "dynamics/123/content").glob("*/record.json"))), 1)

    def test_edited_original_gets_new_revision(self):
        first = self.content(text="原文")
        second = self.content(text="更正后的原文", collected_at=T2)
        self.assertNotEqual(first["content_revision_id"], second["content_revision_id"])
        self.assertEqual((self.root / first["original_text_path"]).read_text(encoding="utf-8"), "原文")

    def test_timezone_missing_invalid_and_future_publication_are_rejected(self):
        for value in ("2026-11-01T00:37:00", "2026-13-99T00:37:00+08:00", "yesterday", None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                timestamp(value)
        self.assertEqual(timestamp("2026-10-31T16:37:00Z"), "2026-10-31T16:37:00Z")
        self.metadata["published_at"] = T2
        with self.assertRaises(ValueError):
            self.content()

    def test_exclusive_file_write_is_idempotent_and_blocks_replacement_and_traversal(self):
        self.store.write_json("runs/test.json", {"original": True})
        self.store.write_json("runs/test.json", {"original": True})
        with self.assertRaises(FileExistsError):
            self.store.write_json("runs/test.json", {"original": False})
        with self.assertRaises(ValueError):
            self.store.write_json("../escape.json", {})
        with self.assertRaises(ValueError):
            self.store.save_content("dynamic", "../id", self.metadata, {}, "text", T1)

    def test_comment_entities_deduplicate_while_memberships_and_likes_remain(self):
        first = self.snapshot(hot=[self.comment()], latest=[self.comment()])
        second = self.snapshot(sampled_at=T2, hot=[self.comment(likes=7)], latest=[])
        self.assertEqual(first["unique_comment_count"], 1)
        self.assertEqual(first["membership_count"], 2)
        self.assertEqual(second["unique_comment_count"], 1)
        self.assertEqual(len(list((self.root / "dynamics/123/comments/456").glob("*.json"))), 1)
        one, two = self.read(first["snapshot_path"]), self.read(second["snapshot_path"])
        self.assertEqual([item["sort"] for item in one["comment_memberships"]], ["hot", "latest"])
        self.assertEqual(one["comment_memberships"][0]["like_count"]["value"], 3)
        self.assertEqual(two["comment_memberships"][0]["like_count"]["value"], 7)
        self.assertEqual(one["metrics"]["favorite_count"], {"value": None, "status": "not_reported"})
        self.assertEqual(one["metrics"]["share_count"], {"value": 0, "status": "observed"})
        replay = self.snapshot(sampled_at=T2, hot=[self.comment(likes=7)], latest=[])
        self.assertEqual(replay["snapshot_path"], second["snapshot_path"])

    def test_edited_comment_does_not_overwrite_original(self):
        self.snapshot(hot=[self.comment()])
        self.snapshot(sampled_at=T2, hot=[self.comment(text="edited")])
        self.assertEqual(len(list((self.root / "dynamics/123/comments/456").glob("*.json"))), 2)

    def test_comment_sort_request_times_are_preserved_within_snapshot_cutoff(self):
        hot = dict(self.comment(), sampled_at=T1)
        latest = dict(self.comment(), sampled_at=T2)
        result = self.snapshot(sampled_at=T2, hot=[hot], latest=[latest])
        members = self.read(result["snapshot_path"])["comment_memberships"]
        self.assertEqual([x["sampled_at"] for x in members], [T1, T2])
        with self.assertRaises(ValueError):
            self.snapshot(sampled_at=T1, hot=[latest])

    def test_budget_duplicates_and_invalid_observed_metric_are_rejected(self):
        with self.assertRaises(ValueError):
            self.snapshot(hot=[self.comment(str(x)) for x in range(6)])
        with self.assertRaises(ValueError):
            self.snapshot(latest=[self.comment(str(x)) for x in range(4)])
        with self.assertRaises(ValueError):
            self.snapshot(hot=[self.comment(), self.comment()])
        with self.assertRaises(ValueError):
            self.snapshot(hot=[self.comment()], comment_status={"hot": "access_error", "latest": "observed"})
        with self.assertRaises(ValueError):
            self.store.save_snapshot("dynamic", "123", T1, {"like_count": True}, [], [])

    def test_current_observation_cannot_be_backfilled_as_historical_sample(self):
        record = self.read(self.snapshot()["snapshot_path"])
        self.assertEqual(record["sampling_point"], "current")
        self.assertIsNone(record["scheduled_for"])
        record["sampling_point"] = "T+6h"
        record["scheduled_for"] = T0
        with self.assertRaises(ValueError):
            validate_record(record)

    def test_availability_transition_records_observation_not_invented_deletion_time(self):
        self.snapshot()
        missing = self.snapshot(sampled_at=T2, status="not_found",
                                comment_status={"hot": "not_collected", "latest": "not_collected"})
        change = self.read(missing["snapshot_path"])["availability_change"]
        self.assertEqual(change["from"], "available")
        self.assertEqual(change["to"], "not_found")
        self.assertEqual(change["change_observed_at"], T2)
        self.assertIsNone(change["actual_change_time"])

    def test_image_analysis_is_independent_and_requires_matching_original(self):
        image = self.store.save_image("dynamic", "123", "https://example.com/original.png",
                                      b"fake offline test bytes", T1, 1, extension=".png")
        analysis = {"image_type": "chart", "objective_content": {"visible_labels": ["100", "200"]},
                    "model_inferences": [{"inference": "测试推断", "certainty": "uncertain"}]}
        result = self.store.save_analysis("dynamic", "123", image, analysis, T2)
        self.assertEqual(self.read(result["analysis_path"])["analysis"], analysis)
        self.assertEqual((self.root / image["image_path"]).read_bytes(), b"fake offline test bytes")
        with self.assertRaises(ValueError):
            self.store.save_analysis("dynamic", "123", image,
                                     {"image_type": "chart", "objective_content": {}}, T2)
        broken = dict(image, image_sha256="0" * 64)
        with self.assertRaises(ValueError):
            self.store.save_analysis("dynamic", "123", broken, analysis, T2)

    def test_video_note_stages_keep_exact_markdown_and_actual_remarks(self):
        initial = self.store.save_video_note("BVtest", "initial", "# 初稿\n\n00:01 原文\n", "", T1)
        extra = self.store.save_video_note("BVtest", "supplement", "补充内容", "美股观点依据是什么？", T2)
        self.assertNotEqual(initial["record_path"], extra["record_path"])
        self.assertEqual((self.root / initial["markdown_path"]).read_bytes(), "# 初稿\n\n00:01 原文\n".encode())
        with self.assertRaises(ValueError):
            self.store.save_video_note("BVtest", "initial", "note", "非空备注", T1)
        with self.assertRaises(ValueError):
            self.store.save_video_note("BVtest", "supplement", "note", "", T2)

    def test_every_record_type_validates_against_new_schema_and_negative_cases_fail(self):
        self.content()
        self.snapshot(hot=[self.comment()], latest=[self.comment()])
        image = self.store.save_image("dynamic", "123", "https://example.com/a.jpg", b"test", T1, 1)
        self.store.save_analysis("dynamic", "123", image,
                                 {"image_type": "unknown", "objective_content": {}, "model_inferences": []}, T2)
        self.store.save_video_note("BVtest", "initial", "note", "", T1)
        schema_path = Path(__file__).resolve().parents[1] / "contracts/bilibili-raw-v0.1/record.schema.json"
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        validator = Draft202012Validator(schema, format_checker=FormatChecker())
        types = set()
        records = []
        for path in self.root.rglob("*.json"):
            record = json.loads(path.read_text(encoding="utf-8"))
            if record.get("schema_version") == SCHEMA_VERSION:
                types.add(record["record_type"])
                records.append(record)
                self.assertEqual(list(validator.iter_errors(record)), [], str(path))
        self.assertEqual(types, {"content", "content_observation", "comment", "snapshot", "image", "image_analysis", "video_note"})
        snapshot = next(record for record in records if record["record_type"] == "snapshot")
        for alter in (
            lambda value: value.update(sampled_at="2026-11-01T00:37:00"),
            lambda value: value.update(sampling_point="T+24h"),
            lambda value: value["metrics"]["favorite_count"].update(value=0),
            lambda value: value.update(historical_replay_eligible=True),
        ):
            bad = copy.deepcopy(snapshot)
            alter(bad)
            self.assertTrue(list(validator.iter_errors(bad)))


if __name__ == "__main__":
    unittest.main()
