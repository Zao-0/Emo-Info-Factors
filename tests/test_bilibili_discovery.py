"""Offline coverage, boundedness and resume checks for seven-account discovery."""
from datetime import datetime
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.bilibili_raw import discovery


START = "2026-10-26T12:37:18+08:00"
END = "2026-11-02T12:37:18+08:00"


def item(cid, published=START, pinned=False):
    modules = {
        "module_author": {"mid": 2233213, "name": "Test author",
                          "pub_ts": int(datetime.fromisoformat(published).timestamp())},
        "module_dynamic": {"major": {"type": "MAJOR_TYPE_OPUS", "opus": {
            "summary": {"text": "Source text", "has_more": False}, "pics": []}}},
    }
    if pinned:
        modules["module_tag"] = {"text": "置顶"}
    return {"id_str": str(cid), "type": "DYNAMIC_TYPE_DRAW", "modules": modules}


def feed(items, more=False, offset=""):
    return {"collected_at": END, "response": {"data": {
        "items": items, "has_more": more, "offset": offset}}}


def inventory(videos, total):
    return {"http_status": 200, "collected_at": END, "response": {"code": 0, "data": {
        "list": {"vlist": videos}, "page": {"count": total, "ps": 30}}}}


def video(bvid, published):
    return {"bvid": bvid, "title": bvid, "created": int(datetime.fromisoformat(published).timestamp()), "length": "05:00"}


class FakeApi:
    def __init__(self, pages):
        self.pages = iter(pages)
        self.requests = 0

    def get(self, *args):
        self.requests += 1
        return next(self.pages)


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "2233213"

    def discover(self, pages, **kwargs):
        api = FakeApi(pages)
        with patch.object(discovery, "ApiClient", return_value=api), patch.object(discovery.time, "sleep"):
            result = discovery.discover_account(self.root, "2233213", "Test author", "run_test", START, END,
                                                "nonexistent-secret-file", **kwargs)
        return result, api

    def test_old_pinned_does_not_end_window_and_duplicate_does_not_add_item(self):
        old = "2026-10-25T12:37:18+08:00"
        existing = self.root / "dynamics/100/content/version/record.json"
        existing.parent.mkdir(parents=True)
        existing.write_text("{}", encoding="utf-8")
        result, api = self.discover([
            feed([item("900", old, True), item("100")], True, "next"),
            feed([item("100"), item("101", END), item("99", old)], True, "older"),
        ], inventory=False)
        self.assertEqual(api.requests, 2)
        self.assertEqual([x["id"] for x in result["items"]], ["100", "101"])
        self.assertEqual(result["counts"]["known_dynamics"], 1)
        self.assertTrue(result["feed_boundary_reached"])
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["items"][1]["source_item_index"], 1)

    def test_completed_resume_does_not_require_cookie_or_network(self):
        first, _ = self.discover([feed([item("100")])], inventory=False)
        with patch.object(discovery, "ApiClient", side_effect=AssertionError("network forbidden")):
            repeated = discovery.discover_account(self.root, "2233213", "Test author", "run_test", START, END,
                                                  "nonexistent-secret-file", inventory=False)
        self.assertEqual(repeated, first)

    def test_item_limit_records_incomplete_coverage(self):
        result, api = self.discover([feed([item("100"), item("101")], True, "next")],
                                   inventory=False, max_items=1)
        self.assertEqual(api.requests, 1)
        self.assertEqual(len(result["items"]), 1)
        self.assertFalse(result["feed_boundary_reached"])
        self.assertEqual(result["status"], "partial")
        self.assertIn("selected_item_limit", [x["error_type"] for x in result["errors"]])

    def test_video_second_page_proves_window_boundary_without_unbounded_fetch(self):
        old = "2026-10-25T12:37:18+08:00"
        page1 = inventory([video("BVrecent", START)], 3)
        page2 = inventory([video("BVlast", END), video("BVold", old)], 3)
        with patch.object(discovery, "fetch_inventory", return_value=page1), \
             patch.object(discovery, "_fetch_video_page", return_value=page2) as fetch_extra:
            result, _ = self.discover([feed([])])
        self.assertEqual(fetch_extra.call_count, 1)
        self.assertEqual(fetch_extra.call_args.args[-1], 2)
        videos = result["video_inventory"]
        self.assertEqual([x["bvid"] for x in videos["items"]], ["BVrecent", "BVlast"])
        self.assertTrue(videos["boundary_reached"])
        self.assertEqual(videos["page_size"], 30)
        self.assertEqual(videos["observed_video_count"], 3)

    def test_naive_window_rejected_before_network(self):
        with patch.object(discovery, "ApiClient", side_effect=AssertionError("network forbidden")):
            with self.assertRaises(ValueError):
                discovery.discover_account(self.root, "2233213", "Test author", "run_test",
                                           "2026-10-26T12:37:18", END, "absent")


if __name__ == "__main__":
    unittest.main()
