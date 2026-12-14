from workspace_paths import workspace_path
from copy import deepcopy
import json
from pathlib import Path
import unittest

from ontology.validate import Ontology, OntologyError, ROOT, digest


class OntologyContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ontology = Ontology()
        cls.cases = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (workspace_path('examples', root=ROOT)).glob("*.json")}

    def case(self, name): return deepcopy(self.cases[name])

    def reject(self, data, message):
        with self.assertRaisesRegex(OntologyError, message): self.ontology.validate(data)

    def test_all_twelve_required_and_linkage_cases(self):
        self.assertGreaterEqual(len(self.cases), 18)
        for case in self.cases.values():
            with self.subTest(case=case["case_id"]): self.ontology.validate(case)

    def test_every_linkage_method_has_valid_case(self):
        actual = {l["linkage_method"] for c in self.cases.values() for l in c["links"]}
        self.assertEqual(actual, set(self.ontology.methods))

    def test_production_vocabulary_breadth(self):
        self.assertGreaterEqual(len(self.ontology.channels), 40)
        self.assertGreaterEqual(len(self.ontology.types), 50)
        self.assertEqual(len(self.ontology.directions), 6)

    def test_structural_channel_cannot_increase(self):
        c = self.case("governance_change")
        c["effects"][0]["economic_direction"] = "increase"
        self.reject(c, "invalid for channel axis")

    def test_scalar_channel_cannot_be_not_applicable(self):
        c = self.case("customer_risk")
        c["effects"][0]["economic_direction"] = "not_applicable"
        self.reject(c, "invalid for channel axis")

    def test_positive_is_not_an_economic_direction(self):
        c = self.case("capacity_and_capex")
        c["effects"][0]["economic_direction"] = "positive"
        self.reject(c, "invalid for channel axis")

    def test_mixed_is_not_uncertainty(self):
        c = self.case("mixed_regional_demand")
        c["effects"][0]["direction_basis"] = "no_direction_evidence"
        self.reject(c, "mixed is not uncertainty")

    def test_mixed_needs_opposing_components(self):
        c = self.case("mixed_regional_demand")
        c["effects"][0]["components"][1]["direction"] = "decrease"
        self.reject(c, "opposite movements")

    def test_source_conflict_is_not_mixed(self):
        c = self.case("mixed_regional_demand")
        components = c["effects"][0]["components"]
        components[1]["scope"] = deepcopy(components[0]["scope"])
        self.reject(c, "not mixed")

    def test_unchanged_requires_positive_stability_evidence(self):
        c = self.case("mixed_regional_demand")
        c["effects"][3]["direction_basis"] = "no_direction_evidence"
        self.reject(c, "absence cannot imply unchanged")

    def test_capex_level_is_not_increase_magnitude(self):
        c = self.case("capacity_and_capex")
        effect = c["effects"][1]
        effect.update({"economic_direction": "increase", "direction_basis": "explicit_change", "direction_evidence_status": "supported", "unsigned_change": {"measurement_id": "msr_capex", "value": 10000000000}})
        self.reject(c, "level is not a change")

    def test_negative_source_change_preserved(self):
        c = self.case("commodity_cost_exposure")
        self.assertEqual(c["events"][0]["measurements"][0]["value"], -0.36)
        self.assertEqual(c["effects"][0]["unsigned_change"]["value"], 0.36)
        self.assertNotIn("unsigned_change", c["effects"][1])

    def test_measurement_sign_and_direction_agree(self):
        c = self.case("commodity_cost_exposure")
        c["effects"][0]["economic_direction"] = "increase"
        self.reject(c, "signed source change")

    def test_proxy_not_direct_company_cost(self):
        c = self.case("commodity_cost_exposure")
        c["effects"][1]["measurement_refs"][0]["role"] = "direct"
        self.reject(c, "scope mismatch")

    def test_no_magnitude_fabrication(self):
        c = self.case("capacity_and_capex")
        c["effects"][0]["unsigned_change"]["value"] = 300
        self.reject(c, "absolute source change")

    def test_conditional_guidance_cannot_be_actual(self):
        c = self.case("policy_guidance_decision")
        c["effects"][0]["state"] = "actual"
        self.reject(c, "future realization")

    def test_guidance_needs_no_fabricated_rate(self):
        c = self.case("policy_guidance_decision")
        self.assertEqual(c["events"][0]["measurements"], [])
        self.assertEqual(c["effects"][1]["economic_direction"], "unknown")

    def test_brand_creation_does_not_mean_organization_increase(self):
        c = self.case("brands_facilities_hiring")
        self.assertEqual(len(c["actions"]), 4)
        self.assertEqual(c["effects"][0]["economic_direction"], "not_applicable")
        self.assertEqual(c["effects"][-1]["unsigned_change"]["value"], 70)
        self.assertEqual(c["effects"][-1]["state"], "planned")

    def test_customer_structural_change_does_not_imply_new_clients(self):
        c = self.case("customer_base_composition")
        self.assertEqual(c["effects"][-1]["economic_direction"], "unknown")

    def test_three_reports_one_action_three_investigations(self):
        c = self.case("supplier_esg_episode")
        self.assertEqual(c["clusters"][0]["counts"], {"report_count": 3, "unique_outlet_count": 3, "provenance_root_count": 1, "independent_action_count": 1})
        self.assertEqual(c["episodes"][0]["independent_action_count"], 4)

    def test_independent_customers_must_not_merge(self):
        c = self.case("supplier_esg_episode")
        c["actions"][1]["event_ids"].append(c["actions"][2]["event_ids"][0])
        self.reject(c, "membership mismatch")

    def test_action_identity_is_documented_and_recomputable(self):
        c = self.case("supplier_esg_episode")
        action = c["actions"][0]
        self.assertEqual(digest(action["identity"]), action["identity_fingerprint"])
        action["identity"]["occurrence_key"] = "different decision"
        self.reject(c, "fingerprint mismatch")

    def test_counts_cannot_treat_reports_as_actions(self):
        c = self.case("supplier_esg_episode")
        c["episodes"][0]["independent_action_count"] = 6
        self.reject(c, "episode action count")

    def test_early_episode_does_not_contain_future_actions(self):
        c = self.case("policy_guidance_decision")
        c["episodes"][0]["known_from"] = "2024-04-02T08:00:00Z"
        self.reject(c, "future action backfilled")

    def test_business_unit_scope_isolated(self):
        c = self.case("private_technology_link")
        c["relationships"][0]["scope"]["business_units"] = ["ent_automotive_unit"]
        self.reject(c, "business-unit scope")

    def test_unknown_exposure_cannot_infer_cost_direction(self):
        c = self.case("commodity_cost_exposure")
        c["exposures"][0]["sensitivity"] = "unknown"
        self.reject(c, "matching sensitivity exposure")

    def test_wrong_driver_rejected(self):
        c = self.case("commodity_cost_exposure")
        c["events"][0]["driver_ids"] = ["wheat_futures"]
        self.reject(c, "driver does not match event")

    def test_regulatory_jurisdiction_matters(self):
        c = self.case("regulatory_scope")
        c["exposures"][0]["scope"]["regions"] = ["US"]
        self.reject(c, "jurisdiction mismatch")

    def test_future_exposure_not_in_historical_snapshot(self):
        c = self.case("commodity_cost_exposure")
        c["exposures"][0]["known_from"] = c["exposures"][0]["available_at"] = "2025-01-01T00:00:00Z"
        self.reject(c, "future provenance dependency|future public information")

    def test_graph_role_preserves_direction(self):
        c = self.case("private_technology_link")
        c["links"][0]["event_role"] = "downstream"
        self.reject(c, "graph role contradicts")

    def test_default_graph_hops_enforced(self):
        c = self.case("private_technology_link")
        c["links"][0]["max_graph_hops"] = 0
        self.reject(c, "hop limit")

    def test_return_prediction_field_not_in_semantics(self):
        c = self.case("governance_change")
        c["effects"][0]["expected_return"] = 0.1
        self.reject(c, "schema:")

    def test_typology_and_mapping_consistency(self):
        c = self.case("capacity_and_capex")
        c["events"][0]["taxonomy"]["event_family"] = "monetary_policy"
        self.reject(c, "taxonomy hierarchy")

    def test_unknown_inference_rule_rejected(self):
        c = self.case("customer_risk")
        c["effects"][0]["provenance"]["rule_id"] = "invented_rule"
        self.reject(c, "unknown inference rule")


if __name__ == "__main__": unittest.main()
