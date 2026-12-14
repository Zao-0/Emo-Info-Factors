"""Validate source bindings, review regressions and compact-view references."""
from collections import Counter
from decimal import Decimal
import json
from pathlib import Path

from jin10_compact_revision import BASE, OUT, ROOT, WORK, digest, instant, read, write


def jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def main():
    manifest = read(OUT / "manifest.json")
    sources = {r["source_id"]: r for r in jsonl(OUT / "sources.jsonl")}
    index = jsonl(OUT / "source_index.jsonl")
    event_index = {r["event_id"]: r for r in jsonl(OUT / "audit/source_event_index.jsonl")}
    assert len(sources) == len(index) == 26041
    assert {r["source_id"] for r in index} == set(sources)
    candidates = jsonl(OUT / "unresolved_candidates.jsonl")
    candidate_sources = {r["source_id"] for r in candidates}
    assert len(candidate_sources) == len(candidates)
    assert {r["source_id"] for r in index if r["previous_decision"] in {"hold", "prior_sidecar"}} <= candidate_sources
    original, blocked = {}, {}
    legacy = read(WORK / "patches/legacy_axes.json")
    numeric = read(WORK / "patches/numeric_entities.json")
    prose = read(WORK / "patches/prose_holds.json")
    for p in legacy["event_patches"]:
        blocked[p["event_id"]] = set(p.get("exclude_semantic_channel_ids", []))
    for name, fingerprint in manifest["baseline_file_hashes"].items():
        path = BASE / name
        assert digest(path.read_bytes()) == fingerprint, "Frozen RC1 changed: " + name
        for record in read(path):
            for event in record["events"]:
                original[event["event_id"]] = event
    assert set(event_index) == set(original)
    expected_effects = {effect["effect_id"] for eid, event in original.items()
                        for effect in event["semantic_channels"] if effect["channel_id"] not in blocked.get(eid, set())}
    seen_events, document_ids, seen_effects, recovered, documents_by_event = set(), set(), set(), [], {}
    file_pins, comparison_count, metric_count = {}, 0, 0
    for path in sorted((OUT / "events").glob("event_documents_*_v2.json")):
        rows = read(path)
        file_pins[path.name] = {"sha256": digest(path.read_bytes()), "documents": len(rows), "bytes": path.stat().st_size}
        for doc in rows:
            assert doc["document_id"] not in document_ids
            document_ids.add(doc["document_id"])
            assert set(doc["source_ids"]) <= set(sources)
            assert instant(doc["latest_source_time"]) == max(instant(sources[s]["published_at"]) for s in doc["source_ids"])
            ids = set(doc.get("source_event_ids", []))
            if not ids:
                recovered.append(doc)
                assert doc["representation"] == "source_attributed_communication"
                continue
            assert ids <= set(original) and not (ids & seen_events)
            seen_events.update(ids)
            for eid in ids:
                documents_by_event[eid] = doc
                assert event_index[eid]["source_id"] in doc["source_ids"]
            assert instant(doc["availability"]["known_from"]) >= instant(doc["latest_source_time"])
            assert instant(doc["availability"]["available_at"]) >= instant(doc["availability"]["known_from"])
            assert doc["facts"] and all(f["text"].strip() and set(f["event_ids"]) <= ids for f in doc["facts"])
            for field in ["types", "participants", "states", "conditions", "measurements", "comparisons", "semantic_channels"]:
                for item in doc[field]:
                    assert item["event_ids"] and set(item["event_ids"]) <= ids
            measurements = {x["value"]["measurement_id"]: x["value"] for x in doc["measurements"]}
            metric_count += len(measurements)
            for item in doc["comparisons"]:
                c = item["value"]
                actual, reference = measurements[c["actual_measurement_id"]], measurements[c["reference_measurement_id"]]
                assert actual["role"] == "actual" and reference["role"] == c["reference_role"]
                assert actual["value"] == c["actual"] and reference["value"] == c["reference"]
                assert c["derived"] is True
                assert Decimal(str(c["actual"])) - Decimal(str(c["reference"])) == Decimal(str(c["delta"]))
                if actual["unit"] == "%":
                    assert c["unit"] == "百分点"
                comparison_count += 1
            for item in doc["semantic_channels"]:
                effect = item["value"]
                seen_effects.add(effect["effect_id"])
                assert all(effect["channel_id"] not in blocked.get(eid, set()) for eid in item["event_ids"])
                for ref in effect.get("measurement_refs", []):
                    assert ref["measurement_id"] in measurements, (doc["document_id"], ref)
    assert seen_events == set(original) and len(seen_events) == 31066
    assert seen_effects == expected_effects
    assert len(recovered) == 3 and len(document_ids) == 30432
    numeric_by_doc = {p["source_document_id"]: p for p in numeric["event_patches"]}
    # New numeric evidence is tied to the exact saved source. No publication
    # year or previous observation period is filled by the validator.
    for patch in numeric["event_patches"]:
        eid = patch["event_id"]
        source = sources[event_index[eid]["source_id"]]
        text = source["title"] + "\n" + source["body"]
        for m in patch["measurements"]:
            assert m["raw_text"] in text, (eid, m)
        for participant in patch.get("participants", []):
            assert participant["mention"] in text
    cpi = numeric_by_doc["doc_jin10_20261014203006520800"]
    assert [m["value"] for m in cpi["measurements"]] == [2.6, 2.5, 2.4]
    assert [c["delta"] for c in cpi["comparisons"]] == [0.1, 0.2]
    pmi = numeric_by_doc["doc_jin10_20260923130100802800"]
    assert [c["delta"] for c in pmi["comparisons"]] == [1.4, 1.7]
    tdy = numeric_by_doc["doc_jin10_20261015172518831800"]
    assert len(tdy["measurements"]) == 10 and tdy["description"].count("同比") == 4
    assert {m["period"] for m in tdy["measurements"] if "新开工" in m["metric"] or "竣工" in m["metric"]} == {"2026年1-9月"}
    focus = numeric_by_doc["doc_jin10_20261011162206735800"]
    assert any(p["mention"] == "成都新潮传媒集团股份有限公司" and p["role"] == "acquisition_target" for p in focus["participants"])
    assert {"approving_regulator", "pending_review_regulator", "pending_registration_regulator"} <= {p["role"] for p in focus["participants"]}
    for patch in legacy["event_patches"]:
        eid, doc = patch["event_id"], documents_by_event[patch["event_id"]]
        if patch["review_method"] == "mechanical_axis_suppression":
            # Axis suppression is not a fresh approval of a reused record.
            assert event_index[eid]["legacy_unreviewed"]
        if patch.get("participants"):
            values = [x["value"] for x in doc["participants"] if eid in x["event_ids"]]
            assert values == patch["participants"]
            assert not any(p["role"] == "subject" and p["mention"] == "金十数据" for p in values)
        if patch.get("representation") != "typed_event":
            assert not any(eid in x["event_ids"] for x in doc["types"])
    bydoc = {r["document_id"]: r for r in candidates}
    for patch in prose["held_source_patches"]:
        c = bydoc[patch["source_document_id"]]
        assert c["current_review"] == patch
        if patch["decision"] == "retain_unresolved_statement":
            assert c["resolution"] == "recovered_communication"
    for patch in prose["document_patches"]:
        events = {eid for claim in patch["claims"] for eid in claim["source_event_ids"]}
        doc = documents_by_event[next(iter(events))]
        assert doc["document_id"] == patch["integrated_document_id"]
        assert [x["text"] for x in doc["facts"]] == [x["text"] for x in patch["claims"]]
        assert events == set(doc["source_event_ids"])
    result = {
        "status": "passed", "saved_sources": len(sources), "source_events_preserved": len(seen_events),
        "compact_documents": len(document_ids), "recovered_communication_sources": len(recovered),
        "candidate_sources": len(candidates), "measurements": metric_count, "derived_comparisons": comparison_count,
        "effects_preserved": len(seen_effects),
        "effects_suppressed": sum(len(e["semantic_channels"]) for e in original.values()) - len(seen_effects),
        "checks": ["Frozen RC1 hashes unchanged", "Unique event and source coverage", "Candidate entrypoint coverage",
                   "Source/participant/raw numeric bindings", "Comparison references and Decimal arithmetic",
                   "Reported-consensus and revised-prior roles", "All remaining effects preserved",
                   "Known wrong axes suppressed", "Mechanical fixes retain legacy_unreviewed",
                   "Four numeric/entity and four held regressions", "Three deduplicated prose groups",
                   "Latest-source time and availability"],
        "not_certified": ["Full semantic accuracy", "All legacy subjects", "All unstructured numbers",
                          "External news facts", "Historical as-of replay", "Full factor-input readiness"],
        "event_files": file_pins,
    }
    write(OUT / "audit/validation.json", result)
    manifest["status"] = "validated"
    manifest["stats"]["compact_documents_total"] = len(document_ids)
    manifest["validation"] = "audit/validation.json"
    manifest["event_files"] = file_pins
    write(OUT / "manifest.json", manifest)
    print(json.dumps({k: v for k, v in result.items() if k not in {"event_files", "checks", "not_certified"}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
