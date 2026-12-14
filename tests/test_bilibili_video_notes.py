"""Offline tests for persisted API side effects and untouched final note evidence."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from tools.bilibili_raw import video_notes as notes


BV = "BV1Y7xi6oEYA"


class FakeClient(notes.Client):
    def __init__(self):
        super().__init__()
        self.submissions = []
        self.status_response = {"code": 0, "data": {"status": "PENDING"}}
        self.fail_submission = False
        self.downloads = []

    def request(self, path, payload=None):
        self.submissions.append(payload)
        if self.fail_submission:
            raise TimeoutError("Simulated response loss after submission")
        return {"code": 0, "data": {"task_id": payload["task_id"]}}

    def status(self, task_id):
        return self.status_response

    def download_image(self, url):
        self.downloads.append(url)
        return b"\x89PNG\r\n\x1a\nfixture-image", ".png"


class VideoNotesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.client = FakeClient()
        self.request = notes.make_request(BV, "qwen", "configured-model")

    def submit(self, request=None, retry=False):
        return notes.submit(self.client, self.root, BV, request or self.request, retry)

    def complete(self, directory, markdown="# Final\n", transcript=None):
        result = {"markdown": markdown, "transcript": transcript or {"segments": []},
                  "audio_meta": {"video_id": BV, "title": "A video"}}
        self.client.status_response = {"code": 0, "data": {"status": "SUCCESS", "result": result}}
        return notes.poll(self.client, directory)

    def test_submit_idempotent_and_required_settings(self):
        directory, first = self.submit()
        _, repeated = self.submit()
        self.assertEqual(first["task_id"], repeated["task_id"])
        self.assertEqual(len(self.client.submissions), 1)
        request = notes.read_json(directory / "request.json")
        self.assertEqual(request["extras"], "")
        self.assertEqual(request["style"], "minimal")
        self.assertTrue(request["video_understanding"])
        self.assertIn("link", request["format"])
        self.assertTrue(first["created_at"].endswith("+08:00"))
        with self.assertRaises(ValueError):
            self.submit({**self.request, "model_name": "different"})

    def test_uncertain_submission_does_not_duplicate_post(self):
        self.client.fail_submission = True
        with self.assertRaises(TimeoutError):
            self.submit()
        directory = notes.stage_path(self.root, BV, "initial")
        persisted = notes.read_json(directory / "task.json")
        self.assertEqual(persisted["state"], "SUBMISSION_UNCERTAIN")
        _, repeated = self.submit()
        self.assertEqual(repeated["task_id"], persisted["task_id"])
        self.assertEqual(len(self.client.submissions), 1)

    def test_failed_retry_preserves_id_and_attempts(self):
        directory, first = self.submit()
        self.client.status_response = {"code": 500, "msg": "Task failed"}
        self.assertEqual(notes.poll(self.client, directory)["state"], "FAILED")
        _, repeated = self.submit(retry=True)
        self.assertEqual(first["task_id"], repeated["task_id"])
        self.assertEqual(len(repeated["attempts"]), 2)
        self.assertEqual(len(list((directory / "submissions").glob("*.json"))), 2)
        self.client.status_response = {"code": 0, "data": {"status": "SUMMARIZING"}}
        with self.assertRaises(ValueError):
            self.submit(retry=True)

    def test_supplement_requires_initial_and_has_independent_task(self):
        extra = notes.make_request(BV, "qwen", "configured-model", "What argument supports the outlook?")
        with self.assertRaises(ValueError):
            self.submit(extra)
        initial_dir, first = self.submit()
        self.complete(initial_dir, "# Initial\n")
        supplement_dir, second = self.submit(extra)
        self.assertNotEqual(first["task_id"], second["task_id"])
        self.assertNotEqual(initial_dir, supplement_dir)
        self.complete(supplement_dir, "# Supplement\n")
        self.assertEqual((initial_dir / "note.original.md").read_text(), "# Initial\n")
        self.assertEqual((supplement_dir / "note.original.md").read_text(), "# Supplement\n")
        _, repeated = self.submit(extra)
        self.assertEqual(second["task_id"], repeated["task_id"])

    def test_single_pass_allows_remarks_without_initial_and_is_idempotent(self):
        request = notes.make_request(BV, "qwen", "qwen3.8-omni-flash", notes.SINGLE_PASS_REMARKS)
        directory, first = notes.submit(self.client, self.root, BV, request, single_pass=True)
        _, repeated = notes.submit(self.client, self.root, BV, request, single_pass=True)
        self.assertEqual(first["task_id"], repeated["task_id"])
        self.assertEqual(first["processing_mode"], "single_pass")
        self.assertEqual(first["model_name"], "qwen3.8-omni-flash")
        self.assertTrue(directory.name.startswith("single-qwen3-8-omni-flash-"))
        self.assertEqual(len(self.client.submissions), 1)
        self.assertEqual(notes.read_json(directory / "request.json")["extras"], notes.SINGLE_PASS_REMARKS)
        self.assertFalse((self.root / BV / "notes" / "initial").exists())

    def test_single_pass_models_use_distinct_stages_and_preserve_legacy_result(self):
        initial_dir, _ = self.submit()
        self.complete(initial_dir, "# Original preserved\n")
        stages = []
        for model in ("qwen3.8-omni-flash", "qwen3.8-omni-flash-realtime"):
            request = notes.make_request(BV, "qwen", model, notes.SINGLE_PASS_REMARKS)
            directory, state = notes.submit(self.client, self.root, BV, request, single_pass=True)
            self.complete(directory, "# " + model)
            stages.append((directory, state["task_id"]))
        self.assertNotEqual(stages[0], stages[1])
        self.assertEqual((initial_dir / "note.original.md").read_text(), "# Original preserved\n")

    def test_single_pass_stage_fingerprint_includes_model_provider_and_remarks(self):
        request = notes.make_request(BV, "qwen", "same-model", notes.SINGLE_PASS_REMARKS)
        original = notes.single_pass_stage(request)
        for key, value in (("model_name", "other"), ("provider_id", "other"), ("extras", "Different question")):
            self.assertNotEqual(original, notes.single_pass_stage({**request, key: value}))
        self.assertEqual(original, notes.single_pass_stage({**request, "task_id": "ignored-transport-id"}))

    def test_text_only_is_a_distinct_request_and_stage(self):
        visual = notes.make_request(BV, "qwen", "same-model", notes.SINGLE_PASS_REMARKS)
        text = notes.make_request(BV, "qwen", "same-model", notes.SINGLE_PASS_REMARKS, video_understanding=False)
        first_dir, first = notes.submit(self.client, self.root, BV, visual, single_pass=True)
        text_dir, second = notes.submit(self.client, self.root, BV, text, single_pass=True)
        self.assertNotEqual(first_dir, text_dir)
        self.assertNotEqual(first["task_id"], second["task_id"])
        self.assertEqual(second["input_modality"], "text_only")
        self.assertFalse(text["video_understanding"])
        self.assertFalse(text["screenshot"])
        with self.assertRaises(ValueError):
            notes.make_request(BV, "qwen", "same-model", screenshots=True, video_understanding=False)

    def test_opt_in_time_aligned_chunks_change_preserved_request_and_stage(self):
        ordinary = notes.make_request(BV, "qwen", "same-model", notes.SINGLE_PASS_REMARKS)
        aligned = notes.make_request(BV, "qwen", "same-model", notes.SINGLE_PASS_REMARKS, long_video_chunk_seconds=600)
        self.assertNotIn("long_video_chunk_seconds", ordinary)
        self.assertEqual(aligned["long_video_chunk_seconds"], 600)
        self.assertNotEqual(notes.single_pass_stage(ordinary), notes.single_pass_stage(aligned))
        directory, _ = notes.submit(self.client, self.root, BV, aligned, single_pass=True)
        self.assertEqual(notes.read_json(directory / "request.json")["long_video_chunk_seconds"], 600)
        with self.assertRaises(ValueError):
            notes.make_request(BV, "qwen", "same-model", video_understanding=False, long_video_chunk_seconds=600)

    def test_explicit_compatibility_variant_has_new_uuid_without_changing_api_parameters(self):
        request = notes.make_request(BV, "qwen", "kimi-k3", notes.SINGLE_PASS_REMARKS)
        original, first = notes.submit(self.client, self.root, BV, request, single_pass=True)
        retry, second = notes.submit(self.client, self.root, BV, request, single_pass=True, run_variant="compatibility_retry")
        self.assertNotEqual(first["task_id"], second["task_id"])
        self.assertIn("compatibility_retry", retry.name)
        self.assertEqual(second["run_variant"], "compatibility_retry")
        p1 = {k:v for k,v in notes.read_json(original/"request.json").items() if k != "task_id"}
        p2 = {k:v for k,v in notes.read_json(retry/"request.json").items() if k != "task_id"}
        self.assertEqual(p1,p2)
        _, repeated = notes.submit(self.client, self.root, BV, request, single_pass=True, run_variant="compatibility_retry")
        self.assertEqual(second["task_id"], repeated["task_id"])
        self.assertEqual(len(self.client.submissions), 2)

    def test_final_result_preserved_and_only_image_links_localized(self):
        directory, _ = self.submit()
        markdown = '# 最终笔记\n\n![](/static/screenshots/example.png)\n文本 /static/screenshots/example.png\n<img src="http://localhost:8483/static/screenshots/example2.png">'
        transcript = {"segments": [{"start": 5.0, "end": 9.2, "text": "原始转写"}]}
        state = self.complete(directory, markdown, transcript)
        self.assertEqual(state["state"], "SUCCESS")
        self.assertEqual((directory / "note.original.md").read_bytes(), markdown.encode())
        result = notes.read_json(directory / "result.json")
        self.assertEqual(result["markdown"], markdown)
        self.assertEqual(result["transcript"], transcript)
        localized = (directory / "note.md").read_text(encoding="utf-8")
        self.assertIn("![](assets/", localized)
        self.assertIn('src="assets/', localized)
        self.assertIn("文本 /static/screenshots/example.png", localized)
        self.assertEqual(len(self.client.downloads), 2)
        notes.export_result(self.client, directory)
        self.assertEqual(len(self.client.downloads), 2)
        self.assertEqual(state["markdown_sha256"], hashlib.sha256(markdown.encode()).hexdigest())

    def test_overwrite_of_original_result_refused(self):
        directory, _ = self.submit()
        self.complete(directory)
        response = {"code": 0, "data": {"status": "SUCCESS", "result": {"markdown": "Changed"}}}
        with self.assertRaises(ValueError):
            notes.export_result(self.client, directory, response)
        self.assertEqual((directory / "note.original.md").read_text(), "# Final\n")

    def test_poll_does_not_mark_incomplete_result_as_exported(self):
        directory, _ = self.submit()
        self.client.status_response = {"code": 0, "data": {"status": "SUCCESS", "result": {"markdown": None}}}
        with self.assertRaises(ValueError):
            notes.poll(self.client, directory)
        self.assertFalse((directory / "result.json").exists())
        self.assertEqual(notes.read_json(directory / "task.json")["state"], "EXPORTING")

    def test_modified_preserved_request_is_not_resubmitted(self):
        directory, _ = self.submit()
        request = notes.read_json(directory / "request.json")
        request["extras"] = "Modified after original submission"
        notes.write_json(directory / "request.json", request)
        with self.assertRaises(ValueError):
            self.submit()
        self.assertEqual(len(self.client.submissions), 1)

    def test_screenshot_scope_and_path_validation(self):
        for reference in ("https://example.com/a.png", "http://127.0.0.1:9000/static/screenshots/a.png",
                          "/static/screenshots/%2e%2e/private.png", "file:///tmp/x", "/uploads/a.png"):
            self.assertIsNone(self.client.screenshot_url(reference))
        self.assertEqual(self.client.screenshot_url("/static/screenshots/a.png"),
                         "http://127.0.0.1:8483/static/screenshots/a.png")
        for invalid in ("../BV1Y7xi6oEYA", "BVbad"):
            with self.assertRaises(ValueError):
                notes.stage_path(self.root, invalid, "initial")
        with self.assertRaises(ValueError):
            notes.Client("https://external.example")


if __name__ == "__main__":
    unittest.main()
