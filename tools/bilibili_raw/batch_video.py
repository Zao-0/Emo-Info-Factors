"""Sequential, budgeted single-pass BiliNote comparison of an approved video set.

No model substitution or POST retry is performed. This runner consumes a local
plan; content collection and model-quality evaluation are separate workflows.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re

from . import video_notes as notes

TERMINAL = {"SUCCESS", "FAILED", "REJECTED"}
PRIVATE_KEYS = {"api_key", "authorization", "cookie", "sessdata", "bili_jct", "access_token", "refresh_token"}


def safe_response(value):
    if isinstance(value, dict):
        return {k: ("[REDACTED]" if k.lower() in PRIVATE_KEYS else safe_response(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [safe_response(x) for x in value]
    if isinstance(value, str):
        value = re.sub(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*", "Bearer [REDACTED]", value)
        value = re.sub(r"\bsk-[A-Za-z0-9_-]{12,}", "[REDACTED_API_KEY]", value)
    return value


def quota_failure(response):
    text = json.dumps(response, ensure_ascii=False).lower()
    return any(token in text for token in ("allocationquota.freetieronly", "insufficient_quota", "insufficient_user_quota", "free tier quota", "免费额度", "额度已用尽"))


def image_input_unsupported(response):
    text = notes.json_bytes(response).decode("utf-8").lower()
    return ((any(x in text for x in ("image_url", "image input", "vision", "multimodal", "image content"))
             and any(x in text for x in ("not support", "unsupported", "doesn't support", "not allowed", "invalid content type")))
            or "不支持图片" in text or "不支持图像" in text)


def repeated_model_error(entries, model, threshold=2):
    """Stop more samples after the same non-quota response error recurs."""
    signatures = defaultdict(int)
    for entry in entries:
        if entry.get("model_name") != model or entry.get("state") not in {"FAILED", "REJECTED"} or entry.get("quota_failure"):
            continue
        path = entry.get("failure_response")
        if path and Path(path).exists():
            response = notes.read_json(Path(path))["response"]
            normalized = notes.json_bytes(response).decode("utf-8")
            normalized = re.sub(r"\b(?:chatcmpl|req)[-_][A-Za-z0-9_-]+", "[REQUEST_ID]", normalized)
            normalized = re.sub(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", "[UUID]", normalized, flags=re.I)
            signature = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
            signatures[signature] += 1
    return any(count >= threshold for count in signatures.values())


def assignment_id(item):
    identity = {k: item[k] for k in ("uid", "bvid", "provider_id", "model_name")}
    if item.get("video_understanding") is False:
        identity["input_modality"] = "text_only"
    if item.get("run_variant"):
        identity["run_variant"] = item["run_variant"]
    return hashlib.sha256(notes.json_bytes(identity)).hexdigest()[:20]


def validate_plan(plan):
    assignments = plan["assignments"]
    if not assignments:
        raise ValueError("An approved nonempty assignment list is required")
    budget = plan.get("max_model_seconds", 1800)
    cap = plan.get("max_single_video_seconds", 2400)
    exceptions = plan.get("authorized_duration_exceptions", [])
    limits = {}
    budget_limit, cap_limit = 1800, 2400
    if exceptions:
        if plan.get("comparison_mode") != "independent_videos" or not plan.get("duration_authorization_basis"):
            raise ValueError("Long-video exceptions require an explicit independent-video authorization record")
        per_model = defaultdict(float)
        for item in exceptions:
            key = (str(item["uid"]), item["bvid"], item["model_name"])
            seconds = item["max_duration_seconds"]
            if key in limits or isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not math.isfinite(seconds) or seconds <= 2400:
                raise ValueError("Each long-video exception must identify one finite duration limit")
            limits[key] = seconds
            per_model[item["model_name"]] += seconds
        assignment_keys = {(str(x["uid"]), x["bvid"], x["model_name"]) for x in assignments}
        if assignment_keys != set(limits):
            raise ValueError("Long-video plans may contain only the explicitly authorized video/model pairs")
        budget_limit, cap_limit = max(per_model.values()), max(limits.values())
    if isinstance(budget, bool) or not isinstance(budget, (int, float)) or not 0 < budget <= budget_limit:
        raise ValueError("Model budget exceeds its ordinary or explicitly authorized limit")
    if isinstance(cap, bool) or not isinstance(cap, (int, float)) or not 0 < cap <= cap_limit:
        raise ValueError("Single-video cutoff exceeds its ordinary or explicitly authorized limit")
    totals = defaultdict(float)
    pairs, bvids, models, model_sets = set(), set(), [], defaultdict(set)
    for item in assignments:
        if not re.fullmatch(r"[1-9][0-9]*", str(item["uid"])) or not notes.BVID.fullmatch(item["bvid"]):
            raise ValueError("Unsafe author UID or BVID")
        if not item.get("provider_id") or not item.get("model_name"):
            raise ValueError("Every assignment requires an explicit provider and model")
        seconds = item["duration_seconds"]
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not 0 < seconds <= cap:
            raise ValueError("Unknown, invalid, or over-limit video duration")
        model = item["model_name"]
        pair = (str(item["uid"]), item["bvid"], model)
        if limits and seconds > limits[pair]:
            raise ValueError("Video duration exceeds its explicit authorization")
        if pair in pairs:
            raise ValueError("Duplicate model/video assignment")
        if item["bvid"] in bvids and plan.get("comparison_mode") != "same_videos":
            raise ValueError("Repeated video across models requires explicit same_videos mode")
        pairs.add(pair); bvids.add(item["bvid"])
        if model not in models:
            models.append(model)
        elif models[-1] != model:
            raise ValueError("Model assignments must be contiguous and sequential")
        totals[model] += seconds
        model_sets[model].add((str(item["uid"]), item["bvid"]))
    if any(total > budget for total in totals.values()):
        raise ValueError("Model video-duration budget exceeded")
    if plan.get("comparison_mode") == "same_videos" and any(model_sets[m] != model_sets[models[0]] for m in models[1:]):
        raise ValueError("All planned models must receive the same video set; runtime baseline failures are recorded as skips")
    return models, dict(totals)


def active_backend_tasks(bilinote_root, exclude=None):
    active = []
    for path in (Path(bilinote_root) / "backend" / "note_results").glob("*.status.json"):
        if not re.fullmatch(r"[0-9a-f-]{36}\.status\.json", path.name):
            continue
        task_id = path.name[:-len(".status.json")]
        if task_id == exclude:
            continue
        try:
            status = notes.read_json(path).get("status")
        except (OSError, ValueError):
            continue
        if status not in {"SUCCESS", "FAILED"}:
            active.append({"task_id": task_id, "status": status})
    return active


def archive_transcript(directory, bilinote_root, state):
    """Preserve task-specific transcript even if generation later failed."""
    directory, bilinote_root = Path(directory), Path(bilinote_root)
    target = directory / "transcript.json"
    if target.exists():
        return notes.read_json(target)
    result_path = directory / "result.json"
    source = result_path if result_path.exists() else (bilinote_root / "backend" / "note_results" / f"{state['task_id']}_transcript.json")
    if not source.exists():
        return None
    data = notes.read_json(source)
    transcript = data.get("transcript") if source == result_path else data
    if not isinstance(transcript, dict):
        return None
    notes.write_json(target, transcript, immutable=True)
    notes.write_json(directory / "transcript_provenance.json", {
        "schema_version": "bilinote-task-transcript/0.1.0", "task_id": state["task_id"],
        "archived_at": notes.now(), "source": str(source.resolve()),
        "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
        "segment_count": len(transcript.get("segments") or []),
        "qualification": "BiliNote transcript; automated transcription may contain recognition errors"
    }, immutable=True)
    return transcript


def archive_temperature_evidence(directory, bilinote_root, state):
    """Preserve only safe temperature-omission messages inside this task's log window."""
    directory, bilinote_root = Path(directory), Path(bilinote_root)
    target = directory / "temperature_fallback_evidence.json"
    if target.exists():
        return notes.read_json(target)
    logfile = bilinote_root / ".local/backend.out.log"
    lines = logfile.read_text(encoding="utf-8", errors="replace").splitlines() if logfile.exists() else []
    marker = state["task_id"] + ".status.json"
    start = next((i for i, line in enumerate(lines) if marker in line and "TaskStatus.PENDING" in line), None)
    end = next((i for i, line in enumerate(lines) if start is not None and i >= start and marker in line and ("TaskStatus.SUCCESS" in line or "TaskStatus.FAILED" in line)), None)
    request = notes.read_json(directory / "request.json")
    matched = [line for line in lines[start:end+1] if request["model_name"] in line and "temperature" in line and "默认值重试" in line] if start is not None and end is not None else []
    evidence = {"task_id": state["task_id"], "model_name": request["model_name"], "observed_at": notes.now(),
        "configured_initial_temperature": 0.7, "temperature_omission_observed": bool(matched),
        "effective_setting": "provider_default_after_omission" if matched else "initial_0.7_requested; omission_not_observed",
        "provider_default_numeric_value": None, "log_window_found": start is not None and end is not None,
        "safe_matching_log_lines": matched, "source_log": str(logfile.resolve()),
        "qualification": "Local adapter log evidence; provider numeric default and complete HTTP request count are not exposed"}
    notes.write_json(target, evidence, immutable=True)
    return evidence


