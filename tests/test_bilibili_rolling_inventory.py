"""Offline checks for partial-month Bilibili publication windows."""
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import patch

from tools.bilibili_raw import rolling_video_inventory as inv


def epoch(stamp):
    return int(datetime.fromisoformat(stamp).timestamp())


class RollingInventoryTests(unittest.TestCase):
    def setUp(self):
        stack = self.enterContext(ExitStack())
        root = stack.enter_context(tempfile.TemporaryDirectory())
        stack.callback(os.chdir, Path.cwd())
        os.chdir(root)
        self.base = Path("data/info_scope_audit/bilibili_202612")
        self.time = "2026-12-09T19:24:58+08:00"
        self.visible = True
        self.published = "2026-12-09T18:00:00+08:00"
        for module, keys in [(inv.src, ("START","END")), (inv.listing, ("START","END","UPLOADS"))]:
            for key in keys:
                stack.enter_context(patch.object(module, key, getattr(module, key)))
        stack.enter_context(patch.object(inv.src, "ACCOUNTS", ["123"]))
        stack.enter_context(patch.object(inv.src, "now", lambda:self.time))
        stack.enter_context(patch.object(inv.src, "fetch_feed", self.feed))
        stack.enter_context(patch.object(inv.listing, "uploads", self.uploads))
        stack.enter_context(patch.object(inv.listing, "detail", self.detail))

    def feed(self, uid, folder):
        path = folder/uid/"responses/feed_001.json"
        card = dict(id_str="77", type="DYNAMIC_TYPE_AV", basic=dict(is_only_fans=True), modules=dict(
            module_author=dict(mid=uid, name="test", pub_ts=epoch("2026-12-09T18:30:00+08:00")),
            module_dynamic=dict(major=dict(archive=dict(bvid="BVtest",title="test")))))
        data = dict(items=[card] if self.visible else [],has_more=False)
        inv.src.put(path,dict(http_status=200,response=dict(code=0,data=data),collected_at=self.time))
        return [path]

    def uploads(self, uid):
        path = inv.listing.UPLOADS/uid/"upload_001.json"
        inv.src.put(path,dict(collected_at=self.time))
        return {}, [inv.src.ref(path)]

    def detail(self, uid, bv):
        path = inv.listing.UPLOADS/uid/"responses/view.json"
        obj = dict(bvid=bv,uid=uid,author="test",title="test",pubdate=epoch(self.published),
                   duration=9,pages_count=1,observed_at=self.time)
        inv.src.put(path,obj)
        return obj, inv.src.ref(path)

    def test_member_video_retains_original_time_and_evidence_across_refresh(self):
        inv.collect()
        first = inv.src.read(self.base/"media_queue.json")[0]
        self.assertTrue(first["member_only"])
        self.assertEqual(first["published_at"], self.published)
        self.assertNotEqual(first["published_at"], first["dynamic_published_at"])
        self.visible = False
        self.time = "2026-12-09T20:00:01+08:00"
        inv.collect()
        result = inv.src.read(self.base/"video_inventory_closed.json")
        self.assertEqual(result["end_exclusive"],self.time)
        self.assertEqual(result["historical_absent_from_both_current_lists"],["BVtest"])
        self.assertEqual(result["items"][0]["source_refs"]["space_pages"],first["source_refs"]["space_pages"])
        with self.assertRaisesRegex(ValueError,"roll back"):
            inv.collect("20261209_192458")

    def test_cutoff_is_exclusive_and_resumable(self):
        self.published = self.time
        inv.collect()
        inv.collect("20261209_192458")
        result = inv.src.read(self.base/"video_inventory_closed.json")
        self.assertEqual(result["items"],[])
        self.assertEqual(result["excluded"][0]["reason"],"official_pubdate_outside_window")
