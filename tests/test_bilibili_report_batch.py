from pathlib import Path
import hashlib
import tempfile
import unittest

from tools.bilibili_raw import report_batch as report
from tools.bilibili_raw.video_notes import write_json


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_inventory_union_keeps_extra_and_excludes_explicit_video(self):
        discovery = {"video_inventory": {"items": [
            {"bvid": "BV1WSxM6wEXk", "title": "Extra upload", "duration_text": "05:55"},
            {"bvid": "BV1L9xe6sEmr", "title": "Excluded", "duration_text": "07:37"}]},
            "items": [{"id": "2", "archive": {"bvid": "BV1L9xe6sEmr"}, "metadata": {}}]}
        capture = {"excluded": [{"dynamic_id": "2"}], "records": []}
        videos = {v["bvid"]: v for v in report.video_candidates(self.root, discovery, capture)}
        self.assertEqual(len(videos), 2)
        self.assertEqual(videos["BV1WSxM6wEXk"]["duration_seconds"], 355)
        self.assertFalse(videos["BV1WSxM6wEXk"]["excluded"])
        self.assertTrue(videos["BV1L9xe6sEmr"]["excluded"])

    def test_report_reuses_saved_notes_and_preserves_raw_files(self):
        batch = self.root / "batches/test"
        account = self.root / "123"
        run = account / "runs/test"
        text = account / "dynamics/1/content/version/original.txt"
        text.parent.mkdir(parents=True)
        text.write_text("Unchanged original\n  literal spaces", encoding="utf-8")
        old_note = account / "videos/BV1ZMxp6xEEE/notes/initial/note.original.md"
        old_note.parent.mkdir(parents=True)
        old_note.write_text("Old preserved note", encoding="utf-8")
        write_json(batch / "batch_manifest.json", {"window": {"start": "2026-01-01T00:00:00+08:00", "end": "2026-01-02T00:00:00+08:00"}, "authorized_account_uids": ["123"]})
        write_json(batch / "discovery_summary.json", [{"uid": "123", "nickname": "Fixture"}])
        write_json(run / "discovery.json", {"status": "complete", "items": [{"id": "1", "archive": {"bvid": "BV1ZMxp6xEEE", "duration_text": "04:16"}, "metadata": {"title": "Original video"}}], "video_inventory": {"items": [{"bvid": "BV1ZMxp6xEEE", "duration_text": "04:16"}]}})
        write_json(run / "capture_manifest.json", {"status": "partial", "records": [{"id": "1", "content": {"original_text_path": str(text.relative_to(account))}, "metadata": {"title": "Raw record"}}]})
        before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in account.rglob("*") if p.is_file()}
        rendered = report.render(self.root, "test")
        self.assertEqual(rendered["counts"]["reused_note_videos"], 1)
        self.assertEqual(rendered["counts"]["pending_videos"], 0)
        self.assertEqual(rendered["counts"]["quality_review_count"], 0)
        self.assertTrue((batch / "reports/123.md").exists())
        self.assertIn(text.resolve().as_posix(), (batch / "reports/123.md").read_text(encoding="utf-8"))
        self.assertEqual(before, {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in account.rglob("*") if p.is_file()})

    def test_duration_handles_hours_and_unknown(self):
        self.assertEqual(report.seconds("1:02:03"), 3723)
        self.assertEqual(report.seconds("170:12"), 10212)
        self.assertIsNone(report.seconds("unknown"))

    def test_uncertain_keep_and_explicit_inventory_review_are_not_conflated(self):
        discovery = {"video_inventory": {"items": [{"bvid": "BV1WSxM6wEXk", "duration_text": "05:55"}]},
            "items": [{"id": "1", "archive": {"bvid": "BV1L9xe6sEmr"}, "metadata": {}}]}
        capture = {"records": [{"id": "1", "selection": {"decision": "keep", "reason": "市场相关性待字幕语义复核"}}],
            "additional_videos": [{"video_id": "BV1WSxM6wEXk", "relevance_decision": "keep", "content": {}}]}
        videos = {x["bvid"]: x for x in report.video_candidates(self.root, discovery, capture)}
        self.assertEqual(videos["BV1L9xe6sEmr"]["relevance_status"], "uncertain_keep_review")
        self.assertEqual(videos["BV1WSxM6wEXk"]["relevance_status"], "selected")

    def minimal_batch(self):
        batch = self.root / "batches/test"
        write_json(batch / "batch_manifest.json", {"window": {"start": "2026-01-01T00:00:00+08:00", "end": "2026-01-02T00:00:00+08:00"}, "authorized_account_uids": []})
        write_json(batch / "discovery_summary.json", [])
        return batch

    def save_round(self, batch, name, modality, tasks):
        write_json(batch / (name + ".json"), {"round_id": name, "video_understanding": modality,
                   "group_human_duration": "29:08", "assignments": [], "style": "minimal"})
        write_json(batch / (name + ".execution.json"), {"state": "complete", "assignments": tasks})

    def test_render_displays_manifest_capture_gaps_before_video_results(self):
        batch = self.minimal_batch()
        manifest_path = batch / "batch_manifest.json"
        manifest = report.read_json(manifest_path)
        notes = ["HTTP 412 导致部分本次评论未采得。", "部分详情不可用，采用原 feed 观测；尚待全文复核。"]
        manifest["raw_capture"] = {"display_notes": notes + [None, "", "   ", 123]}
        write_json(manifest_path, manifest)
        before = manifest_path.read_bytes()
        result = report.render(self.root, "test")
        readme = (batch / "README.md").read_text(encoding="utf-8")
        self.assertEqual(result["raw_capture_display_notes"], notes)
        self.assertIn("## 本次采集缺项\n\n" + "\n".join("- " + note for note in notes), readme)
        self.assertLess(readme.index("## 本次采集缺项"), readme.index("## 视频笔记与待办"))
        self.assertEqual(manifest_path.read_bytes(), before)

    def test_render_without_display_notes_preserves_existing_capture_boundaries(self):
        batch = self.minimal_batch()
        result = report.render(self.root, "test")
        readme = (batch / "README.md").read_text(encoding="utf-8")
        self.assertEqual(result["raw_capture_display_notes"], [])
        self.assertNotIn("## 本次采集缺项", readme)
        self.assertIn("## 采集边界", readme)
        for limitation in result["limitations"]:
            self.assertIn("- " + limitation, readme)

    def task(self, task_id=None, state="SUCCESS", **kwargs):
        return {"uid": "123", "bvid": "BV1ZMxp6xEEE", "model_name": "kimi-k3", "provider_id": "fixture",
                "assignment_id": "same-legacy-assignment", "state": state, "task_id": task_id, **kwargs}

    def test_multiround_dedup_preserves_failures_modalities_and_unsubmitted_slots(self):
        batch = self.minimal_batch()
        old = self.task("failed-before-retry", "FAILED", updated_at="2026-01-01T01:00:00+08:00")
        self.save_round(batch, "video_comparison_plan", True, [old, self.task(state="SKIPPED_MODEL_ERROR")])
        self.save_round(batch, "video_comparison_round1_copy", True, [old])
        directory = batch / "text-result"
        write_json(directory / "request.json", {"task_id": "text-task", "video_understanding": False})
        # The actual preserved request takes precedence over the stale plan flag.
        self.save_round(batch, "video_comparison_text_plan", True, [self.task("text-task", directory=str(directory)), self.task(state="SKIPPED_MODEL_ERROR", video_understanding=False)])
        self.save_round(batch, "video_comparison_compatibility_retry_plan", True, [self.task("new-retry-task")])
        result = report.assemble(self.root, "test")
        tasks = result["model_outcomes"]
        self.assertEqual(len(tasks), 5)
        self.assertEqual({x["task_id"] for x in tasks if x.get("task_id")}, {"failed-before-retry", "text-task", "new-retry-task"})
        failed = next(x for x in tasks if x.get("task_id") == "failed-before-retry")
        self.assertEqual(failed["state"], "FAILED")
        self.assertEqual(len(failed["execution_observations"]), 2)
        self.assertEqual(next(x for x in tasks if x.get("task_id") == "text-task")["input_modality"], "text_only")
        self.assertEqual(len([x for x in tasks if not x.get("task_id")]), 2)
        self.assertEqual(result["counts"]["video_task_states"]["FAILED"], 1)
        self.assertEqual(result["counts"]["video_task_states_by_modality"]["text_only"]["SUCCESS"], 1)

    def test_mismatched_retry_request_cannot_relabel_historical_task(self):
        directory = self.root / "retry"
        write_json(directory / "request.json", {"task_id": "later", "video_understanding": False})
        mode, source = report.input_modality(self.task("earlier", directory=str(directory), video_understanding=True), self.root)
        self.assertEqual(mode, "multimodal")
        self.assertEqual(source, "entry.video_understanding")
        self.assertEqual(report.input_modality({}, self.root)[0], "unknown")

    def test_quality_reviews_keep_modalities_separate_and_preserve_prior_review(self):
        batch = self.minimal_batch()
        mm, text, retry = (batch / x for x in ("mm", "text", "retry"))
        for directory, mode in ((mm, True), (text, False), (retry, True)):
            write_json(directory / "request.json", {"video_understanding": mode})
        first = {"model": "kimi-k3", "bvid": "BV1ZMxp6xEEE", "note_path": str(mm / "note.original.md"), "overall_mean": 1}
        write_json(batch / "quality_reviews.json", {"reviews": [first]})
        write_json(batch / "quality_reviews_round2.json", {"reviews": [
            {**first, "note_path": str(text / "note.original.md"), "overall_mean": 4},
            {**first, "note_path": str(retry / "note.original.md"), "overall_mean": 5}]})
        result = report.quality_reviews(batch, [])
        self.assertEqual(len(result["review_history"]), 3)
        self.assertEqual(len(result["reviews"]), 2)
        self.assertEqual({x["input_modality"]: x["overall_mean"] for x in result["reviews"]}, {"multimodal": 5, "text_only": 4})
        self.assertEqual(len(result["sources"]), 2)

    def test_render_text_only_does_not_claim_video_understanding_or_modify_frozen_round(self):
        batch = self.minimal_batch()
        self.save_round(batch, "video_comparison_text_only_plan", False, [self.task("text-task")])
        frozen = batch / "reports/round1_final/README.md"
        frozen.parent.mkdir(parents=True)
        frozen.write_text("Frozen first-round result", encoding="utf-8")
        for name in ("MODEL_REVIEW.md", "MODEL_REVIEW_ROUND2.md"):
            (batch / name).write_text("Authored quality review", encoding="utf-8")
        before = {p: p.read_bytes() for p in batch.rglob("*") if p.is_file()}
        report.render(self.root, "test")
        readme = (batch / "README.md").read_text(encoding="utf-8")
        self.assertIn("纯文本（视频理解关闭）", readme)
        self.assertNotIn("视频理解开启", readme)
        self.assertIn("MODEL_REVIEW_ROUND2.md", readme)
        self.assertIn("kimi-k3", readme)
        self.assertEqual(before, {p: p.read_bytes() for p in before})

    def test_planned_round_without_execution_is_not_claimed_submitted(self):
        batch = self.minimal_batch()
        write_json(batch / "video_comparison_future_plan.json", {"video_understanding": False, "assignments": [self.task()]})
        rounds, tasks = report.comparison_runs(batch)
        self.assertEqual(tasks, [])
        self.assertEqual(rounds[0]["state"], "not_started")
        self.assertIsNone(rounds[0]["execution_path"])
        self.assertEqual(rounds[0]["input_modalities"], ["text_only"])

    def test_execution_without_top_level_state_is_not_labelled_not_started(self):
        batch = self.minimal_batch()
        write_json(batch / "video_comparison_round2_plan.json", {"video_understanding": True})
        write_json(batch / "video_comparison_round2_plan.execution.json", {"assignments": [self.task("pending-task", "PENDING")]})
        rounds, _ = report.comparison_runs(batch)
        self.assertEqual(rounds[0]["state"], "IN_PROGRESS")

    def test_text_only_visual_null_and_four_dimension_mean_remain_authored_values(self):
        batch = self.minimal_batch()
        common = {"model": "glm-5.3", "bvid": "BV1ZMxp6xEEE", "verdict": "Authored assessment"}
        scores = {"viewpoint_reason_coverage": 5, "source_fidelity": 4, "visual_use": None,
                  "traceability": 4, "concise_information_density": 3}
        write_json(batch / "quality_reviews_round2.json", {"input_modality": "multimodal", "reviews": [
            {**common, "scores_1_to_5": {**scores, "visual_use": 2}, "overall_mean": 3.6}]})
        write_json(batch / "quality_reviews_round3.json", {"input_modality": "text_only", "reviews": [
            {**common, "scores_1_to_5": scores, "overall_mean": 4.0,
             "scoring_dimensions_used": 4, "visual_use_note": "Not applicable to text-only input"}]})
        rendered = report.render(self.root, "test")
        reviews = {r["input_modality"]: r for r in rendered["quality_reviews"]["reviews"]}
        self.assertEqual(set(reviews), {"text_only", "multimodal"})
        text = reviews["text_only"]
        self.assertEqual(text["scores_1_to_5"], scores)
        self.assertIsNone(text["scores_1_to_5"]["visual_use"])
        self.assertEqual(text["overall_mean"], 4.0)
        self.assertEqual(text["scoring_dimensions_used"], 4)
        self.assertEqual(reviews["multimodal"]["overall_mean"], 3.6)
        readme = (batch / "README.md").read_text(encoding="utf-8")
        self.assertIn("纯文本（视频理解关闭） | 4.0", readme)
        self.assertIn("多模态（视频理解开启） | 3.6", readme)

    def long_fixture(self):
        batch = self.minimal_batch()
        account = self.root / "123"
        run = account / "runs/test"
        external = self.root / "batches/independent"
        manifest = report.read_json(batch / "batch_manifest.json")
        manifest["authorized_account_uids"] = ["123"]
        manifest["authorized_long_video_runs"] = [{"run_id": "independent",
            "plan_path": "../independent/long_video_plan.json",
            "execution_path": "../independent/long_video_plan.execution.json",
            "authorized_videos": [{"uid": "123", "bvid": "BVlongA"}, {"uid": "123", "bvid": "BVlongB"}]}]
        manifest["video_execution_summary"] = {"submitted_bilinote_tasks": 39, "successful_notes": 30,
            "failed_tasks": 9, "unsubmitted_assignments": 3}
        write_json(batch / "batch_manifest.json", manifest)
        write_json(batch / "discovery_summary.json", [{"uid": "123", "nickname": "Fixture"}])
        write_json(run / "discovery.json", {"items": [
            {"id": "1", "archive": {"bvid": "BVlongA", "duration_text": "170:12"}},
            {"id": "2", "archive": {"bvid": "BVlongB", "duration_text": "132:24"}}]})
        write_json(run / "capture_manifest.json", {"records": [
            {"id": "1", "selection": {"decision": "keep", "review_status": "uncertain_keep_review", "reason": "Needs source review"}},
            {"id": "2", "selection": {"decision": "keep"}}]})
        return batch, external, account

    def long_task(self, external, bvid, task_id, state="SUCCESS", note=True, request_id=None):
        directory = external / bvid
        write_json(directory / "request.json", {"task_id": request_id or task_id, "video_understanding": True,
            "video_url": "https://www.bilibili.com/video/" + bvid, "model_name": "model-" + bvid, "provider_id": "fixture"})
        if note:
            (directory / "note.original.md").write_text("Preserved long note", encoding="utf-8")
        return self.task(task_id, state, bvid=bvid, directory=str(directory), model_name="model-" + bvid,
                         source_chunk_count=18 if bvid == "BVlongA" else 14)

    def test_independent_long_success_reduces_pending_without_mixing_comparison_or_reviews(self):
        batch, external, account = self.long_fixture()
        self.save_round(batch, "video_comparison_plan", True, [self.task("historical", bvid="BVbaseline")])
        write_json(batch / "quality_reviews.json", {"reviews": [{"model": "kimi-k3", "bvid": "BVbaseline", "overall_mean": 4}]})
        write_json(external / "quality_reviews.json", {"reviews": [{"model": "long-model", "bvid": "BVlongA", "overall_mean": 1}]})
        tasks = [self.long_task(external, "BVlongA", "long-a"), self.long_task(external, "BVlongB", "long-b")]
        write_json(external / "long_video_plan.execution.json", {"state": "completed", "assignments": tasks})
        audit = external / "independent_verification.json"
        write_json(audit, {"status": "passed"})
        manifest = report.read_json(batch / "batch_manifest.json")
        manifest["authorized_long_video_runs"][0]["audits"] = [{"label": "独立完整性核验", "path": str(audit)}]
        write_json(batch / "batch_manifest.json", manifest)
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        result = report.render(self.root, "test")
        self.assertEqual(result["counts"]["pending_videos"], 0)
        self.assertEqual(result["counts"]["completed_authorized_long_videos"], 2)
        self.assertEqual(result["counts"]["reused_note_videos"], 0)
        self.assertEqual(result["counts"]["video_task_states"], {"SUCCESS": 1})
        self.assertEqual(len(result["quality_reviews"]["reviews"]), 1)
        self.assertEqual(result["authorized_long_video_summary"]["successful_notes"], 2)
        self.assertEqual(result["combined_video_execution_summary"]["submitted_bilinote_tasks"], 3)
        self.assertEqual(result["historical_video_execution_summary"]["submitted_bilinote_tasks"], 39)
        self.assertEqual(result["videos"][0]["relevance_status"], "uncertain_keep_review")
        self.assertIn("不是同组模型比较", (batch / "README.md").read_text(encoding="utf-8"))
        self.assertIn(audit.as_posix(), (batch / "README.md").read_text(encoding="utf-8"))
        report.render(self.root, "test")
        self.assertEqual(before, {p: p.read_bytes() for p in before})

    def test_long_success_requires_existing_note_matching_task_and_failure_stays_pending(self):
        batch, external, account = self.long_fixture()
        for state, note, request_id in [("SUCCESS", False, "long-a"), ("SUCCESS", True, "stale"), ("FAILED", True, "long-a")]:
            with self.subTest(state=state, note=note, request_id=request_id):
                tasks = [self.long_task(external, "BVlongA", "long-a", state, note, request_id),
                         self.long_task(external, "BVlongB", "long-b")]
                write_json(external / "long_video_plan.execution.json", {"assignments": tasks})
                result = report.assemble(self.root, "test")
                self.assertEqual(result["counts"]["pending_videos"], 1)
                self.assertEqual(result["authorized_long_video_summary"]["successful_notes"], 1)
                self.assertEqual(result["videos"][0]["queue_state"], "authorized_long_video_pending")

    def test_long_plan_uuid_is_not_a_submission_and_unlisted_video_is_ignored(self):
        batch, external, account = self.long_fixture()
        tasks = [self.task("planned-only", bvid="BVlongA"), self.task("unauthorized", bvid="BVother")]
        write_json(external / "long_video_plan.json", {"video_understanding": True, "assignments": tasks})
        result = report.assemble(self.root, "test")
        self.assertEqual(result["authorized_long_video_summary"]["submitted_bilinote_tasks"], 0)
        self.assertEqual(result["counts"]["pending_videos"], 2)
        self.assertEqual(result["authorized_long_video_outcomes"][0]["state"], "NOT_STARTED")
        self.assertEqual(result["authorized_long_video_runs"][0]["issues"][0]["bvid"], "BVother")

    def test_duplicate_long_reference_does_not_double_count_tasks(self):
        batch, external, account = self.long_fixture()
        manifest = report.read_json(batch / "batch_manifest.json")
        manifest["authorized_long_video_runs"] *= 2
        write_json(batch / "batch_manifest.json", manifest)
        tasks = [self.long_task(external, "BVlongA", "long-a"), self.long_task(external, "BVlongB", "long-b")]
        write_json(external / "long_video_plan.execution.json", {"assignments": tasks})
        result = report.assemble(self.root, "test")
        self.assertEqual(result["authorized_long_video_summary"]["submitted_bilinote_tasks"], 2)
        self.assertEqual(result["counts"]["completed_authorized_long_videos"], 2)

    def test_long_wrong_video_model_provider_or_empty_note_cannot_complete(self):
        batch, external, account = self.long_fixture()
        for mutation in ({"video_url": "https://www.bilibili.com/video/BVwrong"}, {"model_name": "other-model"},
                         {"provider_id": "other-provider"}, {"empty_note": True}):
            with self.subTest(mutation=mutation):
                task = self.long_task(external, "BVlongA", "same-task")
                request_path = external / "BVlongA/request.json"
                request = report.read_json(request_path)
                if mutation.get("empty_note"):
                    (external / "BVlongA/note.original.md").write_text(" \n\t", encoding="utf-8")
                else:
                    request.update(mutation)
                    write_json(request_path, request)
                write_json(external / "long_video_plan.execution.json", {"assignments": [task]})
                result = report.assemble(self.root, "test")
                self.assertEqual(result["counts"]["pending_videos"], 2)
                self.assertEqual(result["authorized_long_video_summary"]["successful_notes"], 0)

    def test_failed_long_partial_is_linked_with_precise_error_but_remains_pending(self):
        batch, external, account = self.long_fixture()
        task = self.long_task(external, "BVlongA", "partial-task", state="FAILED", note=False)
        directory = external / "BVlongA"
        partial = directory / "partial_notes.md"
        partial.write_text("Only the first 14 windows were saved", encoding="utf-8")
        write_json(directory / "failure_summary.json", {"task_id": "partial-task", "http_status": 403,
            "error_code": "insufficient_quota", "message": "Free quota exhausted.", "partial_notes": str(partial),
            "completed_source_windows": 14, "planned_source_windows": 18, "missing_nominal_start_seconds": 8400,
            "final_merged_note_created": False})
        write_json(external / "long_video_plan.json", {"assignments": [task, self.task("planned-uuid", bvid="BVlongB")]})
        write_json(external / "long_video_plan.execution.json", {"state": "PAUSED_BEFORE_SECOND_VIDEO", "assignments": [task]})
        protected = {p: p.read_bytes() for p in external.rglob("*") if p.is_file()}
        result = report.render(self.root, "test")
        self.assertEqual(result["counts"]["pending_videos"], 2)
        self.assertEqual(result["authorized_long_video_summary"]["successful_notes"], 0)
        self.assertEqual(result["authorized_long_video_summary"]["failed_tasks"], 1)
        self.assertEqual(result["authorized_long_video_summary"]["submitted_bilinote_tasks"], 1)
        self.assertEqual(result["authorized_long_video_summary"]["unsubmitted_assignments"], 1)
        text = (batch / "pending_videos.md").read_text(encoding="utf-8")
        self.assertIn(partial.as_posix(), text)
        self.assertIn("HTTP 403 / insufficient_quota", text)
        self.assertIn("Free quota exhausted.", text)
        self.assertIn("14 / 18", text)
        self.assertIn("140:00", text)
        self.assertIn("部分笔记不计完整成功", text)
        self.assertEqual(result["counts"]["video_task_states"], {})
        self.assertEqual(result["quality_reviews"]["reviews"], [])
        self.assertEqual(protected, {p: p.read_bytes() for p in protected})

    def test_saved_access_detail_and_review_status_override_incomplete_card_fields(self):
        path = self.root / "videos/BVpaid/content/version/record.json"
        write_json(path, {"content_id": "BVpaid", "metadata": {"source_access": {
            "is_upower_exclusive": True, "is_upower_play": True, "is_upower_preview": False}}})
        before = path.read_bytes()
        discovery = {"items": [{"id": "1", "archive": {"bvid": "BVpaid", "duration_text": "132:24"}}]}
        capture = {"records": [{"id": "1", "video": {"record_path": str(path.relative_to(self.root))},
            "selection": {"decision": "keep", "review_status": "uncertain_keep_review", "reason": "Review needed"}}]}
        video = report.video_candidates(self.root, discovery, capture)[0]
        self.assertTrue(video["charging_exclusive"])
        self.assertTrue(video["source_access"]["is_upower_play"])
        self.assertEqual(video["relevance_status"], "uncertain_keep_review")
        self.assertEqual(path.read_bytes(), before)

    def test_asr_and_historical_audit_links_survive_repeated_render(self):
        batch = self.minimal_batch()
        evidence = {}
        for name in ("asr.md", "switch.json", "latest.json", "prior.json", "availability.json"):
            path = self.root / name
            path.write_text("Preserved evidence", encoding="utf-8")
            evidence[name] = str(path)
        manifest = report.read_json(batch / "batch_manifest.json")
        manifest.update(asr_evaluation={"status": "completed", "default_model_after": "small", "report": evidence["asr.md"], "configuration_switch_audit": evidence["switch.json"]},
                        video_execution_summary={"submitted_bilinote_tasks": 39, "successful_notes": 30, "failed_tasks": 9, "unsubmitted_assignments": 3,
                            "validation": evidence["latest.json"], "prior_validation": evidence["prior.json"]},
                        followup_comparison_round4={"availability_evidence": evidence["availability.json"], "unavailable_models": ["unavailable-model"]})
        write_json(batch / "batch_manifest.json", manifest)
        for _ in range(2):
            report.render(self.root, "test")
            text = (batch / "README.md").read_text(encoding="utf-8")
            for path in evidence.values():
                self.assertIn(Path(path).as_posix(), text)
            self.assertIn("已提交 39 次、成功 30 篇、失败 9 次", text)
            self.assertIn("本地后备模型：small", text)
            self.assertIn("unavailable-model", text)

    def save_continuation(self, batch, external):
        manifest_path = external / "continuation_a95b_run.json"
        note_path = external / "continuation-stage/note.original.md"
        note_path.parent.mkdir(parents=True, exist_ok=True)
        note_path.write_text("Complete merged note with mixed source models", encoding="utf-8")
        data = {"run_id": "continuation-test", "execution_kind": "library_continuation", "uid": "123", "bvid": "BVlongA",
            "state": "SUCCESS", "source_task_id": "source-failed", "source_model": "model-BVlongA",
            "continuation_model": "a95b", "merge_model": "a95b", "reused_source_window_indices": list(range(14)),
            "continued_source_window_indices": list(range(14, 18)), "planned_source_windows": 18,
            "final_merge_complete": True, "final_note_path": str(note_path),
            "final_note_sha256": hashlib.sha256(note_path.read_bytes()).hexdigest()}
        data["window_model_provenance"] = []
        for index in range(18):
            part = note_path.parent / f"window-{index}.md"
            part.write_text(f"Saved source window {index}", encoding="utf-8")
            data["window_model_provenance"].append({"index": index, "model_name": "model-BVlongA" if index < 14 else "a95b",
                "path": str(part), "sha256": hashlib.sha256(part.read_bytes()).hexdigest()})
        write_json(manifest_path, data)
        manifest = report.read_json(batch / "batch_manifest.json")
        manifest["authorized_long_video_runs"][0]["continuations"] = [{"uid": "123", "bvid": "BVlongA", "continuation_model": "a95b", "merge_model": "a95b", "manifest_path": str(manifest_path)}]
        write_json(batch / "batch_manifest.json", manifest)
        return manifest_path, note_path, data

    def test_library_continuation_completes_video_but_keeps_failed_http_task_and_mixed_models(self):
        batch, external, account = self.long_fixture()
        tasks = [self.long_task(external, "BVlongA", "source-failed", state="FAILED", note=False),
                 self.long_task(external, "BVlongB", "other-success")]
        write_json(external / "long_video_plan.execution.json", {"assignments": tasks})
        manifest_path, note_path, data = self.save_continuation(batch, external)
        protected = {p: p.read_bytes() for p in external.rglob("*") if p.is_file()}
        result = report.render(self.root, "test")
        self.assertEqual(result["counts"]["pending_videos"], 0)
        self.assertEqual(result["counts"]["completed_authorized_long_videos"], 2)
        self.assertEqual(result["authorized_long_video_summary"]["submitted_bilinote_tasks"], 2)
        self.assertEqual(result["authorized_long_video_summary"]["successful_notes"], 1)
        self.assertEqual(result["authorized_long_video_summary"]["failed_tasks"], 1)
        self.assertEqual(result["combined_video_execution_summary"]["submitted_bilinote_tasks"], 2)
        self.assertEqual(result["combined_video_execution_summary"]["successful_notes"], 1)
        self.assertEqual(result["combined_video_execution_summary"]["failed_tasks"], 1)
        self.assertEqual(result["library_continuation_summary"]["completed_merged_notes"], 1)
        self.assertEqual(result["library_continuation_summary"]["bilinote_http_post_count"], 0)
        self.assertEqual(result["counts"]["video_task_states"], {})
        self.assertEqual(result["quality_reviews"]["reviews"], [])
        continuation = result["library_continuations"][0]
        self.assertTrue(continuation["note_verified"])
        self.assertEqual(continuation["model_attribution"], "mixed_source_windows_and_separate_merge")
        text = (batch / "README.md").read_text(encoding="utf-8")
        self.assertIn("model-BVlongA · 14窗", text)
        self.assertIn("a95b · 4窗", text)
        self.assertIn("混合来源完整笔记", text)
        self.assertIn("不计新 BiliNote HTTP 提交", text)
        self.assertEqual(protected, {p: p.read_bytes() for p in protected})

    def test_unverified_or_incomplete_library_continuation_stays_pending(self):
        batch, external, account = self.long_fixture()
        tasks = [self.long_task(external, "BVlongA", "source-failed", state="FAILED", note=False),
                 self.long_task(external, "BVlongB", "other-success")]
        write_json(external / "long_video_plan.execution.json", {"assignments": tasks})
        for mutation in ({"state": "RUNNING"}, {"final_merge_complete": False}, {"final_note_sha256": "wrong"},
                         {"continued_source_window_indices": [14, 15, 16]}, {"continued_source_window_indices": [13, 14, 15, 16, 17]},
                         {"source_task_id": "unrelated"}, {"source_model": "wrong-source"},
                         {"continuation_model": "unapproved-model"}, {"merge_model": "wrong-merge"}, {"empty_note": True}):
            with self.subTest(mutation=mutation):
                path, note, data = self.save_continuation(batch, external)
                if mutation.get("empty_note"):
                    note.write_text(" \n", encoding="utf-8")
                    data["final_note_sha256"] = hashlib.sha256(note.read_bytes()).hexdigest()
                else:
                    data.update(mutation)
                write_json(path, data)
                result = report.assemble(self.root, "test")
                self.assertEqual(result["counts"]["pending_videos"], 1)
                self.assertEqual(result["library_continuation_summary"]["completed_merged_notes"], 0)
                self.assertEqual(result["authorized_long_video_summary"]["failed_tasks"], 1)
                self.assertEqual(result["combined_video_execution_summary"]["submitted_bilinote_tasks"], 2)

    def test_continuation_reference_without_manifest_is_not_a_recorded_library_or_http_run(self):
        batch, external, account = self.long_fixture()
        path, note, data = self.save_continuation(batch, external)
        path.unlink()
        result = report.assemble(self.root, "test")
        self.assertEqual(result["library_continuation_summary"]["planned_runs"], 1)
        self.assertEqual(result["library_continuation_summary"]["recorded_library_runs"], 0)
        self.assertEqual(result["library_continuation_summary"]["completed_merged_notes"], 0)
        self.assertEqual(result["combined_video_execution_summary"]["submitted_bilinote_tasks"], 0)
        self.assertEqual(result["counts"]["pending_videos"], 2)

    def test_continuation_checks_original_window_count_and_each_window_model_hash(self):
        batch, external, account = self.long_fixture()
        tasks = [self.long_task(external, "BVlongA", "source-failed", state="FAILED", note=False),
                 self.long_task(external, "BVlongB", "other-success")]
        write_json(external / "long_video_plan.execution.json", {"assignments": tasks})
        for mistake in ("self_report_one_window", "missing_window", "wrong_model", "wrong_hash", "missing_file", "duplicate_index"):
            with self.subTest(mistake=mistake):
                path, note, data = self.save_continuation(batch, external)
                if mistake == "self_report_one_window":
                    data.update(planned_source_windows=1, reused_source_window_indices=[0], continued_source_window_indices=[])
                    data["window_model_provenance"] = data["window_model_provenance"][:1]
                elif mistake == "missing_window":
                    data["window_model_provenance"].pop()
                elif mistake == "wrong_model":
                    data["window_model_provenance"][14]["model_name"] = "model-BVlongA"
                elif mistake == "wrong_hash":
                    data["window_model_provenance"][0]["sha256"] = "incorrect"
                elif mistake == "missing_file":
                    Path(data["window_model_provenance"][17]["path"]).unlink()
                elif mistake == "duplicate_index":
                    data["window_model_provenance"][17]["index"] = 16
                write_json(path, data)
                result = report.assemble(self.root, "test")
                self.assertFalse(result["library_continuations"][0]["note_verified"])
                self.assertEqual(result["counts"]["pending_videos"], 1)

    def test_continuation_quota_failure_is_counted_without_completing_video(self):
        batch, external, account = self.long_fixture()
        task = self.long_task(external, "BVlongA", "source-failed", state="FAILED", note=False)
        write_json(external / "long_video_plan.execution.json", {"assignments": [task]})
        path, note, data = self.save_continuation(batch, external)
        data.update(state="FAILED_QUOTA", final_merge_complete=False)
        write_json(path, data)
        result = report.assemble(self.root, "test")
        self.assertEqual(result["library_continuation_summary"]["failed_library_runs"], 1)
        self.assertEqual(result["library_continuation_summary"]["completed_merged_notes"], 0)
        self.assertEqual(result["combined_video_execution_summary"]["failed_tasks"], 1)
        self.assertEqual(result["counts"]["pending_videos"], 2)


if __name__ == "__main__":
    unittest.main()
