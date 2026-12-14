"""Rebuild a readable batch index from preserved records; never collect or infer.

python -m tools.bilibili_raw.report_batch --run-id seven_20261102_7d
Only files under batches/<run-id>/reports, README.md, summary.json and
pending_videos.{json,md} are written. Source evidence and reviews are read-only.
"""
from __future__ import annotations

import argparse
import hashlib
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlsplit

from .video_notes import read_json, write_json, write_atomic, now

QUEUE_LABELS = {"comparison_recorded_no_auto_retry": "已记录逐模型结果，不自动重跑",
    "completed_authorized_long_video": "授权长视频已完成（独立任务）",
    "authorized_long_video_pending": "授权长视频待完成；不自动重试",
    "reuse_saved_notes": "复用已有笔记", "pending_relevance_review": "仅视频列表可见或相关性待确认",
    "uncertain_keep_review": "暂保留原文，市场相关性待字幕复核",
    "deferred_unknown_duration": "时长未知，暂缓", "deferred_long_video": "超过40分钟，暂缓",
    "pending_comparison_budget_exhausted": "超出本轮比较组，待后续解析"}
MODALITY_LABELS = {"multimodal": "多模态（视频理解开启）",
                   "text_only": "纯文本（视频理解关闭）", "unknown": "未声明输入模式"}


def read_optional(path, default=None):
    return read_json(Path(path)) if Path(path).exists() else ({} if default is None else default)


def absolute(root, value):
    return str((Path(root) / value).resolve()) if value else None


def link(path, label):
    return f"[{escape(label)}](<{Path(path).resolve().as_posix()}>)" if path else "未取得"


def escape(value):
    return str(value or "").replace("|", "／").replace("[", "［").replace("]", "］").replace("\n", " ")


def seconds(value):
    if isinstance(value, (int, float)):
        return value
    if not value:
        return None
    try:
        total = 0
        for part in str(value).split(":"):
            total = total * 60 + int(part)
        return total
    except ValueError:
        return None


def duration(value):
    return f"{int(value)//60}:{int(value)%60:02}" if value is not None else "未知"


def input_modality(item, batch, planned=None, plan=None):
    """Prefer the preserved request over planned settings; never guess a default."""
    request_path = item.get("request_path")
    if not request_path and item.get("directory"):
        request_path = Path(item["directory"]) / "request.json"
    if not request_path and item.get("note_path"):
        request_path = Path(item["note_path"]).parent / "request.json"
    if request_path:
        request_path = Path(absolute(batch, request_path))
        request = read_optional(request_path)
        # A later retry must not relabel an earlier task from a reused directory.
        if not item.get("task_id") or request.get("task_id") in {None, item["task_id"]}:
            if isinstance(request.get("video_understanding"), bool):
                return ("multimodal" if request["video_understanding"] else "text_only", str(request_path))
    for label, value in (("entry", item), ("plan_assignment", planned or {}), ("plan", plan or {})):
        if isinstance(value.get("video_understanding"), bool):
            return ("multimodal" if value["video_understanding"] else "text_only", label + ".video_understanding")
        if value.get("input_modality") in MODALITY_LABELS:
            return value["input_modality"], label + ".input_modality"
    return "unknown", "not_recorded"


def model_results(tasks):
    grouped = defaultdict(list)
    for task in tasks:
        grouped[(task.get("model_name", "unknown"), task["input_modality"])].append(task)
    return [{"model_name": model, "input_modality": modality,
             "states": dict(Counter(x.get("state", "UNKNOWN") for x in rows)),
             "submitted_tasks": sum(bool(x.get("task_id")) for x in rows),
             "slots": len(rows)} for (model, modality), rows in grouped.items()]


def comparison_runs(batch):
    """Read top-level runs only, leaving frozen reports/round1_final untouched."""
    batch = Path(batch)
    execution_paths = set(batch.glob("video_comparison*.execution.json"))
    execution_paths.update(p.with_suffix(".execution.json") for p in batch.glob("video_comparison*_plan.json"))
    rounds, by_identity = [], {}
    for execution_path in sorted(execution_paths):
        plan_path = execution_path.with_name(execution_path.name.removesuffix(".execution.json") + ".json")
        execution, plan = read_optional(execution_path), read_optional(plan_path)
        round_id = plan.get("round_id") or execution.get("round_id") or plan_path.stem
        planned = {(str(x.get("uid")), x.get("bvid"), x.get("model_name"), x.get("provider_id")): x
                   for x in plan.get("assignments", [])}
        tasks = []
        for position, original in enumerate(execution.get("assignments", [])):
            key = (str(original.get("uid")), original.get("bvid"), original.get("model_name"), original.get("provider_id"))
            modality, modality_source = input_modality(original, batch, planned.get(key), plan)
            task = {**original, "round_id": round_id, "execution_path": str(execution_path.resolve()),
                    "plan_path": str(plan_path.resolve()) if plan_path.exists() else None,
                    "input_modality": modality, "input_modality_source": modality_source}
            for field in ("directory", "failure_response"):
                if task.get(field):
                    task[field] = absolute(batch, task[field])
            identity = ("task", str(task["task_id"])) if task.get("task_id") else (
                "unsubmitted", str(execution_path.resolve()), str(task.get("assignment_id") or position))
            observation = {"execution_path": task["execution_path"], "round_id": round_id,
                           "state": task.get("state"), "updated_at": task.get("updated_at"),
                           "input_modality": modality}
            existing = by_identity.get(identity)
            if existing:
                observations = existing["execution_observations"] + [observation]
                if str(task.get("updated_at", "")) >= str(existing.get("updated_at", "")):
                    existing.update(task)
                existing["execution_observations"] = observations
            else:
                task["execution_observations"] = [observation]
                by_identity[identity] = task
            tasks.append(task)
        modalities = sorted({x["input_modality"] for x in tasks})
        if not modalities:
            modalities = sorted({input_modality(x, batch, plan=plan)[0] for x in plan.get("assignments", [])})
        state = execution.get("state") or execution.get("status")
        if not state:
            if not execution_path.exists():
                state = "not_started"
            elif any(x.get("state") in {"PENDING", "RUNNING", "PROCESSING", "SUBMITTED", "SUBMITTING"} for x in tasks):
                state = "IN_PROGRESS"
            else:
                state = "OUTCOMES_RECORDED_STATUS_UNDECLARED"
        rounds.append({"round_id": round_id, "plan_path": str(plan_path.resolve()) if plan_path.exists() else None,
                       "execution_path": str(execution_path.resolve()) if execution_path.exists() else None,
                       "state": state, "input_modalities": modalities,
                       "group_human_duration": plan.get("group_human_duration", "未指定"),
                       "group_seconds": plan.get("group_seconds"), "style": plan.get("style"),
                       "remarks": plan.get("remarks"), "model_policy": plan.get("model_policy", {}),
                       "model_results": model_results(tasks),
                       "task_states": dict(Counter(x.get("state", "UNKNOWN") for x in tasks))})
    return rounds, list(by_identity.values())


