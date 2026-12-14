import copy
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace

from tools.bilibili_raw import continue_long_video as resume, video_notes as notes


class ContinuationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.path = self.root / "run.json"
        self.state = {"state": "PREPARED", "identity": {"source_task_id": "old"}, "run_id": "new",
                      "planned_source_windows": 18, "continued_source_window_indices": list(range(14, 18)),
                      "continuation_model": "new-model", "window_model_provenance": [],
                      "steps": [{"label": f"window_{i:04d}", "index": i, "state": "NOT_STARTED"} for i in range(14, 18)]
                      + [{"label": "merge", "state": "NOT_STARTED"}]}
        self.merges = []
        def merge(texts):
            self.merges.append(texts[:])
            return [{"role": "user", "content": "\n".join(texts)}]
        self.prepared = {"state": self.state, "manifest_path": self.path, "target": self.root / "stage",
                         "reused": [{"text": f"old-{i}", "index": i} for i in range(14)],
                         "new_chunks": [{"index": i, "messages": [{"role": "user", "content": str(i)}]} for i in range(14, 18)],
                         "gpt": SimpleNamespace(_build_merge_messages=merge, _estimate_messages_bytes=lambda m: 100,
                                                max_request_bytes=1000)}
        notes.write_json(self.path, self.state)
        self.calls = []

    def call(self, label, messages):
        self.calls.append(label)
        return {"text": "new-" + label, "finish_reason": "stop"}

    def test_only_four_remaining_requests_and_one_complete_merge(self):
        state = resume.execute(self.prepared, self.call)
        self.assertEqual(state["state"], "SUCCESS")
        self.assertEqual(self.calls, [f"window_{i:04d}" for i in range(14, 18)] + ["merge"])
        self.assertEqual(self.merges[0][:14], [f"old-{i}" for i in range(14)])
        self.assertEqual(len(self.merges[0]), 18)
        self.assertEqual(Path(state["final_note_path"]).read_text(), "new-merge")
        resume.execute(self.prepared, self.call)
        self.assertEqual(len(self.calls), 5)

    def test_stale_prepared_object_cannot_repeat_running_ledger(self):
        stale = copy.deepcopy(self.state)
        stale["state"] = "RUNNING"
        notes.write_json(self.path, stale)
        with self.assertRaisesRegex(ValueError, "no automatic"):
            resume.execute(self.prepared, self.call)
        self.assertEqual(self.calls, [])

    def test_truncated_step_list_rejected_before_cloud(self):
        self.state["steps"].pop(1)
        notes.write_json(self.path, self.state)
        with self.assertRaisesRegex(ValueError, "ledger"):
            resume.execute(self.prepared, self.call)
        self.assertEqual(self.calls, [])

    def test_prior_index_in_new_chunks_rejected(self):
        self.prepared["new_chunks"][0]["index"] = 13
        with self.assertRaisesRegex(ValueError, "Remaining-only"):
            resume.execute(self.prepared, self.call)
        self.assertEqual(self.calls, [])

    def test_quota_stops_without_merge_or_automatic_retry(self):
        def quota(label, messages):
            self.calls.append(label)
            raise RuntimeError("Error403 insufficient_quota Free quota exhausted")
        state = resume.execute(self.prepared, quota)
        self.assertEqual(state["state"], "FAILED_QUOTA")
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.merges, [])
        with self.assertRaises(ValueError):
            resume.execute(self.prepared, quota)
        self.assertEqual(len(self.calls), 1)

    def test_length_preserves_body_but_does_not_mark_complete(self):
        state = resume.execute(self.prepared, lambda *args: {"text": "cutoff", "finish_reason": "length"})
        self.assertEqual(state["state"], "FAILED")
        self.assertEqual(self.merges, [])
        self.assertEqual((self.prepared["target"] / "source_windows/0015.original.md").read_text(), "cutoff")
        self.assertNotIn("final_note_path", state)


if __name__ == "__main__":
    unittest.main()
