"""Offline reconstruction of multimodal chunk metadata; never sends requests."""
from __future__ import annotations

import base64
import contextlib
import hashlib
import io
import os
from pathlib import Path
import sys

from . import video_notes as notes


def reconstruct_stage(directory, bilinote_root, *, output=None, model_override=None, max_request_bytes=45*1024*1024):
    directory, bilinote_root = Path(directory).resolve(), Path(bilinote_root).resolve()
    output = Path(output) if output else directory / "payload_evidence.json"
    request = notes.read_json(directory / "request.json")
    if output.exists():
        previous = notes.read_json(output)
        if not previous.get("input_hashes"):
            raise ValueError("Legacy payload audit lacks input hashes; use a new audit output path")
        if previous.get("source_task_id") != request["task_id"] or previous.get("model_name") != (model_override or request["model_name"]) or previous.get("max_request_bytes") != max_request_bytes:
            raise ValueError("Preserved payload audit has different task/model/budget")
        for item in previous["input_hashes"] + previous.get("images", []) + previous.get("source_hashes", []):
            if hashlib.sha256(Path(item["path"]).read_bytes()).hexdigest() != item["sha256"]:
                raise ValueError("Preserved payload audit inputs changed")
        # Earlier multimodal audit schema already checked the same inputs.
        previous.setdefault("input_modality", "multimodal" if request["video_understanding"] else "text_only")
        previous.setdefault("eligible_for_requested_modality", previous.get("eligible_for_multimodal_comparison", False))
        previous.setdefault("transcript_segments_sha256", hashlib.sha256(notes.json_bytes(notes.read_json(directory / "transcript.json")["segments"])).hexdigest())
        return previous
    transcript = notes.read_json(directory / "transcript.json")
    result = notes.read_json(directory / "result.json") if (directory / "result.json").exists() else {}
    metadata = result.get("audio_meta")
    if not metadata:
        metadata = notes.read_json(bilinote_root / "backend/note_results" / (request["task_id"] + "_audio.json"))
    evidence = notes.read_json(directory / "visual_evidence/evidence.json")
    if evidence.get("task_id") != request["task_id"] or evidence.get("interfering_tasks"):
        raise ValueError("Visual evidence task mismatch or interfering backend task")
    visual_requested = request["video_understanding"]
    if not visual_requested and evidence["grids"]:
        raise ValueError("Text-only task must not archive shared visual grids")
    images, references = [], []
    for item in evidence["grids"]:
        path = directory / "visual_evidence" / item["path"]
        blob = path.read_bytes()
        digest = hashlib.sha256(blob).hexdigest()
        if digest != item["sha256"]:
            raise ValueError("Archived grid changed before payload reconstruction")
        images.append("data:image/jpeg;base64," + base64.b64encode(blob).decode("ascii"))
        references.append({"path": str(path), "sha256": digest, "byte_size": len(blob)})
    manifest_path, image_ranges = None, None
    if request.get("long_video_chunk_seconds"):
        manifest_info = evidence.get("grid_manifest")
        if not manifest_info:
            raise ValueError("Time-aligned reconstruction requires a preserved grid manifest")
        manifest_path = directory / "visual_evidence" / manifest_info["path"]
        if hashlib.sha256(manifest_path.read_bytes()).hexdigest() != manifest_info["sha256"]:
            raise ValueError("Preserved grid manifest changed")
        manifest = notes.read_json(manifest_path)
        if [x["filename"] for x in manifest["grids"]] != [Path(x["path"]).name for x in evidence["grids"]]:
            raise ValueError("Grid manifest and archived image order differ")
        image_ranges = [{k: x[k] for k in ("start", "end", "frame_timestamps")} for x in manifest["grids"]]
    sys.path.insert(0, str(bilinote_root / "backend"))
    # Upstream module imports initialize configuration and may print headers.
    # Suppress those diagnostics; the reconstruction never needs auth material.
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        from app.gpt.universal_gpt import UniversalGPT
        from app.gpt.request_chunker import RequestChunker
        from app.models.gpt_model import GPTSource
    # Constructor only prepares a local checkpoint directory. No client exists.
    previous = os.environ.get("NOTE_OUTPUT_DIR")
    os.environ["NOTE_OUTPUT_DIR"] = str(output.parent)
    try:
        gpt = UniversalGPT(client=None, model=model_override or request["model_name"])
    finally:
        if previous is None:
            os.environ.pop("NOTE_OUTPUT_DIR", None)
        else:
            os.environ["NOTE_OUTPUT_DIR"] = previous
    gpt.max_request_bytes = max_request_bytes
    segments = gpt.ensure_segments_type(transcript["segments"])
    kwargs = {"title": metadata["title"], "tags": metadata.get("raw_info", {}).get("tags", []),
              "_format": request.get("format"), "style": request.get("style"), "extras": request.get("extras")}
    chunker = RequestChunker(lambda segs, urls, **kw: gpt.create_messages(segs, video_img_urls=urls, **kw),
                             max_request_bytes, gpt._estimate_messages_bytes)
    report = {"schema_version": "bilinote-reconstructed-payload-evidence/0.1.0", "created_at": notes.now(),
        "classification": "reconstructed_local_payload", "network_calls": 0, "provider_client_created": False,
        "source_task_id": request["task_id"], "model_name": model_override or request["model_name"],
        "input_modality": "multimodal" if visual_requested else "text_only",
        "source_request_parameters": {k:v for k,v in request.items() if k not in {"model_name","task_id"}},
        "max_request_bytes": max_request_bytes, "max_request_bytes_basis": "Explicit reconstruction limit matching service code default; no override present in project .env or launcher",
        "grid_count": len(images), "segment_count": len(segments), "images": references, "chunks": [],
        "long_video_chunk_seconds": request.get("long_video_chunk_seconds"),
        "transcript_segments_sha256": hashlib.sha256(notes.json_bytes(transcript["segments"])).hexdigest(),
        "local_chunking_value_error": False, "eligible_for_multimodal_comparison": False,
        "eligible_for_requested_modality": False,
        "limitations": ["This is deterministic offline construction, not an outbound capture or provider receipt.",
                         "A successful SDK response alone cannot prove the provider interpreted images.",
                         "Service may omit temperature on provider rejection and may retry transient errors internally.",
                         "A reused same-task audio cache or empty grids may bypass visual input; this batch uses new UUIDs with one submission each and archived nonempty grids.",
                         "Text-only merging of image-informed chunk summaries is normal and is not a visual-input fallback."]}
    try:
        if request.get("long_video_chunk_seconds"):
            source = GPTSource(segment=segments, video_img_urls=images, video_img_ranges=image_ranges,
                               long_video_chunk_seconds=request["long_video_chunk_seconds"], **kwargs)
            chunks = gpt.build_source_chunks(source)
        else:
            chunks = chunker.chunk(segments, images, **kwargs)
    except ValueError as exc:
        report.update(local_chunking_value_error=True, error=str(exc),
                      status="local_chunking_failed_no_request_validated")
    else:
        range_by_url = dict(zip(images, image_ranges)) if image_ranges is not None else {}
        for i, chunk in enumerate(chunks, 1):
            messages = gpt.create_messages(chunk.segments, video_img_urls=chunk.image_urls, **kwargs)
            payload = {"model": gpt.model, "messages": messages, "temperature": gpt.temperature}
            item = {"chunk": i, "segment_count": len(chunk.segments),
                "image_count": len(chunk.image_urls), "message_bytes": gpt._estimate_messages_bytes(messages),
                "text_characters": sum(len(segment.text) for segment in chunk.segments),
                "text_start": min((segment.start for segment in chunk.segments), default=None),
                "text_end": max((segment.end for segment in chunk.segments), default=None),
                "reconstructed_sdk_payload_sha256": hashlib.sha256(notes.json_bytes(payload)).hexdigest()}
            if image_ranges is not None:
                ranges = [range_by_url[url] for url in chunk.image_urls]
                item.update(image_start=min((x["start"] for x in ranges), default=None),
                            image_end=max((x["end"] for x in ranges), default=None))
            report["chunks"].append(item)
        report["eligible_for_multimodal_comparison"] = bool(images) and sum(c["image_count"] for c in report["chunks"]) == len(images)
        report["segment_count_conserved"] = sum(c["segment_count"] for c in report["chunks"]) == len(segments)
        if request.get("long_video_chunk_seconds") and not report["segment_count_conserved"]:
            report["eligible_for_multimodal_comparison"] = False
        report["eligible_for_requested_modality"] = report["eligible_for_multimodal_comparison"] if visual_requested else bool(segments) and not images
        report["status"] = ("multimodal_chunking_verified_offline" if visual_requested else "text_only_chunking_verified_offline") if report["eligible_for_requested_modality"] else "requested_modality_evidence_incomplete"
    report["source_hashes"] = [{"path": str(p), "sha256": hashlib.sha256(p.read_bytes()).hexdigest()} for p in
        [bilinote_root / "backend/app/gpt/universal_gpt.py", bilinote_root / "backend/app/gpt/request_chunker.py",
         bilinote_root / "backend/app/gpt/prompt_builder.py", bilinote_root / "backend/app/utils/video_reader.py"]]
    metadata_path = directory / "result.json" if (directory / "result.json").exists() else bilinote_root / "backend/note_results" / (request["task_id"] + "_audio.json")
    report["input_hashes"] = [{"path": str(p), "sha256": hashlib.sha256(p.read_bytes()).hexdigest()} for p in
        [directory / "request.json", directory / "transcript.json", directory / "visual_evidence/evidence.json", metadata_path]]
    if manifest_path is not None:
        report["input_hashes"].append({"path": str(manifest_path), "sha256": hashlib.sha256(manifest_path.read_bytes()).hexdigest()})
    notes.write_json(output, report, immutable=True)
    return report
