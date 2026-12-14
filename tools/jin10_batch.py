"""Strict, source-pinned batch runner for the frozen Jin10 review scope.

This module only assembles human/model-authored JSONL candidates.  It performs
no candidate generation, semantic inference, network access, or API calls.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
import tempfile
import zipfile
from jin10_source_overlay import resolve as resolve_sources, read_overlay, OVERLAY_PATH, OVERLAY_SHA256


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "data/structured_events/jin10/_work/through_20260929_v1"
VERSION = "jin10-through-20260929-v1"
CHANNELS = {"flash", "news"}
SPAN_FIELDS = {"body", "headline", "publisher"}
PARTIAL_MISSING_REASONS = {"feed_missing", "not_reported"}
GAP_KEYS = (
    "unit_gaps",
    "taxonomy_fit_gap",
    "source_content_gap",
    "extraction_gap",
    "unresolved_candidates",
    "pit_exclusion",
    "context_review",
    "missing_reason",
    "source_ambiguity",
)


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def json_bytes(value) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def _require(condition, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _queue_path() -> Path:
    return WORK / "queue.json"


def read_queue() -> dict:
    path = _queue_path()
    _require(path.is_file(), f"Frozen queue is absent: {path}")
    queue = load(path)
    required = {
        "version", "cutoff_exclusive", "source_records", "jobs", "origins",
        "raw_sha256", "input_snapshot_sha256", "original_files",
    }
    _require(required <= set(queue), "Frozen queue is missing required manifest fields")
    _require(queue["version"] == VERSION, f"Unexpected queue version: {queue['version']}")
    _require(isinstance(queue["source_records"], int) and queue["source_records"] >= 0,
             "Invalid source_records")
    _require(isinstance(queue["jobs"], list) and isinstance(queue["origins"], dict),
             "Invalid queue jobs/origins")
    _require(len(queue["origins"]) == queue["source_records"],
             "source_records does not match origins")
    _require(set(queue["origins"].values()) <= CHANNELS, "Unknown Jin10 source channel")

    job_ids = [job.get("job_id") for job in queue["jobs"]]
    _require(len(job_ids) == len(set(job_ids)) and all(isinstance(x, str) for x in job_ids),
             "Duplicate or invalid job_id")
    assigned = []
    for job in queue["jobs"]:
        _require(set(job) >= {"job_id", "date", "record_ids", "lane"},
                 f"Malformed job: {job.get('job_id')}")
        _require(job["date"] in queue["raw_sha256"],
                 f"Job date has no frozen raw hash: {job['job_id']}")
        _require(isinstance(job["record_ids"], list) and
                 len(job["record_ids"]) == len(set(job["record_ids"])),
                 f"Duplicate record in job: {job['job_id']}")
        assigned.extend(job["record_ids"])
    _require(len(assigned) == len(set(assigned)), "A source record is assigned to multiple jobs")
    _require(set(assigned) == set(queue["origins"]),
             "Queue jobs do not exactly cover the frozen origin map")
    return queue


def jobs(lane: int | None = None) -> list[dict]:
    rows = read_queue()["jobs"]
    return [job for job in rows if lane is None or job["lane"] == lane]


def find_job(queue: dict, job_id: str | None) -> dict:
    _require(bool(job_id), "job_id is required")
    matches = [job for job in queue["jobs"] if job["job_id"] == job_id]
    _require(len(matches) == 1, f"Unknown job_id: {job_id}")
    return matches[0]


def _verify_frozen_inputs(queue: dict, job: dict) -> tuple[list[dict], dict]:
    """Verify frozen originals in the pinned snapshot, selected raw, and cutoff.

    Live collector files may grow after the scope is frozen. They are not the
    inputs to this extraction; every archived original must still match its
    original manifest hash, as must the snapshot and selected daily envelope.
    """
    queue_digest = sha256_file(_queue_path())
    snapshot = WORK / "input_snapshot.zip"
    _require(snapshot.is_file(), "Frozen input_snapshot.zip is absent")
    _require(sha256_file(snapshot) == queue["input_snapshot_sha256"],
             "Frozen input snapshot hash changed")

    with zipfile.ZipFile(snapshot) as archive:
        members = archive.namelist()
        for relative, expected in sorted(queue["original_files"].items()):
            member = relative.replace("\\", "/")
            _require(members.count(member) == 1,
                     f"Frozen original is absent or duplicated in snapshot: {relative}")
            _require(sha256_bytes(archive.read(member)) == expected,
                     f"Frozen original source hash changed: {relative}")
    for baseline in queue.get("baselines", []):
        path = ROOT / baseline["file"]
        _require(path.is_file(), f"Frozen baseline is absent: {baseline['file']}")
        _require(sha256_file(path) == baseline["sha256"],
                 f"Frozen baseline changed: {baseline['file']}")

    raw_path = WORK / "raw" / f"{job['date']}.json"
    _require(raw_path.is_file(), f"Frozen daily raw is absent: {raw_path}")
    raw_digest = sha256_file(raw_path)
    _require(raw_digest == queue["raw_sha256"][job["date"]],
             f"Frozen daily raw changed: {job['date']}")
    all_day = load(raw_path)
    _require(isinstance(all_day, list), "Frozen daily raw must be a JSON array")
    day_by_id = {row.get("record_id"): row for row in all_day}
    _require(len(day_by_id) == len(all_day), f"Duplicate record_id in raw/{job['date']}.json")
    wanted = set(job["record_ids"])
    _require(wanted <= set(day_by_id), f"Job records are absent from raw/{job['date']}.json")
    raw = [day_by_id[record_id] for record_id in job["record_ids"]]
    raw, effective_channels, revision_bindings = resolve_sources(raw,queue['origins'])

    unresolved = {
        item.get("source_record_id"): item
        for item in queue.get("source_hash_anomalies", [])
        if item.get("status") not in {"confirmed", "accepted", "resolved"}
    }
    affected = sorted((wanted & set(unresolved)) - {b['queued_record_id'] for b in revision_bindings})
    _require(not affected,
             "Source integrity review is required before build: " + ", ".join(affected))

    cutoff = datetime.fromisoformat(queue["cutoff_exclusive"])
    for row in raw:
        rid = row["record_id"]
        _require(rid in effective_channels, f"Source absent from origin map: {rid}")
        published = datetime.fromisoformat(row["published_at_bjt"])
        _require(published < cutoff, f"Source is at/after the frozen cutoff: {rid}")
        basis = row["content_hash"]["basis"]
        _require(basis in {"body_utf8", "headline_utf8"}, f"Unsupported hash basis: {rid}")
        field = basis.removesuffix("_utf8")
        _require(isinstance(row.get(field), str), f"Hash field is absent: {rid}/{field}")
        actual = sha256_bytes(row[field].encode("utf-8"))
        _require(actual == row["content_hash"]["value"],
                 f"Declared content hash does not match source text: {rid}")

    bindings = {
        "queue_sha256": queue_digest,
        "input_snapshot_sha256": queue["input_snapshot_sha256"],
        "daily_raw_sha256": raw_digest,
        "original_files_manifest_sha256": sha256_bytes(json.dumps(
            queue["original_files"], sort_keys=True, separators=(",", ":")
        ).encode("utf-8")),
        "verified_original_files": len(queue["original_files"]),
        "verified_baselines": len(queue.get("baselines", [])),
        "cutoff_exclusive": queue["cutoff_exclusive"],
    }
    if revision_bindings:
        bindings['source_overlay']={'path':str(OVERLAY_PATH.relative_to(WORK)).replace('\\','/'),'sha256':OVERLAY_SHA256}
        bindings['source_revision_bindings']=revision_bindings
    return raw, bindings

def effective_channels(queue,job,raw):
    return {r['record_id']:queue['origins'][old] for old,r in zip(job['record_ids'],raw,strict=True)}


def read_candidates(path: Path) -> tuple[list[dict], bytes]:
    _require(path.is_file(), f"Candidate JSONL is absent: {path}")
    payload = path.read_bytes()
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("Candidate file must be UTF-8 JSONL") from exc
    rows = []
    for line_no, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid candidate JSON on line {line_no}: {exc}") from exc
        _require(isinstance(row, dict), f"Candidate line {line_no} must be an object")
        rows.append(row)
    _require(rows, "Candidate JSONL is empty")
    _require(not text.lstrip().startswith("["), "Candidates must be JSONL, not a JSON array")
    return rows, payload


def _check_model_meta(meta, label: str) -> None:
    _require(isinstance(meta, dict), f"{label} review_meta is required")
    _require(isinstance(meta.get("model"), str) and meta["model"].strip(),
             f"{label} review_meta.model must be the literal reviewing model")
    _require(isinstance(meta.get("model_version"), str) and meta["model_version"].strip(),
             f"{label} review_meta.model_version must be literal")


def _check_span(span: dict, source: dict, label: str) -> None:
    _require(isinstance(span, dict), f"{label} must be an object")
    field = span.get("field")
    _require(field in SPAN_FIELDS, f"{label} has invalid field")
    text = source.get(field)
    _require(isinstance(text, str), f"{label} points to absent source field {field}")
    start, end, quote = span.get("start_char"), span.get("end_char"), span.get("quote")
    _require(isinstance(start, int) and not isinstance(start, bool) and
             isinstance(end, int) and not isinstance(end, bool),
             f"{label} requires integer start_char/end_char")
    _require(0 <= start < end <= len(text), f"{label} span is outside source text")
    _require(isinstance(quote, str) and text[start:end] == quote,
             f"{label} quote does not exactly match its half-open source span")
    if "mention" in span:
        _require(isinstance(span["mention"], str) and span["mention"] in quote,
                 f"{label} mention must occur inside quote")
        _require(span.get("role") in {"speaker", "described_subject", "publisher"},
                 f"{label} has invalid attribution role")


def _source_lookup(queue: dict, selected: list[dict], referenced_ids: set[str]) -> dict[str, dict]:
    found = {row["record_id"]: row for row in selected if row["record_id"] in referenced_ids}
    remaining = referenced_ids - set(found)
    if not remaining:
        return found
    for date in sorted(queue["raw_sha256"]):
        rows,_,_=resolve_sources(load(WORK / "raw" / f"{date}.json"),queue['origins'])
        for row in rows:
            if row["record_id"] in remaining:
                found[row["record_id"]] = row
        remaining -= set(found)
        if not remaining:
            break
    _require(not remaining, "Prior-context source is outside frozen scope: " + ", ".join(sorted(remaining)))
    return found


def validate_candidates(queue: dict, job: dict, raw: list[dict], annotations: list[dict]) -> dict[str, dict]:
    by_raw = {row["record_id"]: row for row in raw}
    ids = [annotation.get("source_record_id") for annotation in annotations]
    _require(len(ids) == len(set(ids)), "Duplicate candidate source_record_id")
    _require(len(annotations) == len(raw) and set(ids) == set(by_raw),
             "Every assigned source requires exactly one reviewed candidate")

    prior_ids = set()
    overlay_gaps={e['raw']['record_id']:e['binding']['source_content_gap'] for e in read_overlay()['entries'] if e['binding']['source_content_gap']}
    for annotation in annotations:
        review = annotation.get("information_review")
        if isinstance(review, dict):
            incrementality = review.get("incrementality", {})
            if isinstance(incrementality, dict):
                prior_ids.update(item.get("source_record_id") for item in
                                 incrementality.get("prior_context", []) if isinstance(item, dict))
    prior_ids.discard(None)
    context_sources = _source_lookup(queue, raw, prior_ids)

    for annotation in annotations:
        rid = annotation["source_record_id"]
        source = by_raw[rid]
        if rid in overlay_gaps:
            _require(bool(annotation.get('source_content_gap')),f'Recovered corrupt/missing source requires source_content_gap: {rid}')
            _require(annotation.get('missing_reason') in PARTIAL_MISSING_REASONS,f'Recovered corrupt/missing source requires missing_reason: {rid}')
            if annotation.get('events'):_require(annotation.get('coverage')=='partial',f'Recovered corrupt source cannot be complete: {rid}')
        _require(annotation.get("whole_source_read") is True,
                 f"whole_source_read must be true: {rid}")
        _require(annotation.get("content_hash") == source["content_hash"]["value"],
                 f"Candidate content hash does not match frozen source: {rid}")
        _check_model_meta(annotation.get("review_meta"), rid)
        events = annotation.get("events")
        _require(isinstance(events, list), f"events must be a list: {rid}")
        decision = annotation.get("decision")
        _require(decision in {"retain", "exclude"}, f"Invalid decision: {rid}")
        _require(bool(events) == (decision == "retain"),
                 f"retain/exclude contradicts events: {rid}")
        _require(isinstance(annotation.get("reason"), str) and annotation["reason"].strip(),
                 f"Candidate reason is required: {rid}")

        coverage = annotation.get("coverage", "complete" if events else "no_events")
        _require(coverage in ({"complete", "partial"} if events else {"no_events"}),
                 f"Coverage contradicts events: {rid}")
        if coverage == "partial":
            _require(bool(annotation.get("source_content_gap") or annotation.get("extraction_gap")),
                     f"partial requires a genuine source or representation gap: {rid}")
            _require(annotation.get("missing_reason") in
                     (PARTIAL_MISSING_REASONS | {"model_unavailable"}),
                     f"partial requires an explicit missing reason: {rid}")
        source_missing = (source.get("full_text_status") in {"metadata_only", "unavailable"}
                          or not source.get("body"))
        if source_missing:
            _require(bool(annotation.get("source_content_gap")),
                     f"Metadata-only source must be marked source_content_gap: {rid}")
            _require(annotation.get("missing_reason") in PARTIAL_MISSING_REASONS,
                     f"Metadata-only source must carry a missing source reason: {rid}")
            if events:
                _require(coverage == "partial",
                         f"Events from metadata-only text must remain partial: {rid}")
        for event in events:
            _require(isinstance(event, dict), f"Event candidate must be an object: {rid}")
            if event.get("subtype") == "coverage_update":
                _require(bool(annotation.get("taxonomy_fit_gap")),
                         f"coverage_update requires taxonomy_fit_gap: {rid}")

        review = annotation.get("information_review")
        _require(isinstance(review, dict), f"information_review is required: {rid}")
        _require(review.get("whole_source_read") is True,
                 f"information_review.whole_source_read must be true: {rid}")
        _check_model_meta(review.get("review_meta"), f"{rid}/information_review")
        _require(isinstance(review.get("communication_functions"), list),
                 f"information_review.communication_functions must be a list: {rid}")
        evidence = review.get("evidence")
        _require(isinstance(evidence, list) and evidence,
                 f"information_review.evidence requires at least one exact span: {rid}")
        for index, span in enumerate(evidence):
            _check_span(span, source, f"{rid}/evidence/{index}")
        attributions = review.get("attributions", [])
        _require(isinstance(attributions, list), f"attributions must be a list: {rid}")
        for index, span in enumerate(attributions):
            _check_span(span, source, f"{rid}/attributions/{index}")
        incrementality = review.get("incrementality")
        _require(isinstance(incrementality, dict) and
                 isinstance(incrementality.get("status"), str) and incrementality["status"].strip() and
                 isinstance(incrementality.get("reason"), str) and incrementality["reason"].strip(),
                 f"information_review.incrementality status/reason are required: {rid}")
        prior = incrementality.get("prior_context", [])
        _require(isinstance(prior, list), f"prior_context must be a list: {rid}")
        current_time = datetime.fromisoformat(source["published_at_utc"].replace("Z", "+00:00"))
        for index, span in enumerate(prior):
            prior_id = span.get("source_record_id") if isinstance(span, dict) else None
            _require(prior_id in context_sources,
                     f"Unknown prior-context source at {rid}/prior_context/{index}")
            prior_source = context_sources[prior_id]
            _check_span(span, prior_source, f"{rid}/prior_context/{index}")
            prior_time = datetime.fromisoformat(prior_source["published_at_utc"].replace("Z", "+00:00"))
            _require(prior_time <= current_time, f"Future prior context is forbidden: {rid}")
            if "known_from" in span:
                _require(span["known_from"] == prior_source["published_at_utc"],
                         f"prior_context.known_from must be publication time: {rid}")
    return context_sources


def _core_module():
    try:
        import jin10_review_core
    except ImportError as exc:
        raise RuntimeError("tools/jin10_review_core.py is required for build") from exc
    return jin10_review_core


def _zip_bytes(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(members):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, members[name])
    return buffer.getvalue()


def _target(job_id: str, revision: str | None) -> Path:
    if revision in (None, "v1"):
        return WORK / "batches" / job_id
    _require(re.fullmatch(r"v[0-9A-Za-z]+", revision) is not None,
             "Revision must be an alphanumeric label beginning with v")
    return WORK / "batch_revisions" / job_id / revision


def _verified_receipt(path: Path, queue: dict) -> dict:
    receipt = load(path)
    _require(receipt.get("input_snapshot_sha256") == queue["input_snapshot_sha256"],
             f"Receipt snapshot binding failed: {path}")
    for name, expected in receipt.get("artifact_sha256", {}).items():
        artifact = path.parent / name
        _require(artifact.is_file() and sha256_file(artifact) == expected,
                 f"Receipt artifact binding failed: {artifact}")
    _require(set(receipt.get("processed_record_ids", [])) ==
             set(find_job(queue, receipt.get("job_id"))["record_ids"]),
             f"Receipt source coverage failed: {path}")
    if receipt.get('manifest_bindings',{}).get('source_overlay'):
        raw,bindings=_verify_frozen_inputs(queue,find_job(queue,receipt['job_id']))
        _require(receipt['manifest_bindings']['source_overlay']==bindings['source_overlay'],'Receipt overlay pin changed')
        _require(receipt['manifest_bindings']['source_revision_bindings']==bindings['source_revision_bindings'],'Receipt revision bindings changed')
        _require(receipt.get('effective_source_record_ids')==[r['record_id'] for r in raw],'Receipt effective source coverage changed')
    return receipt


def completed_receipts(queue: dict) -> list[dict]:
    # A first successful build may already be v2 (v1 never completed). Count
    # unique jobs across both layouts so pending() cannot reassign that work.
    selected = {}
    for job in queue['jobs']:
        job_id = job['job_id']
        base = _target(job_id, None) / 'receipt.json'
        if base.is_file():
            selected[job_id] = (1, base)
        for path in (WORK / 'batch_revisions' / job_id).glob('*/receipt.json'):
            revision = re.fullmatch(r'v([0-9]+)', path.parent.name)
            if revision and int(revision[1]) > selected.get(job_id, (0, None))[0]:
                selected[job_id] = (int(revision[1]), path)
    return [_verified_receipt(path, queue) for _, path in selected.values()]


def pending(lane: int | None = None) -> list[dict]:
    queue = read_queue()
    completed = {receipt["job_id"] for receipt in completed_receipts(queue)}
    return [job for job in queue["jobs"]
            if job["job_id"] not in completed and (lane is None or job["lane"] == lane)]


def build(job_id: str, revision: str | None = None) -> dict:
    queue = read_queue()
    job = find_job(queue, job_id)
    out = _target(job["job_id"], revision)
    _require(not out.exists(), f"Batch output already exists and is immutable: {out}")
    raw, bindings = _verify_frozen_inputs(queue, job)
    candidate_path = WORK / "candidates" / f"{job['job_id']}.jsonl"
    annotations, candidate_payload = read_candidates(candidate_path)
    context_sources = validate_candidates(queue, job, raw, annotations)

    core = _core_module()
    build_time = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    source_channels = effective_channels(queue,job,raw)
    assembled = core.assemble(
        raw, annotations, source_channels,
        build_time=build_time, revision=VERSION,
    )
    _require(isinstance(assembled, tuple) and len(assembled) == 4,
             "jin10_review_core.assemble must return groups, gate, channel_audit, reconstruction_audit")
    groups, gate, channel_audit, reconstruction_audit = assembled
    _require(isinstance(groups, dict) and "structured_event" in groups,
             "Adapter returned an invalid group bundle")
    records = groups["structured_event"]
    _require(len(records) == len(raw), "Adapter did not assemble one record per candidate")
    public_by_original = {item["original_record_id"]: item for item in reconstruction_audit}
    _require(set(public_by_original) == {r['record_id'] for r in raw},
             "Publication-time reconstruction does not cover the job")

    manual = {annotation["source_record_id"]: annotation["information_review"]
              for annotation in annotations}
    raw_by_id = {row["record_id"]: row for row in raw}
    excluded = {raw_by_id[annotation["source_record_id"]]["document_id"]
                for annotation in annotations if annotation.get("pit_exclusion") or annotation.get('source_content_gap')}
    information_args = (
        raw, annotations, records, manual, source_channels, reconstruction_audit
    )
    information = core.build_information(
        *information_args,
        excluded_document_ids=excluded,
        context_raw=context_sources,
    )
    _require(len(information) == len(raw), "Information sidecar does not cover the job")

    # Full closed-bundle validation is the publication gate.  No output or
    # receipt is made visible before this succeeds.
    validation = core.validate(groups)
    quality_gaps = [
        {"source_record_id": annotation["source_record_id"], **{
            key: annotation[key] for key in GAP_KEYS if key in annotation
        }}
        for annotation in annotations if any(key in annotation for key in GAP_KEYS)
    ]
    source_pins = [{
        "original_record_id": rid,
        "queued_record_id":queued,
        "public_view_record_id": public_by_original[rid]["public_view_record_id"],
        "document_id": public_by_original[rid]["document_id"],
        "content_sha256": public_by_original[rid]["content_sha256"],
        "source_channel": source_channels[rid],
    } for queued,rid in zip(job['record_ids'],[r['record_id'] for r in raw],strict=True)]

    structured_payload = json_bytes(records)
    support_members = {
        "candidates.jsonl": candidate_payload,
        "information_review.json": json_bytes(information),
        "gate_audit.json": json_bytes(gate),
        "channel_audit.json": json_bytes(channel_audit),
        "quality_gaps.json": json_bytes(quality_gaps),
        "publication_time_reconstruction.json": json_bytes(reconstruction_audit),
        "source_pins.json": json_bytes(source_pins),
        "validation.json": json_bytes(validation),
    }
    if bindings.get('source_overlay'):
        support_members['source_overlay.json']=OVERLAY_PATH.read_bytes()
        support_members['effective_saved_raw.json']=json_bytes(raw)
    for kind, rows in groups.items():
        if kind != "structured_event":
            support_members[f"{kind}.json"] = json_bytes(rows)
    support_payload = _zip_bytes(support_members)
    artifacts = {
        "structured_event.json": structured_payload,
        "support.zip": support_payload,
    }
    receipt = {
        "job_id": job["job_id"],
        "date": job["date"],
        "lane": job["lane"],
        "revision": revision or "v1",
        "scope": "reviewed_batch",
        "sources": len(raw),
        "events": sum(len(record["events"]) for record in records),
        "no_events": sum(not record["events"] for record in records),
        "metadata_missing_sources": sum(
            row.get("full_text_status") in {"metadata_only", "unavailable"} or not row.get("body")
            for row in raw
        ),
        "processed_record_ids": list(job["record_ids"]),
        "effective_source_record_ids":[r['record_id'] for r in raw],
        "certified_negative_ineligible_sources":[a['source_record_id'] for a in annotations if a.get('source_content_gap') or a.get('pit_exclusion')],
        "source_pins": source_pins,
        "candidate_sha256": sha256_bytes(candidate_payload),
        "input_snapshot_sha256": queue["input_snapshot_sha256"],
        "manifest_bindings": bindings,
        "validation": validation,
        "available_at": build_time,
        "artifact_sha256": {name: sha256_bytes(payload) for name, payload in artifacts.items()},
    }
    receipt_payload = json_bytes(receipt)

    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f".{job['job_id']}.", dir=out.parent) as temporary:
        staging = Path(temporary) / "complete"
        staging.mkdir()
        for name, payload in artifacts.items():
            (staging / name).write_bytes(payload)
        # Written last, after successful full validation and all artifact files.
        (staging / "receipt.json").write_bytes(receipt_payload)
        os.rename(staging, out)
    return receipt


def show(job_id: str) -> dict:
    queue = read_queue()
    job = find_job(queue, job_id)
    raw, bindings = _verify_frozen_inputs(queue, job)
    return {
        "job": job,
        "candidate_path": str(WORK / "candidates" / f"{job['job_id']}.jsonl"),
        "source_channels": effective_channels(queue,job,raw),
        "manifest_bindings": bindings,
        "raw": raw,
    }


def status() -> dict:
    queue = read_queue()
    receipts = completed_receipts(queue)
    completed = {receipt["job_id"] for receipt in receipts}
    reviewed = sum(receipt["sources"] for receipt in receipts)
    acceptance_path = WORK / 'coordinator_acceptance.json'
    acceptance = load(acceptance_path).get('jobs', {}) if acceptance_path.exists() else {}
    accepted_sources = 0
    accepted_jobs = 0
    for job_id, entry in acceptance.items():
        if entry['status'] != 'accepted':
            continue
        revision = entry['revision']
        path = _target(job_id, None if revision == 'v1' else revision) / 'receipt.json'
        _require(entry.get('receipt_sha256') == sha256_file(path), 'Semantic review receipt binding changed: ' + job_id)
        receipt = _verified_receipt(path, queue)
        accepted_sources += receipt['sources']
        accepted_jobs += 1
    overlay_entries=[e for e in read_overlay()['entries'] if e['binding']['queued_record_id'] in queue['origins']]
    resolved_anomalies={e['binding']['queued_record_id'] for e in overlay_entries}
    replacement={e['binding']['queued_record_id']:e['raw'] for e in overlay_entries}
    missing_body=sum(not replacement.get(r['record_id'],r).get('body')
                     for day in queue['raw_sha256'] for r in load(WORK/'raw'/f'{day}.json'))
    return {
        "version": queue["version"],
        "cutoff_exclusive": queue["cutoff_exclusive"],
        "source_records": queue["source_records"],
        "structurally_validated_sources": reviewed,
        "semantically_accepted_sources": accepted_sources,
        "pending_sources": queue["source_records"] - accepted_sources,
        "structurally_validated_batches": len(completed),
        "semantically_accepted_batches": accepted_jobs,
        "pending_batches": len(queue["jobs"]) - len(completed),
        "total_batches": len(queue["jobs"]),
        "unresolved_source_hash_anomalies": sum(
            item.get("status") not in {"confirmed", "accepted", "resolved"}
            and item.get('source_record_id') not in resolved_anomalies
            for item in queue.get("source_hash_anomalies", [])
        ),
        "source_revisions":len(overlay_entries)+len(queue.get('source_envelope_revisions',[])),
        "cached_body_recovery":{
            'usable':sum(e['binding']['mode']=='body_recovery' and not e['binding'].get('source_content_gap') for e in overlay_entries),
            'corrupt':sum(e['binding']['mode']=='body_recovery' and bool(e['binding'].get('source_content_gap')) for e in overlay_entries),
            'still_missing':missing_body,
            'counting_basis':'Effective frozen scope rows without saved body; missing embedded charts require semantic review and are not counted here.'},
        "state": "complete" if accepted_jobs == len(queue["jobs"]) else "in_progress",
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["jobs", "show", "pending", "build", "status"])
    parser.add_argument("job_id", nargs="?")
    parser.add_argument("--lane", type=int)
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--revision")
    args = parser.parse_args(argv)
    _require(args.limit >= 0, "--limit must be non-negative")
    if args.command == "build":
        result = build(args.job_id, args.revision)
    elif args.command == "show":
        result = show(args.job_id)
    elif args.command == "pending":
        result = pending(args.lane)
        if args.limit:
            result = result[:args.limit]
    elif args.command == "jobs":
        result = jobs(args.lane)
        if args.limit:
            result = result[:args.limit]
    else:
        result = status()
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
