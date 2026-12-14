"""Offline incremental capture tests, including sampling and partial failures."""
import argparse
import contextlib
import copy
from datetime import datetime
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.bilibili_raw.capture_selected import capture, find_video_reference, source_metadata, preserve_failed_details_from_feed, archive_inventory_video
from tools.bilibili_raw.collector import SourceError
from tools.bilibili_raw.opus_full_text import parse_opus_html
from tools.bilibili_raw.storage import RawKolStore
from tools.bilibili_raw.validate_selected import SelectedValidator


UID = "322005137"
START = "2026-10-26T12:37:18+08:00"
END = "2026-11-02T12:37:18+08:00"
AT = "2026-11-02T12:45:00+08:00"
HOT = "2026-11-02T12:45:01+08:00"
LATEST = "2026-11-02T12:45:02+08:00"


def epoch(value):
    return int(datetime.fromisoformat(value).timestamp())


def source(cid="123"):
    return {"id_str": cid, "type": "DYNAMIC_TYPE_DRAW", "basic": {"comment_id_str": "99", "comment_type": 11},
        "modules": {"module_author": {"mid": UID, "name": "史诗级韭菜", "pub_ts": epoch(START)},
        "module_dynamic": {"major": {"type": "MAJOR_TYPE_OPUS", "opus": {"title": "市场记录", "jump_url": f"//www.bilibili.com/opus/{cid}",
            "summary": {"text": "原文\r\n\n第二行　 ", "has_more": False}, "pics": []}}},
        "module_stat": {"like": {"count": 0}, "comment": {"count": 10}, "forward": {"count": 1}}}}


def envelope(data, at=AT):
    return {"http_status": 200, "collected_at": at, "response": {"code": 0, "data": data}}


class FakeApi:
    def __init__(self, item=None, bad_hot=False, bad_image=False):
        self.item = item or source()
        self.bad_hot, self.bad_image = bad_hot, bad_image
        self.requests, self.calls = 0, []

    def get(self, label, endpoint, params):
        self.requests += 1
        self.calls.append((label, params))
        if label.startswith("detail"):
            return envelope({"item": copy.deepcopy(self.item)})
        if label.endswith("hot") and self.bad_hot:
            raise RuntimeError("fixture access error")
        if label.startswith("comments"):
            hot = label.endswith("hot")
            values = [1, 2, 3, 4, 5] if hot else [1, 7, 8]
            rows = [{"rpid_str": str(cid), "mid": "7", "member": {"uname": "读者"}, "ctime": epoch(END) - index,
                     "content": {"message": f"评论 {cid}\n原话"}, "like": 100 if index == 1 else index} for index, cid in enumerate(values)]
            return envelope({"replies": rows}, HOT if hot else LATEST)
        if label.startswith("video"):
            return envelope({"bvid": "BV1UvsR6PEMU", "owner": {"mid": UID, "name": "作者"}, "title": "付费视频",
                             "pubdate": epoch(START), "duration": 1035, "desc": "原简介", "is_upower_exclusive": True})
        raise AssertionError(label)

    def image(self, url):
        if self.bad_image:
            raise RuntimeError("fixture image error")
        return b"\x89PNG\r\n\x1a\nfixture", AT


class SelectedCaptureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.run = self.root / "runs" / "seven_20261102_7d"
        self.run.mkdir(parents=True)
        self.selection = self.run / "selection.json"
        self.args = argparse.Namespace(uid=UID, run_id=self.run.name, output=str(self.root), selection=str(self.selection),
                                       cookie_config="DOES_NOT_EXIST", max_requests=100)
        self.discovery = {"uid": UID, "window": {"start": START, "end": END}, "items": [{"id": "123", "known_archived": False}]}
        self.decisions = {"author_uid": UID, "items": [{"dynamic_id": "123", "decision": "keep", "reason": "市场观点", "reviewer": "test"}]}
        self.save_inputs()

    def save_inputs(self):
        (self.run / "discovery.json").write_text(json.dumps(self.discovery), encoding="utf-8")
        self.selection.write_text(json.dumps(self.decisions), encoding="utf-8")

    def execute(self, api):
        with contextlib.redirect_stdout(io.StringIO()):
            return capture(self.args, api=api)

    def test_keeps_raw_format_and_actual_sort_observation_times(self):
        result = self.execute(FakeApi())
        self.assertEqual(result["status"], "complete")
        entry = result["records"][0]
        self.assertEqual((self.root / entry["content"]["original_text_path"]).read_bytes(), "原文\r\n\n第二行　 ".encode())
        snapshot = json.loads((self.root / entry["snapshot"]["snapshot_path"]).read_text())
        members = snapshot["comment_memberships"]
        self.assertEqual(len(members), 8)
        self.assertEqual(snapshot["unique_comment_count"], 7)
        self.assertEqual(members[0]["comment_id"], "1")
        self.assertEqual(members[1]["like_count"]["value"], 100)  # not re-ranked by likes
        self.assertEqual(members[0]["sampled_at"], HOT)
        self.assertEqual(members[-1]["sampled_at"], LATEST)
        self.assertIsNone(snapshot["metrics"]["favorite_count"]["value"])

    def test_completed_item_is_not_recaptured_on_restart(self):
        first = self.execute(FakeApi())
        api = FakeApi()
        second = self.execute(api)
        self.assertEqual(api.calls, [])
        self.assertEqual(first["records"], second["records"])
        self.assertEqual(len(list((self.root / "dynamics/123/snapshots").glob("*.json"))), 1)

    def test_restart_preserves_independent_inventory_video_and_original_files(self):
        self.execute(FakeApi())
        bvid = "BV1WSxM6wEXk"
        inventory_path = self.run / "responses" / "video_inventory.json"
        inventory_path.parent.mkdir(parents=True, exist_ok=True)
        video = {"bvid": bvid, "mid": UID, "author": "史诗级韭菜", "title": "央行消息",
                 "created": epoch(START), "length": "05:55", "description": "原始简介\n  保留格式"}
        inventory_path.write_text(json.dumps(envelope({"list": {"vlist": [video]}})), encoding="utf-8")
        self.discovery["video_inventory"] = {"source_response": inventory_path.relative_to(self.root).as_posix()}
        self.save_inputs()
        archived = archive_inventory_video(self.root, self.run.name, bvid, "独立上传视频已完成市场相关性审阅")
        expected = copy.deepcopy(archived["additional_videos"])
        originals = {path: path.read_bytes() for folder in ("dynamics", "videos")
                     for path in (self.root / folder).rglob("*") if path.is_file()}
        for _ in range(2):
            api = FakeApi()
            result = self.execute(api)
            self.assertEqual(api.calls, [])
            self.assertEqual(result.get("additional_videos"), expected)
            self.assertEqual(result["counts"]["additional_inventory_videos"], 1)
            self.assertEqual(originals, {path: path.read_bytes() for folder in ("dynamics", "videos")
                                        for path in (self.root / folder).rglob("*") if path.is_file()})

    def test_prior_manifest_reference_is_reused_without_new_snapshot(self):
        original = self.execute(FakeApi())
        other = self.root / "runs" / "previous"
        other.mkdir()
        (other / "run_manifest.json").write_text(json.dumps({"records": original["records"]}), encoding="utf-8")
        (self.run / "capture_manifest.json").unlink()
        api = FakeApi()
        result = self.execute(api)
        self.assertEqual(api.calls, [])
        self.assertEqual(result["records"][0]["capture_state"], "reused_prior_capture")
        self.assertEqual(result["counts"]["reused"], 1)

    def test_excluded_and_pending_ids_are_not_requested(self):
        self.discovery["items"] += [{"id": "124"}, {"id": "125"}]
        self.decisions["items"] += [{"dynamic_id": "124", "decision": "exclude", "reason": "生活话题"},
                                     {"dynamic_id": "125", "decision": "pending", "reason": "尚未审阅"}]
        self.save_inputs()
        api = FakeApi()
        result = self.execute(api)
        self.assertEqual(len(result["excluded"]), 1)
        self.assertEqual(len(result["pending_review"]), 1)
        self.assertTrue(all("124" not in label and "125" not in label for label, _ in api.calls))

    def test_comment_failure_does_not_lose_original_or_latest(self):
        result = self.execute(FakeApi(bad_hot=True))
        entry = result["records"][0]
        self.assertTrue((self.root / entry["content"]["original_text_path"]).exists())
        self.assertEqual(entry["comment_counts"], {"hot": 0, "latest": 3})
        self.assertEqual(entry["comment_status"]["hot"], "access_error")
        self.assertEqual(result["status"], "partial")

    def test_image_failure_retains_text_and_sample(self):
        item = source()
        item["modules"]["module_dynamic"]["major"]["opus"]["pics"] = [{"url": "https://i0.hdslb.com/a.png"}]
        result = self.execute(FakeApi(item, bad_image=True))
        self.assertEqual(result["records"][0]["comment_counts"]["hot"], 5)
        self.assertEqual(result["records"][0]["capture_issues"][0]["stage"], "image")

    def test_access_block_is_not_claimed_full_text(self):
        item = source()
        item["modules"]["module_dynamic"]["major"] = {"type": "MAJOR_TYPE_BLOCKED", "blocked": {"title": "充电专属"}}
        result = self.execute(FakeApi(item))
        entry = result["records"][0]
        self.assertEqual(entry["metadata"]["content_completeness"], "access_restricted")
        self.assertEqual(entry["capture_state"], "partial")

    def test_paid_video_link_can_supply_actual_bvid(self):
        item = source()
        item["modules"]["module_dynamic"]["major"] = {"type": "MAJOR_TYPE_UPOWER_COMMON", "upower_common": {"title": "充电", "jump_url": "//www.bilibili.com/video/BV1UvsR6PEMU"}}
        self.assertEqual(find_video_reference(item), {"bvid": "BV1UvsR6PEMU"})
        result = self.execute(FakeApi(item))
        self.assertEqual(result["records"][0]["video_id"], "BV1UvsR6PEMU")
        self.assertEqual(result["records"][0]["video_access_status"], "metadata_observed_playback_not_yet_tested")

    def test_invalid_selection_is_rejected_before_requests(self):
        self.decisions["author_uid"] = "1234"
        self.save_inputs()
        api = FakeApi()
        with self.assertRaises(ValueError):
            self.execute(api)
        self.assertFalse(api.calls)

    def test_http_412_stops_remaining_comment_requests(self):
        api = FakeApi()
        original = api.get
        def throttled(label, endpoint, params):
            if label.endswith("hot"):
                api.calls.append((label, params))
                raise SourceError("comments: http=412 api_code=None")
            return original(label, endpoint, params)
        api.get = throttled
        result = self.execute(api)
        self.assertEqual(result["records"][0]["comment_status"], {"hot": "access_error", "latest": "not_collected"})
        self.assertFalse(any(label.endswith("latest") for label, _ in api.calls))

    def test_explicit_pause_still_preserves_content_without_comment_requests(self):
        self.args.skip_comments = True
        api = FakeApi()
        result = self.execute(api)
        self.assertTrue((self.root / result["records"][0]["content"]["record_path"]).exists())
        self.assertFalse(any(label.startswith("comments") for label, _ in api.calls))
        self.assertEqual(result["records"][0]["comment_status"], {"hot": "not_collected", "latest": "not_collected"})

    def test_feed_fallback_uses_earlier_timestamp_and_no_api_retry(self):
        result = self.execute(FakeApi())
        result["records"] = []
        result["failures"] = [{"id": "123", "stage": "content", "survival_status": "unknown", "error_type": "SourceError", "detail": "detail_123: http=412 api_code=None"}]
        result["counts"]["captured_new"] = 0
        (self.run / "capture_manifest.json").write_text(json.dumps(result), encoding="utf-8")
        self.discovery["items"][0].update(source_response="runs/seven_20261102_7d/responses/feed_01.json", source_item_index=0)
        self.save_inputs()
        responses = self.run / "responses"
        responses.mkdir()
        earlier = "2026-11-02T12:40:00+08:00"
        (responses / "feed_01.json").write_text(json.dumps(envelope({"items": [source()]}, earlier)), encoding="utf-8")
        (responses / "detail_123.json").write_text(json.dumps({"http_status": 412, "response": {}, "collected_at": AT}), encoding="utf-8")
        api = FakeApi()
        with patch("tools.bilibili_raw.capture_selected.ApiClient", return_value=api), contextlib.redirect_stdout(io.StringIO()):
            recovered = preserve_failed_details_from_feed(self.root, self.run.name, "DOES_NOT_EXIST")
        self.assertFalse(api.calls)
        entry = recovered["records"][0]
        self.assertEqual(entry["observed_at"], earlier)
        self.assertEqual(entry["source_observation"]["kind"], "dynamic_feed")
        validation = SelectedValidator(self.root, self.run.name).run_selected()
        self.assertEqual(validation["errors"], [])