def quality_reviews(batch, tasks):
    """Keep review provenance/history while choosing the latest review per mode."""
    selected, history, sources = {}, [], []
    for source_path in sorted(Path(batch).glob("quality_reviews*.json")):
        source = read_optional(source_path)
        sources.append({**{k: v for k, v in source.items() if k != "reviews"}, "path": str(source_path.resolve())})
        for value in source.get("reviews", []):
            review = {**value, "model": value.get("model") or value.get("model_name"),
                      "source_path": str(source_path.resolve())}
            if review.get("note_path"):
                review["note_path"] = absolute(batch, review["note_path"])
            modality, modality_source = input_modality(review, batch, plan=source)
            if modality == "unknown":
                matched = [t for t in tasks if t.get("model_name") == review["model"] and t.get("bvid") == review.get("bvid")]
                if review.get("task_id"):
                    matched = [t for t in matched if t.get("task_id") == review["task_id"]]
                elif review.get("note_path"):
                    matched = [t for t in matched if t.get("directory") == str(Path(review["note_path"]).parent)]
                modes = {t["input_modality"] for t in matched}
                if len(modes) == 1:
                    modality, modality_source = modes.pop(), "matching_execution"
            review.update(input_modality=modality, input_modality_source=modality_source)
            history.append(review)
            identity = (review.get("provider_id"), review["model"], review.get("bvid"), modality)
            previous = selected.get(identity)
            # Files are deterministically ordered; explicit review timestamps take precedence.
            order = str(review.get("reviewed_at") or source.get("reviewed_at") or source.get("generated_at") or "")
            if previous is None or order >= previous[0]:
                selected[identity] = (order, review)
    return {"sources": sources, "reviews": [x[1] for x in selected.values()], "review_history": history,
            "dedup_policy": "provider/model/bvid/input_modality; preserve every source review in history"}


def execution_totals(tasks, require_note=False):
    """Count submitted task IDs once; keep unsubmitted slots separate."""
    submitted = {str(t["task_id"]): t for t in tasks if t.get("task_id")}
    return {"submitted_bilinote_tasks": len(submitted),
            "successful_notes": sum(t.get("state") == "SUCCESS" and (not require_note or t.get("note_verified")) for t in submitted.values()),
            "failed_tasks": sum(t.get("state") == "FAILED" for t in submitted.values()),
            "unsubmitted_assignments": sum(not t.get("task_id") for t in tasks),
            "task_states": dict(Counter(t.get("state", "UNKNOWN") for t in tasks))}


def authorized_long_video_runs(batch, references):
    """Read explicitly referenced independent runs without entering comparisons."""
    runs, tasks, seen = [], [], set()
    for reference in references:
        execution_path = Path(absolute(batch, reference["execution_path"]))
        plan_path = Path(absolute(batch, reference["plan_path"]))
        execution, plan = read_optional(execution_path), read_optional(plan_path)
        allowed = {(str(x["uid"]), x["bvid"]) for x in reference["authorized_videos"]}
        observed = execution.get("assignments", [])
        observed_videos = {(str(x["uid"]), x["bvid"]) for x in observed}
        planned = [x for x in plan.get("assignments", []) if (str(x["uid"]), x["bvid"]) not in observed_videos]
        represented = observed_videos | {(str(x["uid"]), x["bvid"]) for x in planned}
        planned += [x for x in reference["authorized_videos"] if (str(x["uid"]), x["bvid"]) not in represented]
        rows = [(x, True) for x in observed] + [(x, False) for x in planned]
        run_tasks, issues = [], []
        for original, is_observed in rows:
            key = (str(original["uid"]), original["bvid"])
            if key not in allowed:
                issues.append({"uid": key[0], "bvid": key[1], "issue": "not_in_explicit_authorized_videos"})
                continue
            task = {**original, "uid": key[0], "state": original.get("state", "NOT_STARTED"),
                    "run_id": reference["run_id"], "execution_path": str(execution_path),
                    "plan_path": str(plan_path), "comparison_mode": "independent_videos"}
            if not is_observed:
                task.update(task_id=None, state="NOT_STARTED")
            for field in ("directory", "failure_response"):
                if task.get(field):
                    task[field] = absolute(execution_path.parent, task[field])
            modality, source = input_modality(task, execution_path.parent, plan=plan)
            task.update(input_modality=modality, input_modality_source=source)
            directory = Path(task["directory"]) if task.get("directory") else None
            note = directory / "note.original.md" if directory else None
            request = read_optional(directory / "request.json") if directory else {}
            request_url = urlsplit(request.get("video_url") or "")
            request_video = request_url.path.rstrip("/").split("/")[-1]
            identity_matches = bool(task.get("task_id") and request.get("task_id") == task["task_id"]
                                    and request_url.hostname in {"www.bilibili.com", "bilibili.com", "m.bilibili.com"}
                                    and request_video == task["bvid"] and request.get("model_name") == task.get("model_name")
                                    and request.get("provider_id") == task.get("provider_id"))
            task["request_identity_matches"] = identity_matches
            task["note_verified"] = bool(identity_matches and task["state"] == "SUCCESS" and note and note.is_file()
                                         and note.read_text(encoding="utf-8").strip())
            task["note_path"] = str(note) if task["note_verified"] else None
            failure_path = directory / "failure_summary.json" if directory else None
            failure = read_optional(failure_path) if failure_path else {}
            if failure and identity_matches and failure.get("task_id") == task["task_id"]:
                task["failure_summary_path"] = str(failure_path)
                task["failure_details"] = {k: failure[k] for k in ("http_status", "error_type", "error_code", "message") if k in failure}
                task["partial_progress"] = {k: failure[k] for k in ("completed_source_windows", "planned_source_windows", "missing_nominal_start_seconds", "remaining_window_indices_zero_based", "final_merged_note_created") if k in failure}
                partial = Path(absolute(directory, failure.get("partial_notes"))) if failure.get("partial_notes") else None
                task["partial_note_path"] = str(partial) if partial and partial.is_file() and partial.stat().st_size else None
            identity = ("task", str(task["task_id"])) if task.get("task_id") else (str(execution_path), *key, task.get("model_name"))
            if identity not in seen:
                seen.add(identity)
                tasks.append(task)
                run_tasks.append(task)
        runs.append({"run_id": reference["run_id"], "comparison_mode": "independent_videos",
                     "plan_path": str(plan_path) if plan_path.exists() else None,
                     "execution_path": str(execution_path) if execution_path.exists() else None,
                     "state": execution.get("state") or execution.get("status") or "not_started",
                     "quality_report": absolute(batch, reference.get("quality_report")),
                     "audits": [{"label": item["label"], "path": absolute(batch, item["path"])} for item in reference.get("audits", [])],
                     "issues": issues, "summary": execution_totals(run_tasks, require_note=True)})
    return runs, tasks


