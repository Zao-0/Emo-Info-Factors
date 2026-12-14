"""Offline source-adapter tests for time, original evidence and sampling integrity."""
import argparse
import contextlib
import copy
from datetime import datetime
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from tools.bilibili_raw import collector
from tools.bilibili_raw.storage import RawKolStore


START = "2026-10-31T00:00:00+08:00"
END = "2026-11-01T00:00:00+08:00"
DETAIL_TIME = "2026-11-01T00:04:00+08:00"
HOT_TIME = "2026-11-01T00:05:00+08:00"
LATEST_TIME = "2026-11-01T00:06:00+08:00"


def epoch(value):
    return int(datetime.fromisoformat(value).timestamp())


def item(item_id, published=START, text="原文\r\n\n第二段　[doge]  ", pinned=False):
    result = {"id_str": item_id, "type": "DYNAMIC_TYPE_DRAW",
              "basic": {"comment_id_str": "99", "comment_type": 11},
              "modules": {
                  "module_author": {"mid": 322005137, "name": "史诗级韭菜", "pub_ts": epoch(published)},
                  "module_dynamic": {"major": {"opus": {"title": "原题", "jump_url": f"//www.bilibili.com/opus/{item_id}",
                                                              "summary": {"text": text, "has_more": False,
                                                                          "rich_text_nodes": [{"type": "TEXT", "text": text}]},
                                                              "pics": []}}},
                  "module_stat": {"like": {"count": 0}, "comment": {"count": 8}, "forward": {"count": 2}}}}
    if pinned:
        result["modules"]["module_tag"] = {"text": "置顶"}
    return result


def reply(comment_id, at, likes, uid=7):
    value = {"rpid_str": str(comment_id), "ctime": epoch(at), "content": {"message": f"评论 {comment_id}\n原文"}, "like": likes}
    if uid is not None:
        value["member"] = {"mid": str(uid), "uname": "评论作者"}
    return value


def envelope(data, at=DETAIL_TIME):
    return {"http_status": 200, "requested_at": at, "collected_at": at, "response": {"code": 0, "data": data}}


