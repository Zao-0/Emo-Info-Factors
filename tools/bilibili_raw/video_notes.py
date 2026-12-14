"""Persisted BiliNote client for legacy two-stage and explicit single-pass runs.

Examples (run from the workspace root):
  python -m tools.bilibili_raw.video_notes health
  python -m tools.bilibili_raw.video_notes submit --bvid BV... --provider qwen --model MODEL
  python -m tools.bilibili_raw.video_notes wait --bvid BV... --timeout 1800
  python -m tools.bilibili_raw.video_notes submit --bvid BV... --provider qwen --model MODEL --extras-file questions.txt
  python -m tools.bilibili_raw.video_notes wait --bvid BV... --stage supplement-HASH

Submit is idempotent. A failed backend task can be explicitly resumed with
submit --retry-failed and the SAME arguments. An uncertain submission is only
polled, never automatically submitted twice. The final API result is authoritative;
BiliNote's intermediate *_markdown.md cache is intentionally never read.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import time
from typing import Any
import urllib.error
import urllib.parse
import urllib.request
import uuid


ROOT = Path(__file__).resolve().parents[2] / "data/raw_kol/bilibili/322005137/videos"
SHANGHAI = timezone(timedelta(hours=8))
VERSION = "bilinote-two-stage-v1"
SINGLE_PASS_VERSION = "bilinote-single-pass-v1"
SINGLE_PASS_REMARKS = "对于视频中提到的一些看法或观点，尝试在视频中找到对其原因的叙述并记录"
BVID = re.compile(r"BV[0-9A-Za-z]{10}\Z")
STAGE = re.compile(r"(?:initial|supplement-[0-9a-f]{12}|single-[a-zA-Z0-9_-]{1,96}-[0-9a-f]{12})\Z")
IMAGE_URL = re.compile(r'!\[[^\]]*\]\(\s*(?:<([^>]+)>|([^\s)]+))|<img\b[^>]*\bsrc=["\']([^"\']+)["\']', re.I)


def now() -> str:
    return datetime.now(SHANGHAI).isoformat(timespec="microseconds")


def json_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def write_atomic(path: Path, payload: bytes, *, immutable: bool = False) -> None:
    if immutable and path.exists():
        if path.read_bytes() != payload:
            raise ValueError(f"Refusing to overwrite preserved artifact: {path.name}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        temporary.write_bytes(payload)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def write_json(path: Path, value: Any, *, immutable: bool = False) -> None:
    write_atomic(path, json_bytes(value), immutable=immutable)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


@contextmanager
def stage_lock(directory: Path):
    """OS releases this lock after crashes; no stale lock file prevents resume."""
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / ".lock").open("a+b") as handle:
        handle.seek(0, 2)
        if not handle.tell():
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("Redirect refused for local BiliNote request")


class Client:
    def __init__(self, base_url: str = "http://127.0.0.1:8483", timeout: float = 30):
        parsed = urllib.parse.urlsplit(base_url)
        if (parsed.scheme != "http" or parsed.hostname not in {"localhost", "127.0.0.1", "::1"}
                or parsed.username or parsed.password or parsed.query or parsed.fragment
                or parsed.path not in {"", "/"}):
            raise ValueError("Only a loopback HTTP BiliNote service is supported")
        self.base_url = base_url.rstrip("/")
        self.port = parsed.port or 80
        self.timeout = timeout
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

    def request(self, path: str, payload: dict | None = None) -> dict:
        request = urllib.request.Request(self.base_url + path,
            data=json_bytes(payload) if payload is not None else None,
            headers={"Content-Type": "application/json", "Accept": "application/json"})
        with self.opener.open(request, timeout=self.timeout) as response:
            value = json.loads(response.read(50 * 1024 * 1024))
        if not isinstance(value, dict) or "code" not in value:
            raise ValueError("Unexpected BiliNote API response")
        return value

    def status(self, task_id: str) -> dict:
        return self.request("/api/task_status/" + str(uuid.UUID(task_id)))

    def screenshot_url(self, reference: str) -> str | None:
        resolved = urllib.parse.urlsplit(urllib.parse.urljoin(self.base_url + "/", reference))
        decoded_path = urllib.parse.unquote(resolved.path)
        if (resolved.scheme != "http" or resolved.hostname not in {"localhost", "127.0.0.1", "::1"}
                or (resolved.port or 80) != self.port or resolved.username or resolved.password
                or not decoded_path.startswith("/static/screenshots/")
                or "\\" in decoded_path or any(p in {".", ".."} for p in decoded_path.split("/"))):
            return None
        return urllib.parse.urlunsplit(resolved._replace(fragment=""))

    def download_image(self, url: str) -> tuple[bytes, str]:
        with self.opener.open(url, timeout=self.timeout) as response:
            blob = response.read(20 * 1024 * 1024 + 1)
        if len(blob) > 20 * 1024 * 1024:
            raise ValueError("Screenshot exceeds 20 MiB")
        if blob.startswith(b"\x89PNG\r\n\x1a\n"):
            return blob, ".png"
        if blob.startswith(b"\xff\xd8\xff"):
            return blob, ".jpg"
        if blob.startswith((b"GIF87a", b"GIF89a")):
            return blob, ".gif"
        if blob.startswith(b"RIFF") and blob[8:12] == b"WEBP":
            return blob, ".webp"
        raise ValueError("BiliNote screenshot response is not a supported image")


def stage_name(extras: str) -> str:
    return "initial" if extras == "" else "supplement-" + hashlib.sha256(extras.encode()).hexdigest()[:12]


def single_pass_stage(request: dict, run_variant: str = "") -> str:
    """Model-specific, immutable stage, independent of historical two-stage notes."""
    model = re.sub(r"[^a-zA-Z0-9_-]+", "-", request["model_name"]).strip("-")[:70]
    if not model:
        raise ValueError("Model name cannot produce a safe stage identifier")
    parameters = {k: v for k, v in request.items() if k != "task_id"}
    if run_variant:
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,32}", run_variant):
            raise ValueError("Unsafe run variant")
        model = model[:50] + "-" + run_variant
        parameters["_local_run_variant"] = run_variant
    return "single-" + model + "-" + hashlib.sha256(json_bytes(parameters)).hexdigest()[:12]


def stage_path(root: Path, bvid: str, stage: str) -> Path:
    if not BVID.fullmatch(bvid) or not STAGE.fullmatch(stage):
        raise ValueError("Invalid BV ID or stage")
    return root / bvid / "notes" / stage


def make_request(bvid: str, provider: str, model: str, extras: str = "", screenshots: bool = False,
                 *, video_understanding: bool = True, long_video_chunk_seconds: int | None = None) -> dict:
    if not BVID.fullmatch(bvid) or not provider or not model:
        raise ValueError("A valid BV ID, configured provider and model are required")
    if not video_understanding and screenshots:
        raise ValueError("Text-only comparison must not request screenshots")
    request = {"video_url": f"https://www.bilibili.com/video/{bvid}", "platform": "bilibili",
            "quality": "medium", "provider_id": provider, "model_name": model,
            "style": "minimal", "extras": extras, "video_understanding": video_understanding,
            "video_interval": 6, "grid_size": [2, 2], "screenshot": screenshots,
            "link": True, "format": ["link", "screenshot"] if screenshots else ["link"]}
    if long_video_chunk_seconds is not None:
        if not video_understanding or isinstance(long_video_chunk_seconds, bool) or not isinstance(long_video_chunk_seconds, int) or long_video_chunk_seconds <= 0:
            raise ValueError("Time-aligned video chunks require visual input and a positive integer window")
        request["long_video_chunk_seconds"] = long_video_chunk_seconds
    return request


def save_state(directory: Path, state: dict, status: str) -> None:
    state.update(state=status, updated_at=now())
    write_json(directory / "task.json", state)


def submit(client: Client, root: Path, bvid: str, request: dict, retry_failed: bool = False,
           *, single_pass: bool = False, run_variant: str = "") -> tuple[Path, dict]:
    if run_variant and not single_pass:
        raise ValueError("Run variants require an explicit single-pass stage")
    stage = single_pass_stage(request, run_variant) if single_pass else stage_name(request["extras"])
    directory = stage_path(root, bvid, stage)
    if stage.startswith("supplement-"):
        initial = stage_path(root, bvid, "initial") / "result.json"
        if not initial.exists():
            raise ValueError("Supplement requires a preserved successful initial result")
    fingerprint = hashlib.sha256(json_bytes(request)).hexdigest()
    with stage_lock(directory):
        state_file = directory / "task.json"
        if state_file.exists():
            state = read_json(state_file)
            if state["request_sha256"] != fingerprint or state["backend_url"] != client.base_url:
                raise ValueError("Existing stage has different request parameters; preserved request cannot change")
            preserved_request = read_json(directory / "request.json")
            original_parameters = {k: v for k, v in preserved_request.items() if k != "task_id"}
            if (hashlib.sha256(json_bytes(original_parameters)).hexdigest() != fingerprint
                    or preserved_request.get("task_id") != state["task_id"]):
                raise ValueError("Preserved request was modified; refusing to resume")
            if state["state"] != "PREPARED":
                if not retry_failed or (directory / "result.json").exists():
                    return directory, state
                observed = client.status(state["task_id"])
                if observed.get("code") != 500:
                    raise ValueError("Retry refused: backend has not confirmed this task failed")
        else:
            task_id = str(uuid.uuid4())
            request = {**request, "task_id": task_id}
            write_json(directory / "request.json", request, immutable=True)
            state = {"schema_version": SINGLE_PASS_VERSION if single_pass else VERSION,
                     "bvid": bvid, "stage": stage, "task_id": task_id,
                     "processing_mode": "single_pass" if single_pass else "two_stage",
                     "input_modality": "multimodal" if request["video_understanding"] else "text_only",
                     "run_variant": run_variant or None,
                     "provider_id": request["provider_id"], "model_name": request["model_name"],
                     "backend_url": client.base_url, "created_at": now(), "request_sha256": fingerprint,
                     "attempts": [], "state": "PREPARED"}
            write_json(state_file, state)
        request = read_json(directory / "request.json")
        attempt = {"number": len(state["attempts"]) + 1, "started_at": now(), "state": "SUBMITTING"}
        state["attempts"].append(attempt)
        save_state(directory, state, "SUBMITTING")
        try:
            response = client.request("/api/generate_note", request)
        except (OSError, ValueError, urllib.error.URLError) as exc:
            # POST might have reached the service. Poll this known ID on resume.
            attempt.update(state="SUBMISSION_UNCERTAIN", error_type=type(exc).__name__, ended_at=now())
            save_state(directory, state, "SUBMISSION_UNCERTAIN")
            raise
        received_at = now()
        write_json(directory / "submissions" / f"{attempt['number']:04d}.json",
                   {"received_at": received_at, "response": response}, immutable=True)
        if response.get("code") != 0:
            attempt.update(state="REJECTED", ended_at=received_at, api_code=response.get("code"))
            save_state(directory, state, "REJECTED")
            return directory, state
        if (response.get("data") or {}).get("task_id") != state["task_id"]:
            save_state(directory, state, "SUBMISSION_UNCERTAIN")
            raise ValueError("Backend task ID differs from persisted task ID")
        attempt.update(state="ACCEPTED", ended_at=received_at)
        save_state(directory, state, "PENDING")
        return directory, state


def localize_assets(client: Client, directory: Path, markdown: str) -> dict:
    index_path = directory / "assets.json"
    previous = read_json(index_path) if index_path.exists() else {"images": []}
    images = {item["original_url"]: item for item in previous["images"]}
    references = list(dict.fromkeys(next(group for group in match.groups() if group is not None)
                                    for match in IMAGE_URL.finditer(markdown)))
    replacements = {}
    for reference in references:
        entry = images.get(reference)
        if entry and entry.get("status") == "downloaded":
            asset = directory / entry["local_path"]
            if not asset.exists() or hashlib.sha256(asset.read_bytes()).hexdigest() != entry["sha256"]:
                raise ValueError("Preserved screenshot missing or changed")
            replacements[reference] = entry["local_path"]
            continue
        url = client.screenshot_url(reference)
        entry = {"original_url": reference, "checked_at": now()}
        if url is None:
            entry.update(status="not_localized", reason="outside_local_bilinote_screenshot_scope")
        else:
            try:
                blob, extension = client.download_image(url)
                digest = hashlib.sha256(blob).hexdigest()
                relative = "assets/" + digest + extension
                write_atomic(directory / relative, blob, immutable=True)
                entry.update(status="downloaded", source_url=url, collected_at=now(), local_path=relative,
                             sha256=digest, byte_size=len(blob))
                replacements[reference] = relative
            except (OSError, ValueError, urllib.error.URLError) as exc:
                entry.update(status="download_failed", error_type=type(exc).__name__)
        images[reference] = entry
    manifest = {"schema_version": VERSION, "images": list(images.values())}
    write_json(index_path, manifest)
    def replace_image(match):
        group = next(i for i in range(1, 4) if match.group(i) is not None)
        original = match.group(group)
        start, end = match.start(group) - match.start(), match.end(group) - match.start()
        return match.group(0)[:start] + replacements.get(original, original) + match.group(0)[end:]
    localized = IMAGE_URL.sub(replace_image, markdown)
    write_atomic(directory / "note.md", localized.encode("utf-8"))
    return manifest


def export_result(client: Client, directory: Path, response: dict | None = None) -> dict:
    with stage_lock(directory):
        state = read_json(directory / "task.json")
        if response is None:
            preserved = directory / "response.json"
            response = read_json(preserved) if preserved.exists() else client.status(state["task_id"])
        data = response.get("data") or {}
        result = data.get("result")
        if response.get("code") != 0 or data.get("status") != "SUCCESS" or not isinstance(result, dict):
            raise ValueError("Only a completed final task result can be exported")
        markdown = result.get("markdown")
        if not isinstance(markdown, str) or not markdown.strip():
            raise ValueError("Completed task has no final Markdown")
        write_json(directory / "response.json", response, immutable=True)
        write_json(directory / "result.json", result, immutable=True)
        write_atomic(directory / "note.original.md", markdown.encode("utf-8"), immutable=True)
        state.setdefault("result_collected_at", now())
        state["markdown_sha256"] = hashlib.sha256(markdown.encode("utf-8")).hexdigest()
        assets = localize_assets(client, directory, markdown)
        state["asset_failures"] = sum(i["status"] == "download_failed" for i in assets["images"])
        state.setdefault("exported_at", now())
        save_state(directory, state, "SUCCESS")
        return state


def poll(client: Client, directory: Path) -> dict:
    state = read_json(directory / "task.json")
    if (directory / "result.json").exists():
        return export_result(client, directory)
    response = client.status(state["task_id"])
    status = "FAILED" if response["code"] == 500 else (response.get("data") or {}).get("status")
    if response["code"] not in {0, 500} or not isinstance(status, str):
        raise ValueError("Unexpected task-status API result")
    observed_at = now()
    with stage_lock(directory):
        state = read_json(directory / "task.json")
        observation = {"observed_at": observed_at, "status": status, "api_code": response["code"],
                       "message": (response.get("data") or {}).get("message", response.get("msg"))}
        with (directory / "observations.jsonl").open("a", encoding="utf-8", newline="\n") as output:
            output.write(json.dumps(observation, ensure_ascii=False) + "\n")
        state["last_observed_at"] = observed_at
        save_state(directory, state, "EXPORTING" if status == "SUCCESS" else status)
    if status == "SUCCESS":
        return export_result(client, directory, response)
    return state


def wait(client: Client, directory: Path, timeout: float, interval: float) -> dict:
    deadline = time.monotonic() + timeout
    last_status = None
    while True:
        state = poll(client, directory)
        if state["state"] != last_status:
            print(json.dumps({"task_id": state["task_id"], "stage": state["stage"], "state": state["state"],
                              "observed_at": state.get("last_observed_at", now())}), flush=True)
            last_status = state["state"]
        if state["state"] in {"SUCCESS", "FAILED"} or time.monotonic() >= deadline:
            return state
        time.sleep(min(interval, max(0, deadline - time.monotonic())))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", default="http://127.0.0.1:8483")
    parser.add_argument("--root", type=Path, default=ROOT)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("health")
    handoff = commands.add_parser("prepare-agent", help="Prepare archived subtitles and grids for a Codex subagent")
    handoff.add_argument("--bvid", required=True)
    handoff.add_argument("--stage", required=True, help="Existing BiliNote source stage")
    handoff.add_argument("--output", type=Path, required=True)
    check = commands.add_parser("verify-agent", help="Verify the returned local note and its cited evidence")
    check.add_argument("--output", type=Path, required=True)
    submit_parser = commands.add_parser("submit")
    submit_parser.add_argument("--bvid", required=True)
    submit_parser.add_argument("--provider", required=True)
    submit_parser.add_argument("--model", required=True)
    submit_parser.add_argument("--extras-file", type=Path)
    submit_parser.add_argument("--single-pass", action="store_true",
                               help="One independent pass per model; use the uniform financial-viewpoint remarks unless --extras-file is supplied")
    submit_parser.add_argument("--screenshots", action="store_true")
    submit_parser.add_argument("--text-only", action="store_true")
    submit_parser.add_argument("--run-variant", default="", help="Local audit namespace for an explicitly authorized compatibility retry; creates a fresh task UUID")
    submit_parser.add_argument("--retry-failed", action="store_true")
    for command in ("wait", "export"):
        sub = commands.add_parser(command)
        sub.add_argument("--bvid", required=True)
        sub.add_argument("--stage", default="initial")
        if command == "wait":
            sub.add_argument("--timeout", type=float, default=1800)
            sub.add_argument("--interval", type=float, default=15)
    args = parser.parse_args(argv)
    try:
        if args.command in {"prepare-agent", "verify-agent"}:
            from . import subagent_notes
            if args.command == "prepare-agent":
                source = stage_path(args.root, args.bvid, args.stage)
                packet = subagent_notes.prepare(source, args.output)
                report = {"inputs": str(args.output / "inputs.json"), "segment_count": packet["segment_count"],
                          "grids": len(packet["images"])}
            else:
                report = subagent_notes.verify(args.output)
            print(json.dumps(report, ensure_ascii=False))
            return 0
        client = Client(args.base_url)
        if args.command == "health":
            health = client.request("/api/sys_health")
            models = client.request("/api/model_list")
            safe = {"checked_at": now(), "health": health,
                    "models": [{k: m.get(k) for k in ("id", "provider_id", "model_name")}
                               for m in (models.get("data") or [])]}
            print(json.dumps(safe, ensure_ascii=False, indent=2))
            return 0 if health["code"] == 0 and models["code"] == 0 else 2
        if args.command == "submit":
            extras = args.extras_file.read_text(encoding="utf-8-sig") if args.extras_file else (SINGLE_PASS_REMARKS if args.single_pass else "")
            if args.extras_file and not extras.strip():
                raise ValueError("Supplement question file must not be empty")
            directory, state = submit(client, args.root, args.bvid,
                make_request(args.bvid, args.provider, args.model, extras, args.screenshots, video_understanding=not args.text_only), args.retry_failed,
                single_pass=args.single_pass, run_variant=args.run_variant)
        else:
            directory = stage_path(args.root, args.bvid, args.stage)
            if args.command == "wait":
                if args.timeout < 0 or not 1 <= args.interval <= 60:
                    raise ValueError("Timeout must be nonnegative and interval must be 1–60 seconds")
                state = wait(client, directory, args.timeout, args.interval)
            else:
                state = export_result(client, directory)
        print(json.dumps({k: state[k] for k in ("bvid", "stage", "task_id", "state")}
                         | {"directory": str(directory)}, ensure_ascii=False))
        if state["state"] in {"FAILED", "REJECTED"}:
            return 2
        return 0 if args.command != "wait" or state["state"] == "SUCCESS" else 3
    except (OSError, ValueError, KeyError, urllib.error.URLError) as exc:
        # The API may include provider errors; do not echo arbitrary server content or secrets.
        print(json.dumps({"error_type": type(exc).__name__, "message": "Operation incomplete; inspect the saved task and retry/resume as appropriate."}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
