"""Independent integrity checks for the completed subset of CLS production."""
from collections import Counter
from datetime import datetime
from decimal import Decimal
import json
from cls_light_pipeline import OUT, WORK, digest, read, write


def main():
    manifest = read(OUT / "manifest.json")
    source_index = read(OUT / "source_index.jsonl")
    assert len(source_index) == len({r["source_id"] for r in source_index}) == 190921
    decisions = Counter(r["decision"] for r in source_index)
    assert all(manifest["stats"].get(k, 0) == v for k, v in decisions.items())
    sources = {r["source_id"]: r for p in sorted((OUT / "sources").glob("*.jsonl")) for r in read(p)}
    isolated = {r["source"]["source_id"] for r in read(OUT / "audit/quarantine/sources.jsonl")}
    assert not isolated & set(sources)
    assert isolated == {r["source_id"] for r in source_index if r["decision"] == "pit_excluded"}
    assert set(sources) | isolated == {r["source_id"] for r in source_index}
    for source in sources.values():
        basis = source["content_hash"]["basis"]
        text = source["body"] if basis == "body_utf8" else source["title"]
        assert digest(text.encode("utf-8")) == source["content_hash"]["value"]
    reviews = read(OUT / "audit/source_reviews.jsonl")
    assert len(reviews) == len({r["source_id"] for r in reviews})
    assert {r["source_id"] for r in reviews} == {r["source_id"] for r in source_index if r["decision"] != "pending"}
    indexes = read(OUT / "audit/source_event_index.jsonl")
    event_sources = {r["event_id"]: r["source_id"] for r in indexes}
    assert len(event_sources) == len(indexes)
    for item in indexes:
        source = sources[item["source_id"]]
        for span in item["evidence_spans"]:
            assert span["field"] in {"body", "title"}
            assert 0 <= span["start_char"] < span["end_char"] <= len(source[span["field"]])
    docs, events, comparison_count = set(), set(), 0
    actual_by_source = Counter()
    pins = {}
    for path in sorted((OUT / "events").glob("*.json")):
        rows = read(path)
        pins[path.name] = {"sha256": digest(path.read_bytes()), "documents": len(rows)}
        for row in rows:
            assert row["document_id"] not in docs
            docs.add(row["document_id"])
            eids = set(row["source_event_ids"])
            assert not eids & events and eids <= event_sources.keys()
            events.update(eids)
            assert set(row["source_ids"]) == {event_sources[e] for e in eids}
            assert set(row["source_ids"]) <= sources.keys()
            latest = max(datetime.fromisoformat(sources[s]["published_at"]) for s in row["source_ids"])
            assert latest == datetime.fromisoformat(row["latest_source_time"])
            assert datetime.fromisoformat(row["availability"]["known_from"]) >= latest
            assert datetime.fromisoformat(row["availability"]["available_at"]) >= latest
            for fact in row["facts"]:
                assert fact["text"].strip() and set(fact["event_ids"]) <= eids
            for field in ["participants", "measurements", "comparisons", "states", "conditions", "semantic_channels", "types"]:
                assert all(x["event_ids"] and set(x["event_ids"]) <= eids for x in row[field])
            measures = {m["value"]["measurement_id"]: m["value"] for m in row["measurements"]}
            for comp in row["comparisons"]:
                c = comp["value"]
                a, r = measures[c["actual_measurement_id"]], measures[c["reference_measurement_id"]]
                assert a["role"] == "actual" and r["role"] == c["reference_role"]
                assert a["value"] == c["actual"] and r["value"] == c["reference"]
                assert a["unit"] == r["unit"]
                assert c["unit"] == ("百分点" if a["unit"] == "%" else a["unit"])
                assert Decimal(str(a["value"])) - Decimal(str(r["value"])) == Decimal(str(c["delta"]))
                comparison_count += 1
            for channel in row["semantic_channels"]:
                for ref in channel["value"].get("measurement_refs", []):
                    assert ref["measurement_id"] in measures
            for eid in eids:
                actual_by_source[event_sources[eid]] += 1
    assert events == set(event_sources)
    assert len(events) == manifest["events"] and len(docs) == manifest["documents"]
    for row in source_index:
        assert actual_by_source[row["source_id"]] == row["event_count"]
        if row["decision"] in {"pending", "hold", "exclude", "pit_excluded"}:
            assert not actual_by_source[row["source_id"]]
    unresolved = read(OUT / "unresolved_candidates.jsonl")
    assert {r["source_id"] for r in source_index if r["decision"] == "hold"} <= {r["source_id"] for r in unresolved}
    for row in unresolved:
        if row["source_id"] in isolated:
            assert not row["candidates"], "PIT candidate text must stay in quarantine"
            assert row["source_location"] == "audit/quarantine/sources.jsonl"
    result = {
        "status": "passed_for_completed_subset",
        "source_count": len(source_index), "decisions": dict(decisions),
        "events": len(events), "documents": len(docs), "derived_comparisons": comparison_count,
        "checks": ["raw content hashes", "full source-index coverage", "PIT absent from default sources/events",
                   "unique event coverage", "disposition/event count consistency", "fact and field references",
                   "latest-source timestamps", "comparison IDs and Decimal differences",
                   "legacy channel measurement references", "all holds exposed"],
        "not_certified": ["full scope complete", "all legacy semantics reviewed", "independent factual truth",
                          "historical as-of usability", "all explicit numbers typed"],
        "event_files": pins,
    }
    write(OUT / "audit/independent_validation.json", result)
    manifest["independent_validation"] = "audit/independent_validation.json"
    manifest["event_files"] = pins
    write(OUT / "manifest.json", manifest)
    print(json.dumps({k: v for k, v in result.items() if k not in {"checks", "not_certified", "event_files"}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