class FakeApi:
    def __init__(self, feeds, details, latest_bad=False):
        self.feeds = feeds
        self.details = details
        self.latest_bad = latest_bad
        self.requests = 0
        self.calls = []

    def get(self, label, endpoint, params):
        self.calls.append((label, endpoint, params))
        self.requests += 1
        if label.startswith("feed_"):
            return envelope(self.feeds[int(label[-2:]) - 1])
        if label.startswith("detail_"):
            return envelope({"item": copy.deepcopy(self.details[label[7:]])})
        if label.startswith("comments_"):
            if label.endswith("_hot"):
                # Platform hot rank intentionally differs from descending like count.
                rows = [reply(i, START, likes, uid=None if i == 1 else 7) for i, likes in [(1, 3), (2, 90), (3, 2), (4, 7), (5, 0), (6, 100)]]
                return envelope({"replies": rows}, HOT_TIME)
            rows = [reply(1, "2026-10-31T23:59:00+08:00", 3), reply(8, "2026-10-31T23:58:00+08:00", 0), reply(9, "2026-10-31T23:57:00+08:00", 1), reply(10, START, 0)]
            if self.latest_bad:
                rows.reverse()
            return envelope({"replies": rows}, LATEST_TIME)
        if label.startswith("video_"):
            return envelope({"bvid": label[6:], "owner": {"mid": 322005137, "name": "史诗级韭菜"},
                             "title": "投稿视频", "pubdate": epoch(START), "duration": 61, "desc": "视频原简介\n"})
        raise AssertionError(label)


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.cookie = self.root / "cookie.json"
        self.cookie.write_text('{"bilibili":{"cookie":"fixture"}}', encoding="utf-8")
        self.args = argparse.Namespace(uid="322005137", run_id="test-run", start=START, end=END,
                                       max_pages=4, max_items=40, output=str(self.root / "data"),
                                       cookie_config=str(self.cookie), reprocess_cached=False)
        self.inventory = envelope({"list": {"vlist": []}, "page": {"count": 0}}, LATEST_TIME)

    def read(self, relative):
        return json.loads((Path(self.args.output) / relative).read_text(encoding="utf-8"))

    def run_collect(self, api, inventory=None):
        with patch.object(collector, "ApiClient", return_value=api), \
                patch.object(collector, "fetch_inventory", return_value=inventory or self.inventory), \
                contextlib.redirect_stdout(io.StringIO()):
            return collector.collect(self.args)

    def single_api(self, latest_bad=False):
        obj = item("123")
        return FakeApi([{"items": [obj], "has_more": False}], {"123": obj}, latest_bad=latest_bad)

    def test_bounds_are_inclusive_and_old_pinned_item_does_not_end_pagination(self):
        pinned = item("1", "2026-04-03T16:00:00+08:00", pinned=True)
        upper = item("2", END)
        future = item("3", "2026-11-01T00:00:01+08:00")
        lower = item("4", START)
        older = item("5", "2026-10-30T23:59:59+08:00")
        api = FakeApi([{"items": [pinned, future, upper], "has_more": True, "offset": "page2"},
                       {"items": [lower, older], "has_more": True, "offset": "page3"}], {"2": upper, "4": lower})
        manifest = self.run_collect(api)
        self.assertEqual([r["id"] for r in manifest["records"]], ["2", "4"])
        self.assertEqual(len(manifest["feed_pages"]), 2)
        self.assertTrue(manifest["feed_boundary_reached"])

    def test_original_text_and_images_participate_in_content_revision(self):
        first = item("123")
        metadata, text, _, _ = collector.extract_content(first)
        self.assertEqual(text, "原文\r\n\n第二段　[doge]  ")
        self.assertEqual(metadata["rich_text_nodes"][0]["text"], text)
        store = RawKolStore(Path(self.args.output))
        saved = store.save_content("dynamic", "123", metadata, first, text, DETAIL_TIME)
        self.assertEqual((store.root / saved["original_text_path"]).read_bytes(), text.encode("utf-8"))
        image_changed = copy.deepcopy(first)
        image_changed["modules"]["module_dynamic"]["major"]["opus"]["pics"] = [{"url": "https://i0.hdslb.com/source-original.png", "width": 1080}]
        changed_metadata, same_text, _, _ = collector.extract_content(image_changed)
        changed = store.save_content("dynamic", "123", changed_metadata, image_changed, same_text, DETAIL_TIME)
        self.assertNotEqual(saved["content_revision_id"], changed["content_revision_id"])

    def test_has_more_unknown_false_and_true_are_distinct(self):
        obj = item("123")
        summary = obj["modules"]["module_dynamic"]["major"]["opus"]["summary"]
        for value, expected in [(False, "source_reports_complete"), (True, "partial"), (None, "not_declared")]:
            summary["has_more"] = value
            metadata, _, _, _ = collector.extract_content(obj)
            self.assertEqual(metadata["content_completeness"], expected)
            self.assertIs(metadata["source_has_more"], value)
        del summary["has_more"]
        self.assertEqual(collector.extract_content(obj)[0]["content_completeness"], "not_declared")

    def test_comment_ranks_quotas_unknown_uid_and_actual_sampling_times(self):
        api = self.single_api()
        manifest = self.run_collect(api)
        record = manifest["records"][0]
        snapshot = self.read(record["snapshot"]["snapshot_path"])
        members = snapshot["comment_memberships"]
        hot = [v for v in members if v["sort"] == "hot"]
        latest = [v for v in members if v["sort"] == "latest"]
        self.assertEqual([v["comment_id"] for v in hot], ["1", "2", "3", "4", "5"])
        self.assertEqual([v["rank"] for v in hot], [1, 2, 3, 4, 5])
        self.assertEqual([v["comment_id"] for v in latest], ["1", "8", "9"])
        self.assertEqual(len(members), 8)
        self.assertEqual(snapshot["unique_comment_count"], 7)
        self.assertIsNone(self.read(hot[0]["comment_record_path"])["author_uid"])
        self.assertTrue(all(v["sampled_at"] == HOT_TIME for v in hot))
        self.assertTrue(all(v["sampled_at"] == LATEST_TIME for v in latest))
        self.assertEqual(snapshot["sampling_point"], "current")
        self.assertIsNone(snapshot["scheduled_for"])
        self.assertEqual(snapshot["metrics"]["like_count"], {"value": 0, "status": "observed"})
        self.assertEqual(snapshot["metrics"]["favorite_count"], {"value": None, "status": "not_reported"})
        requests = [p for label, _, p in api.calls if label.startswith("comments_")]
        self.assertEqual([(p["sort"], p["ps"]) for p in requests], [(2, 5), (0, 3)])

    def test_nonchronological_latest_is_missing_not_relabelled_as_latest(self):
        manifest = self.run_collect(self.single_api(latest_bad=True))
        snapshot = self.read(manifest["records"][0]["snapshot"]["snapshot_path"])
        self.assertEqual(snapshot["comment_status"]["latest"], "access_error")
        self.assertFalse(any(v["sort"] == "latest" for v in snapshot["comment_memberships"]))
        self.assertEqual(snapshot["availability"], "available")
        self.assertEqual(manifest["status"], "partial")

    def test_complete_run_reuse_does_not_read_credentials_or_create_observations(self):
        first = self.run_collect(self.single_api())
        before = {str(p): p.read_bytes() for p in Path(self.args.output).rglob("*.json")}
        self.cookie.unlink()
        with patch.object(collector, "ApiClient", side_effect=AssertionError("network init forbidden")), \
                patch.object(collector, "fetch_inventory", side_effect=AssertionError("inventory forbidden")), \
                contextlib.redirect_stdout(io.StringIO()):
            second = collector.collect(self.args)
        after = {str(p): p.read_bytes() for p in Path(self.args.output).rglob("*.json")}
        self.assertEqual(first, second)
        self.assertEqual(before, after)

    def test_cached_reprocessing_does_not_manufacture_a_new_snapshot(self):
        first = self.run_collect(self.single_api())
        self.args.reprocess_cached = True
        second = self.run_collect(self.single_api())
        self.assertEqual(first["records"][0]["snapshot"], second["records"][0]["snapshot"])
        snapshots = list((Path(self.args.output) / "dynamics/123/snapshots").glob("*.json"))
        self.assertEqual(len(snapshots), 1)

    def test_video_inventory_adds_video_missing_from_dynamic_feed(self):
        api = FakeApi([{"items": [], "has_more": False}], {})
        inventory = envelope({"list": {"vlist": [{"bvid": "BV1Y7xi6oEYA", "created": epoch(START)}]}, "page": {"count": 1}})
        manifest = self.run_collect(api, inventory)
        self.assertEqual(manifest["video_inventory"]["selected_video_ids"], ["BV1Y7xi6oEYA"])
        self.assertEqual(manifest["additional_videos"][0]["video_id"], "BV1Y7xi6oEYA")
        self.assertEqual(manifest["status"], "complete")

    def test_video_first_page_without_boundary_makes_run_partial(self):
        api = FakeApi([{"items": [], "has_more": False}], {})
        inventory = envelope({"list": {"vlist": [{"bvid": "BV1Y7xi6oEYA", "created": epoch("2026-11-01T01:00:00+08:00")}]}, "page": {"count": 60}})
        manifest = self.run_collect(api, inventory)
        self.assertFalse(manifest["video_inventory"]["boundary_reached"])
        self.assertEqual(manifest["status"], "partial")

    def test_same_run_id_cannot_relabel_another_author(self):
        self.run_collect(self.single_api())
        self.args.uid = "777"
        with self.assertRaises(ValueError), contextlib.redirect_stdout(io.StringIO()):
            collector.collect(self.args)

    def test_invalid_time_window_is_rejected_before_credential_or_output_io(self):
        for start, end in [("2026-10-31T00:00:00", END), (END, START), (START, START)]:
            self.args.start, self.args.end = start, end
            with patch.object(collector, "ApiClient", side_effect=AssertionError("should validate first")) as api:
                with self.assertRaises(ValueError):
                    collector.collect(self.args)
            api.assert_not_called()
            self.assertFalse(Path(self.args.output).exists())

    def test_api_response_cache_preserves_timestamp_and_does_not_request(self):
        session = Mock()
        session.headers = {}
        with patch("requests.Session", return_value=session):
            api = collector.ApiClient(self.cookie, self.root / "run", "322005137")
        cached = envelope({"replies": []}, HOT_TIME)
        cached["url"] = "https://api.bilibili.com/x/v2/reply?type=11&oid=99&sort=2&pn=1&ps=5"
        collector.write_json(api.run_dir / "responses/hot.json", cached)
        self.cookie.unlink()
        observed = api.get("hot", "/x/v2/reply", {"type": 11, "oid": "99", "sort": 2, "pn": 1, "ps": 5})
        self.assertEqual(observed, cached)
        self.assertEqual(api.requests, 0)
        session.get.assert_not_called()

    def test_cache_cannot_be_reused_for_a_different_sort(self):
        session = Mock()
        session.headers = {}
        with patch("requests.Session", return_value=session):
            api = collector.ApiClient(self.cookie, self.root / "run", "322005137")
        cached = envelope({"replies": []}, HOT_TIME)
        cached["url"] = "https://api.bilibili.com/x/v2/reply?type=11&oid=99&sort=2&pn=1&ps=5"
        collector.write_json(api.run_dir / "responses/hot.json", cached)
        with self.assertRaises((ValueError, collector.SourceError)):
            api.get("hot", "/x/v2/reply", {"type": 11, "oid": "99", "sort": 0, "pn": 1, "ps": 5})
        session.get.assert_not_called()

    def test_image_cache_retains_original_collection_time(self):
        with patch("requests.Session") as session_class:
            session_class.return_value.headers = {}
            api = collector.ApiClient(self.cookie, self.root / "run", "322005137")
        url = "https://i0.hdslb.com/original.png"
        path = api.run_dir / "image_cache" / hashlib.sha256(url.encode()).hexdigest()
        path.parent.mkdir(parents=True)
        path.write_bytes(b"original-image")
        collector.write_json(path.with_suffix(".json"), {"source_url": url, "collected_at": DETAIL_TIME})
        with patch("requests.get", side_effect=AssertionError("network forbidden")):
            self.assertEqual(api.image(url), (b"original-image", DETAIL_TIME))


if __name__ == "__main__":
    unittest.main()
