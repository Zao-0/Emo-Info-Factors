from pathlib import Path
import tempfile
import unittest

from tools.news_comparison.inputs import control, headline, load_cnequity, normalize
from tools.news_comparison.extract import call
from tools.news_comparison.match import candidates


class NewsComparisonTests(unittest.TestCase):
    def test_headline_and_missing_acquisition(self):
        row = {
            "document_id": "doc_jin10_77",
            "source": "jin10",
            "source_url": None,
            "headline": "【预计盈利】正文全文",
            "body": "【预计盈利】正文全文",
            "published_at_bjt": "2026-03-02T10:00:00+08:00",
            "full_text_status": "retained",
        }
        record = normalize(row, "source.json", 12)
        self.assertEqual(record["title"], row["headline"])
        self.assertIsNone(record["first_seen_at"])
        self.assertEqual(headline(row)[0], "预计盈利")
        self.assertEqual(record["provenance"]["array_index"], 12)
        self.assertEqual(control("【标题】第一项。第二项。"), "第一项。")

    def test_missing_response_is_offline_by_default(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(FileNotFoundError):
                call(("example", "prompt"), Path(directory))
            self.assertFalse((Path(directory) / "calls").exists())

    def test_canonical_headlines_and_conservative_match(self):
        try:
            import pyarrow as pa
            import pyarrow.parquet as pq
        except ImportError:
            self.skipTest("Parquet fixture requires pyarrow")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "curated/news_headlines"
            path.mkdir(parents=True)
            row = dict(
                news_id="demo42",
                title="公司公布季度经营数据",
                summary="一季度数据",
                source="synthetic",
                publish_date="2026-03-02",
                publish_time="09:00",
                fetched_at="2026-03-02T10:00:00+08:00",
            )
            pq.write_table(pa.Table.from_pylist([row]), path / "first.parquet")
            pq.write_table(
                pa.Table.from_pylist(
                    [
                        dict(
                            row,
                            summary="数据更新",
                            fetched_at="2026-03-03T11:00:00+08:00",
                        )
                    ]
                ),
                path / "next.parquet",
            )
            legacy = root / "curated/flash_news_wire"
            legacy.mkdir()
            pq.write_table(
                pa.Table.from_pylist([dict(row, news_id="legacy")]),
                legacy / "dup.parquet",
            )
            records = load_cnequity(root)
            self.assertEqual(len(records), 1)
            cn = records["cnequity:demo42"]
            self.assertIsNone(cn["full_text"])
            self.assertEqual(cn["summary"], "数据更新")
            self.assertEqual(cn["first_seen_at"], row["fetched_at"])
            article = dict(
                news_id="source",
                title=row["title"],
                text_level="full_text",
                source_url=None,
                source_file="synthetic",
                published_at="2026-03-02T08:00:00+08:00",
            )
            self.assertEqual(
                candidates([article], records)[0]["relation"], "requires_review"
            )
