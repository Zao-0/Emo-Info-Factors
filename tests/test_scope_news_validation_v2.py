from pathlib import Path

import pytest

from finml_market.etf_reference import MarketReferenceProvider
from tools.scope_news.demo import process_sample
from tools.scope_news.validation_samples import load_validation


@pytest.fixture(scope="module")
def real_sample():
    base = Path(__file__).resolve().parents[1]
    documents, facts = load_validation(base)
    tables = process_sample(MarketReferenceProvider(base / "data/scope_mapping/reference"), documents, facts)
    by_key = {a["fact_key"]: u for u in tables["news_units"] + tables["news_unresolved"] for a in u["input_aliases"]}
    return tables, by_key


def test_cross_source_denial_preserves_recalled_rumor_without_backdating(real_sample):
    _, facts = real_sample
    denial = facts["jin10-refuted"]
    assert denial["unit_id"] == facts["cls-denial"]["unit_id"]
    assert len(denial["evidence_news_ids"]) == 2
    assert denial["correction_status"] == "refutation" and denial["revision"] == 2
    rumor = facts["recalled-rumor"]
    assert denial["supersedes_unit_id"] == rumor["unit_id"]
    assert rumor["published_at"] == denial["published_at"]
    assert rumor["status"] == "rumor" and not rumor["scoring_eligible"]
    assert rumor["dimension_values"]["CAPITAL_ALLOCATION"] is None


def test_forecast_correction_keeps_original_uncertainty_and_two_time_axes(real_sample):
    _, facts = real_sample
    prior, new = facts["jan-projection"], facts["apr-revised"]
    assert prior["scope_level"] == new["scope_level"] == "stock"
    assert prior["scope_targets"] == new["scope_targets"] and len(prior["scope_targets"]) == 1
    assert prior["published_at"][:10] == "2026-01-19" and prior["first_seen_at"][:10] == "2026-09-17"
    assert new["published_at"][:10] == "2026-04-12" and new["first_seen_at"][:10] == "2026-09-24"
    assert new["correction_status"] == "correction" and new["supersedes_unit_id"] == prior["unit_id"]
    assert prior["assessed_dimension_values"]["PROFITABILITY"] is None
    assert prior["dimension_values"]["PROFITABILITY"] is None and not prior["scoring_eligible"]
    assert new["confirmation_status"] == "preliminary_unaudited"
    assert new["dimension_values"]["PROFITABILITY"] is None
    assert prior["issuer_expectation"]["revision_direction"] == "not_established"
    assert new["issuer_expectation"]["revision_direction"] == "down"
    assert new["issuer_expectation"]["prior_guidance"]["expected_level"]["lower"] == 213000000
    assert new["issuer_expectation"]["expected_level"]["upper"] == 154000000


def test_portal_notice_is_boring_but_two_reported_sales_periods_survive(real_sample):
    tables, facts = real_sample
    notices = [d for d in tables["news_records"] if d["route_status"] == "BORING"]
    assert [d["news_id"] for d in notices] == ["doc_jin10_20260915153700986800"]
    assert not notices[0]["cluster_ids"] and notices[0]["extraction_review_reason"]
    monthly, year_to_date = facts["oct-sales"], facts["ytd-sales"]
    assert monthly["canonical_event_id"] == year_to_date["canonical_event_id"]
    assert monthly["canonical_fact_id"] != year_to_date["canonical_fact_id"]
    for row in (monthly, year_to_date):
        assert row["route_status"] == "MAPPED" and row["dimension_values"]["BUSINESS_GROWTH"] == 1
        assessment = row["dimension_evidence"]["BUSINESS_GROWTH"]
        assert assessment["reason"] and assessment["evidence_refs"]
