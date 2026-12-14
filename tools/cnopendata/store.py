"""Immutable response observations and resumable, bounded request plans."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from .client import APIError, ENDPOINTS, CnOpenDataClient, validate_params

SCHEMA_VERSION = "finml.cnopendata.raw_response/0.1.0"
OFFICIAL_DOCS = {
    "posts": "https://www.cnopendata.com/api-store/guba-posts",
    "replies": "https://www.cnopendata.com/api-store/guba-reply",
    "xueqiu_posts": "https://www.cnopendata.com/api-store/xueqiu-posts",
}


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def fingerprint(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def atomic_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(value, stream, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, path)
    except BaseException:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def validate_plan(plan: Mapping[str, Any], *, max_requests: int, probe: bool = False) -> dict[str, Any]:
    if not isinstance(plan, Mapping):
        raise ValueError("request plan must be a JSON object")
    endpoint = plan.get("endpoint")
    if endpoint not in ENDPOINTS:
        raise ValueError("plan endpoint must be posts or replies")
    requests = plan.get("requests")
    if not isinstance(requests, list) or not requests:
        raise ValueError("plan requests must be a nonempty array of explicit params objects")
    if not 1 <= max_requests <= 1000 or len(requests) > max_requests:
        raise ValueError("plan exceeds the explicit request limit (maximum 1000)")
    scope = plan.get("scope")
    if not isinstance(scope, dict):
        raise ValueError("plan scope must be an object")
    if not probe:
        try:
            start = date.fromisoformat(scope["start_date"])
            end = date.fromisoformat(scope["end_date"])
        except (KeyError, TypeError, ValueError):
            raise ValueError("collect scope requires explicit start_date/end_date (YYYY-MM-DD)") from None
        if start > end:
            raise ValueError("scope start_date cannot be after end_date")
        if not isinstance(scope.get("timezone"), str) or not scope["timezone"]:
            raise ValueError("collect scope requires a timezone")
    unique = []
    seen = set()
    for request in requests:
        if not isinstance(request, dict) or set(request) != {"params"}:
            raise ValueError("each request must contain exactly one params object")
        params = validate_params(request["params"])
        key = fingerprint(params)
        if key not in seen:
            unique.append({"params": params})
            seen.add(key)
    records_path = plan.get("records_path")
    if records_path is not None and (not isinstance(records_path, str) or not records_path.strip()):
        raise ValueError("records_path must be a nonempty dotted JSON path or null")
    return {"plan_version": "0.1.0", "endpoint": endpoint, "scope": scope,
            "requests": unique, "records_path": records_path,
            "input_request_count": len(requests), "unique_request_count": len(unique),
            "scope_filter_verification": "not_verified", "pagination_completeness": "unknown"}


def count_records(payload: Any, path: str | None) -> tuple[int | None, str]:
    if path is None:
        return None, "not_configured"
    value = payload
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            return None, "configured_path_not_found"
        value = value[part]
    if not isinstance(value, list):
        return None, "configured_path_not_array"
    return len(value), "configured_path_array"


def verify_envelope(envelope: Mapping[str, Any], *, request_id: str, endpoint: str,
                    params: Mapping[str, Any], records_path: str | None,
                    expected_hash: str | None = None) -> None:
    if expected_hash is not None and fingerprint(envelope) != expected_hash:
        raise ValueError("Saved response failed whole-envelope integrity verification")
    if (envelope.get("schema_version") != SCHEMA_VERSION or envelope.get("request_id") != request_id
            or envelope.get("endpoint") != endpoint or envelope.get("public_query_params") != params):
        raise ValueError("Saved response does not match its requested identity and parameters")
    if fingerprint(envelope.get("payload")) != envelope.get("payload_sha256"):
        raise ValueError("Saved response payload hash does not match")
    try:
        observed, first_seen, available = [datetime.fromisoformat(envelope[name]) for name in ("observed_at", "first_seen_at", "available_at")]
        if any(value.utcoffset() is None for value in (observed, first_seen, available)) or first_seen != observed or available < observed:
            raise ValueError("Invalid observation timeline")
    except (KeyError, TypeError, ValueError):
        raise ValueError("Saved response has invalid observation timestamps") from None
    if envelope.get("published_at") is not None or envelope.get("known_from") is not None or envelope.get("historical_content_version") != "unverified":
        raise ValueError("Provider response envelope must not invent publication evidence")
    if not isinstance(envelope.get("http_status"), int) or not 200 <= envelope["http_status"] < 300:
        raise ValueError("Saved response must have an HTTP success status")
    payload = envelope.get("payload")
    if not isinstance(payload, (dict, list)):
        raise ValueError("Saved response has an unsupported payload")
    if isinstance(payload, dict) and (payload.get("success") is False or ("code" in payload and str(payload["code"]) != "0")):
        raise ValueError("A failed provider response cannot be marked saved-success")
    verified = isinstance(payload, dict) and (payload.get("success") is True or str(payload.get("code")) == "0")
    expected_status = "api_success" if verified else "http_success_unverified_envelope"
    if envelope.get("application_status") != expected_status:
        raise ValueError("Saved application status does not match the payload")
    count, shape = count_records(payload, records_path)
    if envelope.get("record_count") != count or envelope.get("record_shape_status") != shape:
        raise ValueError("Saved record counts do not match the configured payload path")


def _run_plan(client: CnOpenDataClient, plan: Mapping[str, Any], output_dir: Path | str,
             run_id: str, *, max_requests: int, probe: bool = False) -> dict[str, Any]:
    """Execute only listed queries. Resume successes; stop at first failure.

    This is request-plan completion, never a claim of complete provider history.
    To observe new data for the same query, use a new run_id.
    """
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", run_id) or run_id.endswith("."):
        raise ValueError("run_id must be a safe directory name of at most 96 characters")
    if run_id.upper().split(".")[0] in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}:
        raise ValueError("run_id cannot be a reserved Windows name")
    plan = validate_plan(plan, max_requests=max_requests, probe=probe)
    _, secret_count = client.redact(plan)
    if secret_count:
        raise ValueError("request plan must not contain credentials")
    plan_hash = fingerprint({"plan": plan, "auth_mode": client.auth_mode})
    folder = Path(output_dir).resolve() / run_id
    folder.mkdir(parents=True, exist_ok=True)
    manifest_path = folder / "manifest.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("plan_hash") != plan_hash:
            raise ValueError("Existing run_id has a different plan; use a new run_id")
    else:
        if any(path.name != ".run.lock" for path in folder.iterdir()):
            raise ValueError("Run directory already contains files without a manifest")
        manifest = {"run_id": run_id, "plan_hash": plan_hash, "plan": plan,
                    "created_at": now_utc(), "updated_at": now_utc(), "status": "pending",
                    "auth_mode": client.auth_mode,
                    "auth_documentation_status": ("posts_bearer_verified_on_bounded_sample_2026-10-29"
                                                  if plan["endpoint"] == "posts" and client.auth_mode == "bearer"
                                                  else "replies_bearer_verified_on_empty_response_2026-10-29"
                                                  if plan["endpoint"] == "replies" and client.auth_mode == "bearer"
                                                  else "generic_example_not_endpoint_verified"),
                    "endpoint_documentation": OFFICIAL_DOCS[plan["endpoint"]],
                    "source_coverage": "unknown", "pagination_completeness": "unknown",
                    "requests": {}, "normalized_records": "not_produced_by_collector_use_separate_normalizer"}
        atomic_json(manifest_path, manifest)
    for index, request in enumerate(plan["requests"]):
        key = fingerprint({"endpoint": plan["endpoint"], "params": request["params"]})
        response_path = folder / "responses" / f"{index:04d}-{key}.json"
        prior = manifest["requests"].get(key, {})
        if prior.get("status") == "saved":
            if not response_path.exists():
                raise ValueError("A saved response is missing; repair the run instead of silently refetching")
            saved = json.loads(response_path.read_text(encoding="utf-8"))
            if not prior.get("envelope_sha256"):
                raise ValueError("Saved checkpoint lacks whole-envelope integrity metadata")
            verify_envelope(saved, request_id=key, endpoint=plan["endpoint"], params=request["params"],
                            records_path=plan["records_path"], expected_hash=prior["envelope_sha256"])
            continue
        if response_path.exists():
            # Recover a crash between durable response storage and checkpoint update.
            envelope = json.loads(response_path.read_text(encoding="utf-8"))
            verify_envelope(envelope, request_id=key, endpoint=plan["endpoint"], params=request["params"],
                            records_path=plan["records_path"])
        else:
            try:
                result = client.fetch(plan["endpoint"], request["params"])
            except APIError as error:
                manifest["requests"][key] = {"status": "failed", "index": index,
                                               "error": error.as_dict(), "attempted_at": now_utc()}
                manifest["status"] = "failed"
                manifest["updated_at"] = now_utc()
                atomic_json(manifest_path, manifest)
                raise
            record_count, shape_status = count_records(result.payload, plan["records_path"])
            envelope = {"schema_version": SCHEMA_VERSION, "provider": "CnOpenData",
                        "upstream_platform": "xueqiu" if plan["endpoint"] == "xueqiu_posts" else "eastmoney_guba", "endpoint": plan["endpoint"],
                        "request_id": key, "public_query_params": request["params"],
                        "observed_at": result.observed_at, "first_seen_at": result.observed_at,
                        "available_at": now_utc(), "published_at": None, "known_from": None,
                        "historical_content_version": "unverified",
                        "http_status": result.http_status, "api_code": result.api_code,
                        "application_status": result.application_status, "attempts": result.attempts,
                        "redactions_applied": result.redactions_applied,
                        "payload_sha256": fingerprint(result.payload), "payload": result.payload,
                        "record_count": record_count, "record_shape_status": shape_status,
                        "source_coverage": "unknown", "pagination_completeness": "unknown"}
            atomic_json(response_path, envelope)
        manifest["requests"][key] = {"status": "saved", "index": index,
                                       "response_file": response_path.relative_to(folder).as_posix(),
                                       "observed_at": envelope["observed_at"],
                                       "application_status": envelope["application_status"],
                                       "record_count": envelope["record_count"],
                                       "envelope_sha256": fingerprint(envelope)}
        manifest["status"] = "in_progress"
        manifest["updated_at"] = now_utc()
        atomic_json(manifest_path, manifest)
    verified = all(item.get("application_status") == "api_success" for item in manifest["requests"].values())
    manifest["status"] = "bounded_requests_complete" if verified else "responses_saved_application_status_unverified"
    manifest["updated_at"] = now_utc()
    atomic_json(manifest_path, manifest)
    return manifest


@contextmanager
def run_lock(folder: Path):
    """OS lock releases on process exit, including crashes; the file may remain."""
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / ".run.lock").open("a+b") as stream:
        if stream.tell() == 0:
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise ValueError("This run_id is already in use") from None
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def run_plan(client: CnOpenDataClient, plan: Mapping[str, Any], output_dir: Path | str,
             run_id: str, *, max_requests: int, probe: bool = False) -> dict[str, Any]:
    # Validate the path before touching the filesystem or acquiring the lock.
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", run_id) or run_id.endswith("."):
        raise ValueError("Invalid run_id")
    if run_id.upper().split(".")[0] in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}:
        raise ValueError("run_id cannot be a reserved Windows name")
    validate_plan(plan, max_requests=max_requests, probe=probe)
    _, secret_count = client.redact(plan)
    if secret_count:
        raise ValueError("request plan must not contain credentials")
    folder = Path(output_dir).resolve() / run_id
    with run_lock(folder):
        return _run_plan(client, plan, output_dir, run_id, max_requests=max_requests, probe=probe)
