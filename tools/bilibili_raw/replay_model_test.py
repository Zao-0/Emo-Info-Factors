"""Replay archived BiliNote comparison inputs with an explicit new model.

Uses BiliNote's library, not its HTTP/download pipeline. Never retries a
started run; the existing adapter may omit temperature on explicit rejection.
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import hashlib
import io
import logging
import os
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace

from . import video_notes as n
from .batch_video import quota_failure, safe_response


def digest(value):
    return hashlib.sha256(n.json_bytes(value)).hexdigest()


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def import_library(backend):
    sys.path.insert(0, str(backend))
    for package in ("app", "app.gpt", "app.models"):
        module = ModuleType(package)
        module.__path__ = [str(backend / package.replace(".", "/"))]
        sys.modules[package] = module
    logging.disable(logging.CRITICAL)
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        from app.gpt.universal_gpt import UniversalGPT
        from app.models.gpt_model import GPTSource
    return UniversalGPT, GPTSource


def prepare(baseline, model, run_dir, backend):
    UniversalGPT, GPTSource = import_library(backend)
    entries = n.read_json(baseline)["assignments"]
    if len(entries) != 3 or sum(x["duration_seconds"] for x in entries) != 1748:
        raise ValueError("Expected the approved three-video, 29:08 comparison group")
    prepared, protected = [], {}
    for entry in entries:
        if entry["state"] != "SUCCESS":
            raise ValueError("Baseline must be successful")
        old = Path(entry["directory"])
        request = n.read_json(old / "request.json")
        transcript = n.read_json(old / "transcript.json")
        result = n.read_json(old / "result.json")
        evidence = n.read_json(old / "visual_evidence/evidence.json")
        payload = n.read_json(old / "payload_evidence.json")
        if request["extras"] != n.SINGLE_PASS_REMARKS or request["style"] != "minimal" or not request["video_understanding"]:
            raise ValueError("Baseline prompt/modality differs")
        if digest(transcript["segments"]) != payload["transcript_segments_sha256"]:
            raise ValueError("Baseline transcript hash differs")
        if evidence["task_id"] != request["task_id"] or evidence.get("interfering_tasks"):
            raise ValueError("Baseline visual provenance differs")
        images, refs = [], []
        for item in evidence["grids"]:
            path = old / "visual_evidence" / item["path"]
            if sha(path) != item["sha256"]:
                raise ValueError("Baseline image hash differs")
            images.append("data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode("ascii"))
            refs.append({"path": str(path), "sha256": sha(path)})
        identity = {"baseline_task_id": request["task_id"], "model": model, "input": payload["transcript_segments_sha256"]}
        target = old.parent / ("replay-" + model.replace(".", "-") + "-" + digest(identity)[:12])
        if target.exists() and any(p.is_file() for p in target.rglob("*")):
            raise ValueError("Existing replay outputs found; refusing a duplicate generation in a new run directory")
        os.environ["NOTE_OUTPUT_DIR"] = str(run_dir / "checkpoints")
        gpt = UniversalGPT(None, model)
        gpt._max_retry_attempts = 1
        gpt.max_request_bytes = payload["max_request_bytes"]
        metadata = result["audio_meta"]
        source = GPTSource(segment=gpt.ensure_segments_type(transcript["segments"]),
            title=metadata["title"], tags=metadata.get("raw_info", {}).get("tags", []),
            _format=request.get("format"), style=request["style"], extras=request["extras"],
            screenshot=request["screenshot"], link=request["link"], video_img_urls=images)
        chunks = gpt.build_source_chunks(source)
        if len(chunks) != 1 or len(payload["chunks"]) != 1:
            raise ValueError("This bounded comparison requires one source request per video")
        messages = gpt.create_messages(chunks[0].segments, title=source.title, tags=source.tags,
            _format=source._format, style=source.style, extras=source.extras, video_img_urls=chunks[0].image_urls)
        old_hash = digest({"model": request["model_name"], "messages": messages, "temperature": 0.7})
        if old_hash != payload["chunks"][0]["reconstructed_sdk_payload_sha256"]:
            raise ValueError("Reconstructed prompt differs from archived baseline")
        for path in old.rglob("*"):
            if path.is_file() and path.name != ".lock":
                protected[str(path)] = sha(path)
        audit = {"bvid": entry["bvid"], "uid": entry["uid"], "title": entry["title"],
            "duration_seconds": entry["duration_seconds"], "model_name": model,
            "provider_id": request["provider_id"], "baseline_directory": str(old),
            "baseline_task_id": request["task_id"], "directory": str(target),
            "state": "PREPARED", "input_modality": "multimodal", "style": source.style,
            "remarks": source.extras, "grid_count": len(images), "segment_count": len(source.segment),
            "transcript_path": str(old / "transcript.json"),
            "transcript_segments_sha256": digest(transcript["segments"]), "images": refs,
            "messages_sha256": digest(messages), "message_bytes": gpt._estimate_messages_bytes(messages),
            "baseline_sdk_payload_hash_verified": old_hash, "calls": []}
        prepared.append({"gpt": gpt, "source": source, "audit": audit, "messages": messages})
    code = [backend / "app/gpt" / x for x in ("universal_gpt.py", "prompt.py", "prompt_builder.py", "request_chunker.py")]
    return prepared, protected, [{"path": str(p), "sha256": sha(p)} for p in code]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--backend", type=Path, default=Path(r"C:\works\BiliNote\backend"))
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    args.run_dir.mkdir(parents=True, exist_ok=True)
    ledger = args.run_dir / "execution.json"
    if ledger.exists():
        print(n.json_bytes({"state": n.read_json(ledger)["state"], "action": "preserved_existing_run_no_resubmit"}).decode())
        return
    prepared, protected, code = prepare(args.baseline, args.model, args.run_dir, args.backend)
    plan = {"schema_version": "bilinote-library-model-replay/0.1.0", "created_at": n.now(),
        "state": "PREFLIGHT_PASSED", "execution_kind": "bilinote_library_replay",
        "model": args.model, "group_seconds": 1748, "bilinote_post_count": 0,
        "sdk_max_retries": 0, "adapter_max_attempts": 1,
        "temperature_policy": "0.7; omit only after explicit unsupported-temperature error",
        "provider_default_temperature": None, "baseline": str(args.baseline.resolve()),
        "source_code": code, "protected_source_hashes": protected,
        "assignments": [p["audit"] for p in prepared]}
    n.write_json(args.run_dir / "preflight.json", plan)
    print(n.json_bytes({"state": "PREFLIGHT_PASSED", "videos": len(prepared), "grids": sum(x["audit"]["grid_count"] for x in prepared)}).decode(), flush=True)
    if not args.execute:
        return
    with n.stage_lock(args.run_dir):
        if ledger.exists():
            raise ValueError("Another process started this run")
        with contextlib.chdir(args.backend), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            from app.services.provider import ProviderService
            from app.utils.openai_client import build_openai_client
            import httpx
            config = ProviderService.get_provider_by_id(prepared[0]["audit"]["provider_id"])
            client = build_openai_client(config["api_key"], config["base_url"], timeout=httpx.Timeout(1800, connect=15, write=90, pool=60))
            client.max_retries = 0
            models = client.models.list()
        ids = [m.id for m in models.data]
        n.write_json(args.run_dir / "model_availability.json", {"checked_at": n.now(), "exact_id": args.model,
            "exact_match": args.model in ids, "model_count": len(ids), "related_ids": [x for x in ids if "kimi" in x.lower()]})
        if args.model not in ids:
            raise ValueError("Exact requested model is absent; no generation submitted")
        plan.update(state="RUNNING", started_at=n.now())
        n.write_json(ledger, plan, immutable=True)
        for index, item in enumerate(prepared):
            audit, gpt, source = item["audit"], item["gpt"], item["source"]
            target = Path(audit["directory"])
            audit.update(state="RUNNING", started_at=n.now())
            n.write_json(ledger, plan)
            def audited_create(**kwargs):
                if kwargs["model"] != args.model or digest(kwargs["messages"]) != audit["messages_sha256"]:
                    raise ValueError("Outbound model or messages differ from verified preflight")
                call = {"started_at": n.now(), "state": "SUBMITTING", "model": kwargs["model"],
                    "sdk_payload_sha256": digest(kwargs), "messages_sha256": digest(kwargs["messages"]),
                    "temperature_sent": kwargs.get("temperature"), "image_count": audit["grid_count"]}
                audit["calls"].append(call)
                n.write_json(ledger, plan)
                number = len(audit["calls"])
                # Text verbatim; images reference the immutable archived bytes.
                outgoing = {k: v for k, v in kwargs.items() if k != "messages"}
                outgoing["messages"] = [{"role": "user", "content": [
                    kwargs["messages"][0]["content"][0],
                    *[{"type": "image_reference", **ref, "detail": "auto"} for ref in audit["images"]]]}]
                n.write_json(target / "requests" / f"{number:04d}.json", outgoing, immutable=True)
                try:
                    response = client.chat.completions.create(**kwargs)
                    response_path = target / "responses" / f"{number:04d}.json"
                    n.write_json(response_path, response.model_dump(mode="json"), immutable=True)
                    call.update(state="RECEIVED", ended_at=n.now(), response_model=response.model,
                        completion_id=response.id, provider_request_id=getattr(response, "_request_id", None),
                        usage=response.usage.model_dump() if response.usage else None,
                        finish_reasons=[c.finish_reason for c in response.choices or []], response_path=str(response_path))
                    n.write_json(ledger, plan)
                    if not response.choices or not response.choices[0].message.content:
                        raise ValueError("Provider returned no usable answer")
                    if response.choices[0].finish_reason != "stop":
                        raise ValueError("Provider answer did not finish normally; preserve as incomplete")
                    return response
                except Exception as exc:
                    call.update(state="FAILED", ended_at=n.now(), error=safe_response({"type": type(exc).__name__,
                        "http_status": getattr(exc, "status_code", None), "message": str(exc)}))
                    n.write_json(ledger, plan)
                    raise
            gpt.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=audited_create)))
            try:
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    body = gpt.summarize(source)
                if not body.strip():
                    raise ValueError("Empty note")
                n.write_atomic(target / "note.original.md", body.encode("utf-8"), immutable=True)
                n.write_atomic(target / "note.md", body.encode("utf-8"), immutable=True)
                audit.update(state="SUCCESS", ended_at=n.now(), note_path=str(target / "note.original.md"),
                    note_sha256=sha(target / "note.original.md"), characters=len(body))
            except Exception as exc:
                error = safe_response({"type": type(exc).__name__, "http_status": getattr(exc, "status_code", None), "message": str(exc)})
                audit.update(state="FAILED_QUOTA" if quota_failure(error) else "FAILED", ended_at=n.now(), error=error)
                for later in prepared[index + 1:]:
                    later["audit"].update(state="NOT_SUBMITTED", reason="stopped_after_generation_error")
            n.write_json(target / "provenance.json", audit, immutable=True)
            n.write_json(ledger, plan)
            print(n.json_bytes({"bvid": audit["bvid"], "state": audit["state"], "calls": len(audit["calls"])}).decode(), flush=True)
            if audit["state"] != "SUCCESS":
                break
        changed = [p for p, value in protected.items() if sha(p) != value]
        plan.update(state="SUCCESS" if all(x["state"] == "SUCCESS" for x in plan["assignments"]) else "INCOMPLETE",
            finished_at=n.now(), original_inputs_unchanged=not changed, changed_original_paths=changed,
            cloud_generation_attempts=sum(len(x["calls"]) for x in plan["assignments"]))
        n.write_json(ledger, plan)
        client.close()
        print(n.json_bytes({"state": plan["state"], "cloud_generation_attempts": plan["cloud_generation_attempts"],
            "original_inputs_unchanged": not changed}).decode(), flush=True)


if __name__ == "__main__":
    main()