def archive_long_parts(directory, bilinote_root, state):
    """Keep source-window model outputs even after service checkpoints are cleared."""
    directory, bilinote_root = Path(directory), Path(bilinote_root)
    request = notes.read_json(directory / "request.json")
    if not request.get("long_video_chunk_seconds"):
        return None
    target = directory / "long_video_parts.original.json"
    if target.exists():
        return notes.read_json(directory / "long_video_parts.provenance.json")
    candidates = [bilinote_root / "backend/note_results" / f"{state['task_id']}{suffix}.gpt.checkpoint.parts.json"
                  for suffix in ("_markdown", "")]
    source = next((p for p in candidates if p.exists()), None)
    if source is None:
        if state["state"] == "SUCCESS":
            raise ValueError("Successful long task lacks its preserved source-window outputs")
        return None
    data = notes.read_json(source)
    if data.get("model") != request["model_name"] or data.get("window_seconds") != request["long_video_chunk_seconds"]:
        raise ValueError("Long-task partial outputs have different model or window")
    if state["state"] == "SUCCESS" and len(data.get("partials", [])) != len(data.get("chunks", [])):
        raise ValueError("Successful long task has missing source-window outputs")
    notes.write_atomic(target, source.read_bytes(), immutable=True)
    for index, partial in enumerate(data.get("partials", []), 1):
        notes.write_atomic(directory / "source_windows" / f"{index:04d}.original.md", partial.encode("utf-8"), immutable=True)
    evidence = {"task_id": state["task_id"], "archived_at": notes.now(), "source": str(source.resolve()),
                "path": str(target.resolve()), "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
                "source_chunk_count": len(data.get("chunks", [])), "preserved_partial_count": len(data.get("partials", [])),
                "qualification": "Task-scoped local adapter outputs, not provider HTTP receipts"}
    notes.write_json(directory / "long_video_parts.provenance.json", evidence, immutable=True)
    return evidence