def library_continuations(batch, references, http_tasks):
    """Verify independently archived continuations without inventing HTTP tasks."""
    sources = {str(t["task_id"]): t for t in http_tasks if t.get("task_id")}
    records, seen = [], set()
    for run in references:
        allowed = {(str(x["uid"]), x["bvid"]) for x in run["authorized_videos"]}
        for reference in run.get("continuations", []):
            expected = (str(reference["uid"]), reference["bvid"])
            if expected not in allowed:
                continue
            manifest_path = Path(absolute(batch, reference["manifest_path"]))
            if str(manifest_path) in seen:
                continue
            seen.add(str(manifest_path))
            data = read_optional(manifest_path)
            source = sources.get(str(data.get("source_task_id")), {})
            identity_ok = bool(data.get("execution_kind") == "library_continuation"
                               and (str(data.get("uid")), data.get("bvid")) == expected
                               and (source.get("uid"), source.get("bvid")) == expected
                               and source.get("state") == "FAILED"
                               and data.get("source_model") == source.get("model_name")
                               and data.get("continuation_model") == reference["continuation_model"]
                               and data.get("merge_model") == reference["merge_model"])
            reused = data.get("reused_source_window_indices") or []
            continued = data.get("continued_source_window_indices") or []
            planned = data.get("planned_source_windows")
            source_count = source.get("source_chunk_count")
            source_parts_path = source.get("long_video_parts")
            if not source_parts_path and source.get("directory"):
                source_parts_path = str(Path(source["directory"]) / "long_video_parts.original.json")
            source_parts = read_optional(source_parts_path) if source_parts_path else {}
            source_chunks = source_parts.get("chunks")
            parts_count = len(source_chunks) if isinstance(source_chunks, list) else None
            if type(source_count) is not int:
                source_count = parts_count
            source_count_ok = bool(type(source_count) is int and source_count > 0 and source_count == planned
                                   and (parts_count is None or parts_count == planned))
            coverage_ok = bool(isinstance(reused, list) and isinstance(continued, list)
                               and type(planned) is int and planned > 0
                               and source_count_ok
                               and all(type(i) is int for i in reused + continued)
                               and len(reused + continued) == planned
                               and set(reused).isdisjoint(continued)
                               and set(reused + continued) == set(range(planned)))
            provenance = data.get("window_model_provenance") or []
            verified_indices = set()
            provenance_ok = bool(coverage_ok and isinstance(provenance, list) and len(provenance) == planned)
            for item in provenance if isinstance(provenance, list) else []:
                index = item.get("index")
                if not coverage_ok or type(index) is not int or index not in range(planned) or index in verified_indices:
                    provenance_ok = False
                    continue
                expected_model = data.get("source_model") if index in reused else data.get("continuation_model")
                path = Path(absolute(manifest_path.parent, item["path"])) if item.get("path") else None
                if item.get("model_name") != expected_model or not path or not path.is_file():
                    provenance_ok = False
                    continue
                content = path.read_bytes()
                if not content.strip() or hashlib.sha256(content).hexdigest() != item.get("sha256"):
                    provenance_ok = False
                    continue
                verified_indices.add(index)
            provenance_ok = bool(provenance_ok and verified_indices == set(range(planned))) if type(planned) is int else False
            note_path = Path(absolute(manifest_path.parent, data["final_note_path"])) if data.get("final_note_path") else None
            artifact_ok = False
            if identity_ok and coverage_ok and provenance_ok and data.get("state") == "SUCCESS" and data.get("final_merge_complete") is True and note_path and note_path.is_file():
                content = note_path.read_bytes()
                artifact_ok = bool(content.strip() and hashlib.sha256(content).hexdigest() == data.get("final_note_sha256"))
            records.append({"run_id": data.get("run_id") or manifest_path.stem, "execution_kind": "library_continuation",
                "uid": expected[0], "bvid": expected[1], "state": data.get("state", "NOT_STARTED"),
                "manifest_path": str(manifest_path) if manifest_path.exists() else None,
                "recorded": bool(data), "source_task_id": data.get("source_task_id"),
                "source_model": data.get("source_model"), "continuation_model": data.get("continuation_model") or reference["continuation_model"],
                "merge_model": data.get("merge_model") or reference["merge_model"],
                "reused_source_window_indices": reused, "continued_source_window_indices": continued,
                "planned_source_windows": planned, "final_merge_complete": data.get("final_merge_complete", False),
                "identity_verified": identity_ok, "source_window_total": source_count, "source_count_verified": source_count_ok,
                "window_coverage_verified": coverage_ok, "window_provenance_verified": provenance_ok,
                "verified_window_indices": sorted(verified_indices), "note_verified": artifact_ok,
                "final_note_path": str(note_path) if artifact_ok else None, "final_note_sha256": data.get("final_note_sha256"),
                "window_model_provenance": provenance,
                "model_attribution": "mixed_source_windows_and_separate_merge", "bilinote_http_post_count": 0})
    summary = {"planned_runs": len(records), "recorded_library_runs": sum(r["recorded"] for r in records),
               "completed_merged_notes": sum(r["note_verified"] for r in records),
               "failed_library_runs": sum(str(r["state"]).startswith("FAILED") for r in records),
               "bilinote_http_post_count": 0,
               "states": dict(Counter(r["state"] for r in records))}
    return records, summary


def selection_status(item):
    selection = item.get("selection") or {}
    reason = selection.get("reason", "")
    return "uncertain_keep_review" if "待字幕" in reason or "uncertain_keep_review" in {selection.get("relevance_status"), selection.get("review_status")} else "keep"


