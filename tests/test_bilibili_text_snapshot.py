import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools.bilibili_raw import monthly_text_release as release
from tools.bilibili_raw.november_sources import put, ref


class TextSnapshotTests(unittest.TestCase):
    def test_cutoff_day_and_restricted_post(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            base = root / "audit"
            out = root / "batch"
            uid = next(iter(release.NAMES))
            stamp = "2026-12-09T11:11:11+08:00"
            cutoff = "2026-12-09T12:00:00+08:00"
            owner = dict(mid=uid, pub_ts=int(release.datetime.fromisoformat(stamp).timestamp()))
            hint = "需要更高充电等级"
            item = dict(id_str="42", modules=dict(module_author=owner,
                        module_dynamic=dict(major=dict(blocked=dict(hint_message=hint)))))
            put(root / "card.json", item)
            put(root / "detail.json", dict(response=dict(data=dict(item=item))))
            relative = lambda p: dict(ref(root / p), path=p)
            restricted = dict(kind="restricted_dynamic", uid=uid, published_at=stamp,
                              dynamic_id="42", content_id="42", actual_body=None,
                              completeness="higher_tier_dynamic_unavailable", source_issues=["restricted"],
                              dynamic_source=relative("card.json"), detail_source=relative("detail.json"),
                              access_hint=hint, subscribers_only=True)
            source = dict(start="2026-12-01T00:00:00+08:00", end_exclusive=cutoff,
                          timezone="Asia/Shanghai", accounts=[dict(uid=uid, feed_page1_observed_at=cutoff)],
                          items=[restricted])
            put(base / "sources/qa_manifest.json", dict(accounts=[dict(uid=uid, latest_list_checked_at=cutoff)], items=[]))
            with patch.multiple(release, ROOT=root, BASE=base, OUT=out):
                put(base / "sources/text_manifest.json", source)
                release.build()
                manifest = release.load(out / "manifest.json")
                self.assertTrue(manifest["window_checked"])
                self.assertFalse(manifest["month_end_verified"])
                self.assertEqual(manifest["daily"]["2026-12-09"], 1)
                self.assertIn(hint, (out / "缺口.md").read_text("utf-8"))
                self.assertIn(stamp[11:19], (out / "全文.md").read_text("utf-8"))
                self.assertEqual((out / "author_texts.jsonl").read_bytes(), b"")
                self.assertIsNone(json.loads((out / "texts.jsonl").read_bytes())["author_text"])
                restricted["published_at"] = cutoff
                put(base / "sources/text_manifest.json", source)
                with self.assertRaises(AssertionError):
                    release.build()

    def test_changed_captions_questions_or_images_invalidate_review(self):
        row = dict(author_text="正文", question_text="问题", images=[dict(speaker="reader", source=dict(sha256="a"))])
        original = release.review_input_digest(row)
        for change in (dict(title="修订"), dict(question_text="补充"), dict(images=[]),
                       dict(polls=[dict(join_num=1)])):
            self.assertNotEqual(original, release.review_input_digest(dict(row, **change)))
