"""Regression checks for replaying versioned and pre-prompt video note packets."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.bilibili_raw import subagent_notes as agent


class SubagentPromptTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.output = self.root / "note"
        self.source = self.root / "archive" / "BV1L9xe6sEmr" / "notes" / "initial"
        visual = self.source / "visual_evidence"
        grid = visual / "grids" / "grid_1.jpg"
        grid.parent.mkdir(parents=True)
        grid.write_bytes(b"image fixture")
        bvid = self.source.parents[1].name
        agent.write_json(visual / "evidence.json", {
            "task_id": "t1", "grid_count": 1,
            "grids": [{"path": "grids/grid_1.jpg", "sha256": agent.digest(grid)}],
        })
        agent.write_json(self.source / "request.json", {
            "video_url": "https://www.bilibili.com/video/" + bvid, "task_id": "t1",
        })
        segment = {"start": 0, "end": 1, "text": "spoken words"}
        agent.write_json(self.source / "transcript.json", {"segments": [segment]})
        agent.write_json(self.output / "evidence_refs.json", {
            "bvid": bvid, "segments_read": 1, "viewed_grids": [grid.name],
            "claims": [{"claim": "evidence", "grids": [grid.name], "segments": [segment]}],
        })
        (self.output / "note.md").write_text("some note", encoding="utf-8")
        self.template = self.root / "template.md"
        self.template.write_text("original instructions", encoding="utf-8")
        replace = patch.object(agent, "DEFAULT_PROMPT", self.template)
        replace.start()
        self.addCleanup(replace.stop)

    def test_replay_uses_frozen_prompt_and_detects_edits(self):
        first = agent.prepare(self.source, self.output)
        self.assertEqual((first["model"], first["reasoning_effort"]), ("gpt-6.3-astra", "high"))
        frozen = self.output / first["prompt"]
        digest = agent.digest(self.template)
        self.assertEqual(digest, first["prompt_sha256"])
        self.template.unlink()
        self.assertEqual(first, agent.prepare(self.source, self.output))
        self.assertEqual(digest, agent.verify(self.output)["prompt_sha256"])
        frozen.write_text("modified instructions", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Frozen subagent prompt"):
            agent.verify(self.output)

    def test_legacy_packet_replays_without_template_or_prompt(self):
        legacy = agent.prepare(self.source, self.output)
        legacy["model"] = "gpt-6.2-sol"
        (self.output / legacy.pop("prompt")).unlink()
        del legacy["prompt_sha256"]
        self.template.unlink()
        agent.write_json(self.output / "inputs.json", legacy)
        self.assertEqual(legacy, agent.prepare(self.source, self.output))
        first = agent.verify(self.output)
        self.assertEqual(first["model"], "gpt-6.2-sol")
        self.assertNotIn("prompt_sha256", first)
        self.assertEqual(first, agent.verify(self.output))
        self.assertFalse((self.output / "prompt.md").exists())
