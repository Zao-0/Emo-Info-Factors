"""Replay the separately reviewed real examples against their original news bodies."""
from collections import defaultdict
from pathlib import Path

from tools.news_comparison.inputs import normalize, read
from .extraction import extract_batch
from .semantics import assess_fact


def load_validation(root):
    root = Path(root)
    spec = read(root / "config/scope_news_validation_v2.json")
    by_file = defaultdict(dict)
    for doc in spec["documents"]:
        by_file[doc["source_file"]][doc["news_id"]] = doc["body_sha256"]
    records = []
    for path, selected in by_file.items():
        for index, raw in enumerate(read(root / path)):
            news_id = raw["document_id"]
            if news_id in selected:
                record = normalize(raw, path, index)
                if record["content_hash"] != selected[news_id]:
                    raise ValueError(f"Independent sample changed: {news_id}")
                records.append(record)
    expected_ids = {doc["news_id"] for doc in spec["documents"]}
    if len(records) != len(expected_ids) or {r["news_id"] for r in records} != expected_ids:
        raise ValueError("Independent sample contains missing or duplicated source records")
    reply = {"facts": spec["facts"], "without_facts": spec["without_facts"]}
    records, extracted = extract_batch(records, backend=lambda _: reply, backend_id="reviewed-real-validation-v2")
    by_id = {r["news_id"]: r for r in records}
    annotations = {row["fact_key"]: row for row in spec["facts"]}
    reviewed = []
    for fact in extracted:
        row = annotations[fact["fact_key"]]
        if "issuer_expectation" in row:
            fact["issuer_expectation"] = row["issuer_expectation"]
        for span in fact["spans"]:
            span.setdefault("content_hash", by_id[span["news_id"]]["content_hash"])
        assessments = {
            dim: dict(value=value, basis="uncertain" if value is None else "observed_change",
                      reason=row["reason"], evidence_refs=[0])
            for dim, value in row["dimensions"].items()
        }
        if row.get("status") == "refuted":
            assessments["CAPITAL_ALLOCATION"] = dict(
                value=0, basis="unchanged", reason="公司否认该笔交易，未披露因该交易产生的资本配置变动。",
                evidence_refs=[0])
        reviewed.append(assess_fact(
            fact, by_id, assessments, all_dimensions_reviewed=True,
            assertion_type=row.get("assertion_type", "refutation" if fact["status"] == "refuted" else "reported_metric"),
            confirmation_status=row.get("confirmation_status", "unconfirmed" if fact["status"] == "rumor" else "source_reported"),
            rationale=row["reason"]))
    return records, reviewed
