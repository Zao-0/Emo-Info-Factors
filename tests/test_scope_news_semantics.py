import hashlib
import json
from pathlib import Path

import pytest

from tools.scope_news.semantics import DIMS, assess_fact, score_fact, validate_issuer_expectation


def example(body="甲公司全年营业收入同比增长20%；诉讼仍在审理，利润影响尚不确定。"):
    h = hashlib.sha256(body.encode()).hexdigest()
    record = dict(news_id="new_cls_1", full_text=body, content_hash=h)
    fact = dict(event_key="annual_report", fact_key="revenue", summary=body,
                status="confirmed", target_labels=["甲公司"], level_hint="stock",
                spans=[dict(news_id=record["news_id"], start=0, end=len(body), quote=body,
                            content_hash=h, relation="primary")])
    return record, fact


def assessment(value=1, basis="observed_change", **extra):
    return dict(value=value, basis=basis, reason="原文营业收入同比增长20%，具有明确同比比较。",
                evidence_refs=[0], **extra)


def test_new_batch_explicit_direction_unknown_and_not_involved():
    record, fact = example()
    result = assess_fact(fact, [record], {
        "BUSINESS_GROWTH": assessment(),
        "PROFITABILITY": assessment(None, "uncertain", ),
        "LEGAL_REGULATORY": assessment(None, "uncertain"),
    }, all_dimensions_reviewed=True, assertion_type="reported_metric")
    assert result["dimensions"]["BUSINESS_GROWTH"] == 1
    assert result["dimensions"]["PROFITABILITY"] is None
    assert result["dimensions"]["LEGAL_REGULATORY"] is None
    assert result["dimensions"]["CASH_LIQUIDITY"] == 0
    assert result["needs_review"]
    assert result["scoring_status"] == "scored_with_unknown"
    assert result["confirmation_status"] == "source_reported"
    assert "dimensions" not in fact  # no caller mutation


def test_new_unassessed_input_does_not_inherit_legacy_numeric_scores():
    record, fact = example()
    fact["dimensions"] = {d: 1 for d in DIMS}
    result = assess_fact(fact, [record])
    assert set(result["dimensions"].values()) == {None}
    assert result["needs_review"]


@pytest.mark.parametrize("kind", ["forecast", "opinion", "rumor", "conditional", "estimate", "unverified_report"])
def test_unrealized_assertions_cannot_be_observed_positive(kind):
    record, fact = example()
    with pytest.raises(ValueError, match="unconfirmed prediction"):
        assess_fact(fact, [record], {"BUSINESS_GROWTH": assessment()}, assertion_type=kind)


@pytest.mark.parametrize("mutation", ["quote", "hash", "source"])
def test_evidence_must_match_original_normalized_source(mutation):
    record, fact = example()
    if mutation == "quote":
        fact["spans"][0]["quote"] = "不存在的有利证据"
    elif mutation == "hash":
        fact["spans"][0]["content_hash"] = "wrong"
    else:
        fact["spans"][0]["news_id"] = "unknown"
    with pytest.raises(ValueError, match="evidence"):
        assess_fact(fact, [record], {"BUSINESS_GROWTH": assessment()})


def test_identity_evidence_cannot_support_economic_direction():
    record, fact = example()
    fact["spans"][0]["relation"] = "identity_only"
    with pytest.raises(ValueError, match="Identity/incidental"):
        assess_fact(fact, [record], {"BUSINESS_GROWTH": assessment()})


def test_unknown_zero_and_magnitude_are_distinct_contracts():
    record, fact = example()
    with pytest.raises(ValueError, match="must be null"):
        assess_fact(fact, [record], {"PROFITABILITY": assessment(-1, "uncertain")})
    with pytest.raises(ValueError, match="Magnitude 2"):
        assess_fact(fact, [record], {"BUSINESS_GROWTH": assessment(2)})
    unchanged = assess_fact(fact, [record], {"GOVERNANCE": assessment(0, "unchanged")})
    assert unchanged["dimensions"]["GOVERNANCE"] == 0
    assert unchanged["dimensions"]["BUSINESS_GROWTH"] is None


