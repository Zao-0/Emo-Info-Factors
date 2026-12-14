"""Bounded multi-account Bilibili discovery, without comments or media downloads."""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
import re
import time

from .collector import ApiClient, TZ, extract_content, now, write_json
from .video_inventory import fetch_inventory, _public_query, _sign_query, _assert_public, _write_new, ENDPOINT, PUBLIC_KEYS

ACCOUNTS = [
    ("322005137", "史诗级韭菜"),
    ("476737284", "只做核心的道士"),
    ("1039025435", "战国时代-姜汁汽水"),
    ("2233213", "星话大白"),
    ("2137589551", "李大霄"),
    ("1372241958", "趋势天哥"),
    ("731771", "点金小侯"),
]


def _saved_content(root: Path, kind: str, content_id: str) -> list[str]:
    folder = root / kind / content_id / "content"
    return [p.relative_to(root).as_posix() for p in sorted(folder.glob("*/record.json"))]


def _is_pinned(item):
    label = (item.get("modules", {}).get("module_tag") or {}).get("text", "")
    return "置顶" in label or label.lower() in {"pinned", "pin"}


def _fetch_video_page(cookie_config, uid, output_path, page):
    """Additional bounded page using the same signer; persist only public parameters."""
    if not 2 <= page <= 3:
        raise ValueError("Only bounded follow-up inventory pages 2 and 3 are supported")
    path = Path(output_path)
    if path.exists():
        cached = json.loads(path.read_text(encoding="utf-8"))
        if cached.get("endpoint") != ENDPOINT or str(cached.get("parameters", {}).get("mid")) != uid or cached["parameters"].get("pn") != page:
            raise ValueError("Mismatched cached video page")
        _assert_public(cached)
        return cached
    import requests
    config = json.loads(Path(cookie_config).read_text(encoding="utf-8"))
    cookie = config.get("bilibili", {}).get("cookie", "")
    query = {**_public_query(uid), "pn": page}
    started = now()
    with requests.Session() as session:
        session.trust_env = False
        session.headers.update({"User-Agent": "Mozilla/5.0", "Cookie": cookie,
                                "Referer": f"https://space.bilibili.com/{uid}/upload/video", "Origin": "https://space.bilibili.com"})
        signed = _sign_query(session, dict(query), uid)
        allowed = PUBLIC_KEYS | {"w_rid", "wts", "dm_img_list", "dm_img_str", "dm_cover_img_str", "dm_img_inter"}
        response = session.get(ENDPOINT, params={k: v for k, v in signed.items() if k in allowed}, timeout=30)
        try:
            body = response.json()
        except ValueError:
            body = {"code": None, "message": "Non-JSON response; body not persisted"}
    envelope = {"schema_version": "finml.bilibili_video_inventory/0.1.0", "uid": uid,
                "requested_at": started, "collected_at": now(), "endpoint": ENDPOINT,
                "parameters": query, "http_status": response.status_code, "response": body,
                "coverage": {"page": page, "page_size": 30, "order": "pubdate", "full_history_claimed": False}}
    _assert_public(envelope)
    serialized = json.dumps(envelope, ensure_ascii=False)
    for part in cookie.split(";"):
        key, separator, value = part.strip().partition("=")
        if separator and key.lower() in {"sessdata", "bili_jct", "dedeuserid__ckmd5"} and len(value) >= 12 and value in serialized:
            raise ValueError("Credential reflection detected")
    _write_new(path, envelope)
    return envelope


