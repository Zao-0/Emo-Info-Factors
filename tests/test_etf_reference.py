"""Offline ETF reference fixtures. Observation and business dates deliberately differ."""
import pyarrow.parquet as pq
import pytest

from finml_market.etf_reference import MarketReferenceProvider, write_reference


START = "2025-01-01"
DAY = "2025-03-03"
SEEN = "2025-03-05T09:00:00+08:00"
I1 = "sw:2021:01"
I2 = "sw:2021:02"
I3 = "sw:2021:03"


def objects():
    symbols = ["600001.SH", "600002.SH", "600003.SH"]
    hierarchy = [dict(industry_id=iid, industry_level=f"industry_l{i}", industry_name=iid,
                      parent_industry_id=parent, valid_from=START, valid_to=None, available_at=SEEN)
                 for i, (iid, parent) in enumerate([(I1, None), (I2, I1), (I3, I2)], 1)]
    catalog = dict(stocks=[], identifiers=[], industry_hierarchy=hierarchy, stock_industry_history=[],
                   entity_aliases=[], entity_records=[])
    for i, symbol in enumerate(symbols, 1):
        sid = f"s{i}"
        catalog["stocks"].append(dict(stock_id=sid, symbol=symbol, list_date=START, delist_date=None,
                                      issuer_id=sid, stock_name=sid, company_legal_name=None, name_valid_from=START,
                                      name_valid_to=None, source="test", source_ref="fixture", available_at=SEEN))
        catalog["identifiers"].append(dict(stock_id=sid, symbol=symbol, valid_from=START, valid_to=None,
                                           verification_status="verified", available_at=SEEN))
        for n in hierarchy:
            catalog["stock_industry_history"].append(dict(stock_id=sid, symbol=symbol, industry_id=n["industry_id"],
                industry_level=n["industry_level"], valid_from=DAY, valid_to=None, snapshot_date=DAY,
                source="test", evidence="fixture", assignment_quality="source_reconstructed",
                taxonomy_id="sw:2021", available_at=SEEN))
    profiles = [dict(etf_id=etf, etf_name="银行", etf_type="industry", first_seen_at=SEEN,
                     listed_at="2025-02-01", valid_from=START, as_of_date=START, tracking_index_id=index)
                for etf, index in [("fund_a","index_a"), ("fund_b","index_b"), ("fund_c",None)]]
    profiles.append({**profiles[0], "tracking_index_id": "index_new", "valid_from": "2025-03-04",
                     "as_of_date": "2025-03-04"})
    relations = [dict(etf_id=p["etf_id"], industry_id=I2, source="fixture", evidence="fixture",
                      tracking_index_id=p["tracking_index_id"], valid_from="2025-02-01",
                      relation_type="tracks_industry_index" if p["tracking_index_id"] else "candidate",
                      evidence_level="derived" if p["tracking_index_id"] else "candidate") for p in profiles[:3]]
    constituents = [dict(tracking_index_id="index_a", symbol=symbols[0], constituent_weight=1.,
                         complete=True, first_seen_at=SEEN, as_of_date=DAY, source="test_index", evidence="exact-day"),
                    dict(tracking_index_id="index_b", symbol=symbols[0], constituent_weight=.5,
                         complete=False, first_seen_at=SEEN, as_of_date=DAY, source="test_index", evidence="partial")]
    return catalog, profiles, relations, constituents


