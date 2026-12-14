"""Offline semantic and integrity checks; no credentials or network are used."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.cnopendata import normalize as n
from tools.cnopendata.store import SCHEMA_VERSION


NOW = "2026-10-30T00:00:00Z"
OBSERVED = "2026-10-29T06:50:44Z"


def sample_row():
    return {"post_id": "123", "author_id": "456", "author_nickname": "name",
            "bar_code": "hk00700", "bar_name": "platform bar", "title": "<b>title</b>",
            "content": "<p>original &amp; text</p>", "image_urls": "https://example.invalid/image.jpg",
            "source": "Android client", "post_time": "2026-10-28T14:00:00+08:00",
            "crawler_time": "2026-10-28T15:32:47+08:00",
            "last_reply_time": "2026-10-28T14:00:00+08:00",
            "read_count": 16, "comment_count": 0, "like_count": 0,
            "ip_address": "do-not-copy-this-location"}


class NormalizeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.output = self.root / "normalized"
        self.clock = patch.object(n, "utc_now", return_value=NOW)
        self.clock.start()

    def tearDown(self):
        self.clock.stop()
        self.temp.cleanup()

    def raw_run(self, name="run1", rows=None, observed=OBSERVED, endpoint="posts", full_hash=False):
        run = self.root / name
        (run / "responses").mkdir(parents=True)
        payload = {"success": True, "data": [sample_row()] if rows is None else rows,
                   "errorMessage": None, "errorId": None}
        params = {"post_time_start": 1793167200000, "post_time_end": 1793167201000}
        request_id = n.digest({"endpoint": endpoint, "params": params})
        envelope = {"schema_version": SCHEMA_VERSION,
                    "provider": "CnOpenData", "upstream_platform": "eastmoney_guba",
                    "endpoint": endpoint, "application_status": "api_success",
                    "observed_at": observed, "first_seen_at": observed,
                    "available_at": observed, "request_id": request_id,
                    "public_query_params": params, "http_status": 200,
                    "published_at": None, "known_from": None,
                    "historical_content_version": "unverified",
                    "record_count": None, "record_shape_status": "not_configured",
                    "payload": payload, "payload_sha256": n.digest(payload)}
        response = run / "responses" / "request-1.json"
        response.write_bytes(n.canonical(envelope))
        manifest = {"plan": {"endpoint": endpoint, "requests": [{"params": params}], "records_path": None},
                    "requests": {request_id: {"status": "saved", "index": 0,
                                              "response_file": "responses/request-1.json",
                                              "observed_at": observed, "application_status": "api_success",
                                              "record_count": None}}}
        if full_hash:
            manifest["requests"][request_id]["envelope_sha256"] = n.digest(envelope)
        (run / "manifest.json").write_bytes(n.canonical(manifest))
        return run

    def records(self, folder):
        return [json.loads(p.read_text(encoding="utf-8")) for p in sorted((self.output / folder).glob("*.json"))]

    def test_preserves_source_and_separates_temporal_meanings(self):
        run = self.raw_run()
        manifest = n.normalize_run(run, self.output)
        post, snapshot = self.records("posts")[0], self.records("engagement")[0]
        self.assertEqual(post["content"]["content"], sample_row()["content"])
        self.assertEqual(post["content"]["title"], sample_row()["title"])
        self.assertEqual(post["content"]["image_urls"], sample_row()["image_urls"])
        self.assertEqual(post["author_id"], "456")
        self.assertEqual(post["posting_client"], "Android client")
        self.assertEqual(post["platform_target_hint"]["security_mapping_status"], "unresolved")
        self.assertEqual(post["platform_target_hint"]["bar_code"], "hk00700")
        self.assertEqual(post["published_at"], "2026-10-28T06:00:00Z")
        self.assertEqual(post["first_seen_at"], OBSERVED)
        self.assertEqual(post["available_at"], NOW)
        self.assertIsNone(post["known_from"])
        self.assertFalse(post["historical_replay_eligible"])
        self.assertEqual(snapshot["observed_at"], OBSERVED)
        self.assertEqual(snapshot["provider_crawler_time"], "2026-10-28T07:32:47Z")
        self.assertEqual(snapshot["metrics"]["comment_count"], {"value": 0, "status": "observed"})
        self.assertEqual(snapshot["metrics"]["share_count"], {"value": None, "status": "not_reported"})
        normalized_text = json.dumps([post, snapshot, manifest])
        self.assertNotIn("do-not-copy-this-location", normalized_text)
        self.assertNotIn('"ip_address"', normalized_text)
        self.assertEqual(manifest["source_coverage"], "unknown")
        self.assertEqual(manifest["pagination_completeness"], "unknown")
        reference = manifest["source_response_mapping"][0]
        self.assertEqual(reference["integrity_basis"], "legacy_payload_verified_file_sha256_pinned")
        self.assertEqual(reference["computed_envelope_sha256"], n.digest(n.load_json(run / "responses/request-1.json")))
        self.assertEqual(manifest["counts"]["normalized_rows"], 1)

    def test_schemas_validate_actual_outputs_and_zero_is_not_null(self):
        row = sample_row()
        row.update(like_count=True, read_count=-1)
        n.normalize_run(self.raw_run(rows=[row], full_hash=True), self.output)
        post, snapshot = self.records("posts")[0], self.records("engagement")[0]
        for record, validator in zip((post, snapshot), n.validators()):
            n.validate_record(record, validator)
        self.assertEqual(snapshot["metrics"]["like_count"], {"value": None, "status": "invalid_value"})
        self.assertEqual(snapshot["metrics"]["read_count"], {"value": None, "status": "invalid_value"})
        self.assertEqual(snapshot["metrics"]["comment_count"]["value"], 0)

    def test_repeat_run_is_idempotent_and_output_bytes_unchanged(self):
        run = self.raw_run()
        first = n.normalize_run(run, self.output)
        before = {p.relative_to(self.output): p.read_bytes() for p in self.output.rglob("*.json")}
        with patch.object(n, "utc_now", return_value="2026-10-31T00:00:00Z"):
            again = n.normalize_run(run, self.output)
        self.assertEqual(first, again)
        self.assertEqual(before, {p.relative_to(self.output): p.read_bytes() for p in self.output.rglob("*.json")})

    def test_metrics_and_crawler_changes_do_not_create_post_revision(self):
        n.normalize_run(self.raw_run(), self.output)
        original = self.records("posts")[0]
        later = sample_row()
        later.update(read_count=40, crawler_time="2026-10-29T16:00:00+08:00",
                     last_reply_time="2026-10-29T15:59:00+08:00")
        result = n.normalize_run(self.raw_run("run2", [later], "2026-10-29T10:00:00Z"), self.output)
        self.assertEqual(self.records("posts"), [original])
        self.assertEqual(len(self.records("engagement")), 2)
        self.assertEqual(result["counts"]["post_revisions_reused"], 1)
        self.assertEqual(result["counts"]["post_revisions_created"], 0)

    def test_content_edit_creates_revision_but_keeps_post_identity(self):
        n.normalize_run(self.raw_run(), self.output)
        changed = sample_row()
        changed["content"] = "edited text"
        n.normalize_run(self.raw_run("run2", [changed], "2026-10-29T10:00:00Z"), self.output)
        a, b = self.records("posts")
        self.assertEqual(a["post_identity"], b["post_identity"])
        self.assertEqual(a["author_id"], b["author_id"])
        self.assertNotEqual(a["revision_sha256"], b["revision_sha256"])
        self.assertNotEqual(a["content_sha256"], b["content_sha256"])

    def test_earlier_observation_is_explicit_conflict_not_silent_rewrite(self):
        n.normalize_run(self.raw_run(), self.output)
        original = self.records("posts")[0]
        result = n.normalize_run(self.raw_run("earlier", observed="2026-10-28T10:00:00Z"), self.output)
        self.assertEqual(self.records("posts"), [original])
        self.assertEqual(result["status"], "complete_with_conflicts")
        self.assertIn("earlier_observation", result["conflicts"][0]["reason"])

    def test_naive_provider_time_is_not_assumed_utc(self):
        row = sample_row()
        row["post_time"] = "2026-10-28 14:00:00"
        n.normalize_run(self.raw_run(rows=[row]), self.output)
        post = self.records("posts")[0]
        self.assertIsNone(post["published_at"])
        self.assertEqual(post["published_at_raw"], row["post_time"])
        self.assertEqual(post["published_at_status"], "invalid_or_timezone_missing")

    def test_unknown_reply_schema_stays_raw_and_is_reported(self):
        result = n.normalize_run(self.raw_run(endpoint="replies", rows=[{"unknown": "field"}]), self.output)
        self.assertFalse(self.records("posts"))
        self.assertFalse(self.records("engagement"))
        self.assertEqual(result["counts"]["skipped_response_files"], 1)
        self.assertEqual(result["status"], "complete_with_conflicts")

    def test_bad_rows_are_rejected_without_partial_records(self):
        a, b = sample_row(), sample_row()
        del a["post_id"]
        b["content"] = {"unexpected": "shape"}
        result = n.normalize_run(self.raw_run(rows=[a, b, None]), self.output)
        self.assertEqual(result["counts"]["rejected_rows"], 3)
        self.assertFalse(self.records("posts"))
        self.assertFalse(self.records("engagement"))

    def test_input_change_after_normalization_fails_closed(self):
        run = self.raw_run()
        n.normalize_run(run, self.output)
        response = run / "responses/request-1.json"
        response.write_bytes(response.read_bytes() + b"\n")
        with self.assertRaisesRegex(n.NormalizationError, "previously_normalized_input_changed"):
            n.normalize_run(run, self.output)

    def test_full_source_envelope_hash_is_verified(self):
        run = self.raw_run(full_hash=True)
        response = run / "responses/request-1.json"
        envelope = n.load_json(response)
        envelope["observed_at"] = "2026-10-29T06:51:00Z"
        response.write_bytes(n.canonical(envelope))
        with self.assertRaisesRegex(n.NormalizationError, "source_envelope_integrity_failure"):
            n.normalize_run(run, self.output)
        self.assertFalse(self.records("posts"))

    def test_existing_post_tampering_is_fatal_across_runs(self):
        n.normalize_run(self.raw_run(), self.output)
        path = next((self.output / "posts").glob("*.json"))
        value = n.load_json(path)
        value["available_at"] = "2020-01-01T00:00:00Z"
        path.write_bytes(n.canonical(value))
        with self.assertRaisesRegex(n.NormalizationError, "existing_output_integrity_failure"):
            n.normalize_run(self.raw_run("run2"), self.output)

    def test_existing_post_schema_corruption_is_fatal(self):
        n.normalize_run(self.raw_run(), self.output)
        path = next((self.output / "posts").glob("*.json"))
        value = n.load_json(path)
        value["extra_field"] = "unexpected"
        value.pop("record_sha256")
        path.write_bytes(n.canonical(n.add_record_hash(value)))
        with self.assertRaisesRegex(n.NormalizationError, "existing_output_integrity_failure"):
            n.normalize_run(self.raw_run("run2"), self.output)

    def test_interrupted_manifest_write_recovers_immutable_records(self):
        run = self.raw_run()
        atomic = n.atomic_create
        def fail_manifest(path, value):
            if path.parent.name == "manifests":
                raise OSError("simulated disk failure")
            return atomic(path, value)
        with patch.object(n, "atomic_create", side_effect=fail_manifest), self.assertRaises(OSError):
            n.normalize_run(run, self.output)
        original = self.records("posts")[0]
        result = n.normalize_run(run, self.output)
        self.assertEqual(self.records("posts"), [original])
        self.assertEqual(result["counts"]["post_revisions_reused"], 1)
        self.assertEqual(result["counts"]["engagement_snapshots_reused"], 1)

    def test_live_os_lock_blocks_concurrent_normalization(self):
        run = self.raw_run()
        with n.output_lock(self.output):
            with self.assertRaisesRegex(n.NormalizationError, "normalization_store_locked"):
                n.normalize_run(run, self.output)
        self.assertFalse(self.records("posts"))
        self.assertEqual(n.normalize_run(run, self.output)["status"], "complete")

    def test_crashed_process_os_lock_releases_without_file_deletion(self):
        run = self.raw_run()
        script = ("import os,sys; from pathlib import Path; "
                  "from tools.cnopendata.store import run_lock; "
                  "lock=run_lock(Path(sys.argv[1])); lock.__enter__(); os._exit(0)")
        subprocess.run([sys.executable, "-c", script, str(self.output)], check=True, timeout=15,
                       cwd=Path(n.__file__).resolve().parents[2])
        self.assertTrue((self.output / ".run.lock").exists())
        self.assertEqual(n.normalize_run(run, self.output)["status"], "complete")

    def test_unlisted_response_file_is_rejected_before_output(self):
        run = self.raw_run()
        envelope = n.load_json(run / "responses/request-1.json")
        envelope["request_id"] = "unlisted-request"
        (run / "responses/z-orphan.json").write_bytes(n.canonical(envelope))
        with self.assertRaisesRegex(n.NormalizationError, "source_response_not_in_manifest"):
            n.normalize_run(run, self.output)
        self.assertFalse(self.records("posts"))

    def test_failed_checkpoint_cannot_be_normalized_as_saved(self):
        run = self.raw_run()
        manifest = n.load_json(run / "manifest.json")
        next(iter(manifest["requests"].values()))["status"] = "failed"
        (run / "manifest.json").write_bytes(n.canonical(manifest))
        with self.assertRaisesRegex(n.NormalizationError, "source_response_not_saved"):
            n.normalize_run(run, self.output)
        self.assertFalse(self.records("posts"))

    def test_duplicate_file_with_saved_identity_is_not_a_saved_checkpoint(self):
        run = self.raw_run()
        (run / "responses/duplicate.json").write_bytes((run / "responses/request-1.json").read_bytes())
        with self.assertRaisesRegex(n.NormalizationError, "source_response_file_mismatch"):
            n.normalize_run(run, self.output)
        self.assertFalse(self.records("posts"))

    def test_legacy_saved_response_still_must_match_plan_query(self):
        run = self.raw_run()
        envelope = n.load_json(run / "responses/request-1.json")
        envelope["public_query_params"]["post_time_start"] += 1
        (run / "responses/request-1.json").write_bytes(n.canonical(envelope))
        with self.assertRaisesRegex(n.NormalizationError, "source_request_envelope_verification_failure"):
            n.normalize_run(run, self.output)
        self.assertFalse(self.records("posts"))

    def test_legacy_saved_response_requires_successful_http_status(self):
        run = self.raw_run()
        envelope = n.load_json(run / "responses/request-1.json")
        envelope["http_status"] = 500
        (run / "responses/request-1.json").write_bytes(n.canonical(envelope))
        with self.assertRaisesRegex(n.NormalizationError, "source_request_envelope_verification_failure"):
            n.normalize_run(run, self.output)
        self.assertFalse(self.records("posts"))

    def test_temporal_input_order_is_enforced(self):
        run = self.raw_run(observed="2026-11-01T00:00:00Z")
        with self.assertRaisesRegex(n.NormalizationError, "source_time_order_failure"):
            n.normalize_run(run, self.output)
        self.assertFalse(self.records("posts"))


if __name__ == "__main__":
    unittest.main()
