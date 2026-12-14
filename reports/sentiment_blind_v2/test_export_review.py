"""Offline request → durable checkpoint → complete Excel roundtrip. Never contacts a service."""
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import json
import unittest
from xml.etree import ElementTree as ET
from unittest.mock import patch
import deepseek_review as review
import export_review as export


class OfflineExportTests(unittest.TestCase):
    def test_complete_run_and_safe_literal_output(self):
        seen=[]
        def transport(endpoint, key, body, timeout):
            self.assertEqual(len(body["messages"]),2)
            self.assertFalse(body["enable_search"])
            p=json.loads(body["messages"][1]["content"])
            self.assertEqual(set(p),review.INPUT_KEYS)
            seen.append(p["id"])
            a={"id":p["id"],"target":"=仅用于测试","future":"方向不明","experience":"未表达","risk":0,"confidence":1,"note":"离线模拟。"}
            return {"model":review.MODEL,"choices":[{"finish_reason":"stop","message":{"content":json.dumps(a,ensure_ascii=False)}}],"usage":{"total_tokens":1}}
        def forbidden(*args): raise AssertionError("should not use credential or network")
        with TemporaryDirectory() as tmp, redirect_stdout(StringIO()), redirect_stderr(StringIO()), patch("urllib.request.build_opener",side_effect=forbidden):
            folder=Path(tmp)/"state";file=Path(tmp)/"checked.xlsx"
            args=["--run-dir",str(folder),"--output",str(file)]
            self.assertEqual(review.run(review.parser().parse_args(args+["--limit","3"]),transport=transport,key_reader=lambda:"TEST",sleep=forbidden),0)
            self.assertFalse(file.exists())
            self.assertEqual(review.run(review.parser().parse_args(args),transport=transport,key_reader=lambda:"TEST",sleep=forbidden),0)
            self.assertEqual(seen,[f"S{i:03d}" for i in range(1,301)])
            with ZipFile(file) as z:
                self.assertIsNone(z.testzip())
                c=export.cells(ET.fromstring(z.read(export.MAIN)))
                g=export.cells(ET.fromstring(z.read(export.GUIDE)))
                self.assertEqual(export.val(g["B8"]),review.MODEL)
                self.assertIn("300 / 300",export.val(c["E1"]))
                for n in range(5,305):
                    self.assertEqual(export.val(c[f"F{n}"]),"=仅用于测试")
                    self.assertIsNone(c[f"F{n}"].find(export.tag("f")))
                    self.assertEqual(c[f"I{n}"].get("t"),"n")
                    self.assertEqual(export.val(c[f"I{n}"]),"0")
                    self.assertEqual(export.val(c[f"O{n}"]),"三项齐全")
            self.assertEqual(review.run(review.parser().parse_args(args+["--export-only"]),transport=forbidden,key_reader=forbidden),0)

    def test_no_partial_or_mixed_score_types(self):
        pk,_=review.load_inputs()
        a=[dict(id=p["id"],target="模拟",future=0,experience=0,risk=0,confidence=1,note="仅测试") for p in pk]
        for invalid in (a[:-1],a[:-1]+[a[0]],a[1:]+[dict(a[0],risk=True)],a[1:]+[dict(a[0],future="0")]):
            with self.assertRaises(ValueError): export.validate_scores(invalid)


if __name__=="__main__":
    unittest.main()

