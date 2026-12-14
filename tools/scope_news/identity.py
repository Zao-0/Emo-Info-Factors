"""Deterministic assertion identity; explicit semantic keys bridge paraphrases.

Exact source assertions can be matched mechanically. Semantic keys are supplied
by the reviewed extractor, never inferred from overlapping industry labels.
"""
from collections import defaultdict
from copy import deepcopy
import json


def canonical_groups(facts, span_builder, score_builder, stable_id):
    entries = []
    for original in facts:
        fact = deepcopy(original)
        spans = span_builder(fact)
        primary = [s for s in spans.values() if s["relation"] == "primary"]
        if not primary:
            primary = [s for s in spans.values() if s["relation"] == "same_fact"]
        if not primary:
            primary = [s for s in spans.values() if s["relation"] not in {"partial_support", "incidental_mention"}]
        signature = (tuple(sorted({(s["content_hash"], s["field"], s["start"], s["end"]) for s in primary})),
                     fact.get("level_hint"), tuple(sorted(set(fact["target_labels"]))),
                     fact.get("status") or "confirmed", fact.get("distinct_assertion_key"))
        event = fact.get("canonical_event_key") or fact["event_key"]
        semantic = (event, fact["canonical_fact_key"]) if fact.get("canonical_fact_key") else None
        entries.append(dict(fact=fact, spans=spans, scores=score_builder(fact), signature=signature,
                            semantic=semantic, alias=(fact["event_key"], fact["fact_key"])))
    parent = list(range(len(entries)))
    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    maps = [dict(), dict(), dict()]
    for i, e in enumerate(entries):
        for position, (mapping, key) in enumerate(zip(maps, (e["alias"], e["semantic"], e["signature"]))):
            if key is not None:
                if key in mapping:
                    # One paragraph may contain several distinct assertions.
                    # Explicit semantic identities take priority over span overlap.
                    previous = entries[mapping[key]]
                    if position == 2 and e["semantic"] and previous["semantic"] and e["semantic"] != previous["semantic"]:
                        continue
                    parent[root(i)] = root(mapping[key])
                else:
                    mapping[key] = i
    groups = defaultdict(list)
    for i, e in enumerate(entries):
        groups[root(i)].append(e)
    result, aliases, canonical = [], {}, {}
    for variants in groups.values():
        variants.sort(key=lambda e: (e["alias"], e["fact"]["source"], e["fact"]["summary"]))
        baseline = variants[0]
        # A duplicate may use different prose/confidence, never contradictory
        # assessment or scope. Reject the batch rather than selecting first-wins.
        def meaning(e):
            f = e["fact"]
            return (e["scores"], f.get("level_hint"), sorted(set(f["target_labels"])),
                    f.get("status") or "confirmed", f.get("correction_status") or "none",
                    f.get("assertion_type"), f.get("confirmation_status"), f.get("score_group_key"),
                    f.get("score_priority", 0), f.get("etf_roles") or {},
                    f.get("metric_observation"), f.get("metric_observations"), f.get("issuer_expectation"))
        if any(meaning(e) != meaning(baseline) for e in variants[1:]):
            raise ValueError("Conflicting assessment or scope for one canonical fact: " + repr([e["alias"] for e in variants]))
        semantic = sorted({e["semantic"] for e in variants if e["semantic"]})
        if len(semantic) > 1:
            raise ValueError("Exact assertion has conflicting canonical semantic keys")
        event_keys = sorted({e["fact"].get("canonical_event_key") or e["fact"]["event_key"] for e in variants})
        event = semantic[0][0] if semantic else event_keys[0]
        identity = ("semantic", *semantic[0]) if semantic else ("source_assertion", min(
            (e["signature"] for e in variants), key=lambda x: json.dumps(x, ensure_ascii=False)))
        fid = stable_id("fact", identity)
        group = dict(variants=variants, canonical_fact_id=fid, canonical_event_id=stable_id("event", event),
                     event=event, unit_id=stable_id("unit", fid), fact=baseline["fact"])
        for e in variants:
            aliases[e["alias"]] = group
            if e["semantic"]:
                canonical[e["semantic"]] = group
        result.append(group)
    for group in result:
        predecessors = set()
        for e in group["variants"]:
            f = e["fact"]
            prior = f.get("supersedes_fact_key")
            semantic_prior = f.get("supersedes_canonical_fact_key")
            if prior:
                previous = aliases.get((f["event_key"], prior))
            elif semantic_prior:
                previous = canonical.get((f.get("canonical_event_key") or f["event_key"], semantic_prior))
            else:
                continue
            if previous is None:
                raise ValueError("Missing previous fact version: " + str(prior or semantic_prior))
            predecessors.add(previous["unit_id"])
        if len(predecessors) > 1 or group["unit_id"] in predecessors:
            raise ValueError("Conflicting or self-referencing canonical supersession")
        group["supersedes_unit_id"] = next(iter(predecessors), None)
    return sorted(result, key=lambda g: g["unit_id"])


def apply_score_groups(rows):
    """Keep factual supplements; count each economic assessment only once."""
    groups = defaultdict(list)
    for row in rows:
        row["dimension_values"] = dict(row["assessed_dimension_values"])
        row["scoring_eligible"] = bool(row.get("scope_level"))
        groups[row["score_group_id"]].append(row)
    for members in groups.values():
        members.sort(key=lambda r: (-r.get("score_priority", 0), r["canonical_fact_id"]))
        eligible = [r for r in members if r.get("scope_level")]
        owner = eligible[0] if eligible else None
        subjects = {(r["scope_level"], tuple(r["scope_targets"])) for r in eligible}
        if len(subjects) > 1:
            raise ValueError("A score group cannot combine different directly affected objects")
        dimension_owners = {}
        for dimension in members[0]["dimension_values"]:
            directional = [r for r in eligible if r["assessed_dimension_values"][dimension] not in (None, 0)]
            signs = {1 if r["assessed_dimension_values"][dimension] > 0 else -1 for r in directional}
            if len(signs) > 1:
                raise ValueError("Conflicting directions in one economic score group")
            if directional:
                dimension_owners[dimension] = directional[0]["unit_id"]
        for r in members:
            r["score_owner_unit_id"] = owner["unit_id"] if owner else None
            r["dimension_score_owners"] = dimension_owners
            r["related_fact_ids"] = sorted(x["canonical_fact_id"] for x in members if x is not r)
            r["scoring_eligible"] = r is owner or r["unit_id"] in dimension_owners.values()
            for dimension, winner in dimension_owners.items():
                if r["unit_id"] != winner and r["dimension_values"][dimension] not in (None, 0):
                    r["dimension_values"][dimension] = 0
