"""Evidence-bound economic assessments, separate from entity resolution and prices.

No sentiment/keyword classifier is hidden here. New batches use ``assess_fact``
with explicit semantic assessments (manual or injected model); ``score_fact`` is
the stateless scorer accepted by NewsProcessor. Without semantic coverage an
unassessed dimension is unknown, not neutral. The frozen demo uses the same
interface and a digest-pinned, fully enumerated editorial review.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path

from tools.news_comparison.inputs import DIMS

VERSION = "scope_semantic_v2"
DIRECTIONAL_BASES = {"observed_change", "documented_progress", "announced_commitment"}
BASES = DIRECTIONAL_BASES | {"uncertain", "unchanged", "not_involved"}
UNCERTAIN_ASSERTIONS = {"forecast", "opinion", "rumor", "unverified_report", "conditional", "estimate"}
ASSERTION_TYPES = UNCERTAIN_ASSERTIONS | {
    "reported_fact", "reported_metric", "company_statement", "plan", "announced_policy",
    "historical_background", "background", "disclosure_gap", "refutation", "schedule"}


def _expectation_level(level):
    if not isinstance(level, dict):
        raise ValueError("Expected level must be an object")
    lower, upper = level.get("lower"), level.get("upper")
    if lower is None or upper is None:
        if lower is not None or upper is not None or not str(level.get("text", "")).strip():
            raise ValueError("Expected level needs both numeric bounds or an explicitly qualitative outlook")
        return None
    if any(type(v) not in {int, float} or not math.isfinite(v) for v in (lower, upper)):
        raise ValueError("Expected level bounds must be finite numbers")
    if lower > upper or not str(level.get("unit", "")).strip():
        raise ValueError("Expected level has invalid bounds or missing unit")
    return lower, upper


def validate_issuer_expectation(fact):
    """Validate issuer guidance as metadata, never an actual earnings score.

    ``revision_direction`` compares two disclosures of the *same* metric/period.
    Without a cited prior guidance it is always ``not_established``: positive
    year-over-year guidance is not evidence that the issuer raised its guidance.
    Text-only company outlooks are retained without inventing numeric bounds.
    """
    source = fact.get("issuer_expectation")
    if source is None:
        return None
    if not isinstance(source, dict):
        raise ValueError("issuer_expectation must be an object")
    e = deepcopy(source)
    if fact.get("assertion_type") not in {"forecast", "company_statement"}:
        raise ValueError("Issuer expectation requires a company statement or issuer forecast")
    if e.get("asserted_by") != "issuer" or e.get("expectation_type") not in {
            "earnings_guidance", "earnings_guidance_revision", "performance_outlook"}:
        raise ValueError("External forecasts and business plans are not issuer earnings guidance")
    for field in ("issuer", "metric", "period"):
        if not isinstance(e.get(field), str) or not e[field].strip():
            raise ValueError("Issuer expectation is missing " + field)
    if e.get("actual_dimension") not in {"BUSINESS_GROWTH", "PROFITABILITY", "OPERATIONS_SUPPLY",
                                          "CASH_LIQUIDITY", "BALANCE_SHEET"}:
        raise ValueError("Issuer expectation needs its related actual economic dimension")
    def evidence(refs):
        if not isinstance(refs, list) or not refs:
            raise ValueError("Issuer expectation requires original evidence references")
        for index in refs:
            if type(index) is not int or not 0 <= index < len(fact.get("spans", [])):
                raise ValueError("Invalid issuer expectation evidence reference")
            if fact["spans"][index].get("relation") in {"identity_only", "incidental"}:
                raise ValueError("Issuer identity alone cannot substantiate an earnings forecast")
    evidence(e.get("evidence_refs"))
    current = _expectation_level(e.get("expected_level"))
    comparison = e.get("comparison_basis")
    if not isinstance(comparison, dict) or comparison.get("kind") not in {
            "year_over_year", "prior_guidance", "not_provided"}:
        raise ValueError("Unknown issuer expectation comparison basis")
    if comparison["kind"] != "not_provided":
        evidence(comparison.get("evidence_refs"))
    prior = e.get("prior_guidance")
    direction = "not_established"
    if prior is not None:
        if not isinstance(prior, dict) or not str(prior.get("fact_key", "")).strip():
            raise ValueError("Prior guidance needs an explicit prior fact key")
        if prior.get("metric") != e["metric"] or prior.get("period") != e["period"]:
            raise ValueError("Guidance revisions must compare the same metric and reporting period")
        evidence(prior.get("evidence_refs"))
        previous = _expectation_level(prior.get("expected_level"))
        if current is not None and previous is not None:
            if prior["expected_level"]["unit"] != e["expected_level"]["unit"]:
                raise ValueError("Guidance revision units must match")
            changes = [c - p for c, p in zip(current, previous)]
            direction = ("unchanged" if changes == [0, 0] else
                         "up" if min(changes) >= 0 else "down" if max(changes) <= 0 else "mixed")
        else:
            direction = "undetermined"
    elif comparison["kind"] == "prior_guidance":
        raise ValueError("A prior-guidance comparison needs the cited prior disclosure")
    if e.get("revision_direction", direction) != direction:
        raise ValueError("Guidance revision direction does not match cited comparable prior guidance")
    e["revision_direction"] = direction
    return e


def input_digest(fact):
    """Pin assertion/evidence, not mutable identity hints or source clocks."""
    payload = {"event_key": fact["event_key"], "fact_key": fact["fact_key"],
               "summary": fact["summary"], "spans": [
                   {k: s[k] for k in ("news_id", "start", "end", "quote", "content_hash")}
                   for s in fact["spans"] if s.get("relation") not in {"identity_only", "incidental"}]}
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def _records(records):
    if isinstance(records, dict):
        return records
    result = {r["news_id"]: r for r in records}
    if len(result) != len(records):
        raise ValueError("Duplicate normalized source ID")
    return result


def _validate_spans(fact, records):
    for span in fact.get("spans", []):
        record = records.get(span.get("news_id"))
        if record is None:
            raise ValueError("Semantic evidence has unknown source ID")
        body = record["full_text"]
        start, end = span.get("start"), span.get("end")
        if (type(start) is not int or type(end) is not int or not 0 <= start < end <= len(body)
                or body[start:end] != span.get("quote")):
            raise ValueError("Semantic evidence quote/offset mismatch")
        digest = hashlib.sha256(body.encode()).hexdigest()
        if record.get("content_hash") != digest or span.get("content_hash") != digest:
            raise ValueError("Semantic evidence source hash mismatch")


def score_fact(fact):
    """Validate then return 12 scores; never infer direction from a target or title.

    Each assessment: value, basis, reason, evidence_refs (indices into spans).
    A +/-2 assessment additionally needs a case-specific magnitude_reason.
    Default 0 requires an explicit all_dimensions_reviewed coverage declaration.
    Related-but-undetermined dimensions must have basis=uncertain and value=None.
    """
    if fact.get("assertion_type", "reported_fact") not in ASSERTION_TYPES:
        raise ValueError("Unknown semantic assertion type")
    expectation = validate_issuer_expectation(fact)
    assessments = fact.get("dimension_evidence") or {}
    if set(assessments) - set(DIMS):
        raise ValueError("Unknown semantic dimension")
    covered = fact.get("semantic_review", {}).get("all_dimensions_reviewed", False)
    related = set(fact.get("related_dimensions", []))
    if related - set(DIMS):
        raise ValueError("Unknown related dimension")
    result = {}
    for dimension in DIMS:
        assessment = assessments.get(dimension)
        if assessment is None:
            result[dimension] = None if dimension in related or not covered else 0
            continue
        value, basis = assessment.get("value"), assessment.get("basis")
        if value is not None and (type(value) is not int or value not in {-2, -1, 0, 1, 2}):
            raise ValueError("Invalid semantic score")
        if basis not in BASES or not str(assessment.get("reason", "")).strip():
            raise ValueError("Semantic assessment requires a known basis and reason")
        refs = assessment.get("evidence_refs", [])
        if basis != "not_involved":
            if not refs:
                raise ValueError("Related semantic assessment requires original evidence")
            for index in refs:
                if type(index) is not int or not 0 <= index < len(fact.get("spans", [])):
                    raise ValueError("Invalid semantic evidence reference")
                span = fact["spans"][index]
                if not span.get("quote") or span.get("relation") in {"identity_only", "incidental"}:
                    raise ValueError("Identity/incidental evidence cannot justify an economic score")
        if basis == "uncertain" and value is not None:
            raise ValueError("Relevant uncertainty must be null")
        if basis in {"unchanged", "not_involved"} and value != 0:
            raise ValueError("Unchanged/not involved must be zero")
        if basis == "not_involved" and dimension in related:
            raise ValueError("A related dimension cannot be declared uninvolved")
        if basis in DIRECTIONAL_BASES and value in {None, 0}:
            raise ValueError("Directional assessment must have a nonzero value")
        if value:
            if (fact.get("assertion_type") in UNCERTAIN_ASSERTIONS or fact.get("status") == "rumor"
                    or fact.get("confirmation_status") in {"unconfirmed", "estimate_only"}):
                raise ValueError("An unconfirmed prediction/opinion is not an observed directional outcome")
            if fact.get("assertion_type") in {"historical_background", "background", "schedule"}:
                raise ValueError("Background/schedule cannot become a current directional score")
            if fact.get("assertion_type") == "plan" and basis != "announced_commitment":
                raise ValueError("An unexecuted plan only scores its explicitly announced commitment")
            if basis == "announced_commitment" and not assessment.get("scoring_subject"):
                raise ValueError("Announced commitment must identify the announced action being scored")
            if abs(value) == 2 and not str(assessment.get("magnitude_reason", "")).strip():
                raise ValueError("Magnitude 2 requires case-specific materiality reasoning")
        result[dimension] = value
    if expectation and result[expectation["actual_dimension"]] is not None:
        raise ValueError("Issuer forecast must keep its actual economic dimension null")
    return result


def assess_fact(fact, records, assessments=None, *, all_dimensions_reviewed=False,
                assertion_type=None, confirmation_status=None, rationale=None,
                review_completed_at=None):
    """Public interface for an arbitrary normalized batch's semantic backend.

    Quote validation is mandatory here. A model/backend may suggest assessments;
    this function validates evidence structure, not whether its reasoning is true.
    Every returned nonzero retains the backend/editorial reason for later review.
    Incomplete or explicitly uncertain assessments are kept and marked for review.
    """
    result = deepcopy(fact)
    _validate_spans(result, _records(records))
    if assessments is not None:
        result["dimension_evidence"] = deepcopy(assessments)
    if assertion_type is not None:
        result["assertion_type"] = assertion_type
    if confirmation_status is not None:
        result["confirmation_status"] = confirmation_status
    result.setdefault("assertion_type", "reported_fact")
    result.setdefault("confirmation_status", "source_reported")
    expectation = validate_issuer_expectation(result)
    if expectation:
        result["issuer_expectation"] = expectation
        dimension = expectation["actual_dimension"]
        result["dimension_evidence"] = dict(result.get("dimension_evidence") or {})
        if dimension not in result["dimension_evidence"]:
            result["dimension_evidence"][dimension] = dict(value=None, basis="uncertain",
                reason="Company guidance is an expectation, not a realized economic result.",
                evidence_refs=expectation["evidence_refs"])
    result["semantic_review"] = dict(result.get("semantic_review") or {},
        review_version=VERSION, all_dimensions_reviewed=all_dimensions_reviewed,
        input_sha256=input_digest(fact), rationale=rationale or "Explicit evidence-bound assessment")
    result["semantic_review_completed_at"] = (review_completed_at or datetime.now(timezone.utc).isoformat())
    result["dimensions"] = score_fact(result)
    unknown = [d for d, v in result["dimensions"].items() if v is None]
    reasons = list(result.get("review_reasons", []))
    if unknown:
        reasons.append("Related or unassessed dimensions remain unknown: " + ", ".join(unknown))
    result["review_reasons"] = list(dict.fromkeys(reasons))
    result["needs_review"] = bool(result.get("needs_review") or reasons)
    result["scoring_status"] = ("scored_with_unknown" if unknown and any(result["dimensions"].values())
                                else "related_unknown" if unknown else "assessed")
    return result


def apply_semantic_review(records, facts, root=None, review_path=None, *, review_completed_at=None):
    """Apply pinned demo review, retaining unreviewed new inputs as unknown.

    Callers supplying new annotations should use assess_fact; no source-specific
    heuristic tries to promote an unseen fact to the fixed review's decision.
    """
    root = Path(root or Path(__file__).resolve().parents[2])
    path = Path(review_path or root / "config/scope_news_semantic_review_v2.json")
    specification = json.loads(path.read_text("utf-8"))
    reviews = {r["fact_key"]: r for r in specification["reviews"]}
    if len(reviews) != len(specification["reviews"]):
        raise ValueError("Duplicate semantic review key")
    indexed = _records(records)
    result = []
    for original in facts:
        entry = reviews.get(original["fact_key"])
        if entry is None:
            result.append(assess_fact(original, indexed, review_completed_at=review_completed_at))
            continue
        if input_digest(original) != entry["input_sha256"]:
            raise ValueError("Pinned semantic input changed: " + original["fact_key"])
        if entry.get("derived_facts"):
            for child in entry["derived_facts"]:
                fact = deepcopy(original)
                fact.update({k: deepcopy(v) for k, v in child.items()
                             if k not in {"dimension_evidence", "rationale"}})
                fact["source_fact_key"] = original["fact_key"]
                fact["source_audit_unit_id"] = entry["audit_unit_id"]
                fact["distinct_assertion_key"] = child["fact_key"]
                fact["semantic_review"] = {"decision": "split_reviewed",
                    "original_summary": original["summary"], "original_dimensions": original.get("dimensions"),
                    "audit_unit_id": entry["audit_unit_id"], "prior_review_reason": entry["prior_review_reason"],
                    "source_fact_key": original["fact_key"], "split_child_key": child["fact_key"],
                    "source": path.relative_to(root).as_posix() if path.is_relative_to(root) else str(path)}
                fact["review_reasons"] = child.get("review_reasons", [])
                fact = assess_fact(fact, indexed, child["dimension_evidence"], all_dimensions_reviewed=True,
                                   assertion_type=child["assertion_type"],
                                   confirmation_status=child["confirmation_status"],
                                   rationale=child["rationale"], review_completed_at=review_completed_at)
                fact["semantic_review"]["input_sha256"] = entry["input_sha256"]
                result.append(fact)
            continue
        fact = deepcopy(original)
        fact.update(deepcopy(entry.get("edits", {})))
        for extra in entry.get("additional_spans", []):
            fact["spans"].append(deepcopy(extra))
        fact["semantic_review"] = {"decision": entry["decision"],
            "original_summary": original["summary"], "original_dimensions": original.get("dimensions"),
            "audit_unit_id": entry["audit_unit_id"], "prior_review_reason": entry["prior_review_reason"],
            "source": path.relative_to(root).as_posix() if path.is_relative_to(root) else str(path)}
        fact["review_reasons"] = entry.get("review_reasons", [])
        fact = assess_fact(fact, indexed, entry["dimension_evidence"], all_dimensions_reviewed=True,
                           assertion_type=entry["assertion_type"], confirmation_status=entry["confirmation_status"],
                           rationale=entry["rationale"], review_completed_at=review_completed_at)
        # Digest is the pre-edit pinned assertion, not the replacement summary.
        fact["semantic_review"]["input_sha256"] = entry["input_sha256"]
        result.append(fact)
    return result
