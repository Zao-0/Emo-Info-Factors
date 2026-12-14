"""Capture reviewed Bilibili discoveries, retaining prior captures without resampling.

The selection file is an explicit, auditable decision list. This module never
classifies relevance, submits model jobs, reconstructs historical observations,
or bypasses platform access restrictions.
"""
from __future__ import annotations

import argparse
import copy
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from .collector import ApiClient, SourceError, extract_content, metrics_of, normalize_comment, now, timestamp, write_json
from .storage import RawKolStore, SCHEMA_PATH

VERSION = "finml.bilibili_selected_capture/0.1.0"


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def relative(root, path):
    resolved = Path(path).resolve()
    if not resolved.is_relative_to(root):
        raise ValueError("source reference leaves author root")
    return resolved.relative_to(root).as_posix()


def load_decisions(path, uid):
    selection = read(path)
    if str(selection.get("author_uid", selection.get("uid"))) != uid:
        raise ValueError("selection UID does not match capture UID")
    decisions = {}
    for item in selection.get("items", []):
        cid = str(item.get("dynamic_id", item.get("id", "")))
        if not cid.isdigit() or cid in decisions:
            raise ValueError("duplicate or invalid selection dynamic ID")
        decision = item.get("decision")
        if decision not in {"keep", "exclude", "pending"}:
            raise ValueError("selection decision must be keep, exclude or pending")
        if not isinstance(item.get("reason"), str) or not item["reason"].strip():
            raise ValueError("each relevance decision must have a recorded reason")
        decisions[cid] = {**item, "dynamic_id": cid}
    return selection, decisions


def prior_entries(root, current_run):
    """Prefer each prior run's current index, never count all old revisions."""
    indexed = {}
    paths = list((root / "runs").glob("*/run_manifest.json")) + list((root / "runs").glob("*/capture_manifest.json"))
    for path in sorted(paths, key=lambda p: p.stat().st_mtime):
        if path.parent == current_run:
            continue
        document = read(path)
        for entry in document.get("records", []):
            cid = str(entry.get("id", ""))
            if not cid or not entry.get("content", {}).get("record_path"):
                continue
            reference = root / entry["content"]["record_path"]
            relative(root, reference)
            if reference.exists():
                indexed[cid] = {**copy.deepcopy(entry), "reused_from_manifest": relative(root, path)}
    return indexed


def find_video_reference(item):
    """Read actual source BVID fields/links; never synthesize an ID from a title."""
    major = item.get("modules", {}).get("module_dynamic", {}).get("major") or {}
    values = []
    for key in ("archive", "upower_common", "blocked"):
        block = major.get(key)
        if isinstance(block, dict):
            values.extend([block.get("bvid"), block.get("jump_url"), block.get("url")])
    values.extend([item.get("basic", {}).get("jump_url")])
    for value in values:
        if isinstance(value, str):
            match = re.search(r"(?<![A-Za-z0-9])(BV[0-9A-Za-z]{10})(?![A-Za-z0-9])", value)
            if match:
                return {"bvid": match.group(1)}
    basic = item.get("basic") or {}
    if basic.get("comment_type") == 1 and str(basic.get("comment_id_str", "")).isdigit():
        return {"aid": str(basic["comment_id_str"])}
    return None


def source_metadata(item):
    metadata, text, pictures, archive = extract_content(item)
    major = item.get("modules", {}).get("module_dynamic", {}).get("major") or {}
    article = major.get("article") or {}
    paid = major.get("upower_common") or {}
    blocked = major.get("blocked") or {}
    if not metadata["title"]:
        metadata["title"] = article.get("title") or paid.get("title") or blocked.get("title") or ""
    metadata["source_major_type"] = major.get("type")
    metadata["source_access"] = {"only_fans": bool((item.get("basic") or {}).get("is_only_fans")),
                               "has_upower_block": bool(paid), "has_blocked_block": bool(blocked)}
    # Source objects remain in raw evidence; absence of text behind an access
    # block is not an empty, complete original post.
    if blocked:
        metadata["content_completeness"] = "access_restricted"
    elif metadata["source_has_more"] is True:
        metadata["content_completeness"] = "partial"
    elif major.get("type") == "MAJOR_TYPE_ARTICLE":
        metadata["content_completeness"] = "article_preview_only"
    return metadata, text, pictures, archive


