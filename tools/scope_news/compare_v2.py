"""Reconcile the pinned v1 audit with a v2 release and a disjoint real sample."""
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

import pyarrow.parquet as pq

from finml_market.etf_reference import MarketReferenceProvider
from .demo import ROOT, process_sample
from .processor import StructuredNewsStore
from .validation_samples import load_validation


DEST = ROOT / "reports/scope_mapping_v02"


def write_csv(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            writer.writerow({k: json.dumps(v, ensure_ascii=False, separators=(",", ":"))
                             if isinstance(v, (list, dict)) else v for k, v in row.items()})


def evidence(row):
    return [{k: span[k] for k in ("news_id", "start", "end", "quote", "relation", "content_hash")}
            for span in row["evidence_spans"]]


def compare(baseline_folder, store, ledger):
    old = [row for table in ("news_units", "news_unresolved")
           for row in pq.read_table(baseline_folder / (table + ".parquet")).to_pylist()]
    new = store.read("news_units") + store.read("news_unresolved")
    aliases = {}
    reviewed = defaultdict(list)
    for fact in new:
        parent = fact.get("source_audit_unit_id") or (fact.get("semantic_review") or {}).get("audit_unit_id")
        if parent:
            reviewed[parent].append(fact)
        for alias in fact["input_aliases"]:
            key = (alias["event_key"], alias["fact_key"])
            if key in aliases and aliases[key]["unit_id"] != fact["unit_id"]:
                raise ValueError(f"Conflicting v2 mapping for v1 assertion {key}")
            aliases[key] = fact
    result = []
    matched = []
    for prev in old:
        targets = {u["unit_id"]: u for u in reviewed.get(prev["unit_id"], [])}
        by_alias = aliases.get((prev["provenance"]["event_key"], prev["provenance"]["fact_key"]))
        if by_alias:
            targets[by_alias["unit_id"]] = by_alias
        if not targets:
            raise ValueError(f"Missing v1 fact linkage: {prev['unit_id']}")
        matched.extend((prev, now, len(targets)) for now in sorted(targets.values(), key=lambda u: u["unit_id"]))
    for prev, now, family_size in matched:
        audit = ledger[prev["unit_id"]]
        assessed = now["assessed_dimension_values"]
        delta = {d: [v, assessed[d]] for d, v in prev["dimension_values"].items() if v != assessed[d]}
        result.append(dict(
            original_unit_id=prev["unit_id"], unit_id=now["unit_id"], outputs_from_original=family_size,
            canonical_fact_id=now["canonical_fact_id"], metric_observation=now.get("metric_observations") or now.get("metric_observation"),
            issuer_expectation=now.get("issuer_expectation"),
            news_ids=now["evidence_news_ids"], titles=json.loads(audit["source_titles"]), source_files=json.loads(audit["local_sources"]),
            before_summary=prev["unit_summary"], after_summary=now["unit_summary"],
            before_scope=prev["scope_level"], after_scope=now["scope_level"],
            before_targets=prev["scope_targets"], after_targets=now["scope_targets"], labels=now["target_labels"],
            route=now["route_status"], route_reason=now["route_reason"], audit_verdict=audit["review_status"],
            audit_reason=audit["review_reason"], assessment_reason=(now["semantic_review"] or {}).get("rationale"),
            before_scores=prev["dimension_values"], assessed_scores=assessed, dimension_deltas=delta,
            counted_scores=now["dimension_values"], scoring_eligible=now["scoring_eligible"],
            score_group=now["score_group_id"], score_owner=now["score_owner_unit_id"],
            per_dimension_owner=now["dimension_score_owners"], needs_score_review=now["needs_review"],
            review_reasons=now["review_reasons"], assertion_type=now["assertion_type"], confirmation=now["confirmation_status"],
            before_cluster=prev["cluster_id"], after_cluster=now["cluster_id"], canonical_event_id=now["canonical_event_id"],
            related_facts=now["related_fact_ids"], before_revision=prev["revision"], after_revision=now["revision"],
            before_correction=prev["correction_status"], after_correction=now["correction_status"],
            supersedes=now["supersedes_unit_id"], before_status=prev["status"], after_status=now["status"],
            publication=now["published_at"], source_first_seen=now["first_seen_at"], source_available=now["available_at"],
            mapping_completed=now["mapping_completed_at"], structured_available=now["derived_available_at"],
            reference_revision=now["provenance"]["reference_revision"], etf_links=now["relevant_etf_links"],
            evidence=evidence(now), dimension_evidence={d: v for d, v in (now["dimension_evidence"] or {}).items()
                                                       if v and v.get("basis") != "not_involved"}))
    if {r["unit_id"] for r in result} != {r["unit_id"] for r in new}:
        raise ValueError("A current fact is missing from the v1 comparison")
    return result


def independent_rows(store):
    docs = {r["news_id"]: r for r in store.read("news_records")}
    rows = []
    for u in store.read("news_units") + store.read("news_unresolved"):
        rows.append(dict(news_ids=u["evidence_news_ids"], unit_id=u["unit_id"], canonical_fact=u["canonical_fact_id"],
            source_aliases=u["input_aliases"], cluster=u["cluster_id"], summary=u["unit_summary"], route=u["route_status"],
            reason=u["route_reason"], scope=u["scope_level"], targets=u["scope_targets"], status=u["status"],
            revision=u["revision"], correction=u["correction_status"], supersedes=u["supersedes_unit_id"],
            assertion_type=u["assertion_type"], confirmation=u["confirmation_status"], issuer_expectation=u.get("issuer_expectation"),
            eligible=u["scoring_eligible"], scores=u["dimension_values"], assessed=u["assessed_dimension_values"],
            score_evidence=u["dimension_evidence"], quotes=evidence(u), publication=u["published_at"],
            source_available=u["available_at"], structured_available=u["derived_available_at"]))
    for d in docs.values():
        if d["cluster_ids"]:
            continue
        rows.append(dict.fromkeys(rows[0]) | dict(news_ids=[d["news_id"]], summary=d["full_text"], route=d["route_status"],
                    reason=d["route_reason"], publication=d["published_at"], source_available=d["available_at"]))
    for r in rows:
        r["raw_sources"] = [{k: docs[n][k] for k in ("news_id","title","source","source_file","source_url","content_hash")}
                            for n in r["news_ids"]]
    return rows


def main():
    audit = ROOT / "reports/task_completion_audit"
    manifest = json.loads((audit / "audit_manifest.json").read_text("utf8"))
    baseline = ROOT / "data/scope_mapping/news/releases" / manifest["releases"]["news"]["current"]
    reference = MarketReferenceProvider(ROOT / "data/scope_mapping/reference")
    primary = StructuredNewsStore(ROOT / "data/scope_mapping/news")
    old_docs = pq.read_table(baseline / "news_records.parquet").to_pylist()
    key = lambda r: (r["news_id"], r["content_hash"], r["published_at"], r["first_seen_at"])
    if {key(r) for r in old_docs} != {key(r) for r in primary.read("news_records")} or len(old_docs) != 65:
        raise ValueError("Original documents, hashes or their clocks differ from the 65-article baseline")
    with (audit / "news_unit_review.csv").open(encoding="utf-8-sig", newline="") as file:
        ledger = {r["unit_id"]: r for r in csv.DictReader(file)}
    comparisons = compare(baseline, primary, ledger)
    docs, facts = load_validation(ROOT)
    if {r["news_id"] for r in docs} & {r["news_id"] for r in old_docs}:
        raise ValueError("Independent sample overlaps audit corpus")
    independent = StructuredNewsStore(ROOT / "data/scope_mapping/news_validation_v2")
    independent.write(process_sample(reference, docs, facts))
    DEST.mkdir(exist_ok=True, parents=True)
    write_csv(DEST / "news_unit_comparison.csv", comparisons)
    write_csv(DEST / "independent_sample_review.csv", independent_rows(independent))
    print("Comparison", len(ledger), "baseline assertions,", len(comparisons), "before/after links")
    print("Routes", dict(Counter(u["route_status"] for t in ("news_units", "news_unresolved") for u in primary.read(t))))
    print("Primary", primary.release)
    print("Independent", independent.release)


if __name__ == "__main__":
    main()