def archive_evidence(directory, bilinote_root, state):
    """Snapshot shared grid outputs before another task can replace them."""
    directory, bilinote_root = Path(directory), Path(bilinote_root)
    transcript = archive_transcript(directory, bilinote_root, state)
    request = notes.read_json(directory / "request.json")
    visual_requested = request["video_understanding"]
    evidence_dir = directory / "visual_evidence"
    path = evidence_dir / "evidence.json"
    if path.exists():
        return notes.read_json(path)
    started_at = state["attempts"][-1]["started_at"]
    lower = datetime.fromisoformat(started_at).timestamp() - 2
    upper = datetime.now(timezone.utc).timestamp() + 2
    interfering = active_backend_tasks(bilinote_root, exclude=state["task_id"])
    root = bilinote_root / "backend" / "data"
    grids, rejected = [], []
    source_grids = sorted((root / "grid_output").glob("grid_*.jpg"),
                          key=lambda p: int(re.search(r"grid_(\d+)", p.name)[1])) if visual_requested else []
    for source in source_grids:
        stamp = source.stat().st_mtime
        if not lower <= stamp <= upper or interfering:
            rejected.append(source.name)
            continue
        blob = source.read_bytes()
        target = evidence_dir / "grids" / source.name
        notes.write_atomic(target, blob, immutable=True)
        grids.append({"path": "grids/" + source.name, "sha256": hashlib.sha256(blob).hexdigest(),
                      "byte_size": len(blob), "source_modified_at": datetime.fromtimestamp(stamp, notes.SHANGHAI).isoformat()})
    frame_count = sum(lower <= p.stat().st_mtime <= upper for p in (root / "output_frames").glob("frame_*.jpg")) if visual_requested else 0
    manifest = None
    manifest_source = root / "grid_output" / "grid_manifest.json"
    if visual_requested and manifest_source.exists() and lower <= manifest_source.stat().st_mtime <= upper and not interfering:
        candidate = notes.read_json(manifest_source)
        if (candidate.get("status") == "complete"
                and [x.get("filename") for x in candidate.get("grids", [])] == [Path(x["path"]).name for x in grids]):
            manifest = candidate
            notes.write_atomic(evidence_dir / "grid_manifest.json", manifest_source.read_bytes(), immutable=True)
    if request.get("long_video_chunk_seconds") and state["state"] == "SUCCESS" and manifest is None:
        raise ValueError("Time-aligned task has no matching complete grid manifest")
    result = notes.read_json(directory / "result.json") if (directory / "result.json").exists() else {}
    record = {"schema_version": "bilinote-task-visual-evidence/0.1.0", "task_id": state["task_id"],
              "archived_at": notes.now(), "task_started_at": started_at, "state": state["state"],
              "model_name": request["model_name"], "provider_id": request["provider_id"],
              "input_modality": "multimodal" if visual_requested else "text_only",
              "grid_policy": "timestamp_scoped_visual_archive" if visual_requested else "text_only_no_shared_grids_read_or_copied",
              "video_understanding_requested": request["video_understanding"], "video_interval": request["video_interval"],
              "grid_size": request["grid_size"], "grids": grids, "grid_count": len(grids),
              "frame_count_in_task_window": frame_count, "rejected_grid_names": rejected,
              "interfering_tasks": interfering,
              "segment_count": len((transcript or {}).get("segments") or []),
              "actual_media_duration_seconds": manifest["duration_seconds"] if manifest else (result.get("audio_meta") or {}).get("duration"),
              "duration_evidence_source": "reader_ffprobe" if manifest else "platform_audio_metadata",
              "provider_usage": {"status": "not_exposed_by_bilinote", "value": None},
              "provider_request_id": {"status": "not_exposed_by_bilinote", "value": None},
              "qualification": "Timestamp-scoped local frame/grid evidence, not an outbound request capture or provider receipt"}
    if manifest is not None:
        record["grid_manifest"] = {"path": "grid_manifest.json", "sha256": hashlib.sha256((evidence_dir / "grid_manifest.json").read_bytes()).hexdigest()}
    notes.write_json(path, record, immutable=True)
    return record


