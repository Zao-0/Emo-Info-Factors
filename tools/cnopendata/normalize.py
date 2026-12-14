"""Normalize verified CnOpenData post fields without inventing historical availability.

Run: python -m tools.cnopendata.normalize --run-dir RAW_RUN --output NORMALIZED_STORE
No network access or credential reads occur in this module.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

from .store import run_lock, verify_envelope


VERSION = "0.1.0"
POST_SCHEMA = "finml.raw_retail_post/0.1.0"
ENGAGEMENT_SCHEMA = "finml.engagement_snapshot/0.1.0"
METRICS = ("read_count", "comment_count", "like_count", "share_count")
TEXT_FIELDS = ("title", "content", "image_urls")


class NormalizationError(ValueError):
    """Only safe fixed messages, never arbitrary provider text."""


def canonical(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.utcoffset() is None:
            return None
        return parsed.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def time_value(value: Any) -> tuple[str | None, str]:
    if value is None or value == "":
        return None, "not_reported"
    parsed = parse_time(value)
    if parsed is None:
        return None, "invalid_or_timezone_missing"
    return parsed.isoformat().replace("+00:00", "Z"), "reported_offset_timestamp"


def identifier(value: Any, *, required: bool = False) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        if required:
            raise NormalizationError("missing_or_invalid_post_id")
        return None
    result = str(value).strip()
    if not result:
        if required:
            raise NormalizationError("missing_or_invalid_post_id")
        return None
    return result


def optional_text(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def add_record_hash(record: dict[str, Any]) -> dict[str, Any]:
    return {**record, "record_sha256": digest(record)}


def verify_record_hash(record: Any) -> None:
    if not isinstance(record, dict) or record.get("record_sha256") != digest(
            {key: value for key, value in record.items() if key != "record_sha256"}):
        raise NormalizationError("normalized_record_integrity_failure")


def load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"),
                          parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
    except (OSError, UnicodeError, ValueError):
        raise NormalizationError("unreadable_or_invalid_json") from None


def validators() -> tuple[Draft202012Validator, Draft202012Validator]:
    folder = Path(__file__).resolve().parents[2] / "contracts" / "information-v2.1"
    result = []
    for name in ("raw_retail_post.schema.json", "engagement_snapshot.schema.json"):
        schema = load_json(folder / name)
        Draft202012Validator.check_schema(schema)
        result.append(Draft202012Validator(schema, format_checker=FormatChecker()))
    return tuple(result)


def validate_record(record: dict[str, Any], validator: Draft202012Validator) -> None:
    if next(validator.iter_errors(record), None) is not None:
        raise NormalizationError("normalized_schema_validation_failure")
    verify_record_hash(record)
    available = parse_time(record["available_at"])
    observed = parse_time(record.get("observed_at", record.get("first_seen_at")))
    if available is None or observed is None or available < observed:
        raise NormalizationError("normalized_time_order_failure")


@contextmanager
def output_lock(folder: Path):
    # The OS releases the lock even if the process exits without running finally.
    # Its persistent .run.lock file is harmless and is never used as a sentinel.
    with ExitStack() as stack:
        try:
            stack.enter_context(run_lock(folder))
        except ValueError:
            raise NormalizationError("normalization_store_locked") from None
        yield


def atomic_create(path: Path, value: Any) -> None:
    """Called under the store lock; existing immutable files are never replaced."""
    if path.exists():
        raise NormalizationError("immutable_output_already_exists")
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".normalize-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(canonical(value) + b"\n")
            stream.flush()
            os.fsync(stream.fileno())
        # A hard link atomically creates the final name without overwrite semantics.
        os.link(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def source_ref(run_dir: Path, response_path: Path, envelope_sha: str,
               row_index: int, row: dict[str, Any]) -> dict[str, Any]:
    return {"run_dir": str(run_dir), "response_file": response_path.relative_to(run_dir).as_posix(),
            "response_file_sha256": envelope_sha, "row_index": row_index,
            "source_row_sha256": digest(row)}


def normalize_row(row: Any, envelope: dict[str, Any], ref: dict[str, Any],
                  available_at: str) -> tuple[dict[str, Any], dict[str, Any]]:
    if not isinstance(row, dict):
        raise NormalizationError("row_is_not_an_object")
    post_id = identifier(row.get("post_id"), required=True)
    author_id = identifier(row.get("author_id"))
    for field in TEXT_FIELDS:
        if row.get(field) is not None and not isinstance(row[field], str):
            raise NormalizationError("unverified_text_field_shape")
    content = {field: row.get(field) for field in TEXT_FIELDS}
    published, published_status = time_value(row.get("post_time"))
    observed, _ = time_value(envelope.get("observed_at"))
    if observed is None:
        raise NormalizationError("invalid_response_observation_time")
    post_identity = "guba_post_" + digest({"platform": "eastmoney_guba", "post_id": post_id})
    # This revision includes source attribution/time metadata, never engagement or crawler_time.
    revision = {"post_id": post_id, "author_id": author_id,
                "author_nickname": optional_text(row.get("author_nickname")),
                "bar_code": identifier(row.get("bar_code")),
                "bar_name": optional_text(row.get("bar_name")),
                "post_time": optional_text(row.get("post_time")),
                "posting_client": optional_text(row.get("source")), "content": content}
    revision_sha = digest(revision)
    record_id = "rrp_" + digest({"post_identity": post_identity, "revision_sha256": revision_sha})
    record = add_record_hash({
        "schema_version": POST_SCHEMA, "normalizer_version": VERSION,
        "record_id": record_id, "post_identity": post_identity,
        "source_id": "cnopendata_guba_posts", "provider": "CnOpenData",
        "upstream_platform": "eastmoney_guba", "source_document_id": post_id,
        "source_revision_id": revision_sha, "revision_sha256": revision_sha,
        "content_sha256": digest(content), "source_url": None,
        "author_id": author_id, "author_namespace": "eastmoney_guba",
        "author_identity_status": "reported" if author_id is not None else "missing_or_invalid",
        "author_nickname": revision["author_nickname"], "posting_client": revision["posting_client"],
        "content_kind": "post", "publication_relation": "unknown",
        "content": content,
        "content_field_status": {field: "not_reported" if content[field] is None else "reported" for field in TEXT_FIELDS},
        "content_coverage": "provider_fields_only_fullness_unverified",
        "platform_target_hint": {"bar_code": revision["bar_code"], "bar_name": revision["bar_name"],
                                 "security_mapping_status": "unresolved"},
        "published_at": published, "published_at_raw": revision["post_time"],
        "published_at_status": published_status, "known_from": None,
        "first_seen_at": observed, "available_at": available_at,
        "historical_content_version": "unverified", "historical_replay_eligible": False,
        "source_observation": ref, "source_coverage": "unknown",
    })
    metrics = {}
    for metric in METRICS:
        value = row.get(metric)
        valid = isinstance(value, int) and not isinstance(value, bool) and value >= 0
        metrics[metric] = {"value": value if valid else None,
                           "status": "observed" if valid else "not_reported" if value is None else "invalid_value"}
    provider_crawler, crawler_status = time_value(row.get("crawler_time"))
    last_reply, last_reply_status = time_value(row.get("last_reply_time"))
    snapshot_identity = {"post_record_id": record_id, "observed_at": observed, "metrics": metrics,
                         "provider_crawler_time_raw": optional_text(row.get("crawler_time")),
                         "last_reply_time_raw": optional_text(row.get("last_reply_time"))}
    snapshot = add_record_hash({
        "schema_version": ENGAGEMENT_SCHEMA, "normalizer_version": VERSION,
        "record_id": "ges_" + digest(snapshot_identity), "post_record_id": record_id,
        "post_identity": post_identity, "source_document_id": post_id,
        "source_id": "cnopendata_guba_posts", "provider": "CnOpenData",
        "upstream_platform": "eastmoney_guba", "observed_at": observed,
        "available_at": available_at, "metrics": metrics,
        "provider_crawler_time": provider_crawler,
        "provider_crawler_time_raw": snapshot_identity["provider_crawler_time_raw"],
        "provider_crawler_time_status": crawler_status,
        "last_reply_time": last_reply, "last_reply_time_raw": snapshot_identity["last_reply_time_raw"],
        "last_reply_time_status": last_reply_status,
        "observation_basis": "client_observed_provider_snapshot",
        "source_observation": ref, "historical_replay_eligible": False, "source_coverage": "unknown",
    })
    return record, snapshot


def persist_record(folder: Path, record: dict[str, Any], validator: Draft202012Validator,
                   *, comparison_fields: tuple[str, ...]) -> tuple[Path, dict[str, Any], bool]:
    validate_record(record, validator)
    path = folder / (record["record_id"] + ".json")
    if path.exists():
        try:
            existing = load_json(path)
            validate_record(existing, validator)
        except NormalizationError:
            raise NormalizationError("existing_output_integrity_failure") from None
        if any(existing.get(field) != record.get(field) for field in comparison_fields):
            raise NormalizationError("immutable_identity_conflict")
        return path, existing, False
    atomic_create(path, record)
    return path, record, True


def verify_source(envelope: Any, source_file: str,
                  provider_manifest: dict[str, Any] | None) -> str:
    """Bind each imported response to its saved request and explicit plan."""
    if not isinstance(envelope, dict) or envelope.get("payload_sha256") != digest(envelope.get("payload")):
        raise NormalizationError("source_payload_integrity_failure")
    if provider_manifest is None:
        return "unmanifested_payload_verified_file_sha256_pinned"
    plan = provider_manifest.get("plan")
    if (not isinstance(plan, dict) or plan.get("endpoint") not in {"posts", "replies"}
            or not isinstance(plan.get("requests"), list)
            or (plan.get("records_path") is not None and not isinstance(plan["records_path"], str))):
        raise NormalizationError("invalid_source_manifest_plan")
    request_id = envelope.get("request_id")
    if not isinstance(request_id, str):
        raise NormalizationError("invalid_source_request_identity")
    entry = provider_manifest["requests"].get(request_id)
    if not isinstance(entry, dict):
        raise NormalizationError("source_response_not_in_manifest")
    if entry.get("status") != "saved":
        raise NormalizationError("source_response_not_saved")
    if entry.get("response_file") != source_file:
        raise NormalizationError("source_response_file_mismatch")
    index = entry.get("index")
    if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(plan["requests"]):
        raise NormalizationError("invalid_source_request_index")
    request = plan["requests"][index]
    if not isinstance(request, dict) or not isinstance(request.get("params"), dict):
        raise NormalizationError("invalid_source_request_params")
    expected_id = digest({"endpoint": plan["endpoint"], "params": request["params"]})
    if request_id != expected_id:
        raise NormalizationError("source_request_identity_mismatch")
    declared_digest = entry.get("envelope_sha256")
    if declared_digest is not None and declared_digest != digest(envelope):
        raise NormalizationError("source_envelope_integrity_failure")
    try:
        verify_envelope(envelope, request_id=expected_id, endpoint=plan["endpoint"],
                        params=request["params"], records_path=plan.get("records_path"),
                        expected_hash=declared_digest)
    except (ValueError, TypeError, KeyError):
        raise NormalizationError("source_request_envelope_verification_failure") from None
    for field in ("observed_at", "application_status", "record_count"):
        if entry.get(field) != envelope.get(field):
            raise NormalizationError("source_checkpoint_metadata_mismatch")
    return "manifest_envelope_sha256_verified" if declared_digest else "legacy_payload_verified_file_sha256_pinned"


def normalize_run(run_dir: Path | str, output: Path | str) -> dict[str, Any]:
    run_dir, output = Path(run_dir).resolve(), Path(output).resolve()
    if output == run_dir or run_dir in output.parents or output in run_dir.parents:
        raise NormalizationError("input_and_output_must_be_separate")
    response_dir = run_dir / "responses"
    response_paths = sorted(response_dir.glob("*.json"))
    if not response_paths:
        raise NormalizationError("no_response_files")
    manifest_path = run_dir / "manifest.json"
    provider_manifest = load_json(manifest_path) if manifest_path.exists() else None
    if provider_manifest is not None and (not isinstance(provider_manifest, dict)
            or not isinstance(provider_manifest.get("requests"), dict)):
        raise NormalizationError("invalid_source_manifest")
    inputs = [{"file": path.relative_to(run_dir).as_posix(), "sha256": file_digest(path)} for path in response_paths]
    input_manifest_hash = file_digest(manifest_path) if manifest_path.exists() else None
    post_validator, engagement_validator = validators()
    manifest_id = "norm_" + digest({"run_dir": str(run_dir), "normalizer_version": VERSION})
    normalization_path = output / "manifests" / (manifest_id + ".json")
    with output_lock(output):
        previous = None
        if normalization_path.exists():
            previous = load_json(normalization_path)
            verify_record_hash(previous)
            if previous.get("input_responses") != inputs or previous.get("input_manifest_sha256") != input_manifest_hash:
                raise NormalizationError("previously_normalized_input_changed")
        # Preflight every file before writing records, including when resuming an
        # existing normalization. Orphans and failed checkpoints cannot slip in.
        verified_sources = []
        for source_input, response_path in zip(inputs, response_paths):
            envelope = load_json(response_path)
            if file_digest(response_path) != source_input["sha256"]:
                raise NormalizationError("source_file_changed_during_normalization")
            source_check = verify_source(envelope, source_input["file"], provider_manifest)
            verified_sources.append((source_input, response_path, envelope, source_check))
        if previous is not None:
            for item in previous["output_records"]:
                path = (output / item["file"]).resolve()
                if output not in path.parents:
                    raise NormalizationError("invalid_output_reference")
                stored = load_json(path)
                validator = post_validator if path.parent.name == "posts" else engagement_validator
                validate_record(stored, validator)
                if stored["record_sha256"] != item["record_sha256"]:
                    raise NormalizationError("previous_output_changed")
            return previous
        available_at = utc_now()
        counts = {"response_files": len(inputs), "input_rows": 0, "normalized_rows": 0,
                  "post_revisions_created": 0, "post_revisions_reused": 0,
                  "engagement_snapshots_created": 0, "engagement_snapshots_reused": 0,
                  "rejected_rows": 0, "skipped_response_files": 0}
        conflicts, references, outputs, seen_outputs = [], [], [], set()
        for source_input, response_path, envelope, source_check in verified_sources:
            reference = {**source_input, "computed_envelope_sha256": digest(envelope),
                         "integrity_basis": source_check, "rows": []}
            references.append(reference)
            payload = envelope.get("payload")
            if envelope.get("endpoint") != "posts":
                counts["skipped_response_files"] += 1
                conflicts.append({"file": source_input["file"], "reason": "unsupported_endpoint_raw_retained"})
                continue
            if (envelope.get("provider") != "CnOpenData" or envelope.get("upstream_platform") != "eastmoney_guba"
                    or envelope.get("application_status") != "api_success" or not isinstance(payload, dict)
                    or payload.get("success") is not True or not isinstance(payload.get("data"), list)):
                counts["skipped_response_files"] += 1
                conflicts.append({"file": source_input["file"], "reason": "unverified_post_response_shape_or_status"})
                continue
            observed = parse_time(envelope.get("observed_at"))
            upstream_available = parse_time(envelope.get("available_at"))
            normalized_at = parse_time(available_at)
            if observed is None or upstream_available is None or not observed <= upstream_available <= normalized_at:
                raise NormalizationError("source_time_order_failure")
            for index, row in enumerate(payload["data"]):
                counts["input_rows"] += 1
                try:
                    ref = source_ref(run_dir, response_path, source_input["sha256"], index, row)
                    post, snapshot = normalize_row(row, envelope, ref, available_at)
                    # Reject unsupported rows before either immutable output is written.
                    validate_record(post, post_validator)
                    validate_record(snapshot, engagement_validator)
                    post_path, stored_post, post_created = persist_record(
                        output / "posts", post, post_validator,
                        comparison_fields=("record_id", "post_identity", "revision_sha256", "content_sha256"))
                    snapshot_path, stored_snapshot, snapshot_created = persist_record(
                        output / "engagement", snapshot, engagement_validator,
                        comparison_fields=("record_id", "post_record_id", "observed_at", "metrics",
                                           "provider_crawler_time_raw", "last_reply_time_raw"))
                    if parse_time(post["first_seen_at"]) < parse_time(stored_post["first_seen_at"]):
                        conflicts.append({"file": source_input["file"], "row_index": index,
                                          "reason": "earlier_observation_arrived_immutable_first_seen_not_rewritten",
                                          "record_id": post["record_id"]})
                    counts["normalized_rows"] += 1
                    counts["post_revisions_created" if post_created else "post_revisions_reused"] += 1
                    counts["engagement_snapshots_created" if snapshot_created else "engagement_snapshots_reused"] += 1
                    reference["rows"].append({"row_index": index, "post_record_id": post["record_id"],
                                              "engagement_record_id": snapshot["record_id"]})
                    for path, stored in ((post_path, stored_post), (snapshot_path, stored_snapshot)):
                        relative = path.relative_to(output).as_posix()
                        if relative not in seen_outputs:
                            outputs.append({"file": relative, "record_sha256": stored["record_sha256"]})
                            seen_outputs.add(relative)
                except NormalizationError as error:
                    if str(error) in {"normalized_record_integrity_failure", "immutable_identity_conflict",
                                      "existing_output_integrity_failure"}:
                        raise
                    counts["rejected_rows"] += 1
                    conflicts.append({"file": source_input["file"], "row_index": index, "reason": str(error)})
        if manifest_path.exists() and file_digest(manifest_path) != input_manifest_hash:
            raise NormalizationError("source_manifest_changed_during_normalization")
        result = add_record_hash({
            "schema_version": "finml.cnopendata.normalization_manifest/0.1.0",
            "normalizer_version": VERSION, "record_id": manifest_id,
            "status": "complete_with_conflicts" if conflicts else "complete",
            "source_run_dir": str(run_dir), "created_at": available_at,
            "input_responses": inputs, "input_manifest_sha256": input_manifest_hash,
            "source_response_mapping": references, "output_records": outputs,
            "counts": counts, "conflicts": conflicts, "source_coverage": "unknown",
            "pagination_completeness": "unknown", "historical_replay_eligible": False,
            "ip_address_policy": "not_copied_to_normalized_records_raw_response_retained",
        })
        atomic_create(normalization_path, result)
        return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = normalize_run(args.run_dir, args.output)
        print(json.dumps({"status": result["status"], "normalization_id": result["record_id"],
                          "counts": result["counts"], "source_coverage": "unknown"}))
        return 0 if result["status"] == "complete" else 2
    except (OSError, ValueError, TypeError, KeyError):
        print(json.dumps({"status": "failed", "error": "invalid_input_or_storage_integrity"}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
