"""Offline behavioral tests of actual functions extracted from isolated source copies.

No app initialization, server, model, database or network is needed. Set
BILINOTE_TEST_SOURCE to original or staged to run exactly the same contracts.
"""
import ast
import copy
from dataclasses import asdict, dataclass
import hashlib
import importlib.util
import json
import logging
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

HERE = Path(__file__).resolve().parent
FINML = HERE.parents[1]
SOURCE = HERE / os.environ.get("BILINOTE_TEST_SOURCE", "staged")
sys.path.insert(0, str(FINML))
spec = importlib.util.spec_from_file_location("transcript_models_under_test",
    HERE / "support/backend/app/models/transcriber_model.py")
models = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = models
spec.loader.exec_module(models)
TranscriptResult, TranscriptSegment = models.TranscriptResult, models.TranscriptSegment


@dataclass
class NoteResult:
    markdown: str
    transcript: object
    audio_meta: object


def load_functions(output):
    scope = {"__name__": "offline_note_functions", "json": json, "logging": logging, "os": os,
        "Path": Path, "asdict": asdict, "logger": logging.getLogger("offline_provenance"),
        "NOTE_OUTPUT_DIR": output, "TranscriptResult": TranscriptResult,
        "TranscriptSegment": TranscriptSegment, "NoteResult": NoteResult,
        "DownloadQuality": SimpleNamespace(medium="medium"),
        "TaskStatus": SimpleNamespace(**{name: name for name in
            ("PARSING", "DOWNLOADING", "TRANSCRIBING", "SAVING", "SUCCESS", "FAILED")}),
        "prepend_source_link": lambda markdown, _url: markdown}
    tree = ast.parse((SOURCE / "backend/app/services/note.py").read_text(encoding="utf-8"))
    original_class = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "NoteGenerator")
    methods = [node for node in original_class.body if isinstance(node, ast.FunctionDef) and
               node.name in {"generate", "_get_transcript", "_transcribe_audio"}]
    actual_class = ast.ClassDef(name="NoteGenerator", bases=[], keywords=[], body=methods, decorator_list=[])
    router = ast.parse((SOURCE / "backend/app/routers/note.py").read_text(encoding="utf-8"))
    persist = next(node for node in router.body if isinstance(node, ast.FunctionDef) and
                   node.name == "_persist_prefetched_transcript")
    tree = ast.Module(body=[ast.ImportFrom(module="__future__", names=[ast.alias(name="annotations")], level=0),
                           actual_class, persist], type_ignores=[])
    exec(compile(ast.fix_missing_locations(tree), "isolated_bilinote_functions", "exec"), scope)
    return scope


class ProvenanceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.output = Path(self.temporary.name)
        self.scope = load_functions(self.output)
        self.gen = self.scope["NoteGenerator"]()
        self.gen._update_status = Mock()
        self.gen._save_metadata = Mock()
        self.gen._handle_exception = Mock(side_effect=AssertionError("Unexpected transcription failure"))
        self.gen._get_gpt = Mock(return_value=object())
        self.gen.video_img_urls = []
        self.gen.video_path = None
        self.meta = SimpleNamespace(video_id="BVtest", file_path="existing-audio.wav")
        self.gen._download_media = Mock(return_value=self.meta)
        self.gen._summarize_text = Mock(return_value="Untouched note")
        self.gen.transcriber = SimpleNamespace(transcript=Mock(side_effect=AssertionError("Unexpected ASR")))
        self.downloader = SimpleNamespace(download_subtitles=Mock(side_effect=AssertionError("Unexpected subtitle fetch")))
        self.gen._get_downloader = Mock(return_value=self.downloader)
        self.base = {"language": "ai-zh", "full_text": "利率为3.5%，同比下降。", "segments": [
            {"start": 0.25, "end": 2.75, "text": "利率为3.5%，同比下降。"}]}
        self.platform = {"source": "bilibili_player_api", "bvid": "BVtest", "cid": 123,
                         "lan": "ai-zh", "ai_type": 1, "p": 1}
        self.local = {"source": "local_asr", "model": "Systran/faster-whisper-medium",
            "revision": "08e178d48790749d25932bbc082711ddcfdfbc4f", "compute_type": "int8",
            "audio_sha256": "a" * 64, "created_at": "2026-11-02T15:00:00+08:00",
            "options": {"language": "zh", "hotwords": None, "beam_size": 5}}

    def write_cache(self, data):
        path = self.output / "fixture_transcript.json"
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return path

    def read_via(self, method, cache):
        if method == "generate":
            result = self.gen.generate(video_url="https://www.bilibili.com/video/BVtest", platform="bilibili",
                task_id="fixture", model_name="unused", provider_id="unused")
            self.assertIsNotNone(result)
            self.assertEqual(result.markdown, "Untouched note")
            return result.transcript
        if method == "_get_transcript":
            return self.gen._get_transcript(self.downloader, "url", "audio.wav", cache, "TRANSCRIBING", "fixture")
        return self.gen._transcribe_audio("audio.wav", cache, "TRANSCRIBING")

    def test_all_cache_paths_preserve_platform_and_local_provenance_without_recollection(self):
        for source in (self.platform, self.local):
            for method in ("generate", "_get_transcript", "_transcribe_audio"):
                with self.subTest(source=source["source"], method=method):
                    payload = {**self.base, "raw": source}
                    cache = self.write_cache(payload)
                    before = cache.read_bytes()
                    result = self.read_via(method, cache)
                    self.assertEqual(asdict(result), payload)
                    self.assertEqual(cache.read_bytes(), before)
        self.downloader.download_subtitles.assert_not_called()
        self.gen.transcriber.transcript.assert_not_called()

    def test_old_and_non_mapping_raw_stay_unknown_in_all_cache_paths(self):
        for raw in (None, [], "unknown", 5):
            for method in ("generate", "_get_transcript", "_transcribe_audio"):
                with self.subTest(raw=raw, method=method):
                    cache = self.write_cache({**self.base, "raw": raw})
                    self.assertIsNone(self.read_via(method, cache).raw)
        cache = self.write_cache(self.base)
        self.assertIsNone(self.read_via("generate", cache).raw)

    def test_prefetched_then_cache_roundtrip_preserves_exact_provenance_and_content(self):
        for raw in (self.platform, self.local, {}):
            with self.subTest(raw=raw):
                payload = {**self.base, "raw": copy.deepcopy(raw)}
                before = copy.deepcopy(payload)
                self.scope["_persist_prefetched_transcript"]("fixture", payload)
                cache = self.output / "fixture_transcript.json"
                self.assertEqual(json.loads(cache.read_text(encoding="utf-8")), payload)
                self.assertEqual(asdict(self.read_via("generate", cache)), payload)
                self.assertEqual(payload, before)

    def test_prefetched_legacy_inputs_do_not_get_a_fabricated_source(self):
        for raw in (None, [], "bilibili", 4):
            self.scope["_persist_prefetched_transcript"]("fixture", {**self.base, "raw": raw})
            saved = json.loads((self.output / "fixture_transcript.json").read_text(encoding="utf-8"))
            self.assertEqual(saved, self.base)

    def test_invalid_raw_json_is_rejected_before_existing_cache_is_opened(self):
        cache = self.write_cache(self.base)
        before = cache.read_bytes()
        for raw in ({"value": float("nan")}, {"value": float("inf")}, {"value": object()}):
            with self.subTest(raw_type=type(raw["value"])):
                with self.assertRaises((ValueError, TypeError)):
                    self.scope["_persist_prefetched_transcript"]("fixture", {**self.base, "raw": raw})
                self.assertEqual(cache.read_bytes(), before)

    def test_subtitles_still_win_over_asr_and_are_cached_with_their_source(self):
        transcript = TranscriptResult(**{**self.base, "segments": [TranscriptSegment(**x) for x in self.base["segments"]],
            "raw": self.platform})
        self.downloader.download_subtitles = Mock(return_value=transcript)
        result = self.read_via("generate", self.output / "fixture_transcript.json")
        self.assertIs(result, transcript)
        self.assertEqual(json.loads((self.output / "fixture_transcript.json").read_text(encoding="utf-8"))["raw"], self.platform)
        self.gen.transcriber.transcript.assert_not_called()

    def test_missing_subtitles_still_fall_back_to_asr_and_keep_its_source(self):
        self.downloader.download_subtitles = Mock(return_value=None)
        transcript = TranscriptResult(language="zh", full_text=self.base["full_text"],
            segments=[TranscriptSegment(**x) for x in self.base["segments"]], raw=self.local)
        self.gen.transcriber.transcript = Mock(return_value=transcript)
        cache = self.output / "fixture_transcript.json"
        result = self.read_via("_get_transcript", cache)
        self.assertIs(result, transcript)
        self.downloader.download_subtitles.assert_called_once()
        self.gen.transcriber.transcript.assert_called_once()
        self.assertEqual(json.loads(cache.read_text(encoding="utf-8"))["raw"], self.local)

    def test_finml_submit_and_archive_preserve_supplied_raw_without_network(self):
        from tools.bilibili_raw import video_notes, batch_video
        payload = {**self.base, "raw": self.local}
        sent = []
        class FakeClient:
            base_url = "http://127.0.0.1:8483"
            def request(self, path, request):
                sent.append(copy.deepcopy(request))
                return {"code": 0, "data": {"task_id": request["task_id"]}}
        request = {"provider_id": "fixture", "model_name": "fixture", "video_understanding": False,
            "extras": "", "prefetched_transcript": payload}
        directory, state = video_notes.submit(FakeClient(), self.output / "archive", "BV1ZMxp6xEEE", request)
        self.assertEqual(sent[0]["prefetched_transcript"], payload)
        video_notes.write_json(directory / "result.json", {"transcript": payload})
        archived = batch_video.archive_transcript(directory, self.output, state)
        self.assertEqual(archived, payload)
        self.assertEqual(video_notes.read_json(directory / "request.json")["prefetched_transcript"], payload)


if __name__ == "__main__":
    unittest.main()