def test_disclosure_switch_lifecycle_and_three_valued_membership(tmp_path):
    provider = write_reference(tmp_path, *objects(), demo_dates=[DAY])
    assert not provider.get_etf_registry(START)
    assert not provider.get_stock_industries("s1", "2025-03-02")
    assert {s["industry_id"] for s in provider.get_stock_industries("s1", DAY)} == {I1, I2, I3}
    assert provider.get_industry_parent(I3, DAY)["industry_id"] == I2
    assert provider.get_industry_children(I2, DAY)[0]["industry_id"] == I3
    assert len(provider.get_industry_stocks(I1, DAY)) == 3
    first = {r["etf_id"]: r for r in provider.get_stock_related_etfs("s1", DAY)}
    third = {r["etf_id"]: r for r in provider.get_stock_related_etfs("s3", DAY)}
    assert first["fund_a"]["is_actual_constituent"] is True and first["fund_a"]["constituent_weight"] == 1
    assert first["fund_b"]["is_actual_constituent"] is True and third["fund_b"]["is_actual_constituent"] is None
    assert third["fund_a"]["is_actual_constituent"] is False
    assert third["fund_a"]["constituent_evidence"] == "exact-day"
    assert first["fund_c"]["is_actual_constituent"] is None and first["fund_c"]["evidence_level"] == "candidate"
    after = "2025-03-04"
    assert not provider.get_etf_constituents("fund_a", after)
    assert not provider.get_etf_industry_exposures("fund_a", after)
    assert not provider.get_etf_constituents("fund_a", "2025-03-02")
    assert [r["constituent_weight"] for r in provider.get_etf_constituents("fund_a", DAY)] == [1.]
    assert provider.get_stock_related_etfs("s1", DAY) == MarketReferenceProvider(tmp_path).get_stock_related_etfs("s1", DAY)


def test_exposure_completeness_observation_cutoff_and_pct_normalization(tmp_path):
    catalog, profiles, relations, constituents = objects()
    provider = write_reference(tmp_path, catalog, profiles, relations, constituents)
    weights = {r["etf_id"]: r["exposure_weight"] for r in provider.get_industry_etfs(I2, DAY)
               if r["relation_type"] == "industry_exposure"}
    assert weights == {"fund_a": 1., "fund_b": None}
    unavailable = MarketReferenceProvider(tmp_path, known_at=SEEN)
    assert not unavailable.get_stock_registry(DAY) and not unavailable.get_stock_related_etfs("s1", DAY)
    assert not unavailable.get_etf_constituents("fund_a", DAY)
    assert MarketReferenceProvider(tmp_path, known_at="2025-03-05T09:00:01+08:00").get_etf_constituents("fund_a", DAY)
    # Even a complete reported list cannot yield full exposure weights if a
    # component's classification is missing, or total mass is incomplete.
    constituents[0]["constituent_weight"] = .5
    constituents.append({**constituents[0], "symbol": "600099.SH"})
    incomplete = write_reference(tmp_path, catalog, profiles, relations, constituents)
    assert all(r["exposure_weight"] is None for r in incomplete.get_etf_industry_exposures("fund_a", DAY)
               if r["relation_type"] == "industry_exposure")


def test_snapshot_is_not_copied_forward_empty_parquets_and_duplicate_guard(tmp_path):
    catalog, profiles, _, constituents = objects()
    profile = dict(profiles[0], as_of_date=DAY)
    del profile["valid_from"]
    provider = write_reference(tmp_path, catalog, [profile], [], [])
    assert len(provider.get_etf_registry(DAY)) == 1
    assert not provider.get_etf_registry("2025-03-02") and not provider.get_etf_registry("2025-03-04")
    schema = pq.ParquetFile(tmp_path / "stock_industry_etf_map.parquet").schema_arrow
    assert str(schema.field("is_actual_constituent").type) == "bool"
    with pytest.raises(ValueError, match="Duplicate index constituent"):
        write_reference(tmp_path, catalog, [profile], [], [constituents[0], constituents[0]])
    assert MarketReferenceProvider(tmp_path).get_etf_constituents("fund_a", DAY) == []


def test_same_code_in_another_classification_is_independent(tmp_path):
    catalog, profiles, relations, components = objects()
    other = "other:2019:02"
    assignment = next(r for r in catalog["stock_industry_history"] if r["stock_id"] == "s1" and r["industry_id"] == I2)
    catalog["stock_industry_history"].append(dict(assignment, taxonomy_id="other:2019", industry_id=other))
    original = next(r for r in catalog["industry_hierarchy"] if r["industry_id"] == I2)
    catalog["industry_hierarchy"].append(dict(original, industry_id=other, valid_from=DAY))
    provider = write_reference(tmp_path,catalog,profiles,relations,components)
    rows = provider.get_stock_industries("s1", DAY)
    assert {r["industry_id"] for r in rows if r["industry_level"] == "industry_l2"} == {I2,other}
    assert not provider.get_industry_etfs(other, DAY)
    assert {r["stock_id"] for r in provider.get_industry_stocks(other, DAY)} == {"s1"}