def dynamic_record(root, item):
    content = item.get("content", {})
    stored = read_optional(root / content["record_path"]) if content.get("record_path") else {}
    metadata = item.get("metadata") or stored.get("metadata", {})
    full = item.get("full_body") or {}
    snapshots = item.get("snapshot") or {}
    snap_path = absolute(root, snapshots.get("snapshot_path"))
    snap = read_optional(snap_path) if snap_path else {}
    images = {}
    for image in item.get("images", []) + full.get("images", []):
        if image.get("image_path"):
            images[image["image_path"]] = {**image, "image_path": absolute(root, image["image_path"])}
    analyses = sorted((root / "dynamics" / str(item["id"]) / "image_analysis").glob("*.json"))
    original = content.get("original_text_path") or stored.get("original_text_path")
    return {"dynamic_id": str(item["id"]), "title": metadata.get("title") or "（无标题）",
            "url": metadata.get("url"), "published_at": metadata.get("published_at"),
            "collected_at": item.get("observed_at") or content.get("first_seen_at") or stored.get("first_seen_at"),
            "capture_state": item.get("capture_state"), "content_completeness": metadata.get("content_completeness"),
            "record_path": absolute(root, content.get("record_path")), "raw_path": absolute(root, content.get("raw_path")),
            "original_text_path": absolute(root, original),
            "full_body_path": absolute(root, full.get("content", {}).get("original_text_path")),
            "full_body_record_path": absolute(root, full.get("content", {}).get("record_path")),
            "full_body_collected_at": full.get("content", {}).get("first_seen_at"),
            "full_body_issues": full.get("issues", []), "images": list(images.values()),
            "image_analysis_paths": [str(p.resolve()) for p in analyses],
            "snapshot_path": snap_path, "sampled_at": snap.get("sampled_at"),
            "comment_counts": dict(Counter(m.get("sort") for m in snap.get("comment_memberships", []))),
            "comment_status": snap.get("comment_status") or item.get("comment_status", {}),
            "comment_ids": sorted({str(m["comment_id"]) for m in snap.get("comment_memberships", [])}),
            "metrics": snap.get("metrics", {}), "availability": snap.get("availability"),
            "issues": item.get("capture_issues", []), "selection": item.get("selection", {}),
            "relevance_status": selection_status(item)}


def video_candidates(root, discovery, capture):
    """Union upload inventory and feed. Explicit exclusion wins only if no keep."""
    by_bvid = {}
    decisions = {str(x.get("dynamic_id", x.get("id"))): "exclude" for x in capture.get("excluded", [])}
    decisions.update({str(x.get("dynamic_id", x.get("id"))): "pending" for x in capture.get("pending_review", [])})
    decisions.update({str(x["id"]): selection_status(x) for x in capture.get("records", [])})
    for item in discovery.get("video_inventory", {}).get("items", []):
        bvid = item.get("bvid")
        if not bvid:
            continue
        raw = item.get("raw") or {}
        by_bvid[bvid] = {"bvid": bvid, "title": item.get("title"), "published_at": item.get("published_at"),
            "duration_seconds": seconds(item.get("duration_text") or raw.get("length")),
            "charging_exclusive": bool(raw.get("is_charging_arc") or raw.get("is_pay")),
            "sources": ["video_inventory"], "dynamic_ids": [], "dynamic_decisions": []}
    for item in discovery.get("items", []):
        archive = item.get("archive") or {}
        metadata = item.get("metadata") or {}
        bvid = archive.get("bvid") or metadata.get("referenced_video_id")
        if not bvid:
            continue
        candidate = by_bvid.setdefault(bvid, {"bvid": bvid, "title": archive.get("title") or metadata.get("title"),
            "published_at": metadata.get("published_at"), "duration_seconds": seconds(archive.get("duration_text") or archive.get("duration")),
            "charging_exclusive": bool(item.get("upower_common") or item.get("blocked")),
            "sources": [], "dynamic_ids": [], "dynamic_decisions": []})
        if "dynamic_feed" not in candidate["sources"]:
            candidate["sources"].append("dynamic_feed")
        candidate["dynamic_ids"].append(str(item["id"]))
        candidate["dynamic_decisions"].append(decisions.get(str(item["id"]), "unreviewed"))
    for item in capture.get("additional_videos", []):
        bvid = item.get("video_id")
        if not bvid:
            continue
        metadata = item.get("metadata") or {}
        candidate = by_bvid.setdefault(bvid, {"bvid": bvid, "title": metadata.get("title"), "published_at": metadata.get("published_at"),
            "duration_seconds": metadata.get("duration_seconds"), "charging_exclusive": False,
            "sources": ["additional_videos"], "dynamic_ids": [], "dynamic_decisions": []})
        candidate["inventory_relevance_decision"] = item.get("relevance_decision")
        candidate["inventory_relevance_reason"] = item.get("relevance_reason")
        candidate["content_paths"] = {key: absolute(root, value) for key, value in item.get("content", {}).items() if key.endswith("_path")}
    # Feed cards can omit paid-access flags. The already saved detail record is
    # stronger evidence; reading it must never mutate original records.
    for item in capture.get("records", []):
        record_path = (item.get("video") or {}).get("record_path")
        stored = read_optional(root / record_path) if record_path else {}
        candidate = by_bvid.get(stored.get("content_id"))
        if candidate is not None:
            access = stored.get("metadata", {}).get("source_access", {})
            candidate["source_access"] = access
            candidate["source_access_record_path"] = absolute(root, record_path)
            if isinstance(access.get("is_upower_exclusive"), bool):
                candidate["charging_exclusive"] = access["is_upower_exclusive"]
    for candidate in by_bvid.values():
        ds = candidate["dynamic_decisions"]
        explicit = candidate.get("inventory_relevance_decision")
        candidate["excluded"] = explicit == "exclude" or (bool(ds) and all(x == "exclude" for x in ds) and explicit != "keep")
        candidate["relevance_status"] = "excluded" if candidate["excluded"] else ("selected" if "keep" in ds or explicit == "keep" else ("uncertain_keep_review" if "uncertain_keep_review" in ds else "needs_review"))
        candidate["url"] = "https://www.bilibili.com/video/" + candidate["bvid"]
        candidate["saved_note_paths"] = [str(p.resolve()) for p in sorted((root / "videos" / candidate["bvid"] / "notes").glob("*/note.original.md"))]
    return list(by_bvid.values())


