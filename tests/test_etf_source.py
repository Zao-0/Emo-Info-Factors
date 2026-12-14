"""Source contracts at the boundary between the lake and the dated registry."""
import unittest
from datetime import datetime

from finml_market.etf_source import _constituent_row, _registry_row
from finml_market.index_aliases import dated_names


class ETFSourceTests(unittest.TestCase):
    def setUp(self):
        self.profile = dict(symbol="599999.SH", name="TEST BANK ETF", exchange="SH",
                            as_of_date="2026-11-16", list_date="2026-01-01",
                            tracking_index_code="TEST01", tracking_index_name="Test Index",
                            fund_category="ETF", investment_category=None, eligibility_status="unverified",
                            classification_basis="exchange", source_url="fixture", source="exchange",
                            data_version="test", fetched_at="2026-11-16T08:01:00+00:00")
        self.index = {"指数全称": "Test Index", "指数简称": "Test", "资产类别": "股票", "指数类别": "主题"}
        self.receipt = {"first_seen_at": "2026-11-16T09:01:00+00:00", "url": "fixture", "sha256": "fixture"}

    def test_issuer_category_is_independent_of_etf_name_and_eligibility(self):
        entry = _registry_row(self.profile, self.index, self.receipt)
        self.assertEqual("thematic", entry["etf_type"])
        self.assertEqual("unverified", entry["eligibility_status"])
        self.assertEqual(datetime.fromisoformat(self.receipt["first_seen_at"]),
                         datetime.fromisoformat(entry["classification_seen_at"]))

    def test_do_not_join_index_codes_across_names_or_observation_dates(self):
        wrong_name = dict(self.profile, tracking_index_name="Other Index")
        yesterday = dict(self.profile, as_of_date="2026-11-15")
        for row in (wrong_name, yesterday):
            self.assertEqual("unclassified", _registry_row(row, self.index, self.receipt)["etf_type"])

    def test_constituent_snapshot_never_claims_completeness_from_weight_sum(self):
        row = dict(index_symbol="000300.SH", as_of_date="2026-10-30", symbol="600519.SH",
                   weight=None, source="exchange", data_version="fixture", fetched_at="2026-11-16T09:00:00+00:00")
        mapped = _constituent_row(row)
        self.assertEqual("000300", mapped["tracking_index_id"])
        self.assertIsNone(mapped["constituent_weight"])
        self.assertFalse(_constituent_row(dict(row, weight=1))["complete"])
        self.assertEqual("TEST.MI", _constituent_row(dict(row, index_symbol="TEST.MI"))["tracking_index_id"])
        with self.assertRaises(ValueError):
            _constituent_row(dict(row, weight=1.5))

    def test_exact_date_index_aliases_and_duplicate_rows(self):
        class Provider:
            def get_stock_registry(self, date):
                return [dict(symbol="900000.SH", entity_id="issuer", stock_id="stock")]

        observation = dict(symbol="900000.SH", security_name_zh="甲公司", security_name_en="Company A",
                           source="fixture", as_of_date="2026-10-30", first_seen_at="2026-11-16T09:00:00Z",
                           evidence="closing-weight file")
        entities, aliases = dated_names(Provider(), [observation, observation, dict(observation, symbol="900000.SZ")])
        self.assertEqual(len(entities), 1)
        self.assertEqual(len(aliases), 2)
        self.assertEqual(entities[0]["aliases"], ["Company A", "甲公司"])
        self.assertEqual({r["valid_from"] for r in [*entities, *aliases]}, {"2026-10-30"})
        self.assertEqual({r["valid_to"] for r in [*entities, *aliases]}, {"2026-10-31"})
        self.assertEqual(entities[0]["available_at"], observation["first_seen_at"])
