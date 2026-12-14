"""Structural rejection and semantic/PIT regression tests using connected fixtures."""
from workspace_paths import workspace_path
from copy import deepcopy
import json
from pathlib import Path
import unittest

from schema_validation.validate import ContractError, SchemaSuite, canonical_hash, load_examples, validate_bundle, validate_initial_factor_pool, walk

ROOT = Path(__file__).resolve().parents[1]


class SchemaContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.suite = SchemaSuite()
        cls.original, cls.calendars = load_examples()

    def setUp(self):
        self.records = deepcopy(self.original)

    def rec(self, rid):
        return next(r for _, r in self.records if r["record_id"] == "rec_" + rid)

    def check(self):
        return validate_bundle(self.records, self.calendars, self.suite)

    def rejects(self, expected):
        with self.assertRaisesRegex(ContractError, expected): self.check()

    def test_all_contracts_and_connected_examples(self):
        self.assertEqual(self.check()["status"], "passed")
        self.assertEqual(len(self.suite.schemas), 16)

    def test_every_schema_reference_resolves_offline(self):
        for schema in self.suite.schemas.values():
            resolver = self.suite.registry.resolver(schema["$id"])
            for node in walk(schema):
                if "$ref" in node:
                    self.assertIsNotNone(resolver.lookup(node["$ref"]).contents)

    def test_invalid_fixtures_fail_structurally(self):
        fixtures = json.loads((workspace_path('examples/manifest.json', root=ROOT)).read_text(encoding="utf-8"))["invalid"]
        for fixture in fixtures:
            with self.subTest(fixture=fixture["path"]):
                data = json.loads((workspace_path('examples', root=ROOT) / fixture["path"]).read_text(encoding="utf-8"))
                with self.assertRaises(ContractError): self.suite.validate(fixture["schema"], data)

    def test_partial_dates_retain_precision(self):
        self.assertEqual(self.rec("relationship_ascend_supplier")["temporal"]["valid_from"], {"precision": "month", "value": "2023-10"})

    def test_guidance_has_no_invented_rate(self):
        event = self.rec("extraction_guidance")["events"][0]
        self.assertEqual(event["quantitative_evidence"], [])
        self.assertTrue(event["event_status"]["conditional"])
        self.check()

    def test_future_realization_rejected_even_at_implementation_stage(self):
        self.rec("extraction_implementation")["events"][0]["lifecycle"]["actual_effective_at"]["value"] = "2025-01-01"
        self.rejects("future realization")

    def test_early_guidance_does_not_inherit_later_realization(self):
        self.assertNotIn("actual_effective_at", self.rec("extraction_guidance")["events"][0]["lifecycle"])
        self.assertIn("actual_effective_at", self.rec("extraction_implementation")["events"][0]["lifecycle"])
        self.check()

    def test_wrong_lifecycle_episode_rejected(self):
        self.rec("extraction_implementation")["events"][0]["event_episode_id"] = "epi_unrelated"
        self.rejects("different episode")

    def test_observed_cannot_use_external_source(self):
        event = self.rec("extraction_guidance")["events"][0]
        event["evidence"][0]["source_role"] = "external_document"
        self.rejects("external evidence mislabeled")

    def test_enrichment_cannot_enter_source_grounded_extraction(self):
        event = self.rec("extraction_guidance")["events"][0]
        event["taxonomy"]["provenance"] = deepcopy(self.rec("entity_supplier")["provenance"])
        self.rejects("cannot contain enrichment")

    def test_explicit_enrichment_mode_is_supported(self):
        extraction = self.rec("extraction_guidance")
        extraction["extraction_meta"]["mode"] = "enrichment_enabled"
        extraction["events"][0]["interpretations"] = [{"text": "External consensus lookup", "provenance": deepcopy(self.rec("entity_supplier")["provenance"])}]
        self.check()

    def test_unknown_taxonomy_rejected_semantically(self):
        self.rec("extraction_guidance")["events"][0]["taxonomy"]["event_type"] = "new_unknown_type"
        self.rejects("does not belong")

    def test_taxonomy_addition_does_not_require_schema_change(self):
        record = self.rec("extraction_guidance")
        record["events"][0]["taxonomy"]["event_type"] = "new_type"
        record["events"][0]["taxonomy"]["event_subtype"] = "new_subtype"
        self.suite.validate("structured_event", record)
        with self.assertRaisesRegex(ContractError, "does not belong"): self.suite.semantic("structured_event", record)

    def test_dst_offset_is_not_fixed_est(self):
        self.rec("raw_guidance")["published_at_et"] = "2024-04-02T03:00:00-05:00"
        self.rejects("DST mismatch")

    def test_future_relationship_cannot_enter_earlier_snapshot(self):
        r = self.rec("relationship_ascend_supplier")
        r["temporal"]["known_from"] = r["temporal"]["available_at"] = r["recorded_at"] = "2024-04-03T08:00:00Z"
        self.rejects("snapshot contains future knowledge")

    def test_later_revision_keeps_earlier_snapshot_replayable(self):
        self.assertIn("rec_entity_supplier", self.rec("snapshot_entity")["members"])
        self.assertNotIn("rec_entity_supplier_revision", self.rec("snapshot_entity")["members"])
        self.check()

    def test_superseded_state_cannot_be_selected_after_disclosure(self):
        self.rec("entity_supplier_revision")["temporal"]["known_from"] = "2024-03-25T08:00:00Z"
        self.rejects("snapshot selects superseded state")

    def test_revision_cannot_change_stable_identity(self):
        self.rec("entity_supplier_revision")["entity_id"] = "ent_another"
        self.rejects("revision changes stable identity")

    def test_entity_hierarchy_cycle_rejected(self):
        self.rec("entity_huawei")["parent_entity_ids"] = ["ent_ascend"]
        self.rejects("hierarchy cycle")

    def test_nonlisted_entities_need_no_security_mapping(self):
        mappings = [r["entity_id"] for kind, r in self.records if kind == "security_mapping"]
        self.assertNotIn("ent_openai", mappings)
        self.assertNotIn("ent_ascend", mappings)
        self.check()

    def test_sibling_business_scope_does_not_propagate(self):
        self.rec("relationship_ascend_supplier")["scope"]["business_unit_ids"] = ["ent_automotive"]
        self.rejects("scope contamination")

    def test_wrong_graph_distance_rejected(self):
        self.rec("link_technology")["graph_distance"] = 0
        self.rejects("graph distance mismatch")

    def test_reverse_supplier_role_rejected(self):
        self.rec("link_technology")["event_role"] = "downstream"
        self.rejects("graph role contradicts direction")

    def test_expired_relationship_cannot_propagate(self):
        self.rec("relationship_ascend_supplier")["temporal"]["valid_to"] = {"precision": "date", "value": "2024-04-01"}
        self.rejects("expired")

    def test_reference_id_record_pair_must_agree(self):
        self.rec("link_technology")["event"]["event_id"] = "evt_missing"
        self.rejects("event ID/record mismatch")

    def test_no_arbitrary_base_relevance_score(self):
        self.rec("link_technology")["relevance_score"] = 0.9
        self.rejects("Additional properties")

    def test_report_counts_are_not_action_counts(self):
        self.rec("cluster_supplier_esg")["counts"]["independent_action_count"] = 2
        self.rejects("independent_action_count")

    def test_same_action_cluster_cannot_hide_independent_actions(self):
        self.rec("cluster_supplier_esg")["members"][1]["action_id"] = "act_independent_other"
        self.rejects("independent actions")

    def test_duplicate_events_rejected(self):
        record = self.rec("extraction_interim")
        record["events"].append(deepcopy(record["events"][0]))
        self.rejects("duplicate event ID")

    def test_rule_has_no_artificial_predictions(self):
        self.assertIsNone(self.rec("impact_rule")["learned_predictions"])
        self.check()

    def test_future_model_training_rejected(self):
        self.rec("impact_linear")["model"]["training_cutoff"] = "2025-01-01T00:00:00Z"
        self.rejects("future model training")

    def test_impact_sections_cannot_be_swapped(self):
        impact = self.rec("impact_rule")
        impact["semantic_measurements"], impact["information_state"] = impact["information_state"], impact["semantic_measurements"]
        self.rejects("wrong semantic section")

    def test_zero_is_not_missing(self):
        for record in [self.rec("impact_rule"), self.rec("impact_linear")]:
            record["semantic_measurements"][0]["measurement"] = {"status": "present", "value": 0}
        self.rec("row_supplier")["features"][1]["measurement"] = {"status": "present", "value": 0}
        self.check()

    def test_reason_coded_missingness(self):
        for reason in ["not_reported", "not_applicable", "feed_missing", "entity_link_failed", "unit_ambiguous", "no_event"]:
            with self.subTest(reason=reason):
                self.rec("row_supplier")["features"][0]["measurement"] = {"status": "missing", "reason": reason}
                self.check()

    def test_missing_value_cannot_also_be_numeric_zero(self):
        self.rec("row_supplier")["features"][0]["measurement"] = {"status": "missing", "reason": "feed_missing", "value": 0}
        self.rejects("quant_dataset")

    def test_futures_roll_method_required(self):
        self.rec("context_wti").pop("continuous_futures")
        self.rejects("required property")

    def test_traditional_factor_cannot_read_text(self):
        self.rec("factor_intraday_return")["required_fields"][0] = {"namespace": "event", "field": "capacity_growth"}
        self.rejects("factor_definition")

    def test_future_cross_market_artifact_rejected(self):
        feature = self.rec("row_supplier")["features"][3]
        feature["input_artifacts"][0]["known_from"] = feature["input_artifacts"][0]["available_at"] = "2024-04-02T20:00:00Z"
        self.rejects("future market input artifact")

    def test_operational_replay_distinguishes_backfilled_processing(self):
        for kind, record in self.records:
            if "decision" in record: record["decision"]["availability_mode"] = "operational_replay"
            if kind == "snapshot": record["availability_mode"] = "operational_replay"
            if kind == "quant_dataset" and record["record_type"] == "manifest":
                record["decision_cutoff_policy"]["availability_mode"] = "operational_replay"
        self.check()
        self.rec("snapshot_entity")["recorded_at"] = "2026-09-01T00:00:00Z"
        self.rejects("snapshot not yet created")

    def test_labels_use_trading_sessions_across_holiday(self):
        first = self.rec("row_supplier")["labels"][0]
        self.assertEqual(first["entry_session"], "2024-04-03")
        self.assertEqual(first["exit_session"], "2024-04-08")
        self.check()

    def test_same_close_entry_rejected(self):
        self.rec("row_supplier")["labels"][0]["entry_session"] = "2024-04-02"
        self.rejects("return offsets")

    def test_wrong_return_formula_rejected(self):
        self.rec("row_supplier")["labels"][0]["measurement"]["value"] = 0.5
        self.rejects("return label formula")

    def test_realized_labels_require_calendar(self):
        with self.assertRaisesRegex(ContractError, "versioned session calendar"):
            validate_bundle(self.records, {}, self.suite)

    def test_duplicate_horizon_rejected(self):
        self.rec("row_supplier")["labels"][2]["horizon_sessions"] = 1
        self.rejects("duplicate label horizon")

    def test_random_or_overlapping_splits_rejected(self):
        self.rec("manifest_fixture")["splits"][1]["start"] = "2022-01-01"
        self.rejects("overlapping or shuffled")

    def test_row_cannot_silently_change_impact_value(self):
        self.rec("row_supplier")["features"][1]["measurement"]["value"] = 10
        self.rejects("row changes impact")

    def test_no_future_label_lineage_in_features(self):
        self.rec("row_supplier")["features"][0]["lineage_record_ids"] = ["rec_row_supplier"]
        self.rejects("label-bearing dataset")

    def test_snapshot_hash_checked(self):
        self.rec("snapshot_entity")["members_sha256"] = "0" * 64
        self.rejects("member hash mismatch")

    def test_artifact_bytes_match_fixture_digests(self):
        import hashlib
        market = self.rec("row_supplier")["features"][0]["input_artifacts"][0]["artifact"]
        self.assertEqual(market["sha256"], hashlib.sha256((workspace_path('examples/market_inputs.json', root=ROOT)).read_bytes()).hexdigest())
        self.assertEqual(self.rec("manifest_fixture")["row_shards"][0]["sha256"], hashlib.sha256((workspace_path('examples/valid/quant_dataset.row.json', root=ROOT)).read_bytes()).hexdigest())

    def test_initial_factor_pool_window_limit(self):
        factors = []
        for i in range(10):
            factor = deepcopy(self.rec("factor_intraday_return"))
            factor["factor_id"] = f"fac_example_{i}"
            factor["lookback"] = {"sessions": 5 if i < 3 else 0, "window_derived": i < 3}
            factors.append(factor)
        self.assertEqual(validate_initial_factor_pool(factors, self.suite)["window_derived_count"], 3)
        factors[3]["lookback"] = {"sessions": 5, "window_derived": True}
        with self.assertRaisesRegex(ContractError, "exceeds 30"):
            validate_initial_factor_pool(factors, self.suite)

    def test_eod_policy_cannot_silently_become_intraday(self):
        self.rec("link_technology")["decision"]["decision_cutoff"] = "2024-04-02T10:00:00Z"
        self.rejects("end-of-day cutoff")


if __name__ == "__main__":
    unittest.main()