def assemble(data_root, run_id):
    data_root = Path(data_root).resolve()
    batch = data_root / "batches" / run_id
    manifest = read_json(batch / "batch_manifest.json")
    display_notes = (manifest.get("raw_capture") or {}).get("display_notes", [])
    display_notes = [note for note in display_notes if isinstance(note, str) and note.strip()] if isinstance(display_notes, list) else []
    discovery_summary = read_json(batch / "discovery_summary.json")
    allowed = set(manifest.get("authorized_account_uids", [str(x["uid"]) for x in discovery_summary]))
    rounds, tasks = comparison_runs(batch)
    long_runs, long_tasks = authorized_long_video_runs(batch, manifest.get("authorized_long_video_runs", []))
    continuations, continuation_summary = library_continuations(batch, manifest.get("authorized_long_video_runs", []), long_tasks)
    quality = quality_reviews(batch, tasks)
    assigned = defaultdict(list)
    for item in tasks:
        assigned[(str(item["uid"]), item["bvid"])].append(item)
    long_assigned = defaultdict(list)
    for item in long_tasks:
        long_assigned[(item["uid"], item["bvid"])].append(item)
    continued_videos = defaultdict(list)
    for item in continuations:
        continued_videos[(item["uid"], item["bvid"])].append(item)
    accounts, videos, excluded_videos, comments, image_hashes, analyzed_hashes = [], [], [], set(), set(), set()
    for source in discovery_summary:
        uid = str(source["uid"])
        if uid not in allowed:
            continue
        root = data_root / uid
        run = root / "runs" / run_id
        discovery = read_optional(run / "discovery.json")
        capture = read_optional(run / "capture_manifest.json")
        records = [dynamic_record(root, item) for item in capture.get("records", [])]
        image_index_path = run / "image_analysis_index.json"
        image_index = read_optional(image_index_path)
        image_analyses = defaultdict(list)
        for item in image_index.get("items", []):
            path = root / item["analysis_path"]
            image_analyses[str(item["dynamic_id"])].append(str(path.resolve()))
            analysis = read_optional(path)
            image_sha = analysis.get("image_ref", {}).get("image_sha256")
            if image_sha:
                analyzed_hashes.add(image_sha)
        if image_index_path.exists():
            for record in records:
                record["image_analysis_paths"] = image_analyses.get(record["dynamic_id"], [])
        for record in records:
            comments.update(record["comment_ids"])
            image_hashes.update(i.get("image_sha256", i["image_path"]) for i in record["images"])
        account_videos = video_candidates(root, discovery, capture)
        for video in account_videos:
            video.update(uid=uid, nickname=source["nickname"], model_outcomes=assigned.get((uid, video["bvid"]), []))
            video["authorized_long_video_outcomes"] = long_assigned.get((uid, video["bvid"]), [])
            video["library_continuations"] = continued_videos.get((uid, video["bvid"]), [])
            if video["excluded"]:
                excluded_videos.append(video)
                continue
            if video["model_outcomes"]:
                video["queue_state"] = "comparison_recorded_no_auto_retry"
            elif video["authorized_long_video_outcomes"] or video["library_continuations"]:
                video["queue_state"] = ("completed_authorized_long_video" if any(t["note_verified"] for t in video["authorized_long_video_outcomes"] + video["library_continuations"])
                                        else "authorized_long_video_pending")
            elif video["saved_note_paths"]:
                video["queue_state"] = "reuse_saved_notes"
            elif video["relevance_status"] == "uncertain_keep_review":
                video["queue_state"] = "uncertain_keep_review"
            elif video["relevance_status"] == "needs_review":
                video["queue_state"] = "pending_relevance_review"
            elif video["duration_seconds"] is None:
                video["queue_state"] = "deferred_unknown_duration"
            elif video["duration_seconds"] > 2400:
                video["queue_state"] = "deferred_long_video"
            else:
                video["queue_state"] = "pending_comparison_budget_exhausted"
            videos.append(video)
        accounts.append({"uid": uid, "nickname": source["nickname"], "discovery_status": discovery.get("status", "missing"),
            "discovered_dynamic_count": len(discovery.get("items", [])), "capture_status": capture.get("status", "missing"),
            "capture_counts": capture.get("counts", {}), "records": records, "excluded": capture.get("excluded", []),
            "pending_review": capture.get("pending_review", []), "failures": capture.get("failures", []),
            "additional_videos": [v for v in account_videos if v.get("content_paths")],
            "image_analysis_index_path": str(image_index_path.resolve()) if image_index_path.exists() else None,
            "image_analysis_associations": len(image_index.get("items", [])),
            "unreviewed_ids": capture.get("unreviewed_ids", []), "video_union_count": len(account_videos),
            "manifest_path": str((run / "capture_manifest.json").resolve()), "discovery_path": str((run / "discovery.json").resolve())})
    pending = [x for x in videos if x["queue_state"] not in {"comparison_recorded_no_auto_retry", "reuse_saved_notes", "completed_authorized_long_video"}]
    counts = {"accounts": len(accounts), "discovered_dynamics": sum(x["discovered_dynamic_count"] for x in accounts),
        "active_dynamic_records": sum(len(x["records"]) for x in accounts),
        "excluded_dynamics": sum(len(x["excluded"]) for x in accounts),
        "pending_dynamic_review": sum(len(x["pending_review"]) for x in accounts),
        "capture_failures": sum(len(x["failures"]) for x in accounts),
        "image_associations": sum(len(r["images"]) for a in accounts for r in a["records"]),
        "unique_image_sha256": len(image_hashes), "unique_comments": len(comments),
        "image_analysis_associations": sum(a["image_analysis_associations"] for a in accounts),
        "unique_analyzed_image_sha256": len(analyzed_hashes),
        "comment_memberships": sum(sum(r["comment_counts"].values()) for a in accounts for r in a["records"]),
        "reused_comment_memberships": sum(sum(r["comment_counts"].values()) for a in accounts for r in a["records"] if str(r.get("capture_state", "")).startswith("reused")),
        "new_comment_memberships": sum(sum(r["comment_counts"].values()) for a in accounts for r in a["records"] if not str(r.get("capture_state", "")).startswith("reused")),
        "video_inventory_union": len(videos)+len(excluded_videos), "excluded_videos": len(excluded_videos),
        "pending_videos": len(pending), "reused_note_videos": sum(x["queue_state"] == "reuse_saved_notes" for x in videos),
        "completed_authorized_long_videos": sum(x["queue_state"] == "completed_authorized_long_video" for x in videos),
        "uncertain_keep_review_videos": sum(x["relevance_status"] == "uncertain_keep_review" for x in videos),
        "video_task_states": dict(Counter(x.get("state", "UNKNOWN") for x in tasks)),
        "video_task_states_by_modality": {mode: dict(Counter(x.get("state", "UNKNOWN") for x in tasks if x["input_modality"] == mode))
                                          for mode in sorted({x["input_modality"] for x in tasks})},
        "quality_review_count": len(quality.get("reviews", []))}
    long_summary = execution_totals(long_tasks, require_note=True)
    combined_summary = execution_totals(tasks + long_tasks)
    # A reported SUCCESS without its matching saved note is not a completed
    # independent output. Preserve the reported state but do not count a note.
    combined_summary["successful_notes"] -= sum(t.get("state") == "SUCCESS" and not t["note_verified"] for t in long_tasks)
    policies = {}
    for comparison in rounds:
        policies.update(comparison["model_policy"])
    states = {x["state"] for x in rounds}
    return {"schema_version": "bilibili-batch-readable-report/0.1.0", "generated_at": now(), "run_id": run_id,
        "window": manifest["window"], "counts": counts, "accounts": accounts, "videos": videos,
        "excluded_videos": excluded_videos, "pending_videos": pending,
        "execution_state": next(iter(states)) if len(states) == 1 else ("multiple_rounds" if states else None),
        "comparison_group_duration": rounds[0]["group_human_duration"] if len(rounds) == 1 else "见各轮记录",
        "comparison_rounds": rounds, "model_results": model_results(tasks), "model_outcomes": tasks,
        "authorized_long_video_runs": long_runs, "authorized_long_video_outcomes": long_tasks,
        "authorized_long_video_summary": long_summary, "combined_video_execution_summary": combined_summary,
        "library_continuations": continuations, "library_continuation_summary": continuation_summary,
        "historical_video_execution_summary": manifest.get("video_execution_summary", {}),
        "followup_comparison_round4": manifest.get("followup_comparison_round4", {}),
        "asr_evaluation": manifest.get("asr_evaluation", {}),
        "model_policy": policies,
        "quality_reviews": quality, "batch_path": str(batch), "raw_capture_display_notes": display_notes,
        "limitations": ["采集仅记录实际可见内容；历史评论采样不补造。", "已保存的旧快照保留原采样时间；评论接口缺失或风控不表示零评论。",
                         "扩展正文为字面文本投影；原格式、图片位置及不支持元素以保存的原始数据为准。",
                         "视频失败与未执行独立记录，本报告不会自动重试；图片分析与笔记不覆盖原始内容。"]}


