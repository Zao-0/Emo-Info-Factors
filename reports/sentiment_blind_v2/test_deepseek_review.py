"""Offline tests. Temporary synthetic scores only; no credential or network access."""
import contextlib
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from zipfile import ZipFile

import deepseek_review as d


def example(sid):
    return dict(id=sid, target="模拟对象", future="方向不明", experience="未表达",
                risk=0, confidence=3, note="离线测试生成的示例，并非真实盲评。")


def fixture(model, sid):
    return {"model": model, "id": "mock-id", "usage": {"total_tokens": 10}, "created": 1,
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(example(sid)),
                         "reasoning_content": "unused-private-test-content"}}]}


def never(*args, **kwargs):
    raise AssertionError("Unexpected call")


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.std = contextlib.ExitStack()
        self.addCleanup(self.std.close)
        self.std.enter_context(contextlib.redirect_stdout(io.StringIO()))
        self.std.enter_context(contextlib.redirect_stderr(io.StringIO()))
        self.sent = []
        def transport(endpoint, key, body, timeout):
            self.assertEqual(key, "offline")
            self.assertTrue(endpoint.startswith("https://"))
            self.assertNotIn("tools", body)
            self.assertFalse(body["enable_search"])
            self.assertEqual([m["role"] for m in body["messages"]], ["system", "user"])
            packet = json.loads(body["messages"][1]["content"])
            self.assertEqual(set(packet), d.INPUT_KEYS)
            self.sent.append(packet["id"])
            return fixture(body["model"], packet["id"])
        self.transport = transport

    def go(self, *args, **overrides):
        opts = d.parser().parse_args(["--run-dir", str(self.folder), *args])
        kw = {"transport": self.transport, "key_reader": lambda: "offline", "sleep": lambda delay: None}
        return d.run(opts, **(kw | overrides))

    def test_freeze_and_offline_check(self):
        self.assertEqual(self.go("--check", transport=never, key_reader=never), 0)
        self.assertEqual(list(self.folder.iterdir()), [])
        pk, rubric = d.load_inputs()
        self.assertEqual(len(pk), 300)
        with self.assertRaises(d.ReviewError):
            d.request_body(d.MODEL, rubric, {**pk[0], "human": "no"}, 100)
        with patch("export_review.LAYOUT", self.folder / "missing.xlsx"):
            with self.assertRaises(d.ReviewError):
                self.go("--limit","1",transport=never,key_reader=never)

    def test_urls(self):
        good = "https://ws-abc.cn-beijing.maas.aliyuncs.com/compatible-mode/v1"
        self.assertEqual(d.base_url(good + "/"), good)
        for bad in (good.replace("https", "http"), good + "?key=x", good.replace("aliyuncs.com", "aliyuncs.com.example.org"),
                    good.replace("ws-abc", "u:p@ws-abc"), good.replace("ws-abc.", ""), "https://example.com/compatible-mode/v1"):
            with self.subTest(bad=bad), self.assertRaises(d.ReviewError):
                d.base_url(bad)
        self.assertIsNone(d.NoRedirect().redirect_request(None, None, 302, "", {}, "https://example.org"))

    def test_invalid_scores(self):
        s = example("S001")
        for key,bad in (("future", True), ("risk",-1), ("risk","0"), ("confidence",4), ("id","S002"),
                        ("note"," "), ("note","\ufffe"), ("experience","方向不明"), ("target","\ud800")):
            with self.subTest(key=key,bad=bad), self.assertRaises(d.ScoreError):
                d.check_score({**s,key:bad},"S001")
        for a in ((-5,-5,0,1),(0,0,3,2),(5,5,"信息不足",3),("无关","信息不足",1,2)):
            d.check_score({**s,**dict(zip(("future","experience","risk","confidence"),a))},"S001")
        reply = fixture(d.MODEL,"S001")
        reply["choices"][0]["message"]["content"] = '{"id":"S001","id":"S001"}'
        with self.assertRaises(d.ScoreError):
            d.extract(reply,"S001",d.MODEL)
        with self.assertRaises(d.ReviewError):
            d.extract(fixture("other-model","S001"), "S001",d.MODEL)

    def test_resume_export_end_to_end(self):
        self.assertEqual(self.go("--limit","3"), 0)
        self.assertEqual(self.sent, ["S001","S002","S003"])
        self.assertFalse(list(self.folder.glob("*.xlsx")))
        self.assertEqual(self.go("--export-only", transport=never, key_reader=never), 2)
        self.assertEqual(self.go(),0)
        self.assertEqual(self.sent,[f"S{i:03d}" for i in range(1,301)])
        with contextlib.closing(sqlite3.connect(self.folder/"review.sqlite3")) as db:
            records = list(db.execute("SELECT id,answer,receipt FROM scores ORDER BY id"))
            self.assertEqual(len(records),300)
            for sid, score, receipt in records:
                self.assertEqual(json.loads(score),example(sid))
                self.assertEqual(json.loads(receipt)["usage"]["total_tokens"],10)
                self.assertNotIn("unused-private-test-content",receipt)
        out = next(self.folder.glob("*.xlsx"))
        with ZipFile(out) as z:
            self.assertIsNone(z.testzip())
        self.assertEqual(self.go("--export-only",key_reader=never,transport=never),0)
        out.write_bytes(b"changed by the user")
        with self.assertRaises(d.ReviewError):
            self.go("--export-only",key_reader=never,transport=never)
        self.assertEqual(out.read_bytes(),b"changed by the user")

    def test_no_cache_mixing(self):
        self.go("--limit","1")
        for args in (("--model","another-model"),("--max-tokens","8192"),
                     ("--base-url","https://dashscope-intl.aliyuncs.com/compatible-mode/v1")):
            with self.subTest(args=args), self.assertRaises(d.ReviewError):
                self.go(*args,transport=never,key_reader=never)

    def test_retry_and_checkpoint(self):
        api = Mock(side_effect=[d.Temporary("429",2),fixture(d.MODEL,"S999"),fixture(d.MODEL,"S001")])
        delays = []
        self.assertEqual(self.go("--limit","1",transport=api,sleep=delays.append),0)
        self.assertEqual(api.call_count,3)
        self.assertGreaterEqual(delays[0],2)
        first = api.call_args_list[0][0][2]
        self.assertTrue(all(call[0][2] == first for call in api.call_args_list))
        bad = Mock(return_value=fixture(d.MODEL,"S999"))
        self.assertEqual(self.go("--limit","1","--retries","1",transport=bad),2)
        self.assertEqual(bad.call_count,2)
        self.go("--limit","1")
        self.assertEqual(self.sent,["S002"])

    def test_fatal_errors_stop_early(self):
        api = Mock(side_effect=d.ReviewError("HTTP 403"))
        with self.assertRaises(d.ReviewError):
            self.go("--limit","3",transport=api)
        self.assertEqual(api.call_count,1)
        self.go("--limit","1")
        self.assertEqual(self.sent,["S001"])

    def test_http_status_and_header_isolation(self):
        opener = Mock()
        with patch("urllib.request.build_opener",return_value=opener):
            for status, cls in ((304,d.ReviewError),(401,d.ReviewError),(429,d.Temporary),(503,d.Temporary)):
                err = HTTPError(d.BEIJING,status,"boom",{"Retry-After":"5"},io.BytesIO(b'{"error":{"code":"Denied"}}'))
                opener.open.side_effect=err
                with self.subTest(status=status), self.assertRaises(cls) as ctx:
                    d.call_api(d.BEIJING,"offline",{"model":d.MODEL},1)
                self.assertNotIn("offline",str(ctx.exception))
                req = opener.open.call_args[0][0]
                self.assertEqual(req.full_url,d.BEIJING+"/chat/completions")
                self.assertEqual(req.get_header("Authorization"),"Bearer offline")
                self.assertNotIn(b"offline",req.data)
            with self.assertRaises(d.ReviewError):
                d.call_api("https://example.com","offline",{},1)
            self.assertEqual(opener.open.call_count,4)

    def test_export_only_does_not_create_or_call(self):
        with self.assertRaises(d.ReviewError):
            self.go("--export-only",key_reader=never,transport=never)
        self.assertFalse(list(self.folder.iterdir()))

    def test_lock_prevents_concurrent_paid_run(self):
        with d.exclusive(self.folder/"run.lock.sqlite3"):
            with self.assertRaises(d.ReviewError):
                self.go("--limit","1",key_reader=never,transport=never)


if __name__ == "__main__":
    unittest.main()
