"""Immutable JSONL releases and verified reads for the reference-data layer."""
from __future__ import annotations

import hashlib
import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .core import SCHEMA_VERSION
DEFAULT_STORE = Path(__file__).resolve().parents[2] / "data" / "reference"


def canonical_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")


def sha256_bytes(value):
    return hashlib.sha256(value).hexdigest()


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    with temp.open("xb") as handle:
        handle.write(canonical_bytes(value))
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp, path)


def validate_machine_contract(tables):
    from jsonschema import Draft202012Validator, FormatChecker
    path = Path(__file__).resolve().parents[2] / "contracts" / "reference-v0.1" / "tables.schema.json"
    schema = json.loads(path.read_text(encoding="utf-8"))
    Draft202012Validator(schema, format_checker=FormatChecker()).validate(tables)


def write_release(tables, *, root=DEFAULT_STORE, provenance=None, is_demo=False):
    from .core import validate_tables, stock_order_metadata

    failures = validate_tables(tables)
    if failures:
        raise ValueError("Invalid reference tables: " + "; ".join(failures[:20]))
    validate_machine_contract(tables)
    if bool(tables["metadata"][0]["is_demo"]) != bool(is_demo):
        raise ValueError("Publication demo flag contradicts table metadata")
    flags = {bool(row.get("is_demo")) for name in ("stocks", "stock_industry_history") for row in tables.get(name, [])}
    if len(flags) > 1 or (flags and flags != {bool(is_demo)}):
        raise ValueError("Demo and real canonical rows cannot be mixed")
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    # A single writer lock also prevents concurrent builds from publishing
    # incompatible append-only orders. No automatic stale-lock takeover.
    lock = root / ".publish.lock"
    fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    try:
        current_path = root / "CURRENT.json"
        current = json.loads(current_path.read_text(encoding="utf-8")) if current_path.exists() else None
        if current:
            if bool(current["is_demo"]) != bool(is_demo):
                raise ValueError("Demo and real data require different stores")
            old, _ = read_release(root)
            old_order = old["stock_order"]
            new_order = tables["stock_order"]
            if len(new_order) < len(old_order) or any(
                (a["row_id"], a["stock_id"]) != (b["row_id"], b["stock_id"])
                for a, b in zip(old_order, new_order)
            ):
                raise ValueError("Published stock order cannot be removed, reordered or reused")
        encoded = {name: b"".join(canonical_bytes(row) for row in rows) for name, rows in sorted(tables.items())}
        identities = {name: {"rows": len(tables[name]), "sha256": sha256_bytes(payload)} for name, payload in encoded.items()}
        identity = {"schema_version": SCHEMA_VERSION, "is_demo": bool(is_demo), "tables": identities}
        revision = "ref_" + sha256_bytes(canonical_bytes(identity))[:24]
        destination = root / "releases" / revision
        if not destination.exists():
            staging = root / "releases" / (".staging-" + uuid.uuid4().hex)
            (staging / "tables").mkdir(parents=True)
            for name, payload in encoded.items():
                if not name.replace("_", "").isalnum():
                    raise ValueError("Unsafe table name")
                (staging / "tables" / (name + ".jsonl")).write_bytes(payload)
            manifest = {**identity, "data_revision": revision,
                        "built_at": datetime.now(timezone.utc).isoformat(),
                        "stock_order": stock_order_metadata(tables),
                        "provenance": provenance or {}}
            atomic_json(staging / "manifest.json", manifest)
            (staging / "manifest.sha256").write_text(sha256_bytes((staging / "manifest.json").read_bytes()), encoding="ascii")
            staging.rename(destination)
        else:
            # A matching directory name alone is not evidence of integrity.
            read_release(root, revision=revision)
        atomic_json(current_path, {"schema_version": SCHEMA_VERSION, "data_revision": revision, "is_demo": bool(is_demo)})
        return destination
    finally:
        os.close(fd)
        lock.unlink()


def read_release(root=DEFAULT_STORE, *, revision=None):
    root = Path(root)
    if revision is None:
        revision = json.loads((root / "CURRENT.json").read_text(encoding="utf-8"))["data_revision"]
    if not isinstance(revision, str) or not revision.startswith("ref_") or not revision[4:].isalnum():
        raise ValueError("Invalid data revision")
    directory = root / "releases" / revision
    manifest_bytes = (directory / "manifest.json").read_bytes()
    if sha256_bytes(manifest_bytes) != (directory / "manifest.sha256").read_text(encoding="ascii").strip():
        raise ValueError("Reference manifest checksum mismatch")
    manifest = json.loads(manifest_bytes.decode("utf-8"))
    if manifest["schema_version"] != SCHEMA_VERSION or manifest["data_revision"] != revision:
        raise ValueError("Reference schema/revision mismatch")
    tables = {}
    for name, metadata in manifest["tables"].items():
        if not name.replace("_", "").isalnum():
            raise ValueError("Unsafe table name")
        data = (directory / "tables" / (name + ".jsonl")).read_bytes()
        if sha256_bytes(data) != metadata["sha256"]:
            raise ValueError("Reference table hash mismatch: " + name)
        rows = [json.loads(line) for line in data.decode("utf-8").splitlines() if line]
        if len(rows) != metadata["rows"]:
            raise ValueError("Reference row count mismatch: " + name)
        tables[name] = rows
    identity = {"schema_version": manifest["schema_version"], "is_demo": manifest["is_demo"], "tables": manifest["tables"]}
    if "ref_" + sha256_bytes(canonical_bytes(identity))[:24] != revision:
        raise ValueError("Reference release identity mismatch")
    from .core import stock_order_metadata
    if manifest["stock_order"] != stock_order_metadata(tables):
        raise ValueError("Reference manifest stock order mismatch")
    return tables, manifest
