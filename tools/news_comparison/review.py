"""Apply independent reviews without changing raw model responses or first-pass scores."""

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
from .inputs import read, write, digest


def jsonlines(path):
    return [
        json.loads(line)
        for line in path.read_text("utf-8-sig").splitlines()
        if line.strip()
    ]


def summarize(root, out):
    inputs = read(out / "inputs.json")
    reviews = jsonlines(root / "config/news_comparison_semantic_review_v1.jsonl")
    gold = read(out / "reviewed_reference.json")
    support = {}
    counters = defaultdict(Counter)
    missing = []
    for r in reviews:
        doc = r["news_id"]
        mode = r["mode"]
        if digest(inputs[mode][doc]) != r["input_sha256"]:
            raise ValueError("Reviewed input changed")
        artifact = root / r["output_path"]
        if hashlib.sha256(artifact.read_bytes()).hexdigest() != r["output_sha256"]:
            raise ValueError("Reviewed output changed")
        facts = gold[doc]["facts"]
        count = counters[mode]
        count.update(
            samples=1,
            gold=len(facts),
            recalled=len(r["recalled_fact_indices"]),
            partial=len(r["partial_fact_indices"]),
            supported=len(r["supported_unit_indices"]),
            unsupported=len(r["unsupported_units"]),
        )
        for i in r["supported_unit_indices"]:
            support[(doc, mode, i)] = (True, r["note"])
        for item in r["unsupported_units"]:
            support[(doc, mode, item["unit_index"])] = (False, item["reason"])
        for i in r["missed_fact_indices"]:
            missing.append(
                dict(
                    news_id=doc,
                    mode=mode,
                    reference_id=i,
                    reference=facts[i],
                    partial=i in r["partial_fact_indices"],
                )
            )
    outputs = read(out / "extracted.json")
    for r in jsonlines(root / "config/news_comparison_remaining_precision_v1.jsonl"):
        doc = r["news_id"]
        mode = r["mode"]
        if (
            digest(inputs[mode][doc]) != r["input_sha256"]
            or [u["fact"] for u in outputs[mode][doc]] != r["facts"]
        ):
            raise ValueError("Remaining-cohort review does not match run")
        for i in r["supported_unit_indices"] + r["unsupported_unit_indices"]:
            support[(doc, mode, i)] = (i in r["supported_unit_indices"], r["notes"])
    disagreements = []
    overlay = root / "config/news_comparison_support_review_v1.jsonl"
    if overlay.exists():
        for r in jsonlines(overlay):
            k = (r["news_id"], r["mode"], r["unit_index"])
            if (
                digest(inputs[k[1]][k[0]]) != r["input_sha256"]
                or digest(outputs[k[1]][k[0]][k[2]]["fact"]) != r["fact_sha256"]
            ):
                raise ValueError("Secondary support review does not match run")
            if k in support and support[k][0] != r["supported"]:
                disagreements.append(
                    dict(
                        key=list(k),
                        first_verdict=support[k][0],
                        first_reason=support[k][1],
                        second=r,
                    )
                )
                # Use stricter verdict in primary table, retaining both readings.
                if not support[k][0]:
                    continue
            support[k] = (r["supported"], r["reason"])
    all_modes = defaultdict(Counter)
    matches = read(out / "unit_matching.json")
    for m in matches:
        key = (m["news_id"], m["mode"], m["unit_index"])
        if key not in support:
            continue
        supported, reason = support[key]
        m["reviewed_support"] = supported
        m["reviewed_support_reason"] = reason
        all_modes[m["mode"]].update(
            audited=1, supported=int(supported), unsupported=int(not supported)
        )
    write(
        out / "independent_review_metrics.json",
        dict(
            critical_fact_cohort=counters,
            fact_grounding=all_modes,
            disagreements=disagreements,
        ),
    )
    write(out / "independent_unit_matching.json", matches)
    write(out / "independent_missing_critical_facts.json", missing)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=Path("."))
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    summarize(a.root, a.out)
