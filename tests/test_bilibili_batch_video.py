import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.bilibili_raw import batch_video as batch, video_notes as notes

VIDEOS = ["BV1ZMxp6xEEE", "BV1L9xe6sEmr", "BV1UvsR6PEMU"]


class Client(notes.Client):
    def __init__(self):
        super().__init__()
        self.submitted = []
        self.responses = {}

    def request(self, path, payload=None):
        self.submitted.append(payload)
        return {"code": 0, "data": {"task_id": payload["task_id"]}}

    def status(self, task_id):
        return self.responses[task_id]


class BatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.client = Client()
        self.plan = {"batch_id": "fixture", "comparison_mode": "same_videos", "max_model_seconds": 1800,
                     "assignments": [{"uid": "123", "bvid": bvid, "provider_id": "qwen", "model_name": model,
                                      "duration_seconds": 300} for model in ("baseline", "second") for bvid in VIDEOS]}

    def run_fixture(self, failure, error=None):
        path = self.root / "plan.json"
        notes.write_json(path, self.plan)

        def wait(client, directory, **kwargs):
            req = notes.read_json(directory / "request.json")
            if (req["model_name"], req["video_url"].split("/")[-1]) == failure:
                client.responses[req["task_id"]] = error or {"code": 500, "msg": "Error403 AllocationQuota.FreeTierOnly: quota exhausted"}
                state = notes.read_json(directory / "task.json")
                notes.save_state(directory, state, "FAILED")
                return state
            response = {"code": 0, "data": {"status": "SUCCESS", "result": {"markdown": "# Fixture", "transcript": {"segments": []}}}}
            client.responses[req["task_id"]] = response
            return notes.export_result(client, directory, response)

        with patch.object(notes, "wait", side_effect=wait), patch.object(batch, "archive_evidence", return_value={"grid_count": 0, "segment_count": 0}):
            record = batch.run_plan(path, self.root / "data", self.root / "BiliNote", client=self.client)
        return path, record

    def test_budget_and_identical_video_sets_required(self):
        self.assertEqual(batch.validate_plan(self.plan)[1], {"baseline": 900, "second": 900})
        self.plan["assignments"][0]["duration_seconds"] = 1500
        with self.assertRaises(ValueError): batch.validate_plan(self.plan)
        self.plan["assignments"][0]["duration_seconds"] = 300
        self.plan["assignments"].pop()
        with self.assertRaises(ValueError): batch.validate_plan(self.plan)

    def long_plan(self):
        return {"batch_id": "long-fixture", "comparison_mode": "independent_videos",
                "max_model_seconds": 10212, "max_single_video_seconds": 10212,
                "duration_authorization_basis": "User authorized these two long videos once each",
                "authorized_duration_exceptions": [
                    {"uid": "322005137", "bvid": "BV1Saxb6PEvs", "model_name": "max-0902", "max_duration_seconds": 10212},
                    {"uid": "731771", "bvid": "BV1rRxM6ZEyc", "model_name": "max", "max_duration_seconds": 7944}],
                "assignments": [
                    {"uid": "322005137", "bvid": "BV1Saxb6PEvs", "provider_id": "qwen", "model_name": "max-0902", "duration_seconds": 10212},
                    {"uid": "731771", "bvid": "BV1rRxM6ZEyc", "provider_id": "qwen", "model_name": "max", "duration_seconds": 7944}]}

    def test_long_video_exception_is_explicit_and_pair_scoped(self):
        plan = self.long_plan()
        self.assertEqual(batch.validate_plan(plan)[1], {"max-0902": 10212, "max": 7944})
        plan["assignments"][1]["duration_seconds"] = 7945
        with self.assertRaises(ValueError): batch.validate_plan(plan)
        plan = self.long_plan()
        plan["assignments"][1]["bvid"] = VIDEOS[0]
        with self.assertRaises(ValueError): batch.validate_plan(plan)
        plan = self.long_plan()
        del plan["authorized_duration_exceptions"]
        with self.assertRaises(ValueError): batch.validate_plan(plan)
        plan = self.long_plan()
        plan["comparison_mode"] = "same_videos"
        with self.assertRaises(ValueError): batch.validate_plan(plan)

    def test_independent_long_video_failure_does_not_filter_second_video(self):
        self.plan = self.long_plan()
        _, record = self.run_fixture(("max-0902", "BV1Saxb6PEvs"))
        self.assertEqual([x["state"] for x in record["assignments"]], ["FAILED", "SUCCESS"])
        self.assertEqual(len(self.client.submitted), 2)
        self.assertEqual(record["schema_version"], "bilinote-independent-video-execution/0.1.0")
        self.assertNotIn("baseline_successful_videos", record)
        self.assertEqual(record["completed_videos"][0]["bvid"], "BV1rRxM6ZEyc")

    def test_baseline_quota_stops_remaining_and_other_model_only_gets_successes(self):
        path, record = self.run_fixture(("baseline", VIDEOS[1]))
        self.assertEqual([x["state"] for x in record["assignments"]],
                         ["SUCCESS", "FAILED", "SKIPPED_MODEL_QUOTA", "SUCCESS", "SKIPPED_BASELINE_NOT_SUCCESSFUL", "SKIPPED_BASELINE_NOT_SUCCESSFUL"])
        self.assertEqual(len(self.client.submitted), 3)
        again = batch.run_plan(path, self.root / "data", self.root / "BiliNote", client=self.client)
        self.assertEqual(len(self.client.submitted), 3)
        self.assertEqual(again["state"], "COMPLETED_WITH_RECORDED_FAILURES")

    def test_other_model_quota_stops_only_that_model(self):
        _, record = self.run_fixture(("second", VIDEOS[0]))
        self.assertEqual([x["state"] for x in record["assignments"]],
                         ["SUCCESS", "SUCCESS", "SUCCESS", "FAILED", "SKIPPED_MODEL_QUOTA", "SKIPPED_MODEL_QUOTA"])
        self.assertEqual(len(self.client.submitted), 4)

    def test_user_disabled_model_is_not_submitted(self):
        self.plan["model_policy"] = {"second": {"status": "disabled_by_user"}}
        _, record = self.run_fixture(("not-a-model", "not-a-video"))
        self.assertEqual(len(self.client.submitted), 3)
        self.assertEqual([x["state"] for x in record["assignments"]][3:], ["SKIPPED_DISABLED_BY_USER"] * 3)

    def test_external_baseline_keeps_other_models_after_first_model_image_failure(self):
        self.plan["baseline_successful_videos"] = [{"uid": "123", "bvid": b} for b in VIDEOS]
        _, record = self.run_fixture(("baseline", VIDEOS[0]), {"code": 500, "msg": "image_url is not supported by this model"})
        self.assertEqual([x["state"] for x in record["assignments"]], ["FAILED", "SKIPPED_MODEL_IMAGE_UNSUPPORTED", "SKIPPED_MODEL_IMAGE_UNSUPPORTED", "SUCCESS", "SUCCESS", "SUCCESS"])
        self.assertEqual(len(self.client.submitted), 4)

    def test_evidence_excludes_old_shared_grids(self):
        _, record = self.run_fixture(("second", VIDEOS[0]))
        directory = Path(record["assignments"][0]["directory"])
        state = notes.read_json(directory / "task.json")
        grids = self.root / "BiliNote/backend/data/grid_output"
        grids.mkdir(parents=True)
        (grids / "grid_1.jpg").write_bytes(b"new-image")
        (grids / "grid_2.jpg").write_bytes(b"old-image")
        os.utime(grids / "grid_2.jpg", (1, 1))
        evidence = batch.archive_evidence(directory, self.root / "BiliNote", state)
        self.assertEqual(evidence["grid_count"], 1)
        self.assertEqual(evidence["rejected_grid_names"], ["grid_2.jpg"])
        self.assertEqual((directory / "visual_evidence/grids/grid_1.jpg").read_bytes(), b"new-image")

    def test_text_only_task_never_copies_shared_visual_cache(self):
        req=notes.make_request(VIDEOS[0], "qwen", "text-model", notes.SINGLE_PASS_REMARKS, video_understanding=False)
        directory,state=notes.submit(self.client,self.root/"data",VIDEOS[0],req,single_pass=True)
        response={"code":0,"data":{"status":"SUCCESS","result":{"markdown":"Text note","transcript":{"segments":[{"text":"original"}]}}}}
        state=notes.export_result(self.client,directory,response)
        grids=self.root/"BiliNote/backend/data/grid_output"
        grids.mkdir(parents=True)
        (grids/"grid_1.jpg").write_bytes(b"current-but-unrelated-image")
        evidence=batch.archive_evidence(directory,self.root/"BiliNote",state)
        self.assertEqual(evidence["grid_count"],0)
        self.assertEqual(evidence["input_modality"],"text_only")
        self.assertFalse((directory/"visual_evidence/grids").exists())

    def test_time_aligned_archive_requires_matching_manifest_and_uses_probed_duration(self):
        req = notes.make_request(VIDEOS[0], "qwen", "long-model", notes.SINGLE_PASS_REMARKS, long_video_chunk_seconds=600)
        directory, state = notes.submit(self.client, self.root / "data", VIDEOS[0], req, single_pass=True)
        state["state"] = "SUCCESS"
        notes.write_json(directory / "result.json", {"audio_meta": {"duration": 999}, "transcript": {"segments": [{"start": 0, "end": 1, "text": "source"}]}})
        grids = self.root / "BiliNote/backend/data/grid_output"
        grids.mkdir(parents=True)
        (grids / "grid_1.jpg").write_bytes(b"fixture image")
        with self.assertRaises(ValueError):
            batch.archive_evidence(directory, self.root / "BiliNote", state)
        manifest = {"status": "complete", "duration_seconds": 10211.3,
                    "grids": [{"filename": "grid_1.jpg", "start": 0, "end": 18, "frame_timestamps": [0, 6, 12, 18]}]}
        notes.write_json(grids / "grid_manifest.json", manifest)
        evidence = batch.archive_evidence(directory, self.root / "BiliNote", state)
        self.assertEqual(evidence["actual_media_duration_seconds"], 10211.3)
        self.assertEqual(evidence["duration_evidence_source"], "reader_ffprobe")
        self.assertEqual(notes.read_json(directory / "visual_evidence/grid_manifest.json"), manifest)

    def test_long_partial_outputs_are_task_scoped_and_immutable(self):
        req = notes.make_request(VIDEOS[0], "qwen", "long-model", notes.SINGLE_PASS_REMARKS, long_video_chunk_seconds=600)
        directory, state = notes.submit(self.client, self.root / "data", VIDEOS[0], req, single_pass=True)
        state["state"] = "SUCCESS"
        backend = self.root / "BiliNote"
        with self.assertRaises(ValueError): batch.archive_long_parts(directory, backend, state)
        source = backend / "backend/note_results" / (state["task_id"] + "_markdown.gpt.checkpoint.parts.json")
        notes.write_json(source, {"model": "long-model", "window_seconds": 600, "chunks": [{"index": 0}, {"index": 1}], "partials": ["# First", "# Second"]})
        evidence = batch.archive_long_parts(directory, backend, state)
        self.assertEqual(evidence["preserved_partial_count"], 2)
        self.assertEqual((directory / "source_windows/0002.original.md").read_text(), "# Second")
        notes.write_json(source, {"model": "different"})
        self.assertEqual(batch.archive_long_parts(directory, backend, state), evidence)

    def test_unverified_media_pauses_before_submission(self):
        self.plan = self.long_plan()
        self.plan["assignments"][0]["media_preflight_path"] = str(self.root / "missing.json")
        _, record = self.run_fixture(("unused", "unused"))
        self.assertEqual(record["state"], "PAUSED_MEDIA_PREFLIGHT_REQUIRED")
        self.assertEqual(self.client.submitted, [])

    def test_temperature_evidence_is_task_scoped_and_omits_other_log_content(self):
        req=notes.make_request(VIDEOS[0],"qwen","kimi-k3",notes.SINGLE_PASS_REMARKS)
        directory,state=notes.submit(self.client,self.root/"data",VIDEOS[0],req,single_pass=True)
        logfile=self.root/"BiliNote/.local/backend.out.log"
        logfile.parent.mkdir(parents=True)
        marker=state["task_id"]+".status.json"
        lines=[marker+" TaskStatus.PENDING", "unrelated secret must not be copied", "[universal_gpt] 模型 kimi-k3 不支持自定义 temperature，改用默认值重试", marker+" TaskStatus.SUCCESS", "[universal_gpt] 模型 kimi-k3 temperature 默认值重试 outside task"]
        logfile.write_text("\n".join(lines),encoding="utf-8")
        evidence=batch.archive_temperature_evidence(directory,self.root/"BiliNote",state)
        self.assertTrue(evidence["temperature_omission_observed"])
        self.assertEqual(len(evidence["safe_matching_log_lines"]),1)
        self.assertNotIn("secret",json.dumps(evidence))

    def test_quota_classifier_and_sensitive_error_filter(self):
        self.assertTrue(batch.quota_failure({"msg": "403 AllocationQuota.FreeTierOnly"}))
        self.assertFalse(batch.quota_failure({"msg": "403 access forbidden"}))
        cleaned = batch.safe_response({"api_key": "secret", "error": "Bearer sample-secret_token sk-abcdefghijklmnop"})
        self.assertEqual(cleaned["api_key"], "[REDACTED]")
        self.assertNotIn("sample-secret_token", cleaned["error"])

    def test_failed_task_transcript_is_preserved_without_final_result(self):
        directory = self.root / "stage"
        backend = self.root / "BiliNote"
        state = {"task_id": "a-task-id", "state": "FAILED"}
        cache = backend / "backend/note_results/a-task-id_transcript.json"
        transcript = {"full_text": "Source words", "segments": [{"start": 0, "text": "Source words"}]}
        notes.write_json(cache, transcript)
        self.assertEqual(batch.archive_transcript(directory, backend, state), transcript)
        notes.write_json(cache, {"full_text": "Changed cache", "segments": []})
        self.assertEqual(batch.archive_transcript(directory, backend, state), transcript)
        self.assertEqual(notes.read_json(directory / "transcript_provenance.json")["segment_count"], 1)

    def test_repeated_model_error_requires_two_identical_nonquota_failures(self):
        entries = []
        for i in range(2):
            path = self.root / f"failure-{i}.json"
            notes.write_json(path, {"response": {"code": 500, "msg": "response choices missing"}})
            entries.append({"model_name": "model-a", "state": "FAILED", "quota_failure": False, "failure_response": str(path)})
        self.assertFalse(batch.repeated_model_error(entries[:1], "model-a"))
        self.assertTrue(batch.repeated_model_error(entries, "model-a"))
        self.assertFalse(batch.repeated_model_error(entries, "model-b"))
        entries[1]["quota_failure"] = True
        self.assertFalse(batch.repeated_model_error(entries, "model-a"))

    def test_repeated_error_ignores_provider_response_ids(self):
        entries=[]
        for i in range(2):
            path=self.root / f"id-{i}.json"
            notes.write_json(path, {"response": {"code":500,"msg":f"temperature not supported; id=chatcmpl-unique-{i}"}})
            entries.append({"model_name":"model-a","state":"FAILED","failure_response":str(path)})
        self.assertTrue(batch.repeated_model_error(entries,"model-a"))


if __name__ == "__main__":
    unittest.main()
