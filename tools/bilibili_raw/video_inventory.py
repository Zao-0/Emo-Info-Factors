"""One-page public video inventory check with credential-free, resumable evidence.

Uses the installed yt-dlp WBI signing implementation. The authenticated nav
response and request headers exist in memory only. This is a bounded coverage
check; it does not claim that one page covers an arbitrary historical window.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
from typing import Any
import uuid

ENDPOINT = "https://api.bilibili.com/x/space/wbi/arc/search"
VERSION = "finml.bilibili_video_inventory/0.1.0"
TZ = timezone(timedelta(hours=8))
PUBLIC_KEYS = frozenset({"keyword", "mid", "order", "order_avoided", "platform",
                         "pn", "ps", "tid", "web_location", "special_type", "index"})
SENSITIVE_KEYS = frozenset({"cookie", "authorization", "sessdata", "bili_jct",
                            "access_token", "refresh_token", "w_rid", "wts"})


def now() -> str:
    return datetime.now(TZ).isoformat(timespec="microseconds")


def _public_query(uid: str) -> dict[str, Any]:
    return {"keyword": "", "mid": uid, "order": "pubdate", "order_avoided": "true",
            "platform": "web", "pn": 1, "ps": 30, "tid": 0,
            "web_location": "333.1387", "special_type": "", "index": 0}


def _sign_query(session: Any, query: dict[str, Any], uid: str) -> dict[str, str]:
    # Lazy imports let cached runs work without installing yt-dlp or requests.
    from yt_dlp import YoutubeDL
    from yt_dlp.extractor.bilibili import BilibiliSpaceVideoIE

    with YoutubeDL({"quiet": True, "proxy": ""}) as ydl:
        extractor = BilibiliSpaceVideoIE(ydl)

        def download_json(url, video_id, **kwargs):
            if url != "https://api.bilibili.com/x/web-interface/nav":
                raise ValueError("Unexpected signing endpoint")
            response = session.get(url, timeout=30)
            response.raise_for_status()
            return response.json()  # Includes account fields: never persist this.

        extractor._download_json = download_json
        runtime_query = {**query, **extractor._dm_params}
        return extractor._sign_wbi(runtime_query, uid)


def _assert_public(value: Any) -> None:
    """Fail closed if a response unexpectedly contains credential fields."""
    if isinstance(value, dict):
        if any(str(key).lower() in SENSITIVE_KEYS for key in value):
            raise ValueError("Refusing to persist a response containing private request fields")
        for child in value.values():
            _assert_public(child)
    elif isinstance(value, list):
        for child in value:
            _assert_public(child)


def _write_new(path: Path, envelope: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        temporary.write_text(json.dumps(envelope, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        # Windows rename refuses an existing destination; existing evidence is immutable.
        if path.exists():
            raise FileExistsError("Inventory evidence already exists")
        os.rename(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def fetch_inventory(cookie_config, uid, output_path, max_pages=1) -> dict[str, Any]:
    """Return/save one response envelope; an existing matching path does no I/O.

    ``cookie_config`` is the BiliNote downloader.json path. A new output path is
    required for a new observation. Inspect ``http_status`` and ``response.code``
    before treating the inventory as successful; API error bodies are preserved.
    Only the first page is implemented and max_pages must be 1.
    """
    uid = str(uid)
    if not re.fullmatch(r"[1-9][0-9]*", uid):
        raise ValueError("uid must be a positive numeric Bilibili UID")
    if type(max_pages) is not int or max_pages != 1:
        raise ValueError("This bounded inventory implementation supports max_pages=1 only")
    path = Path(output_path)
    if path.exists():
        cached = json.loads(path.read_text(encoding="utf-8"))
        if cached.get("endpoint") != ENDPOINT or str(cached.get("parameters", {}).get("mid")) != uid:
            raise ValueError("Cached inventory belongs to a different endpoint or UID")
        _assert_public(cached)
        return cached

    import requests

    config = json.loads(Path(cookie_config).read_text(encoding="utf-8"))
    cookie = config.get("bilibili", {}).get("cookie", "")
    if not isinstance(cookie, str):
        raise ValueError("BiliNote cookie configuration must contain a string")
    query = _public_query(uid)
    requested_at = now()
    with requests.Session() as session:
        session.trust_env = False
        session.headers.update({"User-Agent": "Mozilla/5.0", "Cookie": cookie,
                                "Referer": f"https://space.bilibili.com/{uid}/upload/video",
                                "Origin": "https://space.bilibili.com"})
        signed = _sign_query(session, dict(query), uid)
        # No arbitrary signer additions (e.g. Cookie/token parameters) are sent.
        allowed = PUBLIC_KEYS | {"w_rid", "wts", "dm_img_list", "dm_img_str", "dm_cover_img_str", "dm_img_inter"}
        signed = {key: value for key, value in signed.items() if key in allowed}
        response = session.get(ENDPOINT, params=signed, timeout=30)
        collected_at = now()
        try:
            body = response.json()
        except ValueError:
            # HTML errors may contain reflected request details; retain only status.
            body = {"code": None, "message": "Non-JSON response; body deliberately not persisted"}

    envelope = {"schema_version": VERSION, "uid": uid, "requested_at": requested_at,
                "collected_at": collected_at, "endpoint": ENDPOINT, "parameters": query,
                "http_status": response.status_code, "response": body,
                "coverage": {"requested_pages": 1, "page_size": 30, "order": "pubdate",
                             "full_history_claimed": False},
                "signing_implementation": "installed yt_dlp BilibiliSpaceVideoIE._sign_wbi"}
    _assert_public(envelope)
    serialized = json.dumps(envelope, ensure_ascii=False)
    secret_values = []
    for part in cookie.split(";"):
        key, separator, value = part.strip().partition("=")
        if separator and key.lower() in {"sessdata", "bili_jct", "dedeuserid__ckmd5"} and len(value) >= 12:
            secret_values.append(value)
    if any(secret in serialized for secret in secret_values):
        raise ValueError("Refusing to persist reflected authentication material")
    _write_new(path, envelope)
    return envelope
