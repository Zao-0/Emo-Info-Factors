"""Continue only uncompleted long-video windows, without a BiliNote POST."""
from __future__ import annotations

import argparse
import base64
import contextlib
import hashlib
import io
import json
import logging
import os
from pathlib import Path
import sys
from types import SimpleNamespace, ModuleType
import uuid

from . import video_notes as notes
from .batch_video import quota_failure, safe_response


def digest(value):
    return hashlib.sha256(notes.json_bytes(value)).hexdigest()


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def prepare(source_stage, model, manifest_path, bilinote_root):
    source_stage, manifest_path, bilinote_root = map(lambda p: Path(p).resolve(), (source_stage, manifest_path, bilinote_root))
    task = notes.read_json(source_stage / "task.json")
    request = notes.read_json(source_stage / "request.json")
    failure = notes.read_json(source_stage / "failure_response.json")
    if task["state"] != "FAILED" or not quota_failure(failure):
        raise ValueError("This continuation requires a preserved quota-failed source task")
    parts = notes.read_json(source_stage / "long_video_parts.original.json")
    old_payload = notes.read_json(source_stage / "payload_evidence.json")
    visual = notes.read_json(source_stage / "visual_evidence/evidence.json")
    transcript = notes.read_json(source_stage / "transcript.json")
    if task["task_id"] != request["task_id"] or visual["task_id"] != task["task_id"] or parts["model"] != request["model_name"]:
        raise ValueError("Source task identity does not match")
    if len(parts["partials"]) > len(parts["chunks"]) or parts["window_seconds"] != request["long_video_chunk_seconds"]:
        raise ValueError("Source window counts or settings do not match")
    for item in notes.read_json(source_stage / "source_snapshot/index.json")["sources"]:
        if file_hash(item["snapshot_path"]) != item["sha256"]:
            raise ValueError("Frozen source snapshot changed")
        # Reader was subsequently improved for portrait input; it is never run here.
        if Path(item["source_path"]).name != "video_reader.py" and file_hash(item["source_path"]) != item["sha256"]:
            raise ValueError("Prompt/chunk implementation changed since the original task")
    grid_manifest_path = source_stage / "visual_evidence" / visual["grid_manifest"]["path"]
    if file_hash(grid_manifest_path) != visual["grid_manifest"]["sha256"]:
        raise ValueError("Archived grid manifest changed")
    grid_manifest = notes.read_json(grid_manifest_path)
    if [x["filename"] for x in grid_manifest["grids"]] != [Path(x["path"]).name for x in visual["grids"]]:
        raise ValueError("Archived image order differs from its manifest")
    images = []
    for item in visual["grids"]:
        path = source_stage / "visual_evidence" / item["path"]
        if file_hash(path) != item["sha256"]:
            raise ValueError("Archived image changed")
        images.append("data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode("ascii"))
    if digest(transcript["segments"]) != old_payload["transcript_segments_sha256"]:
        raise ValueError("Archived transcript changed")
    if (source_stage / "audio_metadata.safe.json").exists():
        metadata = notes.read_json(source_stage / "audio_metadata.safe.json")
    else:
        metadata_path = bilinote_root / "backend/note_results" / (task["task_id"] + "_audio.json")
        if not any(x["sha256"] == file_hash(metadata_path) for x in old_payload["input_hashes"]):
            raise ValueError("Source audio metadata does not match its archived hash")
        metadata = notes.read_json(metadata_path)
    reused = []
    for index, body in enumerate(parts["partials"]):
        path = source_stage / "source_windows" / f"{index + 1:04d}.original.md"
        if path.read_bytes() != body.encode("utf-8"):
            raise ValueError("Previously completed source window changed")
        reused.append({"index": index, "text": body, "model_name": request["model_name"],
                       "path": str(path), "sha256": file_hash(path)})
    identity = {"source_task_id": task["task_id"], "continuation_model": model,
                "source_signature": parts["source_signature"], "reused_count": len(reused), "total": len(parts["chunks"])}
    target = source_stage.parent / ("continuation-" + model.replace(".", "-") + "-" + digest(identity)[:12])
    target.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(bilinote_root / "backend"))
    # Import the model library without starting app/__init__ and router imports.
    for package in ("app", "app.gpt", "app.models"):
        if package not in sys.modules:
            module = ModuleType(package)
            module.__path__ = [str(bilinote_root / "backend" / package.replace(".", "/"))]
            sys.modules[package] = module
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        from app.gpt.universal_gpt import UniversalGPT
        from app.models.gpt_model import GPTSource
    previous = os.environ.get("NOTE_OUTPUT_DIR")
    os.environ["NOTE_OUTPUT_DIR"] = str(target)
    try:
        gpt = UniversalGPT(client=None, model=model)
    finally:
        if previous is None: os.environ.pop("NOTE_OUTPUT_DIR", None)
        else: os.environ["NOTE_OUTPUT_DIR"] = previous
    gpt._max_retry_attempts = 1
    gpt.max_request_bytes = old_payload["max_request_bytes"]
    kwargs = {"title": metadata["title"], "tags": metadata.get("raw_info", {}).get("tags", []),
              "_format": request.get("format"), "style": request["style"], "extras": request["extras"]}
    ranges = [{k: x[k] for k in ("start", "end", "frame_timestamps")} for x in grid_manifest["grids"]]
    source = GPTSource(segment=gpt.ensure_segments_type(transcript["segments"]), video_img_urls=images,
                       video_img_ranges=ranges, long_video_chunk_seconds=request["long_video_chunk_seconds"],
                       screenshot=request["screenshot"], link=request["link"], **kwargs)
    chunks = gpt.build_source_chunks(source)
    if len(chunks) != len(parts["chunks"]) or len(chunks) != len(old_payload["chunks"]):
        raise ValueError("Reconstructed source window count differs")
    new_chunks, checks = [], []
    for index, chunk in enumerate(chunks):
        messages = gpt.create_messages(chunk.segments, video_img_urls=chunk.image_urls, **kwargs)
        original_hash = digest({"model": request["model_name"], "messages": messages, "temperature": gpt.temperature})
        if original_hash != old_payload["chunks"][index]["reconstructed_sdk_payload_sha256"]:
            raise ValueError("Reconstructed source request differs from the original archived request")
        check = {"index": index, "segment_count": len(chunk.segments), "image_count": len(chunk.image_urls),
                 "messages_sha256": digest(messages), "original_model_sdk_payload_sha256": original_hash,
                 "reuse_existing_output": index < len(reused)}
        checks.append(check)
        if index >= len(reused): new_chunks.append({**check, "messages": messages})
    reused_indices = [x["index"] for x in reused]
    continued_indices = [x["index"] for x in new_chunks]
    if reused_indices + continued_indices != list(range(len(chunks))):
        raise ValueError("Source window conservation failed")
    if manifest_path.exists():
        state = notes.read_json(manifest_path)
        if state["identity"] != identity or state["directory"] != str(target):
            raise ValueError("Existing continuation manifest has a different identity")
    else:
        state = {"schema_version": "bilinote-library-continuation/0.1.0", "execution_kind": "library_continuation",
                 "run_id": str(uuid.uuid4()), "created_at": notes.now(), "state": "PREPARED", "identity": identity,
                 "uid": source_stage.parents[3].name, "bvid": task["bvid"], "provider_id": request["provider_id"],
                 "source_task_id": task["task_id"], "source_stage": str(source_stage), "source_model": request["model_name"],
                 "continuation_model": model, "merge_model": model, "directory": str(target),
                 "reused_source_window_indices": reused_indices, "continued_source_window_indices": continued_indices,
                 "planned_source_windows": len(chunks), "final_merge_complete": False, "final_note_path": None,
                 "final_note_sha256": None, "bilinote_post_count": 0, "sdk_max_retries": 0,
                 "adapter_max_attempts": 1, "http_read_timeout_seconds": 1800,
                 "window_model_provenance": [{k: x[k] for k in ("index", "model_name", "path", "sha256")} for x in reused],
                 "steps": [{"label": f"window_{x['index']:04d}", "index": x["index"], "state": "NOT_STARTED"} for x in new_chunks]
                          + [{"label": "merge", "state": "NOT_STARTED"}], "call_audit": []}
        notes.write_json(manifest_path, state, immutable=True)
    guard = {"verified_at": notes.now(), "source_task_id": task["task_id"], "model": model,
             "reused_count": len(reused), "remaining_count": len(new_chunks), "total": len(chunks),
             "checks": checks, "new_source_request_indices": continued_indices, "bilinote_post_count": 0,
             "shared_grid_read_or_written": False, "original_source_stage_modified": False}
    guard_path = target / "preflight.json"
    if not guard_path.exists(): notes.write_json(guard_path, guard, immutable=True)
    return {"state": state, "manifest_path": manifest_path, "target": target, "reused": reused,
            "new_chunks": new_chunks, "gpt": gpt, "backend": bilinote_root, "guard": guard}


