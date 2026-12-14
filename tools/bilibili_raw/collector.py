"""Bounded Bilibili raw-content pilot. Credentials are read at runtime only."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

import requests

from .storage import RawKolStore, SCHEMA_PATH
from .video_inventory import fetch_inventory

TZ = timezone(timedelta(hours=8))
VERSION = "0.1.0"


def now():
    return datetime.now(TZ).isoformat(timespec="seconds")


def timestamp(value):
    return datetime.fromtimestamp(int(value), TZ).isoformat(timespec="seconds")


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class SourceError(RuntimeError):
    pass


class ApiClient:
    def __init__(self, cookie_config, run_dir, uid, max_requests=100):
        self.cookie_config = Path(cookie_config)
        self.uid = uid
        self.session = None
        self.run_dir = Path(run_dir)
        self.max_requests = max_requests
        self.requests = 0

    def _session(self):
        if self.session is None:
            config = json.loads(self.cookie_config.read_text(encoding="utf-8"))
            cookie = config.get("bilibili", {}).get("cookie", "")
            self.session = requests.Session()
            self.session.trust_env = False
            self.session.headers.update({"User-Agent": "Mozilla/5.0", "Referer": f"https://space.bilibili.com/{self.uid}/", "Cookie": cookie})
        return self.session

    def get(self, label, endpoint, params):
        path = self.run_dir / "responses" / f"{label}.json"
        # Resuming one run reuses its exact observations, including their timestamps.
        if path.exists():
            envelope = json.loads(path.read_text(encoding="utf-8"))
            parsed = urlsplit(envelope["url"])
            expected_query = {str(k): [str(v)] for k, v in params.items() if v is not None}
            if parsed.scheme != "https" or parsed.netloc != "api.bilibili.com" or parsed.path != endpoint or parse_qs(parsed.query, keep_blank_values=True) != expected_query:
                raise SourceError(f"{label}: cached endpoint or query does not match this request")
        else:
            if self.requests >= self.max_requests:
                raise SourceError("request_limit_reached")
            self.requests += 1
            time.sleep(0.6)
            started = now()
            url = "https://api.bilibili.com" + endpoint
            response = self._session().get(url, params=params, timeout=30)
            try:
                body = response.json()
            except ValueError:
                body = {"non_json_body": response.text}
            envelope = {"requested_at": started, "collected_at": now(), "url": response.url,
                        "http_status": response.status_code, "response": body}
            write_json(path, envelope)
        if envelope["http_status"] != 200 or envelope["response"].get("code") != 0:
            raise SourceError(f"{label}: http={envelope['http_status']} api_code={envelope['response'].get('code')}")
        return envelope

    def image(self, url):
        cache_key = hashlib.sha256(url.encode()).hexdigest()
        cache_path = self.run_dir / "image_cache" / cache_key
        cache_meta = cache_path.with_suffix(".json")
        if cache_path.exists() and cache_meta.exists():
            return cache_path.read_bytes(), json.loads(cache_meta.read_text(encoding="utf-8"))["collected_at"]
        host = urlsplit(url).hostname or ""
        if not (host.endswith(".hdslb.com") or host == "hdslb.com"):
            raise SourceError("unexpected_image_host")
        # Do not forward the account Cookie to the image CDN.
        response = requests.get(url.replace("http://", "https://", 1),
                                headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.bilibili.com/"},
                                proxies={"http": "", "https": ""}, timeout=30)
        response.raise_for_status()
        if not response.headers.get("Content-Type", "").startswith("image/"):
            raise SourceError("image_response_not_image")
        observed = now()
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_bytes(response.content)
        write_json(cache_meta, {"source_url": url, "collected_at": observed})
        return response.content, observed


def extract_content(item):
    modules = item["modules"]
    author = modules["module_author"]
    dynamic = modules.get("module_dynamic") or {}
    major = dynamic.get("major") or {}
    opus = major.get("opus") or {}
    summary = opus.get("summary") or {}
    desc = dynamic.get("desc") or {}
    archive = major.get("archive") or {}
    text = summary.get("text") if "text" in summary else desc.get("text", "")
    pictures = opus.get("pics") or (major.get("draw") or {}).get("items") or []
    basic = item.get("basic") or {}
    url = opus.get("jump_url") or basic.get("jump_url") or f"https://t.bilibili.com/{item['id_str']}"
    if url.startswith("//"):
        url = "https:" + url
    metadata = {
        "author_uid": str(author["mid"]), "author_nickname": author["name"],
        "url": url, "published_at": timestamp(author["pub_ts"]),
        "published_at_raw": author["pub_ts"], "title": opus.get("title") or archive.get("title") or "",
        "platform_type": item["type"], "publication_relation": "repost" if item.get("orig") else "original",
        "content_completeness": "source_reports_complete" if summary.get("has_more") is False else ("partial" if summary.get("has_more") else "not_declared"),
        "source_has_more": summary.get("has_more"), "rich_text_nodes": summary.get("rich_text_nodes") or desc.get("rich_text_nodes"),
        "comment_oid": basic.get("comment_id_str"), "comment_type": basic.get("comment_type"),
        "referenced_video_id": archive.get("bvid"),
        "original_reference": (item.get("orig") or {}).get("id_str"),
        "source_images": pictures,
    }
    return metadata, text, pictures, archive


def normalize_comment(reply, rank, sampled_at):
    uid = reply.get("mid") or (reply.get("member") or {}).get("mid")
    return {"id": str(reply.get("rpid_str") or reply["rpid"]),
            "author_uid": str(uid) if uid is not None else None,
            "author_nickname": (reply.get("member") or {}).get("uname"),
            "published_at": timestamp(reply["ctime"]), "published_at_raw": reply["ctime"], "text": reply["content"]["message"],
            "like_count": reply.get("like"), "rank": rank, "sampled_at": sampled_at, "raw": reply}


def metrics_of(item):
    stat = item["modules"].get("module_stat") or {}
    return {out: (stat.get(key) or {}).get("count") for out, key in
            [("like_count", "like"), ("favorite_count", "favorite"), ("share_count", "forward"), ("comment_count", "comment")]}


def collect(args):
    if not re.fullmatch(r"[1-9][0-9]*", args.uid) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", args.run_id):
        raise ValueError("uid and run-id must be safe identifiers")
    if not (1 <= args.max_pages <= 10 and 1 <= args.max_items <= 100):
        raise ValueError("pilot limits are 1..10 feed pages and 1..100 items")
    start, end = datetime.fromisoformat(args.start), datetime.fromisoformat(args.end)
    if start.utcoffset() is None or end.utcoffset() is None or start >= end:
        raise ValueError("window requires timezone-aware start < end")
    root = Path(args.output)
    run_dir = root / "runs" / args.run_id
    manifest_path = run_dir / "run_manifest.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if str(manifest["author_uid"]) != args.uid:
            raise ValueError("A run ID cannot be reused for a different author UID")
        if manifest["window"]["start"] != args.start or manifest["window"]["end"] != args.end:
            raise ValueError("A run ID cannot be reused with a different window")
        if manifest.get("status") == "complete" and not getattr(args, "reprocess_cached", False):
            print(json.dumps({"reused_completed_run": str(manifest_path), "new_api_requests": 0}))
            return manifest
        old_bytes = manifest_path.read_bytes()
        old_hash = hashlib.sha256(old_bytes).hexdigest()
        old_path = run_dir / "manifest_history" / f"{old_hash}.json"
        if not old_path.exists():
            old_path.parent.mkdir(parents=True, exist_ok=True)
            old_path.write_bytes(old_bytes)
        manifest["supersedes_manifest"] = old_path.relative_to(root).as_posix()
    else:
        manifest = {"schema_version": "finml.bilibili_run/0.1.0", "run_id": args.run_id,
                    "mode": "bounded_pilot", "source": "bilibili", "author_uid": args.uid,
                    "account_approval": "current_user_request_UID_322005137", "account_registry_version": "pilot-2026-11-01",
                    "window": {"start": args.start, "end": args.end, "rule": "start_inclusive_end_inclusive", "timezone": "Asia/Shanghai"},
                    "started_at": now(), "replay_mode": "actual_observation_only", "trading_calendar": "not_applicable_raw_capture",
                    "collector_version": VERSION, "schema_path": SCHEMA_PATH, "factor_version": "not_applicable",
                    "limits": {"feed_pages": args.max_pages, "content_items": args.max_items, "api_requests": 100},
                    "sampling": {"point": "current", "hot": 5, "latest": 3, "scope": "top_level_comments", "historical_samples": "not_collected"},
                    "inputs": {"profile": f"https://space.bilibili.com/{args.uid}"}, "output_root": str(root.resolve()),
                    "completion_condition": "window_boundary_observed; selected_content_and_current_samples_saved_or_failures_reported",
                    "status": "running"}
        write_json(manifest_path, manifest)
    api = ApiClient(args.cookie_config, run_dir, args.uid)
    store = RawKolStore(root)
    selected = {}
    offset = ""
    boundary = False
    pages = []
    for page in range(1, args.max_pages + 1):
        envelope = api.get(f"feed_{page:02d}", "/x/polymer/web-dynamic/v1/feed/space", {"host_mid": args.uid, "offset": offset, "features": "itemOpusStyle"})
        data = envelope["response"]["data"]
        items = data.get("items") or []
        unpinned_times = []
        for item in items:
            pub = datetime.fromtimestamp(int(item["modules"]["module_author"]["pub_ts"]), TZ)
            if not item["modules"].get("module_tag"):
                unpinned_times.append(pub)
            if start <= pub <= end:
                selected[item["id_str"]] = item
        pages.append({"page": page, "count": len(items), "collected_at": envelope["collected_at"], "offset": offset})
        if len(selected) > args.max_items:
            raise SourceError("content_item_limit_reached")
        if (unpinned_times and min(unpinned_times) < start) or not data.get("has_more"):
            boundary = True
            break
        offset = data.get("offset")
        if not offset:
            break
    results, failures = [], []
    for dynamic_id, feed_item in selected.items():
        try:
            detail = api.get(f"detail_{dynamic_id}", "/x/polymer/web-dynamic/v1/detail", {"id": dynamic_id, "features": "itemOpusStyle"})
            item = detail["response"]["data"]["item"]
            metadata, text, pictures, archive = extract_content(item)
            saved = store.save_content("dynamic", dynamic_id, metadata=metadata, raw=item, text=text, collected_at=detail["collected_at"])
            entry = {"id": dynamic_id, "metadata": metadata, "content": saved, "images": []}
            for index, picture in enumerate(pictures, 1):
                image_url = picture.get("url") or picture.get("src")
                try:
                    image_bytes, image_time = api.image(image_url)
                    image_saved = store.save_image("dynamic", dynamic_id, source_url=image_url, content=image_bytes,
                                                   collected_at=image_time, position=index, extension=Path(urlsplit(image_url).path).suffix or ".jpg")
                    entry["images"].append(image_saved)
                except Exception as exc:
                    failures.append({"id": dynamic_id, "stage": "image", "position": index, "error_type": type(exc).__name__})
            samples, sample_status, raw_comments = {}, {}, {}
            for name, sort, limit in [("hot", 2, 5), ("latest", 0, 3)]:
                try:
                    response = api.get(f"comments_{dynamic_id}_{name}", "/x/v2/reply", {"type": metadata["comment_type"], "oid": metadata["comment_oid"], "sort": sort, "pn": 1, "ps": limit})
                    replies = response["response"]["data"].get("replies") or []
                    if name == "latest" and any(int(a["ctime"]) < int(b["ctime"]) for a, b in zip(replies, replies[1:])):
                        raise SourceError("latest_comments_not_time_descending")
                    samples[name] = [normalize_comment(r, i, response["collected_at"]) for i, r in enumerate(replies[:limit], 1)]
                    sample_status[name] = "observed"
                    raw_comments[name] = response
                except Exception as exc:
                    samples[name] = []
                    sample_status[name] = "access_error"
                    failures.append({"id": dynamic_id, "stage": f"comments_{name}", "error_type": type(exc).__name__})
            observed_times = [detail["collected_at"]] + [r["collected_at"] for r in raw_comments.values()]
            snapshot = store.save_snapshot("dynamic", dynamic_id, sampled_at=max(observed_times), metrics=metrics_of(item),
                                           hot=samples["hot"], latest=samples["latest"], status="available", comment_status=sample_status,
                                           raw={"engagement_observed_at": detail["collected_at"], "engagement_source": item["modules"].get("module_stat"),
                                                "comment_responses": raw_comments, "sampling_window_start": min(observed_times),
                                                "sort_definition": {"hot": "platform /x/v2/reply sort=2 order; not a like-count sort", "latest": "sort=0 time descending"},
                                                "favorite_missing_reason": "not_provided" if metrics_of(item)["favorite_count"] is None else None})
            entry["snapshot"] = snapshot
            entry["comment_counts"] = {k: len(v) for k, v in samples.items()}
            if archive.get("bvid"):
                bvid = archive["bvid"]
                video_response = api.get(f"video_{bvid}", "/x/web-interface/view", {"bvid": bvid})
                video = video_response["response"]["data"]
                vm = {"author_uid": str(video["owner"]["mid"]), "author_nickname": video["owner"]["name"],
                      "title": video["title"], "url": f"https://www.bilibili.com/video/{bvid}", "published_at": timestamp(video["pubdate"]),
                      "published_at_raw": video["pubdate"], "linked_dynamic_id": dynamic_id, "duration_seconds": video.get("duration")}
                entry["video"] = store.save_content("video", bvid, metadata=vm, raw=video, text=video.get("desc", ""), collected_at=video_response["collected_at"])
                entry["video_id"] = bvid
            results.append(entry)
            print(json.dumps({"saved": dynamic_id, "images": len(entry["images"]), "comments": entry["comment_counts"]}, ensure_ascii=False), flush=True)
        except Exception as exc:
            # Failed access is unknown survival, never inferred deletion.
            failures.append({"id": dynamic_id, "stage": "content", "survival_status": "unknown", "error_type": type(exc).__name__, "detail": str(exc)[:200]})
    extra_videos = []
    inventory_summary = {"status": "not_checked"}
    try:
        inventory_path = run_dir / "responses" / "video_inventory.json"
        inventory = fetch_inventory(args.cookie_config, args.uid, inventory_path)
        if inventory["http_status"] != 200 or inventory["response"].get("code") != 0:
            raise SourceError("video_inventory_access_failed")
        video_data = inventory["response"]["data"]
        video_list = video_data["list"]["vlist"]
        video_times = [datetime.fromtimestamp(int(v["created"]), TZ) for v in video_list]
        inventory_boundary = (bool(video_times) and min(video_times) < start) or len(video_list) >= int(video_data["page"]["count"])
        in_window = [v for v in video_list if start <= datetime.fromtimestamp(int(v["created"]), TZ) <= end]
        known_videos = {x["video_id"] for x in results if x.get("video_id")}
        for v in in_window:
            bvid = v["bvid"]
            if bvid in known_videos:
                continue
            response = api.get(f"video_{bvid}", "/x/web-interface/view", {"bvid": bvid})
            video = response["response"]["data"]
            vm = {"author_uid": str(video["owner"]["mid"]), "author_nickname": video["owner"]["name"],
                  "title": video["title"], "url": f"https://www.bilibili.com/video/{bvid}",
                  "published_at": timestamp(video["pubdate"]), "published_at_raw": video["pubdate"],
                  "linked_dynamic_id": None, "duration_seconds": video.get("duration")}
            saved = store.save_content("video", bvid, metadata=vm, raw=video, text=video.get("desc", ""), collected_at=response["collected_at"])
            extra_videos.append({"video_id": bvid, "content": saved})
        inventory_summary = {"status": "observed", "response_path": inventory_path.relative_to(root).as_posix(),
                             "observed_at": inventory["collected_at"], "boundary_reached": inventory_boundary,
                             "selected_video_ids": [v["bvid"] for v in in_window], "page_size": len(video_list)}
        if not inventory_boundary:
            failures.append({"stage": "video_inventory", "error_type": "window_exceeds_first_page"})
    except Exception as exc:
        failures.append({"stage": "video_inventory", "error_type": type(exc).__name__, "detail": str(exc)[:150]})
    manifest.update({"schema_version": "finml.bilibili_run/0.1.0", "schema_path": SCHEMA_PATH,
                     "status": "complete" if boundary and not failures else "partial", "finished_at": now(),
                     "feed_boundary_reached": boundary, "feed_pages": pages, "records": results, "failures": failures,
                     "video_inventory": inventory_summary, "additional_videos": extra_videos,
                     "coverage": "visible space dynamic feed plus first-page independent video inventory; unavailable/deleted/private content cannot be reconstructed",
                     "new_api_requests": api.requests})
    write_json(manifest_path, manifest)
    print(json.dumps({"manifest": str(manifest_path), "status": manifest["status"], "dynamics": len(results),
                      "videos": [x["video_id"] for x in results if x.get("video_id")], "failures": failures}, ensure_ascii=False))
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uid", default="322005137")
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--output", default="data/raw_kol/bilibili/322005137")
    parser.add_argument("--cookie-config", default=r"C:\works\BiliNote\backend\config\downloader.json")
    parser.add_argument("--max-pages", type=int, default=4)
    parser.add_argument("--max-items", type=int, default=40)
    parser.add_argument("--reprocess-cached", action="store_true", help="Rebuild normalized records from this run's saved observations; preserve superseded files")
    collect(parser.parse_args())


if __name__ == "__main__":
    main()
