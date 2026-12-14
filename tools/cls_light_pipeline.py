"""Source-pinned, resumable CLS compact-view assembly; never infer reviews."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "data/structured_events/cls/light_20261020"
OUT = WORK / "delivery"
START, END = "20260101", "20260930"


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def read(path):
    text = path.read_text(encoding="utf-8-sig")
    return [json.loads(s) for s in text.splitlines() if s.strip()] if path.suffix == ".jsonl" else json.loads(text)


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def lines(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(canonical(row) + "\n")
    tmp.replace(path)


def compact_array(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text("[\n" + ",\n".join(canonical(r) for r in rows) + "\n]\n", encoding="utf-8")
    tmp.replace(path)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def prepare():
    target = WORK / "input_manifest.json"
    if target.exists():
        old = read(target)
        for pin in old["files"]:
            assert digest((ROOT / pin["path"]).read_bytes()) == pin["sha256"], pin["path"]
        for name, pin in old["snapshots"].items():
            assert digest((WORK / "inputs" / name).read_bytes()) == pin["sha256"], name
        print("Existing source snapshot unchanged:", old["sources"])
        return
    months, pins, seen, documents, days = defaultdict(list), [], set(), set(), Counter()
    for path in sorted((ROOT / "data/raw_news/cls").glob("*.json")):
        match = re.fullmatch(r"(tele|article)_(\d{8})", path.stem)
        if not match or not START <= match[2] <= END:
            continue
        blob = path.read_bytes()
        records = json.loads(blob)
        pins.append({"path": path.relative_to(ROOT).as_posix(), "sha256": digest(blob), "sources": len(records)})
        for i, r in enumerate(records):
            rid, did = r["record_id"], r["document_id"]
            assert rid not in seen and did not in documents, (rid, "source revisions require explicit handling")
            assert r["source"] == "cls"
            date = r["published_at_bjt"][:10].replace("-", "")
            assert date == match[2]
            value = r["body"] if r["content_hash"]["basis"] == "body_utf8" else r["headline"]
            assert digest(value.encode("utf-8")) == r["content_hash"]["value"], rid
            seen.add(rid)
            documents.add(did)
            days[date] += 1
            months[date[:6]].append({
                "source_id": rid, "document_id": did, "date": date,
                "published_at": r["published_at_utc"], "published_at_bjt": r["published_at_bjt"],
                "channel": match[1], "title": r["headline"], "body": r.get("body") or "",
                "content_hash": r["content_hash"], "full_text_status": r["full_text_status"],
                "retrieved_at": r["retrieved_at_utc"], "source_availability": r["availability"],
                "source_url": r.get("source_url"), "origin_file": pins[-1]["path"], "array_index": i,
            })
    snapshots = {}
    for month, rows in sorted(months.items()):
        path = WORK / "inputs" / f"sources_{month}.jsonl"
        lines(path, sorted(rows, key=lambda x: (x["published_at"], x["source_id"])))
        snapshots[path.name] = {"sha256": digest(path.read_bytes()), "sources": len(rows)}
    write(target, {"status": "frozen_input_not_extraction", "prepared_at": now(), "start": START, "end": END,
                   "sources": len(seen), "source_files": len(pins), "files": pins,
                   "snapshots": snapshots, "days": dict(sorted(days.items())),
                   "external_enrichment": False})
    print(canonical({"sources": len(seen), "files": len(pins), "days": len(days),
                     "months": {k: len(v) for k, v in months.items()}}))


def thin(obj):
    if isinstance(obj, list):
        return [thin(x) for x in obj]
    if isinstance(obj, dict):
        return {k: thin(v) for k, v in obj.items() if k not in {"provenance", "evidence_ids"}}
    return obj


def source_check(annotation, source):
    assert annotation["content_hash"] == source["content_hash"]["value"], source["source_id"]
    if annotation.get("review_basis") == "legacy_reuse_not_reread":
        return
    assert annotation["whole_source_read"] is True
    assert annotation["decision"] in {"retain", "exclude", "hold"} and annotation["reason"]
    assert bool(annotation["events"]) == (annotation["decision"] == "retain")
    assert annotation["decision"] != "exclude" or not annotation.get("unresolved_candidates")
    body, title = source["body"], source["title"]
    def quoted(text):
        return isinstance(text, str) and bool(text.strip()) and (text in body or text in title)
    for event in annotation["events"]:
        assert event["summary"].strip()
        assert event["evidence_quotes"] and all(quoted(q) for q in event["evidence_quotes"])
        assert event["state"] in {"reported_fact", "planned", "expectation", "opinion", "denial", "conditional", "mixed"}
        for participant in event["participants"]:
            assert quoted(participant["mention"]), (source["source_id"], participant)
        for measurement in event.get("measurements", []):
            assert quoted(measurement["raw_text"]), (source["source_id"], measurement)
            assert {"metric", "value", "unit", "period", "role", "raw_text"} <= measurement.keys()
        if event.get("same_action_key"):
            assert event.get("same_action_reason")
    for candidate in annotation.get("unresolved_candidates", []):
        assert candidate.get("reason")
        if candidate.get("quote"):
            assert quoted(candidate["quote"])


def dedup(items):
    output = {}
    for value, eid in items:
        key = canonical(value)
        item = output.setdefault(key, {"value": value, "event_ids": []})
        if eid not in item["event_ids"]:
            item["event_ids"].append(eid)
    return list(output.values())


def comparisons(measurements):
    """Only unambiguous, explicitly role-tagged scalar pairs; no missing-value inference."""
    output = []
    by_metric = defaultdict(list)
    for measurement in measurements:
        if (type(measurement.get("value")) not in (int, float)
                or measurement.get("operator") not in (None, "eq", "=")
                or not measurement.get("unit") or "未" in str(measurement["unit"])):
            continue
        by_metric[(measurement["metric"], measurement["unit"],
                   measurement.get("change_basis"))].append(measurement)
    for (metric, unit, _), values in by_metric.items():
        actual = [m for m in values if m["role"] == "actual"]
        if len(actual) != 1:
            continue
        for role in ("reported_consensus", "revised_prior", "prior"):
            refs = [m for m in values if m["role"] == role]
            if role == "prior" and any(m["role"] == "revised_prior" for m in values):
                continue
            if len(refs) != 1:
                continue
            a, r = actual[0], refs[0]
            delta = Decimal(str(a["value"])) - Decimal(str(r["value"]))
            output.append({
                "metric": metric, "actual": a["value"], "reference": r["value"],
                "reference_role": role, "delta": float(delta),
                "unit": "百分点" if unit == "%" else unit,
                "actual_measurement_id": a["measurement_id"],
                "reference_measurement_id": r["measurement_id"],
                "actual_period": a["period"], "reference_period": r["period"],
                "derived": True, "basis": "同事件中唯一同指标同单位的明示实际值减明示参照值；非额外新闻事实。",
            })
    return output


def build():
    scope = read(WORK / "input_manifest.json")
    sources = {}
    for name, pin in scope["snapshots"].items():
        path = WORK / "inputs" / name
        assert digest(path.read_bytes()) == pin["sha256"]
        for row in read(path):
            assert row["source_id"] not in sources
            sources[row["source_id"]] = row
    annotations, worker_pins = {}, {}
    files = ([WORK / "workers/legacy_import.jsonl"] if (WORK / "workers/legacy_import.jsonl").exists() else [])
    files += sorted(p for p in (WORK / "workers").glob("*/*.jsonl")
                    if re.fullmatch(r"\d{8}_\d{4,}_\d{4,}\.jsonl", p.name))
    for path in files:
        blob = path.read_bytes()
        worker_pins[path.relative_to(WORK).as_posix()] = digest(blob)
        for annotation in (json.loads(line) for line in blob.decode("utf-8-sig").splitlines() if line.strip()):
            rid = annotation["source_record_id"]
            assert rid in sources and rid not in annotations, (rid, "duplicate authored source")
            source_check(annotation, sources[rid])
            annotation["_worker_file"] = path.relative_to(WORK).as_posix()
            annotations[rid] = annotation
    groups, event_index, ledger, held, pit, review_log = defaultdict(list), [], [], [], [], []
    totals, monthly = Counter(), defaultdict(Counter)
    for rid, source in sources.items():
        a = annotations.get(rid)
        decision = a["decision"] if a else "pending"
        legacy = bool(a and a.get("review_basis") == "legacy_reuse_not_reread")
        excluded = bool(a and a.get("known_pit_exclusion", a.get("pit_exclusion")))
        if excluded:
            decision = "pit_excluded"
            pit.append({"source": source, "annotation": a})
        counts = [totals, monthly[source["date"][:6]]]
        for count in counts:
            count["sources"] += 1
            count[decision] += 1
            count["legacy_reused" if legacy else "directly_reviewed" if a else "unread"] += 1
        ledger.append({"source_id": rid, "document_id": source["document_id"], "date": source["date"],
                       "decision": decision, "event_count": len(a.get("events", [])) if a and not excluded else 0,
                       "legacy_unreviewed": legacy, "reason": a.get("reason", a.get("pit_reason", "")) if a else "not_yet_read",
                       "review_basis": a.get("review_basis", "direct_source_read") if a else "pending",
                       "source_location": "audit/quarantine/sources.jsonl" if excluded else f"sources/sources_{source['date'][:6]}.jsonl"})
        if not a:
            continue
        review_log.append({"source_id": rid, "content_hash": a["content_hash"],
                           "worker_file": a["_worker_file"], "review_basis": ledger[-1]["review_basis"],
                           "original_record_id": a.get("original_record_id"), "origin_file": a.get("origin_file")})
        if decision == "hold" or a.get("unresolved_candidates"):
            held.append({"source_id": rid, "decision": decision, "reason": ledger[-1]["reason"],
                         "candidates": [] if excluded else a.get("unresolved_candidates", []),
                         "source_location": ledger[-1]["source_location"],
                         "quarantined_candidates": bool(excluded),
                         "legacy_unreviewed": legacy})
        if excluded:
            continue
        for n, event in enumerate(a["events"]):
            if legacy:
                eid = event["event_id"]
                fact = event["action"]["description"]
                participants, state = thin(event["participants"]), thin(event["event_status"])
                measurements = thin(event["quantitative_evidence"])
                channels = thin(event["semantic_channels"])
                conditions = thin(event.get("conditions", []))
                representation = "legacy_typed_event"
                action = event.get("economic_action_id") or eid
                quotes = []
                typed = thin(event.get("taxonomy"))
                comps = []
            else:
                eid = "evt_cls_" + digest(canonical([rid, n, event]).encode())[:24]
                fact = event["summary"]
                participants, state = event["participants"], event["state"]
                measurements = []
                for mi, measurement in enumerate(event.get("measurements", [])):
                    measurements.append({"measurement_id": "qm_" + digest(f"{eid}/{mi}".encode())[:24], **measurement})
                channels, conditions = event.get("semantic_channels", []), event.get("conditions", [])
                # New effects require an explicit compatible contract; do not infer them.
                assert not channels, "Source-only candidate contract does not accept unvalidated effects"
                representation = event["representation"]
                action = event.get("same_action_key") or eid
                quotes = event["evidence_quotes"]
                typed = None
                comps = comparisons(measurements)
            spans = []
            for quote in quotes:
                field = "body" if quote in source["body"] else "title"
                start = source[field].index(quote)
                spans.append({"field": field, "start_char": start, "end_char": start + len(quote)})
            event_index.append({"event_id": eid, "source_id": rid, "original_event_id": eid if legacy else None,
                                "original_record_id": a.get("original_record_id"), "legacy_unreviewed": legacy,
                                "evidence_spans": spans})
            groups[action].append({"eid": eid, "source_id": rid, "source": source, "fact": fact,
                                   "participants": participants, "state": state, "measurements": measurements,
                                   "semantic_channels": channels, "conditions": conditions,
                                   "taxonomy": typed, "comparisons": comps,
                                   "representation": representation, "legacy": legacy,
                                   "same_action_reason": event.get("same_action_reason")})
    assert len({x["event_id"] for x in event_index}) == len(event_index)
    delivery, used = defaultdict(list), set()
    for action, members in groups.items():
        latest = max(m["source"]["published_at"] for m in members)
        day = max(m["source"]["date"] for m in members)
        eids = [m["eid"] for m in members]
        assert not used.intersection(eids)
        used.update(eids)
        flags = []
        if any(m["legacy"] for m in members):
            flags.append("legacy_unreviewed")
        if any(p.get("mention") == "财联社" and p.get("role") == "subject" for m in members for p in m["participants"]):
            flags.append("publisher_subject_requires_review")
        doc = {
            "document_id": "view_cls_" + digest(action.encode())[:24], "economic_action_id": action,
            "source_ids": sorted({m["source_id"] for m in members}), "source_event_ids": eids,
            "latest_source_time": latest,
            "availability": {"known_from": latest, "available_at": now()},
            "representations": sorted({m["representation"] for m in members}),
            "types": dedup((m["taxonomy"], m["eid"]) for m in members if m["taxonomy"]),
            "facts": [{"text": d["value"], "event_ids": d["event_ids"]} for d in dedup((m["fact"], m["eid"]) for m in members)],
            "participants": dedup((p, m["eid"]) for m in members for p in m["participants"]),
            "states": dedup((m["state"], m["eid"]) for m in members),
            "conditions": dedup((c, m["eid"]) for m in members for c in m["conditions"]),
            "measurements": dedup((q, m["eid"]) for m in members for q in m["measurements"]),
            "comparisons": dedup((c, m["eid"]) for m in members for c in m["comparisons"]),
            "semantic_channels": dedup((c, m["eid"]) for m in members for c in m["semantic_channels"]),
            "review": {"status": flags or ["direct_source_read"],
                       "grouping_reasons": sorted({m["same_action_reason"] for m in members if m["same_action_reason"]})},
        }
        delivery[day].append(doc)
    for day, docs in sorted(delivery.items()):
        compact_array(OUT / "events" / f"event_documents_{day}_v2.json", docs)
    # A snapshot build is additive during production; stale dates are an error.
    assert {p.stem.split("_")[-2] for p in (OUT / "events").glob("event_documents_*_v2.json")} == set(delivery)
    excluded_ids = {p["source"]["source_id"] for p in pit}
    for month in monthly:
        lines(OUT / "sources" / f"sources_{month}.jsonl",
              (s for rid, s in sources.items() if s["date"].startswith(month) and rid not in excluded_ids))
    lines(OUT / "source_index.jsonl", ledger)
    lines(OUT / "unresolved_candidates.jsonl", held)
    lines(OUT / "audit/quarantine/sources.jsonl", pit)
    lines(OUT / "audit/source_event_index.jsonl", event_index)
    lines(OUT / "audit/source_reviews.jsonl", review_log)
    validation = {
        "status": "passed_for_completed_subset", "sources_accounted": len(sources),
        "events": len(event_index), "documents": sum(map(len, delivery.values())),
        "checks": ["frozen source hashes", "unique source and event IDs", "authored-source content hashes",
                   "exact evidence and participant/measurement substrings", "explicit dispositions",
                   "PIT physical segregation", "one document per event", "latest-source grouping time"],
        "not_certified": ["full scope extracted", "full semantic accuracy", "historical as-of",
                          "all legacy fields rereviewed", "complete factor-ready numeric layer"],
    }
    write(OUT / "audit/validation.json", validation)
    manifest = {
        "view_schema": "cls-source-faithful-compact/2.1", "status": "in_progress" if totals["pending"] else "scope_accounted",
        "scope": [START, END], "built_at": now(), "stats": dict(totals), "monthly": {k: dict(v) for k, v in sorted(monthly.items())},
        "events": len(event_index), "documents": sum(map(len, delivery.values())),
        "dates_without_pending_sources": [day for day in scope["days"] if not any(r["decision"] == "pending" for r in ledger if r["date"] == day)],
        "accounting_rule": "No pending sources does not mean all sources are represented as events or semantically certified.",
        "worker_files": worker_pins, "input_manifest_sha256": digest((WORK / "input_manifest.json").read_bytes()),
        "external_enrichment": False, "rc1_modified": False, "full_semantic_certification": False,
        "validation": "audit/validation.json",
    }
    write(OUT / "manifest.json", manifest)
    write(WORK / "progress.json", {"stats": dict(totals), "monthly": manifest["monthly"], "updated_at": now(),
                                  "pending_by_date": dict(Counter(r["date"] for r in ledger if r["decision"] == "pending"))})
    print(canonical({"stats": dict(totals), "events": len(event_index), "documents": manifest["documents"]}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["prepare", "build"])
    args = parser.parse_args()
    prepare() if args.command == "prepare" else build()