def execute(prepared, call):
    with notes.stage_lock(prepared["target"]):
        current = notes.read_json(prepared["manifest_path"])
        if current.get("identity") != prepared["state"].get("identity"):
            raise ValueError("Continuation identity changed after preparation")
        # Keep the same dict captured by the audit adapter, but reload disk state.
        prepared["state"].clear()
        prepared["state"].update(current)
        return _execute_locked(prepared, call)


def _execute_locked(prepared, call):
    state, path, target = prepared["state"], prepared["manifest_path"], prepared["target"]
    if state["state"] == "SUCCESS": return state
    if state["state"] != "PREPARED":
        raise ValueError("A started or failed continuation is preserved; no automatic resubmission")
    expected = list(range(len(prepared["reused"]), state["planned_source_windows"]))
    if [x["index"] for x in prepared["new_chunks"]] != expected or state["continued_source_window_indices"] != expected:
        raise ValueError("Remaining-only guard failed before any cloud request")
    expected_steps = [{"label": f"window_{i:04d}", "index": i} for i in expected] + [{"label": "merge"}]
    actual_steps = [{k: step[k] for k in ("label", "index") if k in step} for step in state["steps"]]
    if actual_steps != expected_steps or any(step["state"] != "NOT_STARTED" for step in state["steps"]):
        raise ValueError("Continuation step ledger does not match the remaining windows")
    state["state"] = "RUNNING"
    notes.write_json(path, state)
    texts = [x["text"] for x in prepared["reused"]]
    active = None
    try:
        for chunk, step in zip(prepared["new_chunks"], state["steps"][:-1]):
            active = step
            step.update(state="SUBMITTING", started_at=notes.now())
            notes.write_json(path, state)
            response = call(step["label"], chunk["messages"])
            body = response["text"] or ""
            output = target / "source_windows" / f"{chunk['index'] + 1:04d}.original.md"
            notes.write_atomic(output, body.encode("utf-8"), immutable=True)
            if response.get("finish_reason") == "length" or not body.strip():
                raise ValueError("Source-window response is empty or truncated")
            step.update(state="SUCCESS", ended_at=notes.now(), output_path=str(output), output_sha256=file_hash(output))
            state["window_model_provenance"].append({"index": chunk["index"], "model_name": state["continuation_model"],
                                                     "path": str(output), "sha256": file_hash(output)})
            texts.append(body)
            notes.write_json(path, state)
            print(json.dumps({"run_id": state["run_id"], "window_index": chunk["index"], "state": "SUCCESS"}), flush=True)
        if len(texts) != state["planned_source_windows"]:
            raise ValueError("Merge input does not cover every source window")
        messages = prepared["gpt"]._build_merge_messages(texts)
        if prepared["gpt"]._estimate_messages_bytes(messages) > prepared["gpt"].max_request_bytes:
            raise ValueError("One merge request exceeds its declared budget")
        active = state["steps"][-1]
        active.update(state="SUBMITTING", started_at=notes.now(), input_window_count=len(texts), messages_sha256=digest(messages))
        notes.write_json(path, state)
        response = call("merge", messages)
        body = response["text"] or ""
        if response.get("finish_reason") == "length" or not body.strip():
            notes.write_atomic(target / "merge.incomplete.original.md", body.encode("utf-8"), immutable=True)
            raise ValueError("Merged response is empty or truncated")
        output = target / "note.original.md"
        notes.write_atomic(output, body.encode("utf-8"), immutable=True)
        active.update(state="SUCCESS", ended_at=notes.now(), output_path=str(output), output_sha256=file_hash(output))
        state.update(state="SUCCESS", finished_at=notes.now(), final_merge_complete=True,
                     final_note_path=str(output), final_note_sha256=file_hash(output))
    except Exception as exc:
        error = safe_response({"type": type(exc).__name__, "http_status": getattr(exc, "status_code", None), "message": str(exc)})
        if active: active.update(state="FAILED", ended_at=notes.now(), error=error)
        state.update(state="FAILED_QUOTA" if quota_failure(error) else "FAILED", finished_at=notes.now(), error=error)
    notes.write_json(path, state)
    return state


