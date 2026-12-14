"""Append-only local storage for Bilibili raw content and current observations.

This is a raw-data adapter, not a sentiment/event extractor. Existing CnOpenData
schemas are intentionally not reused: their source and identity constants apply
to Eastmoney only. Paths returned by this module are relative to ``root``.

``raw`` objects retain every supplied field, using canonical UTF-8 JSON (the
transport's JSON whitespace is not evidence). Pass response bytes separately to
``save_raw_bytes`` if byte-identical transport evidence is available. Never pass
request headers, Cookies, API credentials or session state as source data.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Sequence

SCHEMA_VERSION = "finml.bilibili_raw/0.1.0"
SCHEMA_PATH = "contracts/bilibili-raw-v0.1/record.schema.json"
KINDS = {"dynamic": "dynamics", "video": "videos"}
METRICS = ("like_count", "favorite_count", "share_count", "comment_count")
AVAILABILITY = {"available", "not_found", "unavailable", "access_error", "unknown"}
SAMPLING_STATUS = {"observed", "not_collected", "access_error", "unsupported", "partial"}


def canonical_json(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2,
                       allow_nan=False) + "\n").encode("utf-8")


def sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def timestamp(value: str, *, nullable: bool = False) -> str | None:
    """Reject naive timestamps instead of guessing the publication timezone."""
    if value is None and nullable:
        return None
    if not isinstance(value, str) or not re.search(r"T.*(?:Z|[+-]\d{2}:\d{2})$", value):
        raise ValueError("timestamp must be an ISO 8601 string with an explicit timezone")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("invalid ISO 8601 timestamp") from None
    if parsed.utcoffset() is None:
        raise ValueError("timestamp must have an explicit timezone")
    return value


def _identifier(value: Any) -> str:
    value = str(value)
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value) or value.upper() in {
        "CON", "PRN", "AUX", "NUL", *{f"COM{x}" for x in range(1, 10)},
        *{f"LPT{x}" for x in range(1, 10)},
    }:
        raise ValueError("unsafe or empty platform identifier")
    return value


def _metric(value: Any) -> dict[str, Any]:
    if value is None:
        return {"value": None, "status": "not_reported"}
    if isinstance(value, Mapping):
        result = dict(value)
        valid_statuses = {"observed", "not_reported", "unsupported", "access_error", "invalid_value"}
        if result.get("status") not in valid_statuses or "value" not in result:
            raise ValueError("metric requires value and a supported status")
        if result["status"] != "observed":
            if result["value"] is not None:
                raise ValueError("unobserved metrics must be null")
            return result
        value = result["value"]
    else:
        result = {"value": value, "status": "observed"}
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("observed metric must be a nonnegative integer")
    return result


class RawKolStore:
    """One author root, stable platform IDs, immutable revisions and snapshots."""

    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, relative: str | Path) -> Path:
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError("path must remain inside the raw-data root")
        return path

    def _item(self, kind: str, content_id: str) -> Path:
        if kind not in KINDS:
            raise ValueError("kind must be dynamic or video")
        return Path(KINDS[kind]) / _identifier(content_id)

    def _put(self, relative: str | Path, content: bytes) -> str:
        """Publish a complete file without ever replacing an existing file."""
        target = self._path(relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            if target.read_bytes() != content:
                raise FileExistsError(f"immutable file differs: {target}")
            return target.relative_to(self.root).as_posix()
        descriptor, temp = tempfile.mkstemp(prefix=".pending-", dir=target.parent)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                # Atomic exclusive creation; os.replace would overwrite evidence.
                os.link(temp, target)
            except FileExistsError:
                if target.read_bytes() != content:
                    raise FileExistsError(f"immutable file differs: {target}") from None
        finally:
            os.unlink(temp)
        return target.relative_to(self.root).as_posix()

    def write_json(self, relative: str | Path, value: Any) -> str:
        """Write immutable auxiliary evidence/manifests; identical retries are safe."""
        return self._put(relative, canonical_json(value))

    def _record(self, relative: str | Path, value: Mapping[str, Any]) -> str:
        validate_record(value)
        return self.write_json(relative, value)

    def _base(self, record_type: str, kind: str, content_id: str) -> dict[str, Any]:
        self._item(kind, content_id)
        return {"schema_version": SCHEMA_VERSION, "record_type": record_type,
                "platform": "bilibili", "content_kind": kind,
                "content_id": str(content_id), "historical_replay_eligible": False}

    def save_raw_bytes(self, kind: str, content_id: str, content: bytes,
                       *, extension: str = ".json") -> str:
        if not isinstance(content, bytes):
            raise TypeError("raw content must be bytes")
        if extension not in {".json", ".html", ".txt"}:
            raise ValueError("unsupported raw evidence extension")
        return self._put(self._item(kind, content_id) / "raw" / (sha256(content) + extension), content)

    def _raw(self, kind: str, content_id: str, raw: Any) -> str | None:
        return None if raw is None else self.save_raw_bytes(kind, content_id, canonical_json(raw))

    def save_content(self, kind: str, content_id: str, metadata: Mapping[str, Any],
                     raw: Any, text: str, collected_at: str) -> dict[str, Any]:
        """Save a content revision and a separate observation of that revision.

        Keep engagement counts out of metadata; put them in ``save_snapshot``.
        Repeated equal content preserves its original first_seen_at, while raw
        responses and observations retain later collection times independently.
        """
        timestamp(collected_at)
        metadata = dict(metadata)
        for key in ("author_uid", "author_nickname", "url", "published_at", "title"):
            if key not in metadata:
                raise ValueError(f"metadata is missing {key}")
        if not isinstance(text, str):
            raise TypeError("original text must be a string, including empty when genuinely empty")
        _identifier(metadata["author_uid"])
        timestamp(metadata["published_at"], nullable=True)
        if not isinstance(metadata["url"], str) or not metadata["url"].startswith("https://"):
            raise ValueError("metadata url must be an HTTPS source URL")
        if metadata["published_at"] is not None and datetime.fromisoformat(metadata["published_at"].replace("Z", "+00:00")) > datetime.fromisoformat(collected_at.replace("Z", "+00:00")):
            raise ValueError("observed publication time cannot be after collection time")
        revision = sha256(canonical_json({"metadata": metadata, "text": text}))
        folder = self._item(kind, content_id)
        raw_path = self._raw(kind, content_id, raw)
        text_path = self._put(folder / "content" / revision / "original.txt", text.encode("utf-8"))
        record_relative = folder / "content" / revision / "record.json"
        record_path = self._path(record_relative)
        if record_path.exists():
            record = json.loads(record_path.read_text(encoding="utf-8"))
            validate_record(record)
            if record["content_revision_id"] != revision or record["metadata"] != metadata:
                raise ValueError("existing content record does not match its revision")
        else:
            record = {**self._base("content", kind, content_id), "metadata": metadata,
                      "content_revision_id": revision, "content_sha256": sha256(text.encode("utf-8")),
                      "original_text_path": text_path, "raw_path": raw_path,
                      "first_seen_at": collected_at, "available_at": collected_at}
            self._record(record_relative, record)
        observation = {**self._base("content_observation", kind, content_id),
                       "observed_at": collected_at, "content_revision_id": revision,
                       "record_path": record_relative.as_posix(), "raw_path": raw_path}
        observation_hash = sha256(canonical_json(observation))
        observation_path = self._record(folder / "observations" / (observation_hash + ".json"), observation)
        return {"record_path": record_relative.as_posix(), "raw_path": raw_path,
                "observation_path": observation_path, "content_revision_id": revision,
                "first_seen_at": record["first_seen_at"], "original_text_path": text_path}

    def _comment(self, kind: str, content_id: str, value: Mapping[str, Any]) -> dict[str, Any]:
        comment_id = _identifier(value["id"])
        author_uid = value.get("author_uid")
        if author_uid is not None:
            author_uid = _identifier(author_uid)
        published_at = timestamp(value.get("published_at"), nullable=True)
        text = value.get("text")
        if not isinstance(text, str):
            raise ValueError("comment text must retain the source string")
        identity = {"comment_id": comment_id, "author_uid": author_uid,
                    "author_nickname": value.get("author_nickname"),
                    "published_at": published_at, "published_at_raw": value.get("published_at_raw"),
                    "text": text}
        revision = sha256(canonical_json(identity))
        record = {**self._base("comment", kind, content_id), **identity,
                  "comment_revision_id": revision}
        record_path = self._record(self._item(kind, content_id) / "comments" / comment_id /
                                   (revision + ".json"), record)
        return {"comment_id": comment_id, "comment_record_path": record_path,
                "comment_revision_id": revision,
                "raw_path": self._raw(kind, content_id, value.get("raw")),
                "like_count": _metric(value.get("like_count"))}

    def save_snapshot(self, kind: str, content_id: str, sampled_at: str,
                      metrics: Mapping[str, Any], hot: Sequence[Mapping[str, Any]],
                      latest: Sequence[Mapping[str, Any]], *, status: str = "available",
                      comment_status: Mapping[str, str] | None = None,
                      raw: Any = None, notes: Sequence[str] = ()) -> dict[str, Any]:
        """Capture only current hot5/latest3; never label it as a historical slot.

        A comment appearing in both lists, or on later sampling occasions, keeps
        every membership. Equal comment text/identity has one immutable revision;
        its changing likes belong to each membership, not the comment entity.
        """
        timestamp(sampled_at)
        if status not in AVAILABILITY:
            raise ValueError("unknown content availability status")
        comment_status = dict(comment_status or {"hot": "observed", "latest": "observed"})
        if set(comment_status) != {"hot", "latest"} or any(x not in SAMPLING_STATUS for x in comment_status.values()):
            raise ValueError("each comment sort requires an explicit sampling status")
        if set(metrics) - set(METRICS):
            raise ValueError("unsupported metric name; extend the versioned contract before storing")
        entries = []
        for sort, values, limit in (("hot", hot, 5), ("latest", latest, 3)):
            if len(values) > limit:
                raise ValueError(f"{sort} exceeds its sampling limit {limit}")
            if values and comment_status[sort] not in {"observed", "partial"}:
                raise ValueError("unobserved comment sort cannot contain samples")
            seen = set()
            for rank, value in enumerate(values, 1):
                if str(value["id"]) in seen:
                    raise ValueError("duplicate comment in the same sorted sample")
                seen.add(str(value["id"]))
                member = self._comment(kind, content_id, value)
                source_rank = value.get("rank", rank)
                if isinstance(source_rank, bool) or not isinstance(source_rank, int) or source_rank < 1:
                    raise ValueError("comment rank must be a positive integer")
                member_time = timestamp(value.get("sampled_at", sampled_at))
                if datetime.fromisoformat(member_time.replace("Z", "+00:00")) > datetime.fromisoformat(sampled_at.replace("Z", "+00:00")):
                    raise ValueError("comment observation cannot be after snapshot completion")
                member.update({"sort": sort, "rank": source_rank, "sampled_at": member_time})
                entries.append(member)
        record = {**self._base("snapshot", kind, content_id), "sampled_at": sampled_at,
                  "sampling_point": "current", "scheduled_for": None,
                  "availability": status, "availability_change": None,
                  "metrics": {key: _metric(metrics.get(key)) for key in METRICS},
                  "comment_status": comment_status, "comment_memberships": entries,
                  "unique_comment_count": len({entry["comment_id"] for entry in entries}),
                  "raw_path": self._raw(kind, content_id, raw), "notes": list(notes)}
        folder = self._item(kind, content_id) / "snapshots"
        previous = []
        for path in self._path(folder).glob("*.json"):
            candidate = json.loads(path.read_text(encoding="utf-8"))
            if datetime.fromisoformat(candidate["sampled_at"].replace("Z", "+00:00")) < datetime.fromisoformat(sampled_at.replace("Z", "+00:00")):
                previous.append(candidate)
        if previous:
            previous.sort(key=lambda value: datetime.fromisoformat(value["sampled_at"].replace("Z", "+00:00")))
            last = previous[-1]
            if last["availability"] != status:
                record["availability_change"] = {"from": last["availability"], "to": status,
                                                 "previous_observed_at": last["sampled_at"],
                                                 "change_observed_at": sampled_at,
                                                 "actual_change_time": None}
        digest = sha256(canonical_json(record))
        path = self._record(folder / (digest + ".json"), record)
        return {"snapshot_path": path, "unique_comment_count": record["unique_comment_count"],
                "membership_count": len(entries)}

    def save_image(self, kind: str, content_id: str, source_url: str, content: bytes,
                   collected_at: str, position: int, *, extension: str = ".jpg",
                   metadata: Mapping[str, Any] | None = None) -> dict[str, Any]:
        timestamp(collected_at)
        if not isinstance(content, bytes) or not content:
            raise ValueError("image content must be nonempty bytes")
        if extension.lower() not in {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif"}:
            raise ValueError("unsupported image extension")
        if isinstance(position, bool) or not isinstance(position, int) or position < 1:
            raise ValueError("image position must be one-based")
        digest = sha256(content)
        folder = self._item(kind, content_id)
        image_path = self._put(folder / "images" / (digest + extension.lower()), content)
        record = {**self._base("image", kind, content_id), "source_url": source_url,
                  "image_path": image_path, "image_sha256": digest,
                  "position": position, "collected_at": collected_at,
                  "metadata": dict(metadata or {})}
        record_path = self._record(folder / "image_observations" / (sha256(canonical_json(record)) + ".json"), record)
        return {"image_path": image_path, "image_sha256": digest, "record_path": record_path}

    def save_analysis(self, kind: str, content_id: str, image_ref: Mapping[str, Any],
                      analysis: Mapping[str, Any], analyzed_at: str, *,
                      producer: str = "codex_direct", model: str | None = None) -> dict[str, Any]:
        """Versioned vision output interface for direct, cloud or local producers.

        analysis: image_type; objective_content (OCR/chart numbers/description);
        model_inferences (separate inference objects or strings); optional limits.
        No scores or Structured Event records are produced here.
        """
        timestamp(analyzed_at)
        if producer not in {"codex_direct", "cloud_vision", "local_vision"}:
            raise ValueError("unsupported vision producer")
        image_path = self._path(image_ref["image_path"])
        if not image_path.is_file() or sha256(image_path.read_bytes()) != image_ref["image_sha256"]:
            raise ValueError("image evidence is missing or does not match its hash")
        record = {**self._base("image_analysis", kind, content_id),
                  "image_ref": dict(image_ref), "analysis": dict(analysis),
                  "analyzed_at": analyzed_at, "producer": producer, "model": model,
                  "vision_interface_version": "0.1.0"}
        path = self._record(self._item(kind, content_id) / "image_analysis" /
                            (sha256(canonical_json(record)) + ".json"), record)
        return {"analysis_path": path}

    def save_video_note(self, content_id: str, stage: str, markdown: str, remarks: str,
                        generated_at: str, *, raw: Any = None,
                        metadata: Mapping[str, Any] | None = None) -> dict[str, Any]:
        timestamp(generated_at)
        if stage not in {"initial", "supplement"}:
            raise ValueError("video stage must be initial or supplement")
        if not isinstance(markdown, str) or not isinstance(remarks, str):
            raise ValueError("video Markdown and remarks must be strings")
        if stage == "initial" and remarks != "":
            raise ValueError("initial BiliNote parsing must have empty remarks")
        if stage == "supplement" and not remarks.strip():
            raise ValueError("supplement parsing must record its actual remarks")
        folder = self._item("video", content_id)
        record = {**self._base("video_note", "video", content_id), "stage": stage,
                  "remarks": remarks, "generated_at": generated_at,
                  "metadata": dict(metadata or {}), "raw_path": self._raw("video", content_id, raw),
                  "markdown_sha256": sha256(markdown.encode("utf-8"))}
        digest = sha256(canonical_json(record))
        record["markdown_path"] = self._put(folder / "notes" / stage / digest / "note.md", markdown.encode("utf-8"))
        path = self._record(folder / "notes" / stage / digest / "record.json", record)
        return {"record_path": path, "markdown_path": record["markdown_path"]}


def validate_record(record: Mapping[str, Any]) -> None:
    """Runtime invariants without installing a JSON Schema dependency."""
    if record.get("schema_version") != SCHEMA_VERSION or record.get("platform") != "bilibili":
        raise ValueError("unknown Bilibili raw record contract")
    if record.get("content_kind") not in KINDS or record.get("historical_replay_eligible") is not False:
        raise ValueError("invalid content kind or unsupported historical replay claim")
    _identifier(record.get("content_id", ""))
    fields = {"content": ("first_seen_at", "available_at"),
              "content_observation": ("observed_at",), "comment": (),
              "snapshot": ("sampled_at",), "image": ("collected_at",),
              "image_analysis": ("analyzed_at",), "video_note": ("generated_at",)}
    record_type = record.get("record_type")
    if record_type not in fields:
        raise ValueError("unknown raw record type")
    for name in fields[record_type]:
        timestamp(record[name])
    if record_type == "content":
        timestamp(record["metadata"]["published_at"], nullable=True)
    if record_type == "comment":
        timestamp(record["published_at"], nullable=True)
    if record_type == "snapshot":
        if record.get("sampling_point") != "current" or record.get("scheduled_for") is not None:
            raise ValueError("current test observations cannot substitute historical sampling slots")
        entries = record["comment_memberships"]
        if len(entries) > 8 or sum(x["sort"] == "hot" for x in entries) > 5 or sum(x["sort"] == "latest" for x in entries) > 3:
            raise ValueError("comment sample budget exceeded")
        if record["unique_comment_count"] != len({x["comment_id"] for x in entries}):
            raise ValueError("incorrect unique comment count")
        for entry in entries:
            timestamp(entry["sampled_at"])
            if datetime.fromisoformat(entry["sampled_at"].replace("Z", "+00:00")) > datetime.fromisoformat(record["sampled_at"].replace("Z", "+00:00")):
                raise ValueError("comment observation cannot be after snapshot completion")
            _metric(entry["like_count"])
        for value in record["metrics"].values():
            _metric(value)
    if record_type == "image_analysis":
        analysis = record["analysis"]
        if analysis.get("image_type") not in {"chart", "screenshot", "meme", "other", "mixed", "unknown"}:
            raise ValueError("image analysis requires a supported image_type")
        if not isinstance(analysis.get("objective_content"), dict) or not isinstance(analysis.get("model_inferences"), list):
            raise ValueError("image observations and model inferences must be separate")
