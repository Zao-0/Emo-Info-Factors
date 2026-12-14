"""Offline migration tests for a real-format, synthetic version-1 checkpoint."""
from contextlib import closing, redirect_stdout
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import deepseek_review as d
from test_deepseek_review import fixture, never


class TokenUpgradeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.dbfile = self.folder / "review.sqlite3"
        self.calls = []
        guard = patch("urllib.request.build_opener", side_effect=never)
        guard.start()
        self.addCleanup(guard.stop)

    def go(self, *args, **kwargs):
        opts = d.parser().parse_args(["--run-dir", str(self.folder), *args])
        def fake(endpoint, key, body, timeout):
            self.assertEqual(key, "test")
            sid = json.loads(body["messages"][1]["content"])["id"]
            self.calls.append((sid, body["max_tokens"], timeout))
            return fixture(body["model"], sid)
        with redirect_stdout(io.StringIO()):
            return d.run(opts, transport=kwargs.get("transport", fake),
                         key_reader=kwargs.get("key_reader", lambda:"test"), sleep=never)

    def legacy(self):
        self.assertEqual(self.go("--limit", "1", "--max-tokens", "4096"), 0)
        with closing(sqlite3.connect(self.dbfile)) as db, db:
            db.execute("DROP TABLE score_limits")
            db.execute("DROP TABLE token_limit_changes")
            settings = json.loads(db.execute("SELECT settings FROM run").fetchone()[0])
            # This is the actual fingerprint of the frozen Beijing model + legacy request body.
            self.assertEqual(settings["request_template_sha256"], "e9a81cc5beb36660c7ebabc3a5b1341848f710f36802923d678b53dd16a9d82b")
            return db.execute("SELECT * FROM scores WHERE id='S001'").fetchone()

    def test_resume_without_rescoring_and_audit_mixed_caps(self):
        initial = self.legacy()
        for invalid in (["--base-url","https://dashscope-intl.aliyuncs.com/compatible-mode/v1"],
                        ["--model","another-model"],["--max-tokens","8192"]):
            with self.subTest(invalid=invalid), self.assertRaises(d.ReviewError):
                self.go("--limit","1",*invalid,transport=never,key_reader=never)
        self.assertEqual(self.go("--limit","1"), 0)
        self.assertEqual(self.go("--limit","1"), 0)
        self.assertEqual(self.calls, [("S001",4096,900),("S002",32768,900),("S003",32768,900)])
        with self.assertRaises(d.ReviewError):
            self.go("--max-tokens","4096","--limit","1",transport=never,key_reader=never)
        with closing(sqlite3.connect(self.dbfile)) as db:
            self.assertEqual(db.execute("SELECT * FROM scores WHERE id='S001'").fetchone(), initial)
            self.assertEqual(db.execute("SELECT id,max_tokens FROM score_limits ORDER BY id").fetchall(),
                             [("S001",4096),("S002",32768),("S003",32768)])
            self.assertEqual(db.execute("SELECT from_tokens,to_tokens,preserved_count FROM token_limit_changes").fetchall(),
                             [(4096,32768,1)])

    def test_other_prompt_change_prevents_migration_without_touching_reviews(self):
        initial = self.legacy()
        with patch.object(d,"JSON_REQUEST",d.JSON_REQUEST+" extra"), self.assertRaises(d.ReviewError):
            self.go("--limit","1",transport=never,key_reader=never)
        with closing(sqlite3.connect(self.dbfile)) as db:
            self.assertEqual(db.execute("SELECT * FROM scores").fetchall(), [initial])
            names = {x[0] for x in db.execute("SELECT name FROM sqlite_master")}
            self.assertNotIn("token_limit_changes", names)

    def test_fresh_nondefault_cap_remains_supported_but_separate(self):
        self.assertEqual(self.go("--limit","1","--max-tokens","16000","--timeout","300"), 0)
        with self.assertRaises(d.ReviewError):
            self.go("--limit","1",transport=never,key_reader=never)
        self.assertEqual(self.calls,[("S001",16000,300)])


if __name__ == "__main__":
    unittest.main()
