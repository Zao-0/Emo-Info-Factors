"""Apply bounded review patches to a compact, source-bound consumption view.

Frozen RC1 files are never changed. This script does not infer new links,
economic effects, counterparties, or missing source facts.
"""
try:
    from workspace_paths import workspace_path
except ModuleNotFoundError:
    from _workspace import workspace_path
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "data/structured_events/jin10/light_20261019/delivery"
WORK = ROOT / "data/structured_events/jin10/revised_20261020"
OUT = WORK / "delivery"


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def canonical(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(x):
    return hashlib.sha256(x).hexdigest()


def write(path, x):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(x, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def lines(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(canonical(x) + "\n" for x in rows), encoding="utf-8")


def compact_array(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("[\n" + ",\n".join(canonical(x) for x in rows) + "\n]\n", encoding="utf-8")


def thin(x):
    if isinstance(x, list):
        return [thin(v) for v in x]
    if isinstance(x, dict):
        return {k: thin(v) for k, v in x.items() if k not in {"provenance", "evidence_ids"}}
    return x


def instant(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def sid(key):
    return "src_" + digest(key.encode())[:24]


def dedup(items):
    result = {}
    for value, event_id in items:
        key = canonical(value)
        if key not in result:
            result[key] = {"value": value, "event_ids": []}
        if event_id not in result[key]["event_ids"]:
            result[key]["event_ids"].append(event_id)
    return list(result.values())


def clean_text(text):
    """Move only explicit source-coverage editorial sentences into notes.

    Do not strip missing economic disclosures, uncertainty or reported facts.
    """
    parts = re.split(r"(?<=[；。])", text)
    kept, notes = [], []
    for p in parts:
        if re.match(r"^\s*(?:本条|本快讯)(?:原文)?(?:未给(?:出)?(?:具体)?(?:幅度|日期)|未列|未提供)", p):
            notes.append(p.strip())
        else:
            kept.append(p)
    result = "".join(kept).strip()
    return (result or text), notes if result else []


def source_sidecars(ledgers):
    """Project existing authored reasons/candidates; never certify new semantics."""
    held_cache, old_cache = {}, {}
    result = {}
    legacy_zip = workspace_path('releases/jin10_completed_events_review_20261013.zip', root=ROOT)
    z = zipfile.ZipFile(legacy_zip)
    try:
        for row in ledgers:
            if row["decision"] not in {"hold", "prior_sidecar"} and not row.get("held_count"):
                continue
            candidates, reason = [], row.get("reason") or row.get("disposition")
            if row.get("held_reference"):
                path = ROOT / row["held_reference"]
                if str(path) not in held_cache:
                    held_cache[str(path)] = {r["source_record_id"]: r for r in read(path)}
                old = held_cache[str(path)].get(row["saved_source_record_id"], {})
                candidates = old.get("candidates", [])
                reason = old.get("reason") or reason
            else:
                if row.get("origin_directory"):
                    location = ROOT / row["origin_directory"] / "information_review.json"
                    cachekey = str(location)
                    data = read(location) if location.exists() and cachekey not in old_cache else None
                elif row.get("origin_zip"):
                    name = "/".join(row["main_entry"].split("/")[:2]) + "/support/information_review.json"
                    cachekey = name
                    data = json.loads(z.read(name)) if name in z.namelist() and name not in old_cache else None
                else:
                    cachekey, data = "", None
                if cachekey not in old_cache:
                    index = {}
                    if data:
                        items = data if isinstance(data, list) else data.get("sources", data.get("source_reviews", []))
                        for item in items:
                            for field in ["document_id", "source_record_id"]:
                                if item.get(field):
                                    index[item[field]] = item
                    old_cache[cachekey] = index
                index = old_cache[cachekey]
                old = index.get(row["saved_document_id"]) or index.get(row["saved_source_record_id"]) or {}
                candidates = old.get("candidates", old.get("event_reviews", []))
                reason = old.get("reason") or reason
            compact = []
            for c in candidates:
                item = {k: c[k] for k in ["statement", "summary", "quote", "representation_gap", "reason",
                                          "subtype", "disposition", "candidate_key", "main_event_id"] if c.get(k) is not None}
                if isinstance(c.get("evidence"), dict) and c["evidence"].get("quote"):
                    item["quote"] = c["evidence"]["quote"]
                if item:
                    compact.append(item)
            disposition = row.get("disposition") or ""
            text = str(reason or "") + " " + disposition
            if re.search("content_gap|正文为空|正文缺失|来源残缺|标题无正文|metadata_only|truncat", text, re.I):
                category = "documented_source_content_gap"
            elif re.search("long.*digest|长汇总未拆|尚未.*拆", text):
                category = "documented_incomplete_representation"
            elif re.search("identity|actor|主体|实体|未具名", text, re.I):
                category = "documented_identity_or_type_gap"
            elif re.search("taxonomy|type_gap|contract|类型|契约", text, re.I):
                category = "documented_type_gap"
            elif disposition.startswith("no_events"):
                category = "historical_exclusion_in_sidecar"
            else:
                category = "unreviewed_legacy_sidecar" if row["decision"] == "prior_sidecar" else "other_documented_hold"
            result[row["source_instance_key"]] = {
                "reason_group": category, "reason": reason or "历史侧表未提供统一原因；未重新判定为无信息。",
                "classification_basis": "projection_of_existing_reason_not_new_semantic_review",
                "prior_disposition": row["decision"], "candidates": compact}
    finally:
        z.close()
    return result


def main():
    patch_files = [WORK / "patches" / n for n in ["numeric_entities.json", "legacy_axes.json", "prose_holds.json"]]
    patches = [read(p) for p in patch_files]
    base_manifest = read(BASE / "manifest.json")
    assert base_manifest["pending_sources"] == 0
    event_patches, risks = defaultdict(list), defaultdict(list)
    for patch in patches:
        for p in patch.get("event_patches", []):
            event_patches[p["event_id"]].append(p)
        for p in patch.get("risk_queue", []):
            risks[p["event_id"]].append(p)
    prose = {p["integrated_document_id"]: p for p in patches[2].get("document_patches", [])}
    hold_patches = {p["source_document_id"]: p for p in patches[2].get("held_source_patches", [])}
    ledgers = [r for p in sorted((BASE / "support").glob("source_dispositions_*.json")) for r in read(p)]
    bykey = {r["source_instance_key"]: r for r in ledgers}
    byrecord = {r["structured_record_id"]: r for r in ledgers if r.get("structured_record_id")}
    raw = {}
    for info in read(BASE.parent / "run_scope.json")["source_files"]:
        for r in read(ROOT / info["path"]):
            k = r["record_id"] + "|" + instant(r["published_at_utc"]).isoformat()
            if k in bykey and r["content_hash"]["value"] == bykey[k]["content_hash"]:
                raw[k] = r
    assert len(raw) == len(bykey) == base_manifest["saved_sources"]
    sides = source_sidecars(ledgers)
    source_rows, source_index, candidates, recovered = [], [], [], []
    for k, row in sorted(bykey.items(), key=lambda pair: (instant(pair[1]["published_at"]), pair[0])):
        source_id, r = sid(k), raw[k]
        original_text = (r.get("headline", "") + "\n" + (r.get("body") or ""))
        source_rows.append({"source_id": source_id, "document_id": r["document_id"],
                            "source_record_id": r["record_id"], "published_at": r["published_at_utc"],
                            "content_hash": r["content_hash"], "full_text_status": r["full_text_status"],
                            "title": r["headline"], "body": r.get("body") or ""})
        decision = row["decision"]
        hp = hold_patches.get(row["saved_document_id"])
        if hp:
            for participant in hp.get("participants", []):
                assert participant["mention"] in original_text, participant
            if hp["decision"] == "retain_unresolved_statement":
                decision = "retain_unresolved_statement"
                recovered.append({"document_id": "recovered_" + source_id, "source_ids": [source_id],
                                  "latest_source_time": r["published_at_utc"],
                                  "representation": "source_attributed_communication",
                                  "facts": [{"text": hp["statement"], "source_ids": [source_id]}],
                                  "participants": hp.get("participants", []), "status": hp.get("status"),
                                  "measurements": hp.get("measurements", []),
                                  "review": {"status": ["targeted_revised"], "notes": [hp["reason"]]}})
        source_index.append({"source_id": source_id, "document_id": r["document_id"],
                             "published_at": r["published_at_utc"], "decision": decision,
                             "previous_decision": row["decision"], "review_basis": row.get("review_basis"),
                             "legacy_unreviewed": row.get("review_basis", "").startswith("reused") and not hp})
        if k in sides:
            item = {"candidate_id": "candidate_" + source_id, "source_id": source_id,
                    "document_id": r["document_id"], "published_at": r["published_at_utc"],
                    "resolution": "recovered_communication" if hp and hp["decision"] == "retain_unresolved_statement" else "unresolved",
                    **sides[k]}
            if item["reason_group"] == "historical_exclusion_in_sidecar":
                item["resolution"] = "historical_exclusion"
            if hp:
                item["current_review"] = hp
                if hp["decision"] == "remain_hold":
                    item["reason_group"] = "source_reviewed_market_observation_type_gap"
            candidates.append(item)
    events, source_event_index, edit_log = {}, [], []
    baseline_pins = {}
    for path in sorted(BASE.glob("structured_event_*_v2.json")):
        baseline_pins[path.name] = digest(path.read_bytes())
        for record in read(path):
            ledger = byrecord[record["record_id"]]
            source_id = sid(ledger["source_instance_key"])
            source = raw[ledger["source_instance_key"]]
            for original in record["events"]:
                e = thin(original)
                eid = e["event_id"]
                e["source_id"] = source_id
                e["legacy_unreviewed"] = ledger.get("review_basis", "").startswith("reused")
                e["revision_notes"], e["comparisons"], e["representation"] = [], [], "typed_event"
                for patch in event_patches.get(eid, []):
                    assert patch.get("source_document_id", record["document_id"]) == record["document_id"]
                    for field in ["description", "participants", "measurements", "comparisons", "representation"]:
                        if field not in patch:
                            continue
                        value = patch[field]
                        if field == "description":
                            e["action"]["description"] = value
                        elif field == "measurements":
                            e["quantitative_evidence"] = value
                        else:
                            e[field] = value
                    removed = set(patch.get("exclude_semantic_channel_ids", []))
                    e["semantic_channels"] = [x for x in e["semantic_channels"] if x["channel_id"] not in removed]
                    e["revision_notes"].append(patch["reason"])
                    edit_log.append(patch)
                    if patch.get("review_method") != "mechanical_axis_suppression":
                        e["legacy_unreviewed"] = False
                    if "participants" in patch:
                        for participant in patch["participants"]:
                            assert participant["mention"] in (source["headline"] + "\n" + (source.get("body") or "")), participant
                description, notes = clean_text(e["action"]["description"])
                e["action"]["description"] = description
                e["revision_notes"].extend(notes)
                for measurement in e["quantitative_evidence"]:
                    if "measurement_id" not in measurement:
                        measurement["measurement_id"] = "qm_" + digest(
                            canonical([eid, measurement]).encode())[:24]
                for comparison in e["comparisons"]:
                    actual = [m for m in e["quantitative_evidence"]
                              if m.get("metric") == comparison["metric"] and m.get("role") == "actual"
                              and m.get("value") == comparison["actual"]]
                    reference = [m for m in e["quantitative_evidence"]
                                 if m.get("metric") == comparison["metric"]
                                 and m.get("role") == comparison["reference_role"]
                                 and m.get("value") == comparison["reference"]]
                    assert len(actual) == len(reference) == 1, (eid, comparison)
                    comparison["actual_measurement_id"] = actual[0]["measurement_id"]
                    comparison["reference_measurement_id"] = reference[0]["measurement_id"]
                e["risk_flags"] = risks.get(eid, [])
                assert eid not in events, eid
                events[eid] = e
                source_event_index.append({"event_id": eid, "source_id": source_id,
                                           "structured_record_id": record["record_id"],
                                           "baseline_file": path.name,
                                           "original_taxonomy": thin(original["taxonomy"]),
                                           "legacy_unreviewed": e["legacy_unreviewed"],
                                           "patch_applied": bool(event_patches.get(eid))})
    assert set(event_patches) <= set(events), set(event_patches) - set(events)
    source_legacy = defaultdict(list)
    for event in events.values():
        source_legacy[event["source_id"]].append(event["legacy_unreviewed"])
    for index_row in source_index:
        if index_row["source_id"] in source_legacy:
            index_row["legacy_unreviewed"] = any(source_legacy[index_row["source_id"]])
    grouped, used, stats = defaultdict(list), set(), Counter()
    for path in sorted((BASE / "integrated_events").glob("event_documents_*_v2.json")):
        for document in read(path):
            eids = [r["event_id"] for r in document["source_event_refs"]]
            members = [events[eid] for eid in eids]
            assert not (used & set(eids))
            used.update(eids)
            pp = prose.get(document["integrated_document_id"])
            if pp:
                facts = []
                covered = set()
                for claim in pp["claims"]:
                    refs = claim["source_event_ids"]
                    assert set(refs) <= set(eids) and refs
                    covered.update(refs)
                    facts.append({"text": claim["text"], "event_ids": refs})
                # Repeated supporting messages remain in source_event_ids even
                # when the prose patch needs only a subset to support its claims.
                assert pp["body"].strip()
                assert covered == set(eids), (document["integrated_document_id"], set(eids) - covered)
            else:
                facts = [{"text": x["value"], "event_ids": x["event_ids"]} for x in dedup(
                    (e["action"]["description"], e["event_id"]) for e in members)]
            flags = sorted({r.get("handling", r.get("reason", "review_required"))
                            for e in members for r in e["risk_flags"]})
            status = []
            if any(e["legacy_unreviewed"] for e in members):
                status.append("legacy_unreviewed")
            if pp or any(event_patches.get(e["event_id"]) for e in members):
                status.append("targeted_revised")
            if not status:
                status.append("light_source_reviewed")
            result = {
                "document_id": document["integrated_document_id"],
                "economic_action_id": document["economic_action_id"],
                "latest_source_time": document["latest_source_published_at"],
                "availability": document["availability"],
                "source_ids": sorted({e["source_id"] for e in members}),
                "source_event_ids": eids,
                "representations": sorted({e["representation"] for e in members}),
                "types": dedup((e["taxonomy"], e["event_id"]) for e in members if e["representation"] == "typed_event"),
                "participants": dedup((p, e["event_id"]) for e in members for p in e["participants"]),
                "facts": facts,
                "states": dedup((e["event_status"], e["event_id"]) for e in members),
                "conditions": dedup((c, e["event_id"]) for e in members for c in e["conditions"]),
                "measurements": dedup((m, e["event_id"]) for e in members for m in e["quantitative_evidence"]),
                "comparisons": dedup((c, e["event_id"]) for e in members for c in e["comparisons"]),
                "semantic_channels": dedup((c, e["event_id"]) for e in members for c in e["semantic_channels"]),
                "review": {"status": status, "flags": flags},
            }
            notes = [n for e in members for n in e["revision_notes"]]
            if pp:
                notes.extend(pp.get("notes", []))
            if notes:
                result["review"]["notes"] = list(dict.fromkeys(notes))
            grouped[document["delivery_window"]].append(result)
            stats.update({"documents": 1, "measurements": len(result["measurements"]),
                          "comparisons": len(result["comparisons"]),
                          "semantic_channels": len(result["semantic_channels"]),
                          "legacy_unreviewed_documents": int("legacy_unreviewed" in status)})
    assert used == set(events)
    from datetime import timedelta
    for record in recovered:
        day = (instant(record["latest_source_time"]).astimezone(timezone(timedelta(hours=8))) + timedelta(hours=12)).strftime("%Y%m%d")
        grouped[day].append(record)
    lines(OUT / "sources.jsonl", source_rows)
    lines(OUT / "source_index.jsonl", source_index)
    lines(OUT / "unresolved_candidates.jsonl", candidates)
    lines(OUT / "audit/source_event_index.jsonl", source_event_index)
    lines(OUT / "audit/applied_event_patches.jsonl", edit_log)
    lines(OUT / "audit/risk_queue.jsonl", [r for rows in risks.values() for r in rows])
    for day, records in sorted(grouped.items()):
        compact_array(OUT / "events" / f"event_documents_{day}_v2.json", records)
    stats.update({"saved_sources": len(raw), "baseline_source_events": len(events),
                  "event_ids_patched": len(event_patches), "event_patch_operations": len(edit_log),
                  "prose_groups_revised": len(prose), "recovered_communication_sources": len(recovered),
                  "candidate_sources_in_entrypoint": len(candidates)})
    write(OUT / "manifest.json", {
        "view_schema": "jin10-compact-reviewed-view/2.1",
        "status": "built_pending_validation",
        "purpose": "source_faithful_reading_and_controlled_03_integration",
        "is_frozen_rc1": False, "frozen_rc1_modified": False,
        "source_snapshot_latest_bjt": "2026-10-19 09:34:35",
        "external_enrichment": False, "complete_factor_dataset_certified": False,
        "stats": dict(stats), "source_decisions": dict(Counter(x["decision"] for x in source_index)),
        "candidate_reason_groups": dict(Counter(x["reason_group"] for x in candidates)),
        "patch_files": {p.name: digest(p.read_bytes()) for p in patch_files},
        "patch_coverage": {p.name: data.get("coverage", {}) for p, data in zip(patch_files, patches)},
        "baseline_file_hashes": baseline_pins,
        "reading_rule": "Read events once; original RC1/integrated views are provenance, not additional samples.",
        "time_rule": "Latest-source reading view, not historical as-of replay.",
        "candidate_rule": "Unresolved candidates and prior exclusions stay explicit; zero pending never implies full event representation.",
        "legacy_rule": "Unchanged reused records remain legacy_unreviewed; risk flags are not universal error labels.",
    })
    print(json.dumps(dict(stats), ensure_ascii=False))


if __name__ == "__main__":
    main()