def capture_video(api, store, root, reference, linked_dynamic_id):
    value = reference.get("bvid") or reference["aid"]
    response = api.get(f"video_{value}", "/x/web-interface/view", reference)
    video = response["response"]["data"]
    bvid = video["bvid"]
    metadata = {"author_uid": str(video["owner"]["mid"]), "author_nickname": video["owner"]["name"],
                "title": video["title"], "url": f"https://www.bilibili.com/video/{bvid}",
                "published_at": timestamp(video["pubdate"]), "published_at_raw": video["pubdate"],
                "linked_dynamic_id": linked_dynamic_id, "duration_seconds": video.get("duration"),
                "rights": video.get("rights"), "source_access": {k: video[k] for k in
                    ("is_upower_exclusive", "is_upower_play", "is_upower_preview", "upower_vip", "need_jump_bv") if k in video}}
    saved = store.save_content("video", bvid, metadata, video, video.get("desc", ""), response["collected_at"])
    return {"video_id": bvid, "video": saved, "video_metadata": metadata,
            "video_access_status": "metadata_observed_playback_not_yet_tested"}


def capture_one(api, store, root, cid, decision, *, source_detail=None, source_reference=None):
    failures = []
    detail = source_detail or api.get(f"detail_{cid}", "/x/polymer/web-dynamic/v1/detail", {"id": cid, "features": "itemOpusStyle"})
    item = detail["response"]["data"]["item"]
    metadata, text, pictures, archive = source_metadata(item)
    saved = store.save_content("dynamic", cid, metadata, item, text, detail["collected_at"])
    entry = {"id": cid, "metadata": metadata, "content": saved, "images": [], "selection": decision,
             "capture_state": "complete", "observed_at": detail["collected_at"]}
    if source_reference:
        entry["source_observation"] = source_reference
        failures.append({"stage": "detail", "error_type": "detail_access_error_feed_preserved", "reason": "The earlier successful feed item is preserved; the later failed detail was not retried or overwritten"})
    if metadata["content_completeness"] in {"partial", "article_preview_only", "access_restricted"}:
        failures.append({"stage": "full_text", "status": metadata["content_completeness"],
                         "reason": "Saved the authenticated detail response; full source content is not confirmed. No access restriction was bypassed."})
    for index, picture in enumerate(pictures, 1):
        url = picture.get("url") or picture.get("src")
        try:
            content, observed = api.image(url)
            extension = Path(urlsplit(url).path).suffix.lower()
            if extension not in {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif"}:
                if content.startswith(b"\x89PNG"):
                    extension = ".png"
                elif content.startswith(b"\xff\xd8"):
                    extension = ".jpg"
                else:
                    raise SourceError("unrecognized_image_extension")
            ref = store.save_image("dynamic", cid, url, content, observed, index, extension=extension, metadata=picture)
            entry["images"].append({**ref, "position": index})
        except Exception as exc:
            failures.append({"stage": "image", "position": index, "error_type": type(exc).__name__})
    samples, statuses, raw_comments = {}, {}, {}
    for name, sort, limit in [("hot", 2, 5), ("latest", 0, 3)]:
        if getattr(api, "comment_pause_reason", None):
            samples[name], statuses[name] = [], "not_collected"
            failures.append({"stage": "comments_" + name, "error_type": "comment_requests_paused",
                             "reason": api.comment_pause_reason})
            continue
        if not metadata.get("comment_oid") or not metadata.get("comment_type"):
            samples[name], statuses[name] = [], "unsupported"
            continue
        try:
            response = api.get(f"comments_{cid}_{name}", "/x/v2/reply", {"type": metadata["comment_type"],
                               "oid": metadata["comment_oid"], "sort": sort, "pn": 1, "ps": limit})
            replies = response["response"]["data"].get("replies") or []
            if name == "latest" and any(int(a["ctime"]) < int(b["ctime"]) for a, b in zip(replies, replies[1:])):
                raise SourceError("latest_comments_not_time_descending")
            samples[name] = [normalize_comment(value, rank, response["collected_at"]) for rank, value in enumerate(replies[:limit], 1)]
            statuses[name], raw_comments[name] = "observed", response
        except Exception as exc:
            samples[name], statuses[name] = [], "access_error"
            failures.append({"stage": "comments_" + name, "error_type": type(exc).__name__, "detail": str(exc)[:180]})
            if isinstance(exc, SourceError) and "http=412" in str(exc):
                api.comment_pause_reason = "HTTP 412 observed; remaining comment requests paused for this batch"
    times = [detail["collected_at"]] + [value["collected_at"] for value in raw_comments.values()]
    entry["snapshot"] = store.save_snapshot("dynamic", cid, max(times), metrics_of(item), samples["hot"], samples["latest"],
        status="available", comment_status=statuses, raw={"engagement_observed_at": detail["collected_at"],
            "engagement_source": item["modules"].get("module_stat"), "comment_responses": raw_comments,
            "sampling_window_start": min(times), "sort_definition": {"hot": "platform /x/v2/reply sort=2 order", "latest": "sort=0 time descending"},
            "favorite_missing_reason": "not_provided" if metrics_of(item)["favorite_count"] is None else None})
    entry["comment_counts"] = {name: len(value) for name, value in samples.items()}
    entry["comment_status"] = statuses
    video_reference = find_video_reference(item)
    if video_reference and source_reference:
        entry["video_reference"] = video_reference
        entry["video_access_status"] = "metadata_not_requested_after_throttle"
    elif video_reference:
        try:
            entry.update(capture_video(api, store, root, video_reference, cid))
        except Exception as exc:
            entry["video_reference"] = video_reference
            entry["video_access_status"] = "metadata_access_error"
            failures.append({"stage": "video_metadata", "error_type": type(exc).__name__})
    elif item.get("type") == "DYNAMIC_TYPE_AV" or metadata["source_access"]["has_upower_block"]:
        entry["video_access_status"] = "video_identifier_unavailable"
        failures.append({"stage": "video_metadata", "error_type": "video_identifier_unavailable"})
    if failures:
        entry["capture_state"] = "partial"
    entry["capture_issues"] = failures
    return entry


def preserve_failed_details_from_feed(root, run_id, cookie_config):
    """Use already observed feed items after detail throttling; no API requests."""
    root = Path(root).resolve()
    run = root / "runs" / run_id
    manifest_path = run / "capture_manifest.json"
    manifest = read(manifest_path)
    discovery = read(run / "discovery.json")
    discoveries = {x["id"]: x for x in discovery["items"]}
    _, decisions = load_decisions(manifest["selection_file"], manifest["author_uid"])
    api = ApiClient(cookie_config, run, manifest["author_uid"])
    api.comment_pause_reason = "Observed HTTP 412; no further comment requests"
    store = RawKolStore(root)
    old_bytes = manifest_path.read_bytes()
    store._put(Path("runs") / run_id / "manifest_history" / (hashlib.sha256(old_bytes).hexdigest() + ".json"), old_bytes)
    completed, remaining = [], []
    existing = {x["id"] for x in manifest["records"]}
    for failure in manifest["failures"]:
        cid = failure["id"]
        if cid in existing or "http=412" not in failure.get("detail", ""):
            remaining.append(failure)
            continue
        source = discoveries[cid]
        envelope = read(root / source["source_response"])
        item = envelope["response"]["data"]["items"][source["source_item_index"]]
        if str(item["id_str"]) != cid or str(item["modules"]["module_author"]["mid"]) != manifest["author_uid"]:
            raise SourceError("feed_fallback_identity_mismatch")
        adapted = {"collected_at": envelope["collected_at"], "response": {"data": {"item": item}}}
        reference = {"kind": "dynamic_feed", "response_path": source["source_response"], "item_index": source["source_item_index"],
                     "detail_failure": failure}
        entry = capture_one(api, store, root, cid, decisions[cid], source_detail=adapted, source_reference=reference)
        manifest["records"].append(entry)
        completed.append(cid)
        print(json.dumps({"id": cid, "fallback": "original_feed_observation", "images": len(entry["images"])}, ensure_ascii=False), flush=True)
    manifest["failures"] = remaining
    manifest["recovered_from_feed_ids"] = completed
    manifest["feed_fallback_completed_at"] = now()
    manifest["counts"]["active_records"] = len(manifest["records"])
    manifest["counts"]["captured_new"] += len(completed)
    manifest["counts"]["images"] = sum(len(x.get("images", [])) for x in manifest["records"])
    write_json(manifest_path, manifest)
    return manifest


def archive_inventory_video(root, run_id, bvid, reason):
    """Save a separately reviewed upload from existing inventory evidence only."""
    root = Path(root).resolve()
    run = root / "runs" / run_id
    discovery = read(run / "discovery.json")
    manifest_path = run / "capture_manifest.json"
    manifest = read(manifest_path)
    if any(x.get("video_id") == bvid for x in manifest.get("additional_videos", [])):
        return manifest
    source, index, envelope, video = None, None, None, None
    inventory = discovery["video_inventory"]
    for page in inventory.get("pages") or [inventory]:
        value = read(root / page["source_response"])
        for offset, row in enumerate(value["response"]["data"]["list"]["vlist"]):
            if row["bvid"] == bvid:
                source, index, envelope, video = page["source_response"], offset, value, row
                break
        if source:
            break
    if not video or str(video["mid"]) != manifest["author_uid"]:
        raise ValueError("reviewed inventory video was not found for the requested author")
    start, end = (datetime.fromisoformat(manifest["window"][key]) for key in ("start", "end"))
    published = timestamp(video["created"])
    if not start <= datetime.fromisoformat(published) <= end:
        raise ValueError("inventory video lies outside requested window")
    duration = 0
    for component in video["length"].split(":"):
        duration = duration * 60 + int(component)
    metadata = {"author_uid": str(video["mid"]), "author_nickname": video["author"], "title": video["title"],
                "url": f"https://www.bilibili.com/video/{bvid}", "published_at": published, "published_at_raw": video["created"],
                "duration_seconds": duration, "duration_text": video["length"], "source_type": "video_inventory",
                "content_completeness": "inventory_metadata_only", "linked_dynamic_id": None}
    store = RawKolStore(root)
    old_bytes = manifest_path.read_bytes()
    store._put(Path("runs") / run_id / "manifest_history" / (hashlib.sha256(old_bytes).hexdigest() + ".json"), old_bytes)
    saved = store.save_content("video", bvid, metadata, video, video.get("description", ""), envelope["collected_at"])
    entry = {"video_id": bvid, "content": saved, "metadata": metadata, "source_observation": {"kind": "video_inventory", "response_path": source, "item_index": index},
             "relevance_decision": "keep", "relevance_reason": reason, "video_access_status": "inventory_observed_playback_not_tested"}
    manifest.setdefault("additional_videos", []).append(entry)
    manifest["counts"]["additional_inventory_videos"] = len(manifest["additional_videos"])
    write_json(manifest_path, manifest)
    return manifest


def capture(args, *, api=None):
    uid, run_id = str(args.uid), args.run_id
    if not uid.isdigit() or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", run_id):
        raise ValueError("invalid UID or run identifier")
    root = Path(args.output).resolve()
    run = root / "runs" / run_id
    discovery = read(run / "discovery.json")
    if str(discovery.get("uid", discovery.get("author_uid"))) != uid:
        raise ValueError("discovery UID does not match capture UID")
    selection, decisions = load_decisions(args.selection, uid)
    discoveries = {str(x["id"]): x for x in discovery["items"]}
    if set(decisions) - set(discoveries):
        raise ValueError("selection includes IDs not found in bounded discovery")
    window = discovery["window"]
    start, end = (datetime.fromisoformat(window[key]) for key in ("start", "end"))
    if start.utcoffset() is None or end.utcoffset() is None or start >= end:
        raise ValueError("discovery window must be timezone-aware and increasing")
    path = run / "capture_manifest.json"
    old = read(path) if path.exists() else None
    if old and (old["author_uid"] != uid or old["window"] != window):
        raise ValueError("capture manifest belongs to a different UID/window")
    processed = {str(x["id"]): x for x in old.get("records", [])} if old else {}
    prior = prior_entries(root, run)
    store = RawKolStore(root)
    if old:
        old_bytes = path.read_bytes()
        store._put(Path("runs") / run_id / "manifest_history" / (hashlib.sha256(old_bytes).hexdigest() + ".json"), old_bytes)
    api = api or ApiClient(args.cookie_config, run, uid, max_requests=getattr(args, "max_requests", 1200))
    if getattr(args, "skip_comments", False):
        api.comment_pause_reason = "Prior batch observed HTTP 412; this capture intentionally makes no comment requests"
    manifest = {"schema_version": VERSION, "run_id": run_id, "author_uid": uid, "window": window,
                "started_at": old["started_at"] if old else now(), "schema_path": SCHEMA_PATH,
                "status": "running", "records": [], "excluded": [], "pending_review": [], "failures": [],
                "selection_file": str(Path(args.selection).resolve()), "selection_sha256": hashlib.sha256(Path(args.selection).read_bytes()).hexdigest(),
                "replay_mode": "actual_observation_only", "historical_comment_sampling": "not_attempted",
                "dedup_policy": "reuse_existing_dynamic_ID_content_and_original_comment_snapshot; do_not_resample",
                "discovery_file": relative(root, run / "discovery.json"), "output_root": str(root)}
    # Reviewed uploads found only in the video inventory have no dynamic entry.
    # Preserve their independent references when rebuilding this run's manifest.
    if old and old.get("additional_videos"):
        manifest["additional_videos"] = copy.deepcopy(old["additional_videos"])
    for cid, decision in decisions.items():
        if decision["decision"] == "exclude":
            manifest["excluded"].append(decision)
            continue
        if decision["decision"] == "pending":
            manifest["pending_review"].append(decision)
            continue
        try:
            if cid in processed:
                entry = processed[cid]
            elif cid in prior:
                entry = prior[cid]
                entry["capture_state"] = "reused_prior_capture"
                entry["selection"] = decision
            elif discoveries[cid].get("known_archived"):
                # A content record without a prior manifest is preserved as an
                # incomplete reference, never silently treated as a full capture.
                refs = discoveries[cid].get("existing_content_records") or []
                if not refs:
                    raise ValueError("known_archived has no evidence reference")
                record_path = refs[-1]
                record = read(root / record_path)
                entry = {"id": cid, "metadata": record["metadata"], "content": {"record_path": record_path,
                          "raw_path": record["raw_path"], "original_text_path": record["original_text_path"],
                          "content_revision_id": record["content_revision_id"]}, "images": [], "selection": decision,
                          "capture_state": "reused_partial_archive", "capture_issues": [{"stage": "archive", "error_type": "prior_manifest_missing"}]}
            else:
                entry = capture_one(api, store, root, cid, decision)
            entry["selection"] = decision
            manifest["records"].append(entry)
            print(json.dumps({"uid": uid, "id": cid, "state": entry["capture_state"],
                              "images": len(entry.get("images", [])), "comments": entry.get("comment_counts"),
                              "video_id": entry.get("video_id"), "issues": len(entry.get("capture_issues", []))}, ensure_ascii=False), flush=True)
        except Exception as exc:
            manifest["failures"].append({"id": cid, "stage": "content", "survival_status": "unknown", "error_type": type(exc).__name__,
                                         "detail": str(exc)[:180]})
        # A completed item survives interruption before the remaining queue.
        write_json(path, manifest)
    missing_decisions = set(discoveries) - set(decisions)
    manifest["unreviewed_ids"] = sorted(missing_decisions)
    manifest["finished_at"] = now()
    manifest["new_api_requests"] = api.requests
    manifest["counts"] = {"selected": sum(x["decision"] == "keep" for x in decisions.values()),
        "captured_new": sum(x.get("capture_state") in {"complete", "partial"} and x["id"] not in processed for x in manifest["records"]),
        "reused": sum(x.get("capture_state", "").startswith("reused") for x in manifest["records"]),
        "active_records": len(manifest["records"]), "excluded": len(manifest["excluded"]), "pending_review": len(manifest["pending_review"]),
        "images": sum(len(x.get("images", [])) for x in manifest["records"]),
        "comment_memberships": sum(x.get("snapshot", {}).get("membership_count", sum(x.get("comment_counts", {}).values())) for x in manifest["records"])}
    if manifest.get("additional_videos"):
        manifest["counts"]["additional_inventory_videos"] = len(manifest["additional_videos"])
    if any(x.get("full_body") for x in manifest["records"]):
        manifest["counts"]["full_bodies"] = sum(bool(x.get("full_body")) for x in manifest["records"])
        manifest["counts"]["full_body_image_refs"] = sum(len(x.get("full_body", {}).get("images", [])) for x in manifest["records"])
        manifest["counts"]["unique_image_files"] = len({img["image_path"] for x in manifest["records"] for img in x.get("images", []) + x.get("full_body", {}).get("images", [])})
    issue_count = sum(len(x.get("capture_issues", [])) for x in manifest["records"])
    manifest["status"] = "complete" if not (manifest["failures"] or manifest["pending_review"] or missing_decisions or issue_count) else "partial"
    write_json(path, manifest)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uid", required=True)
    parser.add_argument("--run-id", default="seven_20261102_7d")
    parser.add_argument("--selection", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--cookie-config", default=r"C:\works\BiliNote\backend\config\downloader.json")
    parser.add_argument("--max-requests", type=int, default=1200)
    parser.add_argument("--skip-comments", action="store_true", help="Preserve content while pausing comment requests after observed platform throttling")
    args = parser.parse_args()
    result = capture(args)
    print(json.dumps({"status": result["status"], "counts": result["counts"], "failures": result["failures"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
