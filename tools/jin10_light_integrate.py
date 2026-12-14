"""Build a reading view using existing economic_action_id links only.

This is not an RC1 source-document producer. No source text is re-extracted,
no numeric disagreement is resolved, and no action link is inferred here.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DELIVERY = ROOT / "data/structured_events/jin10/light_20261019/delivery"
BJT = timezone(timedelta(hours=8))
SCHEMA = "jin10-integrated-reading-view/1.0"


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def instant(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError(f"Timestamp must include timezone: {value}")
    return parsed.astimezone(timezone.utc)


def utc(value):
    return value.isoformat().replace("+00:00", "Z")


def noon_window(value):
    """Label [previous day 12:00, current day 12:00) in Beijing time."""
    return (instant(value).astimezone(BJT) + timedelta(hours=12)).strftime("%Y%m%d")


def reference(record, event):
    return {
        "source_record_id": record["source_document"]["record_id"],
        "source_document_id": record["source_document"]["document_id"],
        "structured_record_id": record["record_id"],
        "event_id": event["event_id"],
        "published_at": record["document_meta"]["published_at"],
    }


def deduplicate(items):
    """Exact payload equality only; all supporting source-event refs survive."""
    indexed = {}
    for value, ref in items:
        key = canonical(value)
        if key not in indexed:
            indexed[key] = {"value": value, "source_event_refs": []}
        if ref not in indexed[key]["source_event_refs"]:
            indexed[key]["source_event_refs"].append(ref)
    return list(indexed.values())


def integrate(records):
    groups = defaultdict(list)
    seen = {}
    no_events = 0
    for record in records:
        if not record["events"]:
            no_events += 1
        for event in record["events"]:
            ref = reference(record, event)
            instant(ref["published_at"])
            identity = (record["record_id"], event["event_id"])
            payload = canonical([record, event])
            if identity in seen:
                if seen[identity] != payload:
                    raise ValueError(f"Conflicting duplicate source event: {identity}")
                continue
            seen[identity] = payload
            action_id = event.get("economic_action_id")
            if action_id is not None and (not isinstance(action_id, str) or not action_id.strip()):
                raise ValueError(f"Invalid action ID: {identity}")
            # Missing IDs cannot cause two independent events to be merged.
            key = ("action", action_id) if action_id else ("singleton", *identity)
            groups[key].append((record, event, ref))

    documents = []
    for key, members in sorted(groups.items()):
        members.sort(key=lambda row: (instant(row[2]["published_at"]), row[2]["source_record_id"], row[2]["event_id"]))
        refs = [ref for _, _, ref in members]
        source_map = {}
        known_times, available_times = [], []
        for record, event, ref in members:
            source_key = (ref["source_record_id"], ref["source_document_id"])
            source = {k: ref[k] for k in ("source_record_id", "source_document_id", "published_at")}
            source["availability"] = record["availability"]
            if source_key in source_map and source_map[source_key] != source:
                raise ValueError(f"Conflicting source metadata: {source_key}")
            source_map[source_key] = source
            known_times.extend([instant(ref["published_at"]), instant(record["availability"]["known_from"])])
            available_times.append(instant(record["availability"]["available_at"]))
            for name, target in (("known_from", known_times), ("available_at", available_times)):
                if event.get("time", {}).get(name):
                    target.append(instant(event["time"][name]))

        latest_publication = max(instant(ref["published_at"]) for ref in refs)
        known_from, available_at = max(known_times), max(available_times)
        if available_at < known_from:
            raise ValueError(f"Availability precedes source knowledge: {key}")
        statements = deduplicate((event["action"]["description"], ref) for _, event, ref in members)
        if any(not isinstance(s["value"], str) or not s["value"].strip() for s in statements):
            raise ValueError(f"Missing source description: {key}")
        # Preserve complete measurement objects, including IDs, scope and evidence.
        # Different numbers or metadata remain separate observations.
        measurements = deduplicate((m, ref) for _, event, ref in members for m in event.get("quantitative_evidence", []))
        taxonomies = deduplicate(({k: v for k, v in event["taxonomy"].items() if k != "provenance"}, ref) for _, event, ref in members)
        participants = deduplicate((p, ref) for _, event, ref in members for p in event.get("participants", []))
        action_id = key[1] if key[0] == "action" else None
        source_count = len(source_map)
        document = {
            "view_schema": SCHEMA,
            "document_kind": "derived_action_reading_view",
            "is_rc1_source_document": False,
            "integrated_document_id": "view_" + hashlib.sha256(canonical(key).encode()).hexdigest()[:24],
            "economic_action_id": action_id,
            "grouping_basis": "existing_economic_action_id" if action_id else "unlinked_single_source_event",
            "delivery_window": noon_window(utc(latest_publication)),
            "latest_source_published_at": utc(latest_publication),
            "availability": {"known_from": utc(known_from), "available_at": utc(available_at)},
            "event_types": taxonomies,
            "participants": participants,
            "sources": list(source_map.values()),
            "source_event_refs": refs,
            "source_event_context": [{"source_event_ref": ref, "event_status": event.get("event_status"),
                                       "lifecycle": event.get("lifecycle"), "time": event.get("time")}
                                      for _, event, ref in members],
            "statements": [{"text": item["value"], "source_event_refs": item["source_event_refs"]} for item in statements],
            "quantitative_evidence": measurements,
            "body": "\n\n".join(item["value"] for item in statements),
            "source_count": source_count,
        }
        documents.append(document)

    documents.sort(key=lambda d: (instant(d["latest_source_published_at"]), d["integrated_document_id"]))
    multi = [d for d in documents if d["source_count"] > 1]
    summary = {
        "input_records": len(records), "input_records_without_events": no_events,
        "source_events": len(seen), "integrated_documents": len(documents),
        "confirmed_shared_action_groups": len(multi),
        "source_events_in_confirmed_shared_groups": sum(len(d["source_event_refs"]) for d in multi),
        "source_documents_in_confirmed_shared_groups": sum(d["source_count"] for d in multi),
        "source_events_combined": sum(len(d["source_event_refs"]) - 1 for d in multi),
        "all_source_event_reduction": len(seen) - len(documents),
        "same_source_multi_event_action_groups": sum(d["source_count"] == 1 and len(d["source_event_refs"]) > 1 for d in documents),
        "single_source_action_documents": sum(d["source_count"] == 1 for d in documents),
        "unlinked_singleton_documents": sum(d["economic_action_id"] is None for d in documents),
        "confirmation_basis": "Existing shared economic_action_id links supplied by the reviewed RC1 inputs; no new link confirmation is performed.",
        "unconfirmed_flash_policy": "Unconfirmed relationships are not automatically merged. Time proximity and text similarity are not used. Held/pending sources outside the main input remain outside this view.",
        "measurement_policy": "Exact JSON equality deduplicates observations; numerical differences and original metadata are retained, never reconciled.",
        "archive_policy": "One current reading document per action, filed by the latest included source publication in BJT [previous noon, current noon). Later text is never inserted into an earlier window. This is not a historical as-of replay.",
    }
    validate_documents(documents, len(seen))
    return documents, summary


def validate_documents(documents, event_count):
    identities = set()
    action_ids = set()
    for document in documents:
        if document["economic_action_id"] is not None:
            assert document["economic_action_id"] not in action_ids
            action_ids.add(document["economic_action_id"])
        refs = document["source_event_refs"]
        assert document["delivery_window"] == noon_window(document["latest_source_published_at"])
        assert instant(document["latest_source_published_at"]) == max(instant(r["published_at"]) for r in refs)
        assert instant(document["availability"]["known_from"]) >= max(instant(r["published_at"]) for r in refs)
        assert document["body"] == "\n\n".join(s["text"] for s in document["statements"])
        assert len({s["text"] for s in document["statements"]}) == len(document["statements"])
        for ref in refs:
            identity = (ref["structured_record_id"], ref["event_id"])
            assert identity not in identities
            identities.add(identity)
        for item in document["statements"] + document["quantitative_evidence"] + document["event_types"] + document["participants"]:
            assert item["source_event_refs"] and all(r in refs for r in item["source_event_refs"])
    assert len(identities) == event_count


def write_json(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def build(delivery, output):
    upstream = delivery / "manifest.json"
    upstream_bytes = upstream.read_bytes() if upstream.exists() else None
    input_status = json.loads(upstream_bytes.decode("utf-8-sig")) if upstream_bytes else {}
    paths = sorted(delivery.glob("structured_event_*_v2.json"))
    if not paths:
        raise ValueError(f"No main structured-event input files in {delivery}")
    records, inputs = [], []
    for path in paths:
        content = path.read_bytes()
        rows = json.loads(content.decode("utf-8-sig"))
        if not isinstance(rows, list):
            raise ValueError(f"Expected record array: {path}")
        records.extend(rows)
        inputs.append({"file": path.name, "sha256": hashlib.sha256(content).hexdigest(), "records": len(rows)})
    documents, summary = integrate(records)
    buckets = defaultdict(list)
    for document in documents:
        buckets[document["delivery_window"]].append(document)
    # Empty windows still get a file. Include old generated windows so reruns
    # cannot leave obsolete action documents visible in a stale output file.
    days = set(buckets) | {p.stem.removeprefix("structured_event_").removesuffix("_v2") for p in paths}
    if output.exists():
        days |= {p.stem.removeprefix("event_documents_").removesuffix("_v2") for p in output.glob("event_documents_*_v2.json")}
    if any(len(day) != 8 or not day.isdigit() for day in days):
        raise ValueError("Invalid delivery-window filename")
    # Fail before publishing if an upstream refresh overlapped this read.
    if sorted(delivery.glob("structured_event_*_v2.json")) != paths:
        raise ValueError("Delivery input files changed during integration; rerun after refresh")
    for path, metadata in zip(paths, inputs):
        if hashlib.sha256(path.read_bytes()).hexdigest() != metadata["sha256"]:
            raise ValueError(f"Delivery input changed during integration: {path}")
    if (upstream.read_bytes() if upstream.exists() else None) != upstream_bytes:
        raise ValueError("Delivery manifest changed during integration; rerun after refresh")
    output.mkdir(parents=True, exist_ok=True)
    for day in sorted(days):
        write_json(output / f"event_documents_{day}_v2.json", buckets[day])
    examples = []
    for predicate in (
        lambda d: d["source_count"] > 1,
        lambda d: len({noon_window(r["published_at"]) for r in d["source_event_refs"]}) > 1,
        lambda d: d["source_count"] > 1 and bool(d["quantitative_evidence"]),
    ):
        example = next((d for d in documents if predicate(d) and d not in examples), None)
        if example:
            examples.append(example)
    write_json(output / "integration_examples.json", examples)
    manifest = {"view_schema": SCHEMA, "status": "validated_snapshot", "is_rc1_source_document": False,
                "built_at": utc(datetime.now(timezone.utc)), "delivery_input_status": input_status.get("status", "unknown"),
                "delivery_pending_sources": input_status.get("pending_sources"), "inputs": inputs,
                "summary": summary, "windows": [{"delivery_window": day, "documents": len(buckets[day])} for day in sorted(days)],
                "example_document_ids": [d["integrated_document_id"] for d in examples],
                "validation": "passed: unique action/event coverage, source refs, exact body, latest-publication window, availability"}
    write_json(output / "manifest.json", manifest)
    write_json(output / "integration_summary.json", summary)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--delivery", type=Path, default=DEFAULT_DELIVERY)
    parser.add_argument("--out", type=Path, help="Default: DELIVERY/integrated_events")
    args = parser.parse_args()
    manifest = build(args.delivery, args.out or args.delivery / "integrated_events")
    print(json.dumps({"status": manifest["status"], "delivery_input_status": manifest["delivery_input_status"],
                      **manifest["summary"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