def discover_account(root: Path, uid: str, nickname: str, run_id: str, start: str,
                     end: str, cookie_config: str, max_pages: int = 20,
                     max_items: int = 300, inventory: bool = True):
    if not re.fullmatch(r"[1-9][0-9]*", uid) or not re.fullmatch(r"[A-Za-z0-9_-]+", run_id):
        raise ValueError("Unsafe UID or run ID")
    start_dt, end_dt = datetime.fromisoformat(start), datetime.fromisoformat(end)
    if start_dt.utcoffset() is None or end_dt.utcoffset() is None or start_dt >= end_dt:
        raise ValueError("Require timezone-aware start < end")
    if not (1 <= max_pages <= 20 and 1 <= max_items <= 300):
        raise ValueError("Discovery requires 1..20 pages, 1..300 items per account")
    root = Path(root).resolve()
    run = root / "runs" / run_id
    output = run / "discovery.json"
    if output.exists():
        existing = json.loads(output.read_text(encoding="utf-8"))
        if existing["uid"] != uid or existing["window"] != {"start": start, "end": end}:
            raise ValueError("Existing discovery uses another UID/window")
        if existing["status"] == "complete" and (not inventory or existing.get("video_inventory") is not None):
            return existing
    result = {"schema_version": "finml.bilibili_discovery/0.1.0", "run_id": run_id,
              "uid": uid, "requested_nickname": nickname,
              "window": {"start": start, "end": end}, "started_at": now(),
              "mode": "bounded_backfill_discovery", "timezone": "Asia/Shanghai",
              "limits": {"feed_pages": max_pages, "selected_items": max_items, "video_pages": 3},
              "account_authorization": "explicit_current_user_UID_list_2026-11-02",
              "status": "running", "feed_boundary_reached": False,
              "pages": [], "items": [], "video_inventory": None, "errors": []}
    write_json(output, result)
    api = ApiClient(cookie_config, run, uid, max_requests=max_pages)
    selected = {}
    offset, seen_offsets = "", set()
    for page in range(1, max_pages + 1):
        label = f"feed_{page:02d}"
        try:
            envelope = api.get(label, "/x/polymer/web-dynamic/v1/feed/space",
                               {"host_mid": uid, "offset": offset, "features": "itemOpusStyle"})
        except Exception as exc:
            # Store a bounded sanitized failure; credential-bearing URLs/headers are never printed.
            result["errors"].append({"stage": label, "error_type": type(exc).__name__})
            break
        body = envelope["response"]["data"]
        items = body.get("items") or []
        unpinned_times = []
        source = (run / "responses" / f"{label}.json").relative_to(root).as_posix()
        for index, item in enumerate(items):
            author = item.get("modules", {}).get("module_author") or {}
            pub_ts = author.get("pub_ts")
            if pub_ts is None:
                result["errors"].append({"stage": label, "error_type": "missing_publication_time", "source_index": index})
                continue
            published = datetime.fromtimestamp(int(pub_ts), TZ)
            if not _is_pinned(item):
                unpinned_times.append(published)
            if not start_dt <= published <= end_dt:
                continue
            content_id = item["id_str"]
            if str(author.get("mid")) != uid:
                result["errors"].append({"stage": label, "error_type": "unexpected_author_uid", "id": content_id})
                continue
            if content_id in selected:
                continue
            if len(selected) >= max_items:
                result["errors"].append({"stage": label, "error_type": "selected_item_limit"})
                break
            try:
                metadata, text, images, archive = extract_content(item)
            except Exception as exc:
                result["errors"].append({"stage": label, "error_type": "extract_" + type(exc).__name__, "id": content_id})
                continue
            known = _saved_content(root, "dynamics", content_id)
            major = item.get("modules", {}).get("module_dynamic", {}).get("major") or {}
            selected[content_id] = {
                "id": content_id, "source_response": source, "source_item_index": index,
                "source_collected_at": envelope["collected_at"], "metadata": metadata,
                "text": text, "images": images, "archive": archive,
                "major_type": major.get("type"),
                "upower_common": major.get("upower_common"),
                "blocked": major.get("blocked"),
                "known_archived": bool(known), "existing_content_records": known,
                "relevance": "pending_main_agent_review",
            }
        result["pages"].append({"page": page, "count": len(items), "source_response": source,
                                "collected_at": envelope["collected_at"], "offset": offset,
                                "next_offset": body.get("offset"), "has_more": body.get("has_more")})
        result["items"] = list(selected.values())
        write_json(output, result)
        if any(e["error_type"] == "selected_item_limit" for e in result["errors"]):
            break
        if (unpinned_times and min(unpinned_times) < start_dt) or not body.get("has_more"):
            result["feed_boundary_reached"] = True
            break
        next_offset = body.get("offset")
        if not next_offset or next_offset in seen_offsets:
            result["errors"].append({"stage": label, "error_type": "missing_or_repeated_pagination_cursor"})
            break
        seen_offsets.add(next_offset)
        offset = next_offset
    if not result["feed_boundary_reached"] and not result["errors"]:
        result["errors"].append({"stage": "feed", "error_type": "page_limit_before_window_boundary"})

    if inventory:
        inventory_path = run / "responses" / "video_inventory.json"
        try:
            time.sleep(0.6)
            env = fetch_inventory(cookie_config, uid, inventory_path)
            if env["http_status"] != 200 or env["response"].get("code") != 0:
                raise ValueError("video_inventory_api_error")
            data = env["response"]["data"]
            videos = data["list"]["vlist"]
            pages = [{"page": 1, "source_response": inventory_path.relative_to(root).as_posix(), "collected_at": env["collected_at"], "count": len(videos)}]
            all_videos = list(videos)
            for video_page in range(2, 4):
                oldest = min((datetime.fromtimestamp(int(v["created"]), TZ) for v in videos), default=None)
                if not videos or (oldest is not None and oldest < start_dt) or len(all_videos) >= int(data["page"]["count"]):
                    break
                time.sleep(0.8)
                extra_path = run / "responses" / f"video_inventory_{video_page:02d}.json"
                extra = _fetch_video_page(cookie_config, uid, extra_path, video_page)
                if extra["http_status"] != 200 or extra["response"].get("code") != 0:
                    raise ValueError("video_inventory_followup_api_error")
                videos = extra["response"]["data"]["list"]["vlist"]
                all_videos.extend(videos)
                pages.append({"page": video_page, "source_response": extra_path.relative_to(root).as_posix(), "collected_at": extra["collected_at"], "count": len(videos)})
            videos = list({v["bvid"]: v for v in all_videos}.values())
            selected_videos = []
            times = []
            for v in videos:
                pub = datetime.fromtimestamp(int(v["created"]), TZ)
                times.append(pub)
                if start_dt <= pub <= end_dt:
                    known = _saved_content(root, "videos", v["bvid"])
                    selected_videos.append({"bvid": v["bvid"], "title": v["title"],
                                            "published_at": pub.isoformat(), "duration_text": v.get("length"),
                                            "known_archived": bool(known), "existing_content_records": known,
                                            "raw": v})
            reached = (bool(times) and min(times) < start_dt) or len(videos) >= int(data["page"]["count"])
            result["video_inventory"] = {"status": "observed", "boundary_reached": reached,
                                         "source_response": inventory_path.relative_to(root).as_posix(),
                                         "collected_at": env["collected_at"], "page_size": int(data["page"].get("ps", 30)),
                                         "observed_video_count": len(videos),
                                         "total_visible_upload_count": data["page"]["count"], "pages": pages, "items": selected_videos}
            if not reached:
                result["errors"].append({"stage": "video_inventory", "error_type": "window_exceeds_bounded_video_pages"})
        except Exception as exc:
            result["video_inventory"] = {"status": "access_error", "source_response": inventory_path.relative_to(root).as_posix()}
            result["errors"].append({"stage": "video_inventory", "error_type": type(exc).__name__})
    result["status"] = "complete" if result["feed_boundary_reached"] and not result["errors"] else "partial"
    result["finished_at"] = now()
    result["new_feed_requests"] = api.requests
    result["counts"] = {"in_window_dynamics": len(selected), "new_dynamics": sum(not x["known_archived"] for x in selected.values()),
                        "known_dynamics": sum(x["known_archived"] for x in selected.values()),
                        "image_references": sum(len(x["images"]) for x in selected.values()),
                        "feed_videos": sum(bool(x["archive"].get("bvid")) for x in selected.values())}
    write_json(output, result)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", default="data/raw_kol/bilibili")
    p.add_argument("--uid", action="append", help="Omit to run the seven explicitly authorized UIDs")
    p.add_argument("--run-id", default="seven_20261102_7d")
    p.add_argument("--start", default="2026-10-26T12:37:18+08:00")
    p.add_argument("--end", default="2026-11-02T12:37:18+08:00")
    p.add_argument("--cookie-config", default=r"C:\works\BiliNote\backend\config\downloader.json")
    p.add_argument("--max-pages", type=int, default=20)
    p.add_argument("--max-items", type=int, default=300)
    p.add_argument("--no-video-inventory", action="store_true")
    args = p.parse_args()
    selected_accounts = [(uid, name) for uid, name in ACCOUNTS if args.uid is None or uid in args.uid]
    if args.uid and {x[0] for x in selected_accounts} != set(args.uid):
        raise ValueError("Only explicitly authorized account UIDs are supported")
    summary = []
    for uid, name in selected_accounts:
        value = discover_account(Path(args.root) / uid, uid, name, args.run_id, args.start, args.end,
                                 args.cookie_config, args.max_pages, args.max_items, not args.no_video_inventory)
        brief = {"uid": uid, "nickname": name, "status": value["status"], "counts": value["counts"],
                 "video_inventory_count": len((value["video_inventory"] or {}).get("items", [])),
                 "discovery_path": str((Path(args.root) / uid / "runs" / args.run_id / "discovery.json").resolve()),
                 "errors": value["errors"]}
        summary.append(brief)
        print(json.dumps(brief, ensure_ascii=False), flush=True)
    summary_path = Path(args.root) / "batches" / args.run_id / "discovery_summary.json"
    if summary_path.exists():
        previous = json.loads(summary_path.read_text(encoding="utf-8"))
        combined = {item["uid"]: item for item in previous}
        combined.update({item["uid"]: item for item in summary})
        summary = [combined[uid] for uid, _ in ACCOUNTS if uid in combined]
    write_json(summary_path, summary)


if __name__ == "__main__":
    main()