def test_announced_plan_scores_only_named_commitment():
    record, fact = example("甲公司董事会已批准每10股派现1元方案，尚待股东大会审议与实施。")
    with pytest.raises(ValueError, match="unexecuted plan"):
        assess_fact(fact, [record], {"CAPITAL_ALLOCATION": assessment()}, assertion_type="plan")
    with pytest.raises(ValueError, match="identify the announced action"):
        assess_fact(fact, [record], {"CAPITAL_ALLOCATION": assessment(1, "announced_commitment")},
                    assertion_type="plan")
    approved = assessment(1, "announced_commitment", scoring_subject="已公告的股东现金回报提案，不是派息完成")
    approved["reason"] = "董事会正式提出每10股派现1元，正向仅指拟向股东提供现金回报，不评价资本效率或股价。"
    valid = assess_fact(fact, [record], {"CAPITAL_ALLOCATION": approved},
        assertion_type="plan", all_dimensions_reviewed=True)
    assert valid["dimensions"]["CAPITAL_ALLOCATION"] == 1


def guidance_example():
    text = "甲公司预计2026年归母净利润2至3亿元，同比增长50%至70%；此前公司预告为3至4亿元。"
    h = hashlib.sha256(text.encode()).hexdigest()
    record = dict(news_id="guidance", full_text=text, content_hash=h)
    fact = dict(event_key="annual_guidance", fact_key="revision", summary=text,
        assertion_type="forecast", status="confirmed", target_labels=["甲公司"],
        spans=[dict(news_id="guidance", start=0, end=len(text), quote=text, content_hash=h, relation="primary")],
        issuer_expectation=dict(asserted_by="issuer", issuer="甲公司", expectation_type="earnings_guidance",
            metric="归母净利润", period="2026全年", actual_dimension="PROFITABILITY",
            expected_level=dict(lower=2, upper=3, unit="亿元"),
            comparison_basis=dict(kind="year_over_year", evidence_refs=[0]),
            evidence_refs=[0], prior_guidance=None, revision_direction="not_established"))
    return record, fact


def test_yoy_positive_guidance_is_not_raised_guidance_or_realized_profit():
    record, fact = guidance_example()
    reviewed = assess_fact(fact, [record], {}, all_dimensions_reviewed=True)
    assert reviewed["issuer_expectation"]["revision_direction"] == "not_established"
    assert reviewed["dimensions"]["PROFITABILITY"] is None
    assert set(reviewed["dimensions"]) == set(DIMS)
    fact["issuer_expectation"]["revision_direction"] = "up"
    with pytest.raises(ValueError, match="revision direction"):
        assess_fact(fact, [record])


def test_lower_guidance_is_distinct_from_positive_yoy_expectation():
    record, fact = guidance_example()
    fact["issuer_expectation"]["prior_guidance"] = dict(fact_key="prior_guidance",
        metric="归母净利润", period="2026全年", expected_level=dict(lower=3, upper=4, unit="亿元"), evidence_refs=[0])
    fact["issuer_expectation"]["revision_direction"] = "down"
    reviewed = assess_fact(fact, [record], {}, all_dimensions_reviewed=True)
    assert reviewed["issuer_expectation"]["revision_direction"] == "down"
    assert reviewed["issuer_expectation"]["comparison_basis"]["kind"] == "year_over_year"
    assert reviewed["dimensions"]["PROFITABILITY"] is None
    fact["issuer_expectation"]["prior_guidance"]["period"] = "2025全年"
    with pytest.raises(ValueError, match="same metric and reporting period"):
        validate_issuer_expectation(fact)


def test_external_opinion_and_capital_plan_are_not_issuer_guidance():
    record, fact = guidance_example()
    for kind in ("opinion", "plan", "announced_policy"):
        fact["assertion_type"] = kind
        with pytest.raises(ValueError, match="company statement or issuer forecast"):
            assess_fact(fact, [record])


@pytest.fixture(scope="module")
def reviewed_demo():
    root = Path(__file__).resolve().parents[1]
    if not (root / "data/news/normalized_v1/news_records.jsonl.gz").exists():
        pytest.skip("retained real-news archive unavailable")
    from tools.scope_news.inputs import load_demo
    records, facts = load_demo(root)
    return root, records, {f["fact_key"]: f for f in facts}