def run_plan(plan_path, data_root, bilinote_root, *, timeout=3600, interval=15, client=None):
    plan_path, data_root = Path(plan_path), Path(data_root)
    plan = notes.read_json(plan_path)
    models, totals = validate_plan(plan)
    policy_path = Path(__file__).resolve().parents[2] / "config" / "bilibili_video_policy.json"
    policy = notes.read_json(policy_path) if policy_path.exists() else {}
    model_policy = {**plan.get("model_policy", {}), **policy.get("model_policy", {})}
    client = client or notes.Client()
    output = plan_path.with_name(plan_path.stem + ".execution.json")
    schema = "bilinote-independent-video-execution/0.1.0" if plan.get("comparison_mode") == "independent_videos" else "bilinote-comparison-execution/0.1.0"
    record = notes.read_json(output) if output.exists() else {"schema_version": schema,
            "batch_id": plan.get("batch_id"), "started_at": notes.now(), "assignments": []}
    record.update(plan_path=str(plan_path.resolve()), model_order=models, planned_model_seconds=totals,
                  comparison_mode=plan.get("comparison_mode"), uniform_remarks=notes.SINGLE_PASS_REMARKS)
    if plan.get("authorized_duration_exceptions"):
        record.update(authorized_duration_exceptions=plan["authorized_duration_exceptions"],
                      duration_authorization_basis=plan["duration_authorization_basis"])
    indexed = {x["assignment_id"]: x for x in record["assignments"]}
    requires_payload = bool(plan.get("require_visual_preflight") or plan.get("require_payload_validation"))
    baseline_success = {(x["uid"], x["bvid"]) for x in indexed.values() if x["model_name"] == models[0] and x["state"] == "SUCCESS"
                        and (not requires_payload or x.get("offline_multimodal_construction" if plan.get("require_visual_preflight") else "offline_requested_modality_construction") is True)}
    baseline_success.update((str(x["uid"]), x["bvid"]) for x in plan.get("baseline_successful_videos", []))
    stopped_models = {x["model_name"] for x in indexed.values() if x.get("quota_failure")}
    image_unsupported_models = {x["model_name"] for x in indexed.values() if x.get("image_input_unsupported")}
    for item in plan["assignments"]:
        aid = assignment_id(item)
        entry = indexed.get(aid)
        verification_field = "offline_multimodal_construction" if plan.get("require_visual_preflight") else "offline_requested_modality_construction"
        visual_success_needs_check = bool(entry and requires_payload and entry["state"] == "SUCCESS" and entry.get(verification_field) is not True)
        if entry and not visual_success_needs_check and entry["state"] in TERMINAL | {"SKIPPED_BASELINE_NOT_SUCCESSFUL", "SKIPPED_MODEL_QUOTA", "SKIPPED_REPEATED_MODEL_ERROR", "SKIPPED_DISABLED_BY_USER", "SKIPPED_MODEL_IMAGE_UNSUPPORTED"}:
            continue
        if entry is None:
            entry = {**item, "uid": str(item["uid"]), "assignment_id": aid, "state": "NOT_STARTED"}
            record["assignments"].append(entry); indexed[aid] = entry
        visual_requested = item.get("video_understanding", plan.get("video_understanding", True))
        variant = item.get("run_variant", plan.get("run_variant", ""))
        entry.update(input_modality="multimodal" if visual_requested else "text_only", run_variant=variant or None)
        model = item["model_name"]
        if model_policy.get(model, {}).get("status") == "disabled_by_user" and not entry.get("task_id"):
            entry.update(state="SKIPPED_DISABLED_BY_USER", updated_at=notes.now())
        elif model in stopped_models:
            entry.update(state="SKIPPED_MODEL_QUOTA", updated_at=notes.now())
        elif model in image_unsupported_models:
            entry.update(state="SKIPPED_MODEL_IMAGE_UNSUPPORTED", updated_at=notes.now())
        elif (model != models[0] or plan.get("baseline_successful_videos")) and not entry.get("task_id") and repeated_model_error(record["assignments"], model):
            entry.update(state="SKIPPED_REPEATED_MODEL_ERROR", skip_reason="Two prior tasks returned an identical non-quota model error; no further task submitted", updated_at=notes.now())
        elif plan.get("comparison_mode") == "same_videos" and model != models[0] and (str(item["uid"]), item["bvid"]) not in baseline_success:
            entry.update(state="SKIPPED_BASELINE_NOT_SUCCESSFUL", updated_at=notes.now())
        else:
            if item.get("media_preflight_path") and not entry.get("task_id"):
                preflight_path = Path(item["media_preflight_path"])
                media = notes.read_json(preflight_path) if preflight_path.exists() else {}
                media_path = Path(media.get("video_path", ""))
                valid = (media.get("bvid") == item["bvid"] and media.get("full_duration_verified") is True
                         and abs(media.get("actual_duration_seconds", 0) - item["duration_seconds"]) < 2
                         and media_path.is_file() and media_path.stat().st_size == media.get("video_byte_size"))
                if not valid:
                    record.update(state="PAUSED_MEDIA_PREFLIGHT_REQUIRED", updated_at=notes.now())
                    notes.write_json(output, record)
                    return record
            request = notes.make_request(item["bvid"], item["provider_id"], model, notes.SINGLE_PASS_REMARKS,
                                         video_understanding=visual_requested,
                                         long_video_chunk_seconds=item.get("long_video_chunk_seconds", plan.get("long_video_chunk_seconds")))
            if plan.get("require_visual_preflight"):
                preflight = notes.read_json(Path(plan["visual_preflight_by_bvid"][item["bvid"]]))
                source_parameters = {k:v for k,v in request.items() if k not in {"model_name", "task_id"}}
                if not preflight.get("eligible_for_multimodal_comparison") or preflight.get("source_request_parameters") != source_parameters:
                    raise ValueError("Multimodal preflight failed or source parameters changed; no task submitted")
            directory = notes.stage_path(data_root / str(item["uid"]) / "videos", item["bvid"], notes.single_pass_stage(request, variant))
            existing_state = notes.read_json(directory / "task.json") if (directory / "task.json").exists() else {}
            competing = active_backend_tasks(bilinote_root, exclude=existing_state.get("task_id"))
            if competing:
                record.update(state="PAUSED_OTHER_BACKEND_TASK", active_tasks=competing, updated_at=notes.now())
                notes.write_json(output, record)
                return record
            try:
                directory, state = notes.submit(client, data_root / str(item["uid"]) / "videos", item["bvid"], request, single_pass=True, run_variant=variant)
                entry.update(directory=str(directory.resolve()), task_id=state["task_id"], stage=state["stage"], state=state["state"], updated_at=notes.now())
                notes.write_json(output, record)
                if state["state"] != "REJECTED":
                    state = notes.wait(client, directory, timeout=timeout, interval=interval)
                entry.update(state=state["state"], updated_at=notes.now())
                if state["state"] in {"FAILED", "REJECTED"}:
                    response = client.status(state["task_id"]) if state["state"] == "FAILED" else notes.read_json(directory / "submissions" / "0001.json")["response"]
                    safe = safe_response(response)
                    if not (directory / "failure_response.json").exists():
                        notes.write_json(directory / "failure_response.json", {"observed_at": notes.now(), "response": safe}, immutable=True)
                    entry.update(quota_failure=quota_failure(safe), failure_response=str((directory / "failure_response.json").resolve()))
                    entry["image_input_unsupported"] = image_input_unsupported(safe)
                    error_id = re.search(r"\bchatcmpl-[A-Za-z0-9_-]+", notes.json_bytes(safe).decode("utf-8"))
                    if error_id:
                        entry["provider_error_response_id"] = error_id[0]
                    if entry["quota_failure"]:
                        stopped_models.add(model)
                    if entry["image_input_unsupported"]:
                        image_unsupported_models.add(model)
                if state["state"] in TERMINAL:
                    parts = archive_long_parts(directory, bilinote_root, state)
                    if parts:
                        entry.update(long_video_parts=parts["path"], source_chunk_count=parts["source_chunk_count"],
                                     preserved_partial_count=parts["preserved_partial_count"])
                    evidence = archive_evidence(directory, bilinote_root, state)
                    entry.update(grid_count=evidence["grid_count"], segment_count=evidence["segment_count"],
                                 visual_evidence=str((directory / "visual_evidence" / "evidence.json").resolve()))
                    if plan.get("capture_temperature_fallback"):
                        temperature = archive_temperature_evidence(directory, bilinote_root, state)
                        entry.update(temperature_omission_observed=temperature["temperature_omission_observed"],
                                     effective_temperature_setting=temperature["effective_setting"],
                                     temperature_evidence=str((directory / "temperature_fallback_evidence.json").resolve()))
                    if requires_payload and state["state"] == "SUCCESS" and ((visual_requested and not evidence["grid_count"]) or not (directory / "transcript.json").exists()):
                        entry.update(offline_multimodal_construction=False, visual_verification_error="Successful task has no preserved grid or transcript")
                        record.update(state="PAUSED_VISUAL_INPUT_VERIFICATION_FAILED", updated_at=notes.now())
                        notes.write_json(output, record)
                        return record
                    if requires_payload and (evidence["grid_count"] or not visual_requested) and (directory / "transcript.json").exists():
                        from .payload_evidence import reconstruct_stage
                        payload = reconstruct_stage(directory, bilinote_root, max_request_bytes=plan.get("max_request_bytes", 45*1024*1024))
                        entry.update(payload_evidence=str((directory / "payload_evidence.json").resolve()),
                                     offline_multimodal_construction=payload["eligible_for_multimodal_comparison"],
                                     offline_requested_modality_construction=payload["eligible_for_requested_modality"])
                        expected_transcript = plan.get("baseline_transcript_hashes", {}).get(item["bvid"])
                        if expected_transcript:
                            entry["transcript_matches_baseline"] = payload["transcript_segments_sha256"] == expected_transcript
                        if not payload["eligible_for_requested_modality"] or entry.get("transcript_matches_baseline") is False:
                            record.update(state="PAUSED_VISUAL_INPUT_VERIFICATION_FAILED", updated_at=notes.now())
                            notes.write_json(output, record)
                            return record
                else:
                    record.update(state="PAUSED_UNRESOLVED_TASK", updated_at=notes.now())
                    notes.write_json(output, record)
                    return record
                if state["state"] == "SUCCESS" and model == models[0]:
                    baseline_success.add((str(item["uid"]), item["bvid"]))
            except (OSError, ValueError) as exc:
                entry.update(state="UNRESOLVED", error_type=type(exc).__name__, updated_at=notes.now())
                record.update(state="PAUSED_UNRESOLVED_TASK", updated_at=notes.now())
                notes.write_json(output, record)
                return record
        notes.write_json(output, record)
        print(json.dumps({k: entry.get(k) for k in ("uid", "bvid", "model_name", "state", "task_id", "grid_count", "quota_failure")}, ensure_ascii=False), flush=True)
    record.update(state="COMPLETED_WITH_RECORDED_FAILURES" if any(x["state"] != "SUCCESS" for x in record["assignments"]) else "SUCCESS",
                  finished_at=notes.now())
    if plan.get("comparison_mode") == "same_videos":
        record["baseline_successful_videos"] = [{"uid": u, "bvid": b} for u, b in sorted(baseline_success)]
    else:
        record["completed_videos"] = [{k: x[k] for k in ("uid", "bvid", "model_name")} for x in record["assignments"] if x["state"] == "SUCCESS"]
    notes.write_json(output, record)
    return record


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--data-root", type=Path, default=Path("data/raw_kol/bilibili"))
    parser.add_argument("--bilinote-root", type=Path, default=Path(r"C:\works\BiliNote"))
    parser.add_argument("--timeout", type=float, default=3600)
    parser.add_argument("--interval", type=float, default=15)
    args = parser.parse_args()
    result = run_plan(args.plan, args.data_root, args.bilinote_root, timeout=args.timeout, interval=args.interval)
    print(json.dumps({"state": result["state"], "assignments": len(result["assignments"])}, ensure_ascii=False))
