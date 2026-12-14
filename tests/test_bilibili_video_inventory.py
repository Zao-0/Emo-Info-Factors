"""Offline privacy, boundedness and resumability checks for video inventory."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.bilibili_raw import video_inventory as inventory


class FakeResponse:
    status_code = 200

    def __init__(self, body):
        self.body = body

    def json(self):
        return self.body


class FakeSession:
    def __init__(self, body):
        self.headers = {}
        self.calls = []
        self.body = body
        self.trust_env = True

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return FakeResponse(self.body)


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.cookie = self.root / "downloader.json"
        self.cookie.write_text(json.dumps({"bilibili": {"cookie": "SESSDATA=secret-test-session-value;bili_jct=secret-test-csrf-value"}}), encoding="utf-8")
        self.output = self.root / "inventory.json"
        self.session = FakeSession({"code": 0, "data": {"list": {"vlist": [{"bvid": "BV1Y7xi6oEYA", "created": 1793373450}]}}})

    def fetch(self):
        def signer(session, query, uid):
            return {**query, "wts": "1793465000", "w_rid": "test-signature",
                    "dm_img_str": "public-fingerprint", "Cookie": "must-not-send", "access_token": "must-not-send"}
        with patch("requests.Session", return_value=self.session), patch.object(inventory, "_sign_query", side_effect=signer):
            return inventory.fetch_inventory(self.cookie, "322005137", self.output)

    def test_unsigned_public_provenance_and_cookie_only_in_header(self):
        result = self.fetch()
        persisted = self.output.read_text(encoding="utf-8")
        self.assertNotIn("secret-test", persisted)
        self.assertNotIn("test-signature", persisted)
        self.assertNotIn("w_rid", result["parameters"])
        self.assertNotIn("wts", result["parameters"])
        self.assertEqual(set(result["parameters"]), inventory.PUBLIC_KEYS)
        self.assertTrue(result["collected_at"].endswith("+08:00"))
        self.assertEqual(result["response"], self.session.body)
        self.assertFalse(self.session.trust_env)
        self.assertIn("SESSDATA=", self.session.headers["Cookie"])
        endpoint, options = self.session.calls[0]
        self.assertEqual(endpoint, inventory.ENDPOINT)
        self.assertNotIn("Cookie", options["params"])
        self.assertNotIn("access_token", options["params"])
        self.assertEqual(options["params"]["w_rid"], "test-signature")

    def test_cache_reuses_time_without_reading_cookie_or_request(self):
        first = self.fetch()
        self.cookie.unlink()
        with patch("requests.Session", side_effect=AssertionError("network forbidden")):
            cached = inventory.fetch_inventory(self.cookie, "322005137", self.output)
        self.assertEqual(cached, first)

    def test_different_uid_cannot_relabel_cached_evidence(self):
        self.fetch()
        with self.assertRaises(ValueError):
            inventory.fetch_inventory(self.cookie, "123", self.output)

    def test_cannot_expand_bound_or_inject_uid_query(self):
        for uid, pages in [("322005137&cookie=x", 1), ("322005137", 2), ("322005137", True)]:
            with self.assertRaises(ValueError):
                inventory.fetch_inventory(self.cookie, uid, self.output, pages)
        self.assertFalse(self.output.exists())

    def test_reflected_credentials_or_private_fields_are_not_saved(self):
        for body in [{"code": 0, "data": {"cookie": "accidental-private-field"}},
                     {"code": 0, "message": "secret-test-session-value"}]:
            self.session.body = body
            with self.assertRaises(ValueError):
                self.fetch()
            self.assertFalse(self.output.exists())

    def test_api_failure_is_evidence_not_a_success_claim(self):
        self.session.body = {"code": -352, "message": "Request rejected"}
        result = self.fetch()
        self.assertEqual(result["response"]["code"], -352)
        self.assertFalse(result["coverage"]["full_history_claimed"])


if __name__ == "__main__":
    unittest.main()