def cloud_call(prepared):
    state, manifest_path, gpt = prepared["state"], prepared["manifest_path"], prepared["gpt"]
    logging.disable(logging.CRITICAL)
    with contextlib.chdir(prepared["backend"] / "backend"), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        from app.services.provider import ProviderService
        import httpx
        from app.utils.openai_client import build_openai_client
        config = ProviderService.get_provider_by_id(state["provider_id"])
        client = build_openai_client(config["api_key"], config["base_url"],
                                     timeout=httpx.Timeout(1800, connect=10, write=60, pool=60))
        client.max_retries = 0
    current = {"label": None}
    def audited_create(**kwargs):
        item = {"step": current["label"], "started_at": notes.now(), "state": "SUBMITTING",
                "requested_model": kwargs["model"], "sdk_payload_sha256": digest(kwargs),
                "messages_sha256": digest(kwargs["messages"]), "temperature_sent": kwargs.get("temperature"),
                "image_count": sum(x.get("type") == "image_url" for msg in kwargs["messages"] if isinstance(msg.get("content"), list) for x in msg["content"])}
        state["call_audit"].append(item)
        notes.write_json(manifest_path, state)
        try:
            response = client.chat.completions.create(**kwargs)
            safe_body = [{"index": choice.index, "finish_reason": choice.finish_reason,
                          "content": choice.message.content} for choice in response.choices]
            response_path = prepared["target"] / "responses" / f"{len(state['call_audit']):04d}.{current['label']}.json"
            notes.write_json(response_path, {"completion_id": response.id, "model": response.model,
                                             "choices": safe_body}, immutable=True)
            item.update(state="RECEIVED", ended_at=notes.now(), completion_id=response.id,
                        provider_request_id=getattr(response, "_request_id", None), response_model=response.model,
                        usage=response.usage.model_dump() if response.usage else None,
                        finish_reasons=[x["finish_reason"] for x in safe_body],
                        response_path=str(response_path), response_sha256=file_hash(response_path))
            notes.write_json(manifest_path, state)
            return response
        except Exception as exc:
            item.update(state="FAILED", ended_at=notes.now(), error_type=type(exc).__name__, http_status=getattr(exc, "status_code", None))
            notes.write_json(manifest_path, state)
            raise
    gpt.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=audited_create)))
    def call(label, messages):
        current["label"] = label
        response = gpt._chat_completion_create(messages)
        if not response.choices:
            raise ValueError("Provider response has no choices")
        return {"text": response.choices[0].message.content, "finish_reason": response.choices[0].finish_reason}
    return call, client


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_stage", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--model", default="qwen3.8-2.4t-a95b")
    parser.add_argument("--bilinote-root", type=Path, default=Path("C:/works/BiliNote"))
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    prepared = prepare(args.source_stage, args.model, args.manifest, args.bilinote_root)
    print(json.dumps({"preflight": "passed", "directory": str(prepared["target"]),
                      "reused": len(prepared["reused"]), "remaining_indices": prepared["guard"]["new_source_request_indices"]}), flush=True)
    if args.execute:
        call, client = cloud_call(prepared)
        try: result = execute(prepared, call)
        finally: client.close()
        print(json.dumps({k: result.get(k) for k in ("execution_kind", "run_id", "state", "final_note_path")}), flush=True)