def test_all_65_sources_and_200_input_assertions_are_reviewed(reviewed_demo):
    root, records, facts = reviewed_demo
    config = json.loads((root / "config/scope_news_semantic_review_v2.json").read_text("utf-8"))
    assert len(records) == 65 and len(facts) == 206
    assert {f["fact_key"] for f in config["reviews"]} == {
        f.get("source_fact_key", f["fact_key"]) for f in facts.values()}
    for f in facts.values():
        assert f["semantic_review"]["decision"] in {"reviewed", "split_reviewed"}
        assert f["semantic_review"]["prior_review_reason"]
        assert set(f["dimension_evidence"]) == set(DIMS)
        assert score_fact(f) == f["dimensions"]
        for d, value in f["dimensions"].items():
            a = f["dimension_evidence"][d]
            if value:
                assert a["evidence_refs"] and a["reason"]
            if value is None:
                assert a["basis"] == "uncertain"


def test_known_false_direction_and_summary_regressions(reviewed_demo):
    _, _, facts = reviewed_demo
    assert facts["doc_cls_detail_2328310/full_text/20"]["dimensions"]["GOVERNANCE"] == 0
    assert facts["doc_cls_detail_2329318/full_text/2"]["dimensions"]["PROFITABILITY"] is None
    assert facts["doc_cls_detail_2329318/full_text/0"]["dimensions"]["LEGAL_REGULATORY"] is None
    assert facts["doc_cls_detail_2483713/full_text/3"]["dimensions"]["INNOVATION_PRODUCT"] is None
    assert "阿布盖格" in facts["doc_jin10_230101/full_text/6"]["summary"]
    assert "强一股份" in facts["doc_cls_detail_2329318/full_text/1"]["summary"]
    assert facts["doc_jin10_230139/full_text/1"]["status"] == "rumor"
    assert facts["doc_jin10_230139/full_text/8"]["assertion_type"] == "historical_background"


def test_three_overlap_groups_and_real_revision_evidence(reviewed_demo):
    _, _, facts = reviewed_demo
    for doc, a, b in [("doc_cls_detail_2328310",4,10), ("doc_cls_detail_2483205",2,0),
                      ("doc_cls_detail_2483205",7,4)]:
        first, second = facts[f"{doc}/full_text/{a}"], facts[f"{doc}/full_text/{b}"]
        assert first["score_group_key"] == second["score_group_key"]
        assert first["score_priority"] < second["score_priority"]
    old = facts["doc_cls_detail_2483205/full_text/1"]
    new = facts["doc_cls_detail_2483205/full_text/0"]
    assert new["supersedes_fact_key"] == old["fact_key"]
    assert new["event_key"] == old["event_key"]
    assert old["revision_coverage"] == "retrospective_context_only"
    assert new["status"] == "changed"
    denial = facts["doc_jin10_230101/full_text/11"]
    assert denial["status"] == "refuted" and denial["correction_status"] == "refutation"
    assert "supersedes_fact_key" not in denial
    assert denial["revision_coverage"] == "predecessor_source_missing"


def test_opposite_retail_directions_are_separate_economic_subjects(reviewed_demo):
    _, records, facts = reviewed_demo
    children = [f for f in facts.values() if f.get("source_fact_key") == "doc_cls_detail_2483066/full_text/6"]
    assert len(children) == 5
    assert len({f["semantic_review"]["audit_unit_id"] for f in children}) == 1
    assert len({f["distinct_assertion_key"] for f in children}) == 5
    assert {f["metric_observation"]["new_value"] for f in children} == {5.5, 3.8, -2.2, -3.0, -10.0}
    for f in children:
        assert f["dimensions"]["BUSINESS_GROWTH"] == (1 if f["metric_observation"]["new_value"] > 0 else -1)
        assert f["metric_observation"]["comparison_basis"] == "year_over_year"
        assert len(f["target_labels"]) == 1
    rail = facts["doc_cls_detail_2483785/full_text/1"]
    assert rail["dimensions"]["BUSINESS_GROWTH"] is None
    assert {o["comparison_basis"] for o in rail["metric_observations"]} == {"year_over_year", "month_over_month"}


def test_capital_action_occurrence_does_not_imply_improvement(reviewed_demo):
    _, _, facts = reviewed_demo
    assert facts["jinqi_established"]["dimensions"]["CAPITAL_ALLOCATION"] is None
    assert facts["huichuangda_holder"]["dimensions"]["CAPITAL_ALLOCATION"] is None
    assert facts["storage_target"]["dimensions"]["POLICY_MACRO"] is None
    split = [f for f in facts.values() if f.get("source_fact_key") == "doc_jin10_230145/full_text/9"]
    assert {f["assertion_type"] for f in split} == {"reported_fact", "forecast", "conditional"}
    assert {f["target_labels"][0] for f in split} == {"美国", "欧元区", "日本"}
