"""Check the publication boundary and retention of mid-month Bilibili releases."""
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

from tools.bilibili_raw import monthly_video_release as release


class SnapshotTests(unittest.TestCase):
    def period(self, month, through=""):
        with patch.dict(os.environ, FINML_BILI_REVIEW_MONTH=month, FINML_BILI_REVIEW_THROUGH=through):
            return runpy.run_path(str(Path(release.__file__).with_name("review_month.py")))

    def test_ranges(self):
        self.assertEqual(self.period("202611")["RANGE"], "20261101_20261130")
        self.assertEqual(self.period("202402")["RANGE"], "20240201_20240229")
        self.assertEqual(self.period("202612", "2026-12-09")["RANGE"], "20261201_20261209")
        with self.assertRaises(ValueError):
            self.period("202612", "2027-01-09")

    def test_as_of_and_frozen_source(self):
        tz=timezone(timedelta(hours=8))
        start=datetime(2026,12,1,tzinfo=tz)
        end=datetime(2026,12,10,tzinfo=tz)
        observed=datetime(2026,12,9,19,30,tzinfo=tz)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            with patch.multiple(release,ROOT=root,BASE=root,OUT=root/"batch",START=start,END=end):
                path=root/"video_inventory_closed.json"
                def inventory(stop):
                    release.dump(path,dict(start=start.isoformat(),end_exclusive=stop.isoformat(),closed=True,items=[]))
                    return release.inventory()
                _,closed,ref,cutoff=inventory(observed)
                self.assertTrue(closed)
                self.assertEqual(cutoff,observed)
                copy=release.frozen_receipt(ref)
                for outside in (end-timedelta(days=1),end+timedelta(seconds=1),observed.replace(tzinfo=None)):
                    with self.assertRaises(ValueError):
                        inventory(outside)
                self.assertEqual(release.checked(root/copy["path"]),copy)
                with self.assertRaises(ValueError):
                    release.frozen_receipt(ref)


if __name__=="__main__":
    unittest.main()