class OpusProjectionTests(unittest.TestCase):
    def fixture(self, *, preview=False, unknown=False):
        nodes = [{"type": "TEXT_NODE_TYPE_WORD", "word": {"words": "原句\n保留　 "}},
                 {"type": "TEXT_NODE_TYPE_RICH", "rich": {"text": "链接原标签", "orig_text": "https://example.test/"}}]
        if unknown:
            nodes.append({"type": "FUTURE_NODE", "payload": "not guessed"})
        state = {"id": "123", "isPreview": preview, "detail": {"id_str": "123", "basic": {"uid": UID}, "modules": [
            {"module_title": {"text": "标题"}}, {"module_content": {"paragraphs": [
                {"text": {"nodes": nodes}}, {"text": {"nodes": []}},
                {"pic": {"pics": [{"url": "https://i0.hdslb.com/x.png"}]}},
                {"pic": {"pics": [{"url": "https://i0.hdslb.com/x.png"}]}}]}}]}}
        return ("<html><script>window.__INITIAL_STATE__=" + json.dumps(state) + ";</script></html>").encode()

    def test_literal_text_whitespace_and_image_relations_are_retained(self):
        result = parse_opus_html(self.fixture(), "123", UID)
        self.assertEqual(result["text"], "原句\n保留　 链接原标签\n")
        self.assertEqual(len(result["pictures"]), 1)
        self.assertEqual(len(result["paragraphs"]), 4)
        self.assertEqual(result["completeness"], "full_page_paragraphs_observed")

    def test_preview_or_unknown_nodes_cannot_claim_complete(self):
        self.assertEqual(parse_opus_html(self.fixture(preview=True), "123", UID)["completeness"], "access_restricted")
        self.assertEqual(parse_opus_html(self.fixture(unknown=True), "123", UID)["completeness"], "partial")

    def test_mismatched_opus_uid_rejected(self):
        with self.assertRaises(SourceError):
            parse_opus_html(self.fixture(), "123", "999")


if __name__ == "__main__":
    unittest.main()