def render_account(account):
    lines = [f"# {account['nickname']}（UID {account['uid']}）", "", link(account["manifest_path"], "采集清单") + " · " + link(account["discovery_path"], "发现证据") + (" · " + link(account["image_analysis_index_path"], "图像分析索引") if account["image_analysis_index_path"] else ""), "",
             "正文链接指向保存的原文；图片与分析分别列出。快照采样时间可能早于本轮，旧证据保持原时间。", ""]
    for record in account["records"]:
        lines += [f"## {escape(record['title'])} · {record['dynamic_id']}", "",
                  f"发布：{record['published_at']}；采集：{record['collected_at']}；状态：{record['capture_state']}。", "",
                  " · ".join([link(record["original_text_path"], "原文"), link(record["record_path"], "结构化记录"), link(record["raw_path"], "原始数据")]) +
                  (f" · [原网页]({record['url']})" if record["url"] else ""), ""]
        if record["relevance_status"] == "uncertain_keep_review":
            lines += ["相关性：暂保留原始内容，市场相关性待复核；笔记生成状态不改变此判断。", ""]
        if record["full_body_path"]:
            lines += [link(record["full_body_path"], "扩展正文（字面文本）") + " · " + link(record["full_body_record_path"], "扩展正文来源及格式限制") + f"；采集：{record['full_body_collected_at']}。", ""]
        if record["images"]:
            lines += ["原图：" + " · ".join(link(x["image_path"], f"图 {i+1}") for i, x in enumerate(record["images"])), ""]
            lines += ["图片分析：" + (" · ".join(link(p, f"分析 {i+1}") for i, p in enumerate(record["image_analysis_paths"])) or "尚未保存分析"), ""]
        counts = record["comment_counts"]
        lines += [link(record["snapshot_path"], "评论与互动快照") + f"；采样：{record['sampled_at']}；热门 {counts.get('hot',0)} 席，最新 {counts.get('latest',0)} 席；评论接口状态：{escape(record['comment_status'])}。", ""]
        if record["issues"]:
            lines += ["采集限制：" + "；".join(escape(x.get("stage", "") + ": " + x.get("error_type", "")) for x in record["issues"]), ""]
    if account["excluded"] or account["pending_review"] or account["failures"]:
        lines += ["## 排除、待确认与失败", ""]
        for name in ("excluded", "pending_review", "failures"):
            for item in account[name]:
                lines += [f"- {name} · {item.get('dynamic_id',item.get('id'))}：{escape(item.get('reason') or item.get('detail') or item.get('error_type'))}"]
    if account["additional_videos"]:
        lines += ["", "## 仅独立视频列表出现的补充记录", ""]
        for video in account["additional_videos"]:
            paths = video["content_paths"]
            lines += [f"- {escape(video['title'])} · {video['bvid']}：" + link(paths.get("original_text_path"), "原始描述") + " · " + link(paths.get("record_path"), "结构化元数据") + "；相关性：" + video["relevance_status"]]
    return "\n".join(lines) + "\n"


