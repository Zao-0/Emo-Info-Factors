"""Prepare BiliNote evidence for a Codex subagent and verify the returned note locally."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import math
import re

from .review_models import MODEL, REVIEW_MODELS
from .video_notes import read_json, stage_lock, write_atomic, write_json


DEFAULT_PROMPT = Path(__file__).with_name("prompts") / "subagent_note_v2.md"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def prepare(directory, output):
    directory, output = directory.resolve(), output.resolve()
    if directory.is_relative_to(output) or output.is_relative_to(directory):
        raise ValueError("Use a separate note output directory")
    if not (output / "inputs.json").exists():
        with stage_lock(output):
            return _prepare_packet(directory, output)
    return _prepare_packet(directory, output)


def _prepare_packet(directory, output):
    request = read_json(directory / "request.json")
    visual = directory / "visual_evidence"
    report = read_json(visual / "evidence.json")
    bvid = directory.parents[1].name
    if (request["video_url"].rstrip("/").split("/")[-1] != bvid
            or request["task_id"] != report["task_id"] or report.get("interfering_tasks")):
        raise ValueError("The archived video, task and grid evidence must agree")
    source = directory / "transcript.json"
    if source.exists():
        transcript = read_json(source)
    else:
        source = directory / "result.json"
        transcript = read_json(source)["transcript"]
    origin = transcript.get("raw") or {}
    if origin.get("bvid", bvid) != bvid or not transcript["segments"]:
        raise ValueError("Missing transcript or incorrect video identity")
    segments = transcript["segments"]
    for row in segments:
        if not (0 <= row["start"] < row["end"] and math.isfinite(row["end"]) and row["text"].strip()):
            raise ValueError("Invalid transcript segment")
    legacy = report.get("direct_evidence", {})
    entries = report.get("grids") or legacy.get("archived_grids", [])
    expected = report.get("grid_count", legacy.get("generated_grid_count"))
    if not entries or len(entries) != expected:
        raise ValueError("The archive does not contain its complete grid sequence")
    images = []
    for row in entries:
        relative = row.get("path") or row["filename"]
        if not re.fullmatch(r"grids/grid_[1-9][0-9]*\.jpg", relative):
            raise ValueError("Unexpected grid reference: " + relative)
        path = visual / relative
        if digest(path) != row["sha256"]:
            raise ValueError("Grid digest mismatch: " + relative)
        images.append(dict(path=str(path), sha256=row["sha256"]))
    if {Path(i["path"]).name for i in images} != {f"grid_{n}.jpg" for n in range(1, len(images) + 1)}:
        raise ValueError("Duplicated or missing grid number")
    images.sort(key=lambda item: int(Path(item["path"]).stem.split("_")[-1]))
    # The pilot stores subtitles inside an older result that also contains a model's Markdown.
    # Give the reviewer only the timed text and its origin.
    text_path = output / "source_transcript.json"
    text_input = dict(bvid=bvid, language=transcript.get("language"), source=origin.get("source"), segments=segments)
    write_json(text_path, text_input, immutable=True)
    packet = dict(bvid=bvid, producer="codex_subagent", model=MODEL, reasoning_effort="high",
                  source_stage=str(directory), source_task_id=request["task_id"], source_transcript=str(source),
                  source_sha256=digest(source), timed_text=str(text_path), timed_text_sha256=digest(text_path),
                  segment_count=len(segments), grid_evidence_sha256=digest(visual / "evidence.json"), images=images)
    manifest = output / "inputs.json"
    prompt = output / "prompt.md"
    if manifest.is_file():
        saved = read_json(manifest)
        if saved.get("model") not in REVIEW_MODELS:
            raise ValueError("Unknown model in frozen subagent input")
        packet["model"] = saved["model"]
        if "prompt" in saved or "prompt_sha256" in saved:
            if saved.get("prompt") != prompt.name or digest(prompt) != saved.get("prompt_sha256"):
                raise ValueError("Frozen subagent prompt does not match the saved input digest")
            packet.update(prompt=prompt.name, prompt_sha256=saved["prompt_sha256"])
    else:
        prompt_bytes = DEFAULT_PROMPT.read_bytes()
        write_atomic(prompt, prompt_bytes, immutable=True)
        packet.update(prompt=prompt.name, prompt_sha256=sha256(prompt_bytes).hexdigest())
    write_json(manifest, packet, immutable=True)
    return packet


def verify_quotes(segments, quotes):
    known = {(s["start"], s["end"], s["text"]) for s in segments}
    if not quotes or any((s["start"], s["end"], s["text"]) not in known for s in quotes):
        raise ValueError("Quote must match an archived segment's original time and text")


def verify(output):
    output = output.resolve()
    saved = read_json(output / "inputs.json")
    packet = prepare(Path(saved["source_stage"]), output)
    refs_path, note_path = output / "evidence_refs.json", output / "note.md"
    refs = read_json(refs_path)
    names = [Path(i["path"]).name for i in packet["images"]]
    if (refs["bvid"] != packet["bvid"] or refs["segments_read"] != packet["segment_count"]
            or Counter(refs["viewed_grids"]) != Counter(names)):
        raise ValueError("Reviewed video, transcript count or grid list disagrees with input")
    segments = read_json(Path(packet["timed_text"]))["segments"]
    if not note_path.read_text(encoding="utf-8").strip() or not refs["claims"]:
        raise ValueError("Missing note or supporting claims")
    for claim in refs["claims"]:
        if not claim["claim"].strip() or not set(claim["grids"]).issubset(names):
            raise ValueError("Empty claim or unrecognized grid citation")
        verify_quotes(segments, claim["segments"])
    result = dict(status="verified", bvid=packet["bvid"], model=packet["model"],
                  reasoning_effort=packet["reasoning_effort"], input_sha256=digest(output / "inputs.json"),
                  note_sha256=digest(note_path), refs_sha256=digest(refs_path), grids=len(names),
                  transcript_segments=len(segments), cited_claims=len(refs["claims"]))
    if "prompt_sha256" in packet:
        result["prompt_sha256"] = packet["prompt_sha256"]
    audio_quotes = list(refs.get("audio_check", []))
    for claim in refs["claims"]:
        for quote in claim.get("audio_check", []):
            if quote not in audio_quotes:
                audio_quotes.append(quote)
    if audio_quotes:
        asr = output / "local_asr.json"
        audio = read_json(asr)
        if (audio["bvid"] != packet["bvid"]
                or digest(Path(audio["source"]["audio_path"])) != audio["source"]["sha256"]):
            raise ValueError("Local audio identity or file digest mismatch")
        verify_quotes(audio["segments"], audio_quotes)
        result["local_audio_transcript_sha256"] = digest(asr)
        result["local_audio_segments"] = len(audio["segments"])
        result["local_audio_quotes"] = len(audio_quotes)
    write_json(output / "validation.json", result, immutable=True)
    return result