def render_authorized_long(report):
    if not report["authorized_long_video_runs"]:
        return []
    lines = ["", "## 独立授权长视频", "",
             "不同视频分别使用指定模型各运行一次，不是同组模型比较；不纳入前三视频的模型评分或平均值。仅 SUCCESS 且匹配任务的笔记已保存才移出待办。", "",
             "| 视频 | 模型 | 输入模式 | 状态 | 市场相关性 | 充电专属 | 笔记或错误 |",
             "| --- | --- | --- | --- | --- | --- | --- |"]
    videos = {(v["uid"], v["bvid"]): v for v in report["videos"]}
    for task in report["authorized_long_video_outcomes"]:
        video = videos.get((task["uid"], task["bvid"]), {})
        artifacts = [link(task["note_path"], "完整笔记")] if task.get("note_path") else []
        if task.get("partial_note_path"):
            artifacts.append(link(task["partial_note_path"], "部分笔记（未完成）"))
        error_path = task.get("failure_summary_path") or task.get("failure_response")
        if error_path:
            artifacts.append(link(error_path, "错误证据"))
        status = task["state"] + ("（笔记未核验）" if task["state"] == "SUCCESS" and not task["note_verified"] else "")
        lines += [f"| {escape(video.get('nickname', task['uid']))} · {task['bvid']} | {escape(task.get('model_name', '待执行计划'))} | {MODALITY_LABELS[task['input_modality']]} | {escape(status)} | {escape(video.get('relevance_status', '未记录'))} | {'是' if video.get('charging_exclusive') else '否'} | {' · '.join(artifacts) or '尚无结果'} |"]
    for task in report["authorized_long_video_outcomes"]:
        failure, progress = task.get("failure_details", {}), task.get("partial_progress", {})
        if failure:
            lines += ["", f"- {task['bvid']}：HTTP {escape(failure.get('http_status'))} / {escape(failure.get('error_code') or failure.get('error_type'))}；{escape(failure.get('message'))}"]
        if progress:
            finished_elsewhere = any(r["note_verified"] and r["uid"] == task["uid"] and r["bvid"] == task["bvid"] for r in report["library_continuations"])
            lines += [f"  已保存 {progress.get('completed_source_windows', '未记录')} / {progress.get('planned_source_windows', '未记录')} 个来源窗口；该原任务及部分笔记不计完整成功。" + ("完整视频已由下方独立续跑完成，原失败保留。" if finished_elsewhere else "视频仍在待办。") +
                      (f"首个未完成窗口名义起点 {duration(progress['missing_nominal_start_seconds'])}。" if progress.get("missing_nominal_start_seconds") is not None else "")]
    if report["library_continuations"]:
        lines += ["", "### 独立库调用续跑（不计新 BiliNote HTTP 提交）", "",
                  "原失败任务保留；仅复用已存窗口并续跑剩余窗口。最终笔记具有混合模型来源，不能整篇归为任一分段模型。", "",
                  "| 视频 | 续跑状态 | 复用窗口模型 | 新窗口模型 | 合并模型 | 完整笔记 | 审计 |",
                  "| --- | --- | --- | --- | --- | --- | --- |"]
        for continuation in report["library_continuations"]:
            state = continuation["state"] + ("（完整归档未核验）" if continuation["state"] == "SUCCESS" and not continuation["note_verified"] else "")
            lines += [f"| {continuation['bvid']} | {escape(state)} | {escape(continuation['source_model'])} · {len(continuation['reused_source_window_indices'])}窗 | {escape(continuation['continuation_model'])} · {len(continuation['continued_source_window_indices'])}窗 | {escape(continuation['merge_model'])} | {link(continuation['final_note_path'], '混合来源完整笔记') if continuation['note_verified'] else '尚未完整归档'} | {link(continuation['manifest_path'], '续跑来源与调用审计')} |"]
    for run in report["authorized_long_video_runs"]:
        lines += ["", escape(run["run_id"]) + "：" + link(run["plan_path"], "独立计划") + " · " + link(run["execution_path"], "执行审计")]
        if run.get("quality_report") and Path(run["quality_report"]).is_file():
            lines += [link(run["quality_report"], "独立长视频评价（不并入同组评分）")]
        for audit in run.get("audits", []):
            if Path(audit["path"]).is_file():
                lines += [link(audit["path"], audit["label"])]
    total = report["authorized_long_video_summary"]
    combined = report["combined_video_execution_summary"]
    continuation_total = report["library_continuation_summary"]
    lines += ["", f"独立长视频原 BiliNote HTTP 任务：已提交 {total['submitted_bilinote_tasks']} 次、已核验笔记 {total['successful_notes']} 篇、失败 {total['failed_tasks']} 次。",
              f"库调用续跑：已记录 {continuation_total['recorded_library_runs']} 次，已核验完整合并笔记 {continuation_total['completed_merged_notes']} 篇；这些不计新 BiliNote HTTP 提交。",
              f"授权长视频最终完成 {report['counts']['completed_authorized_long_videos']} 个（按视频去重，包含已核验续跑）。",
              f"合并 BiliNote HTTP 任务统计（仅计数，不合并评分）：已提交 {combined['submitted_bilinote_tasks']} 次、成功笔记 {combined['successful_notes']} 篇、失败 {combined['failed_tasks']} 次；未提交槽 {combined['unsubmitted_assignments']} 个。"]
    return lines


def render_preserved_evidence(report):
    batch = Path(report["batch_path"])
    lines = []
    historical = report["historical_video_execution_summary"]
    if historical:
        lines += ["", "## 原同组比较审计（保留）", "",
                  f"原同组三视频：已提交 {historical.get('submitted_bilinote_tasks', '未记录')} 次、成功 {historical.get('successful_notes', '未记录')} 篇、失败 {historical.get('failed_tasks', '未记录')} 次；未提交槽 {historical.get('unsubmitted_assignments', '未记录')} 个。独立授权长视频不改变这些历史数值。"]
        for key, label in (("validation", "原同组最终输入与任务审计"), ("prior_validation", "前三轮视频审计（历史）")):
            path = absolute(batch, historical.get(key))
            if path and Path(path).is_file():
                lines += ["", link(path, label)]
        lines += ["", "输入校验为本地归档与离线重建证据，不是云端收据。"]
    followup = report["followup_comparison_round4"]
    availability = absolute(batch, followup.get("availability_evidence"))
    if availability and Path(availability).is_file():
        lines += ["", link(availability, "第四轮供应商模型查询与精确ID映射") + "；未提供而未提交的模型：" + "、".join(followup.get("unavailable_models", [])) + "。"]
    asr = report["asr_evaluation"]
    if asr:
        lines += ["", "## 本地 ASR 评估", "",
                  f"评估状态：{escape(asr.get('status'))}；本地后备模型：{escape(asr.get('default_model_after', '未记录'))}。原比较输入为B站平台字幕，ASR试验未混入同组评分；缓存和平台字幕优先策略保持。"]
        for key, label in (("report", "tiny / small / medium 对照与最终选择"), ("configuration_switch_audit", "ASR配置切换审计")):
            path = absolute(batch, asr.get(key))
            if path and Path(path).is_file():
                lines += ["", link(path, label)]
    return lines


def render(data_root, run_id):
    report = assemble(data_root, run_id)
    batch = Path(report["batch_path"])
    reports = batch / "reports"
    for account in report["accounts"]:
        write_atomic(reports / f"{account['uid']}.md", render_account(account).encode("utf-8"))
    write_json(batch / "summary.json", report)
    queue = {"schema_version": report["schema_version"], "generated_at": report["generated_at"], "run_id": run_id,
        "items": report["pending_videos"], "reused": [x for x in report["videos"] if x["queue_state"] == "reuse_saved_notes"],
        "comparisons": [x for x in report["videos"] if x["model_outcomes"]], "excluded": report["excluded_videos"],
        "comparison_rounds": report["comparison_rounds"],
        "authorized_long_videos": [x for x in report["videos"] if x["authorized_long_video_outcomes"]],
        "authorized_long_video_runs": report["authorized_long_video_runs"],
        "authorized_long_video_summary": report["authorized_long_video_summary"],
        "combined_video_execution_summary": report["combined_video_execution_summary"],
        "library_continuations": report["library_continuations"],
        "library_continuation_summary": report["library_continuation_summary"],
        "automatic_retry": False, "long_video_cutoff_seconds": 2400}
    write_json(batch / "pending_videos.json", queue)
    qlines = ["# 视频待完成与执行记录", "", "未列入比较组的视频保持待办；比较失败按模型保留，不自动重跑。超过 40 分钟默认暂缓；明确授权的个别长视频独立记录。", "",
              "| 作者 | 视频 | 时长 | 状态 | 市场相关性 | 充电专属 |", "| --- | --- | --- | --- | --- | --- |"]
    for video in report["videos"]:
        qlines += [f"| {escape(video['nickname'])} | [{escape(video['title'])}]({video['url']}) · {video['bvid']} | {duration(video['duration_seconds'])} | {QUEUE_LABELS[video['queue_state']]} | {video['relevance_status']} | {'是' if video['charging_exclusive'] else '否'} |"]
    if queue["reused"]:
        qlines += ["", "## 复用的已有笔记", ""]
        for video in queue["reused"]:
            qlines += [f"- {escape(video['title'])} · {video['bvid']}：" + " · ".join(link(p,Path(p).parent.name) for p in video["saved_note_paths"])]
    qlines += ["", "## 比较模型执行记录", ""]
    for video in queue["comparisons"]:
        qlines += [f"### {escape(video['title'])} · {video['bvid']}", ""]
        for task in video["model_outcomes"]:
            directory = Path(task["directory"]) if task.get("directory") else None
            artifact = directory / "note.original.md" if directory and task["state"] == "SUCCESS" else (Path(task["failure_response"]) if task.get("failure_response") else None)
            qlines += [f"- {escape(task['round_id'])} · {escape(task['model_name'])} · {MODALITY_LABELS[task['input_modality']]}：{task['state']}" +
                       (f" · task_id={task['task_id']}" if task.get("task_id") else " · 未提交") +
                       (" · " + link(artifact, "结果或错误证据") if artifact else "")]
    qlines += render_authorized_long(report)
    write_atomic(batch / "pending_videos.md", ("\n".join(qlines)+"\n").encode("utf-8"))
    c = report["counts"]
    lines = ["# 七位财经作者 · B站原始信息采集", "", f"发布时间窗口：{report['window']['start']} 至 {report['window']['end']}。报告生成：{report['generated_at']}。", "",
        f"发现 {c['discovered_dynamics']} 条动态，保留 {c['active_dynamic_records']} 条，排除 {c['excluded_dynamics']} 条，待确认 {c['pending_dynamic_review']} 条。保存 {c['image_associations']} 个图片关联、{c['unique_image_sha256']} 张去重原图；已关联图片分析 {c['image_analysis_associations']} 项、覆盖 {c['unique_analyzed_image_sha256']} 张去重图。评论共 {c['comment_memberships']} 个采样席位（{c['unique_comments']} 条去重评论），其中本轮新采 {c['new_comment_memberships']} 席、复用旧快照 {c['reused_comment_memberships']} 席。", "",
        "| 作者 | 发现 | 保留 | 排除 | 待确认 | 采集状态 | 原文、图片、分析与快照 |", "| --- | --- | --- | --- | --- | --- | --- |"]
    for a in report["accounts"]:
        lines += [f"| {escape(a['nickname'])} | {a['discovered_dynamic_count']} | {len(a['records'])} | {len(a['excluded'])} | {len(a['pending_review'])} | {a['capture_status']} | {link(reports/(a['uid']+'.md'),'打开目录')} |"]
    if report["raw_capture_display_notes"]:
        lines += ["", "## 本次采集缺项", ""] + ["- " + escape(note) for note in report["raw_capture_display_notes"]]
    lines += ["", "## 视频笔记与待办", "", f"动态与独立视频列表合并得到 {c['video_inventory_union']} 个 BV；明确排除 {c['excluded_videos']} 个，复用旧笔记 {c['reused_note_videos']} 个，其余待办 {c['pending_videos']} 个。", "",
              link(batch / "pending_videos.md", "视频清单、已生成笔记及逐模型失败记录"), "",
              "各轮保留独立请求与结果；纯文本、视频理解及兼容性重试按实际记录区分。历史失败任务继续展示，不自动重试。", "",
              "| 轮次 | 输入模式 | 比较组时长 | 状态 | 证据 |", "| --- | --- | --- | --- | --- |"]
    for comparison in report["comparison_rounds"]:
        modes = "、".join(MODALITY_LABELS[x] for x in comparison["input_modalities"]) or MODALITY_LABELS["unknown"]
        evidence = link(comparison["plan_path"], "计划") + " · " + link(comparison["execution_path"], "执行审计")
        lines += [f"| {escape(comparison['round_id'])} | {modes} | {comparison['group_human_duration']} | {escape(comparison['state'])} | {evidence} |"]
    lines += ["", "| 轮次 | 模型 | 输入模式 | 已提交任务 | 已记录状态 |", "| --- | --- | --- | --- | --- |"]
    for comparison in report["comparison_rounds"]:
        for model in comparison["model_results"]:
            lines += [f"| {escape(comparison['round_id'])} | {escape(model['model_name'])} | {MODALITY_LABELS[model['input_modality']]} | {model['submitted_tasks']} | {escape(model['states'])} |"]
    lines += ["", "原同组各轮按 task_id 去重后的任务状态：" + escape(c["video_task_states"]) + "。", ""]
    lines += render_authorized_long(report)
    disabled = [model for model, rule in report["model_policy"].items() if rule.get("status") == "disabled_by_user"]
    if disabled:
        lines += ["用户已停用：" + "、".join(disabled) + "。历史失败记录保留，后续不再请求。", ""]
    lines += ["## 主代理已保存的质量评价", "", "以下仅呈现主代理评价文件中已有的评分和结论，本报告不推断或补打分。相同模型与视频的不同输入模式分开列出；历次评价保存在结构化汇总中。", "",
              "| 模型 | 视频 | 输入模式 | 已保存评分 | 主代理结论 |", "| --- | --- | --- | --- | --- |"]
    for review in report["quality_reviews"].get("reviews", []):
        path = absolute(batch, review.get("note_path"))
        lines += [f"| {escape(review.get('model'))} | {link(path,review.get('bvid'))} | {MODALITY_LABELS[review['input_modality']]} | {review.get('overall_mean','未评分')} | {escape(review.get('verdict'))} |"]
    if report["quality_reviews"]["sources"]:
        lines += ["", "完整质检来源：" + " · ".join(link(x["path"], Path(x["path"]).name) for x in report["quality_reviews"]["sources"])]
    for review_path in sorted(batch.glob("MODEL_REVIEW*.md")):
        lines += ["", link(review_path, "主代理人工比较报告：" + review_path.name)]
    lines += render_preserved_evidence(report)
    lines += ["", "## 采集边界", ""] + ["- " + x for x in report["limitations"]]
    for name, label in [("video_comparison_validation.json", "各模型输入一致性与单次提交校验"), ("model_response_diagnostics.json", "模型响应解析失败定位")]:
        if (batch / name).exists():
            lines += ["", link(batch / name, label)]
    lines += ["", link(batch / "summary.json", "结构化汇总") + " · " + link(batch / "batch_manifest.json", "窗口与任务配置"), ""]
    write_atomic(batch / "README.md", "\n".join(lines).encode("utf-8"))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, default=Path("data/raw_kol/bilibili"))
    parser.add_argument("--run-id", default="seven_20261102_7d")
    args = parser.parse_args()
    result = render(args.data_root, args.run_id)
    print({"readme": str(Path(result["batch_path"]) / "README.md"), "counts": result["counts"]})
