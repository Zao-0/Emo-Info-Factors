"""Focused contract tests for the five-day CLS revision helpers.

The release consumer fixtures live in temporary directories. These tests do
not depend on the in-progress release or historical batch output.
"""

import copy
import hashlib
import json
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "engine" if (ROOT / "engine").is_dir() else ROOT / "tools"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ENGINE))

from cls_information_review import build_information, check_manual
from cls_release_consumer import load_release, select_events
from cls_revision_core import RevisionAssembly, source_channel
from cls_revision_units import normalize, scalar
try:
    import rebuild_cls_revision as portable_rebuild
except ModuleNotFoundError:
    import rebuild as portable_rebuild
ReleaseReader = portable_rebuild.ReleaseReader
compare_by_document = portable_rebuild.compare_by_document
compare_objects = portable_rebuild.compare_objects
write_output = portable_rebuild.write_output


class UnitNormalizationTests(unittest.TestCase):
    def test_power_scale_and_price_denominator_are_preserved(self):
        power = scalar("1.25吉瓦")
        self.assertEqual(power["value"], 1250)
        self.assertEqual(power["unit"], {"code": "megawatt"})
        self.assertEqual(power["normalization_multiplier"], "1000")

        price = scalar("约2.5万美元/吨")
        self.assertEqual(price["value"], 25000)
        self.assertEqual(
            price["unit"],
            {"code": "currency_per_unit", "currency": "USD", "denominator": "tonne"},
        )
        self.assertEqual(price["qualifier"], "approximate")
        self.assertEqual(price["raw"], "约2.5万美元/吨")

    def test_qualified_bound_is_not_mislabeled_exact(self):
        lower = scalar("超过300万辆")
        upper = scalar("不超过20天")
        self.assertEqual((lower["value"], lower["qualifier"]), (3000000, "strict_lower_bound"))
        self.assertEqual((upper["value"], upper["qualifier"]), (20, "inclusive_upper_bound"))

    def test_ranges_and_unsupported_physical_units_are_not_guessed(self):
        for raw in ("200至300千瓦", "2×450MW", "2-3万辆", "5吨", "100公里", "3平方米", "-3辆"):
            with self.subTest(raw=raw):
                self.assertIsNone(scalar(raw))

    def test_normalize_changes_only_supported_scalar_and_keeps_raw_audit(self):
        annotations = [{
            "source_record_id": "rec_demo",
            "events": [{
                "subtype": "capacity_measurement",
                "measurements": [
                    {"metric": "installed_power_kw", "value": "1.2万千瓦", "unit": {"code": "category"}, "raw": "1.2万千瓦", "value_type": "categorical"},
                    {"metric": "warehouse_area", "value": "500平方米", "unit": {"code": "category"}, "raw": "500平方米", "value_type": "categorical"},
                    {"metric": "equipment_count", "value": 3, "unit": {"code": "count"}, "raw": "3台", "value_type": "count"},
                ],
            }],
        }]
        before = copy.deepcopy(annotations)
        audit = normalize(annotations)
        self.assertEqual(len(audit), 1)
        self.assertEqual(annotations[0]["events"][0]["measurements"][0]["value"], 12)
        self.assertEqual(annotations[0]["events"][0]["measurements"][0]["unit"], {"code": "megawatt"})
        self.assertEqual(annotations[0]["events"][0]["measurements"][0]["metric"], "installed_power_mw")
        self.assertEqual(annotations[0]["events"][0]["measurements"][1:], before[0]["events"][0]["measurements"][1:])
        self.assertEqual(audit[0]["normalization"]["raw"], "1.2万千瓦")
        self.assertEqual(audit[0]["before"]["unit"], {"code": "category"})

    def test_bounded_raw_and_qualifier_survive_normalization(self):
        annotations = [{
            "source_record_id": "rec-bounded", "events": [{"subtype": "sales_measurement", "measurements": [
                {"metric": "vehicles_delivered", "value": "超过300万辆", "unit": {"code": "category"},
                 "raw": "超过300万辆", "value_type": "categorical"},
            ]}],
        }]
        audit = normalize(annotations)
        measurement = annotations[0]["events"][0]["measurements"][0]
        self.assertEqual(measurement["raw"], "超过300万辆")
        self.assertEqual(measurement["value"], 3000000)
        self.assertEqual(audit[0]["normalization"]["qualifier"], "strict_lower_bound")
        self.assertEqual(audit[0]["normalization"]["raw"], measurement["raw"])

    def test_unsupported_energy_and_price_units_remain_categorical(self):
        annotations = [{
            "source_record_id": "rec-unsupported", "events": [{"subtype": "coverage_update", "measurements": [
                {"metric": "energy_output", "value": "5千瓦时", "unit": {"code": "category"},
                 "raw": "5千瓦时", "value_type": "categorical"},
                {"metric": "power_price", "value": "2美元/千瓦时", "unit": {"code": "category"},
                 "raw": "2美元/千瓦时", "value_type": "categorical"},
            ]}],
        }]
        before = copy.deepcopy(annotations)
        self.assertEqual(normalize(annotations), [])
        self.assertEqual(annotations, before)

    def test_explicit_matching_review_is_required_to_accept_unit_migration(self):
        before = {"metric": "installed_power_kw", "value": "1.2万千瓦", "unit": {"code": "category"}, "value_type": "categorical"}
        annotations = [{"source_record_id": "source-power", "events": [{"subtype": "capacity_measurement", "measurements": [
            {**before, "raw": "1.2万千瓦"},
        ]}]}]
        review = {"source_record_id": "source-power", "raw": "1.2万千瓦", "before": before,
                  "decision": "accept", "reason": "原文为单一装机功率，千瓦到兆瓦换算确定。"}
        audit = normalize(annotations, reviews=[review])
        self.assertEqual(len(audit), 1)
        self.assertEqual(audit[0]["semantic_review_reason"], review["reason"])
        self.assertEqual(audit[0]["before"], before)
        self.assertEqual(annotations[0]["events"][0]["measurements"][0]["value"], 12)
        self.assertEqual(annotations[0]["events"][0]["measurements"][0]["unit"], {"code": "megawatt"})

    def test_explicit_rejection_keeps_exact_categorical_source(self):
        before = {"metric": "reported_days", "value": "约30天", "unit": {"code": "category"}, "value_type": "categorical"}
        annotations = [{"source_record_id": "source-duration", "events": [{"subtype": "coverage_update", "measurements": [
            {**before, "raw": "约30天"},
        ]}]}]
        untouched = copy.deepcopy(annotations)
        review = {"source_record_id": "source-duration", "raw": "约30天", "before": before,
                  "decision": "reject", "reason": "近似时长不作为精确日数迁移。"}
        self.assertEqual(normalize(annotations, reviews=[review]), [])
        self.assertEqual(annotations, untouched)

    def test_missing_or_stale_unit_review_fails_closed(self):
        before = {"metric": "vehicles_delivered", "value": "300万辆", "unit": {"code": "category"}, "value_type": "categorical"}
        annotations = [{"source_record_id": "source-cars", "events": [{"subtype": "sales_measurement", "measurements": [
            {**before, "raw": "300万辆"},
        ]}]}]
        with self.assertRaisesRegex(AssertionError, "Missing source-grounded unit migration review"):
            normalize(copy.deepcopy(annotations), reviews=[])
        stale = {"source_record_id": "source-cars", "raw": "300万辆", "before": {**before, "value": "301万辆"},
                 "decision": "accept", "reason": "stale number"}
        with self.assertRaisesRegex(AssertionError, "Stale unit review"):
            normalize(copy.deepcopy(annotations), reviews=[stale])

    def test_negative_change_and_native_currency_price_are_not_migrated_blindly(self):
        annotation = [{
            "source_record_id": "rec_demo",
            "unit_gaps": [{"numeric_candidates": [-300]}],
            "events": [{"subtype": "coverage_update", "measurements": [
                {"metric": "vehicle_count_decline", "value": "300辆", "unit": {"code": "category"}, "raw": "300辆", "value_type": "categorical"},
                {"metric": "reported_price", "value": "20新台币", "unit": {"code": "category"}, "raw": "20新台币", "value_type": "categorical"},
            ]}],
        }]
        before = copy.deepcopy(annotation)
        self.assertEqual(normalize(annotation), [])
        self.assertEqual(annotation, before)


def raw_fixture(*, channel="tele", record_id="raw-1", document_id="doc-1", published="2026-01-01T01:00:00Z"):
    body = "甲公司表示将继续执行现行计划。"
    return {
        "record_id": record_id,
        "document_id": document_id,
        "registry_versions": {"vocabulary": "1.0.0-rc1"},
        "content_hash": {"value": "a" * 64},
        "headline": "甲公司重申计划",
        "body": body,
        "publisher": "财联社",
        "published_at_utc": published,
        "first_received_at": "2026-01-04T01:00:00Z",
        "retrieved_at_utc": "2026-01-04T01:00:00Z",
        "language": "zh-CN",
        "market_day_labels": [],
        "collection_metadata": {"scope_topics": [channel]},
    }


class RevisionMetadataTests(unittest.TestCase):
    def test_tele_and_article_have_distinct_document_types(self):
        for channel, expected in (("tele", "flash_news"), ("article", "news")):
            with self.subTest(channel=channel):
                raw = raw_fixture(channel=channel)
                annotation = {
                    "source_record_id": raw["record_id"], "content_hash": raw["content_hash"]["value"],
                    "whole_source_read": True, "decision": "exclude", "reason": "fixture with no event", "events": [],
                }
                assembly = RevisionAssembly([raw])
                record = assembly.record(raw, annotation)
                self.assertEqual(source_channel(raw), channel)
                self.assertEqual(record["document_meta"]["document_type"], expected)
                self.assertEqual(record["extraction_meta"]["extractor_version"], "cls-20260101-20260105-v2")
                self.assertEqual(assembly.gate[-1]["structured_record_id"], record["record_id"])

    def test_ambiguous_tele_article_scope_is_unknown(self):
        raw = raw_fixture()
        raw["collection_metadata"]["scope_topics"] = ["tele", "article"]
        self.assertEqual(source_channel(raw), "unknown")


class InformationReviewTests(unittest.TestCase):
    def test_future_comparator_is_rejected_even_if_quote_matches(self):
        earlier = raw_fixture(record_id="current", document_id="doc-current")
        future = raw_fixture(record_id="future", document_id="doc-future", published="2026-01-02T01:00:00Z")
        review = {
            "communication_functions": ["reiteration"], "attributions": [],
            "evidence": [{"field": "body", "quote": "甲公司表示"}],
            "incrementality": {"reason": "comparison proposed", "prior_context": [{
                "source_record_id": future["record_id"], "field": "body", "quote": "甲公司表示",
                "known_from": future["published_at_utc"],
            }]},
        }
        with self.assertRaisesRegex(AssertionError, "Future context"):
            check_manual(review, earlier, {earlier["record_id"]: earlier, future["record_id"]: future})

    def test_single_event_uses_manual_communication_labels(self):
        raw = raw_fixture()
        annotation = {
            "source_record_id": raw["record_id"], "decision": "retain", "reason": "specific reiteration",
            "events": [{"assertion": "fact", "status": "reported", "subtype": "coverage_update",
                        "verb": "reports_statement", "quote": raw["body"], "participants": []}],
        }
        record = {
            "document_id": raw["document_id"], "record_id": "structured-1", "recorded_at": "2026-01-04T02:00:00Z",
            "document_meta": {"published_at": raw["published_at_utc"]},
            "source_document": {"record_id": raw["record_id"]},
            "events": [{"event_id": "event-1", "economic_action_id": "action-1", "evidence": [{"evidence_id": "evidence-1"}]}],
        }
        manual = {raw["record_id"]: {
            "communication_functions": ["reiteration", "denial_clarification"],
            "attributions": [{"mention": "甲公司", "role": "speaker", "field": "body", "quote": "甲公司"}],
            "evidence": [{"field": "body", "quote": raw["body"]}],
            "incrementality": {"status": "context_missing", "reason": "no reviewed earlier source", "prior_context": []},
        }}
        output = build_information([raw], [annotation], [record], manual, set())
        self.assertEqual(len(output), 1)
        self.assertEqual(output[0]["review_method"], "current_revision_whole_source_model_review")
        self.assertEqual(output[0]["event_reviews"][0]["communication_functions"], ["reiteration", "denial_clarification"])
        self.assertEqual(output[0]["source_channel"], "tele")


class ReleaseConsumerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "audit").mkdir()
        (self.root / "data").mkdir()
        self.relative = "data/structured_events_20260101.json"
        self.policy_relative = "audit/pit_exclusions.json"
        self.record = {
            "document_id": "doc-visible", "availability": {
                "known_from": "2026-01-01T01:00:00Z", "available_at": "2026-01-03T01:00:00Z",
            }, "events": [{"event_id": "evt-1"}],
        }
        self._write_release([self.record], [])

    def _write_release(self, records, excluded):
        policy = {"excluded_sources": [{"document_id": doc} for doc in excluded]}
        self._write_json(self.relative, records)
        self._write_json(self.policy_relative, policy)
        files = {
            path: hashlib.sha256((self.root / path).read_bytes()).hexdigest()
            for path in (self.relative, self.policy_relative)
        }
        self.manifest = {
            "release_status": "ready_for_review", "files": files,
            "pit_excluded_document_ids": excluded, "data_files": [self.relative],
        }
        self._write_json("manifest.json", self.manifest)

    def _write_json(self, relative, value):
        (self.root / relative).write_text(json.dumps(value, ensure_ascii=False), encoding="utf8")

    def test_missing_policy_entry_is_refused(self):
        self.manifest["files"].pop(self.policy_relative)
        self._write_json("manifest.json", self.manifest)
        with self.assertRaisesRegex(ValueError, "manifest-bound artifact"):
            load_release(self.root)

    def test_missing_policy_file_is_refused(self):
        (self.root / self.policy_relative).unlink()
        with self.assertRaises(FileNotFoundError):
            load_release(self.root)

    def test_changed_data_hash_is_refused(self):
        self._write_json(self.relative, [{**self.record, "document_id": "doc-mutated"}])
        with self.assertRaisesRegex(ValueError, "manifest-bound artifact"):
            load_release(self.root)

    def test_quarantined_record_in_data_is_refused(self):
        self._write_release([self.record], [self.record["document_id"]])
        with self.assertRaisesRegex(ValueError, "Quarantined source"):
            load_release(self.root)

    def test_public_and_operational_cutoffs_use_different_clocks(self):
        cutoff = "2026-01-02T00:00:00Z"
        public = load_release(self.root, dates=["20260101"], cutoff=cutoff, mode="public_information_reconstruction")
        operational = load_release(self.root, dates=["20260101"], cutoff=cutoff, mode="operational_replay")
        self.assertEqual(public, [self.record])
        self.assertEqual(operational, [])
        self.assertEqual(load_release(self.root, cutoff="2026-01-04T00:00:00Z", mode="operational_replay"), [self.record])
        with self.assertRaisesRegex(ValueError, "timezone"):
            load_release(self.root, cutoff="2026-01-02T00:00:00")

    def test_information_profiles_select_without_mutating_records(self):
        records = load_release(self.root)
        information = [{"event_reviews": [{"event_id": "evt-1", "communication_functions": ["reiteration"]}]}]
        self.assertEqual(list(select_events(records, information, "reported_facts")), [])
        self.assertEqual(list(select_events(records, information, "communications")), self.record["events"])
        self.assertEqual(records, [self.record])


class PortableRebuildTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "release"
        self.root.mkdir()
        self.public_raw = {"record_id": "raw-public", "document_id": "doc-public", "published_at_bjt": "2026-01-01T09:00:00+08:00"}
        self.quarantine_raw = {"record_id": "raw-quarantine", "document_id": "doc-quarantine", "published_at_bjt": "2026-01-01T09:05:00+08:00"}
        self.public_record = {"record_id": "structured-public", "document_id": "doc-public", "events": []}
        self.quarantine_record = {"record_id": "structured-quarantine", "document_id": "doc-quarantine", "events": []}
        self.files = {}
        self._add("support/raw_news/20260101.json", [self.public_raw])
        self._add("audit/quarantine/raw_news.json", [self.quarantine_raw])
        self._add("support/candidates.jsonl", [
            {"source_record_id": "raw-public"}, {"source_record_id": "raw-quarantine"},
        ], jsonl=True)
        self._add("support/episode_reviews.json", [])
        self._add("audit/rebuild_settings.json", {
            "build_time": "2026-09-29T01:02:03Z", "excluded_document_ids": ["doc-quarantine"],
            "episode_reviews": "support/episode_reviews.json",
        })
        self._add("data/structured_events_20260101.json", [self.public_record])
        self._add("audit/quarantine/structured_event.json", [self.quarantine_record])
        for prefix in ("support", "audit/quarantine"):
            for kind in ("entity", "economic_action", "event_cluster"):
                self._add(f"{prefix}/{kind}.json", [])
        self._manifest()

    def _add(self, relative, value, *, jsonl=False):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        text = (
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in value)
            if jsonl else json.dumps(value, ensure_ascii=False)
        )
        path.write_text(text, encoding="utf8")
        self.files[relative] = hashlib.sha256(path.read_bytes()).hexdigest()

    def _manifest(self):
        (self.root / "manifest.json").write_text(json.dumps({
            "release_status": "ready_for_review", "files": self.files,
            "data_files": ["data/structured_events_20260101.json"],
        }), encoding="utf8")

    def test_portable_rebuild_compares_all_partitions_without_old_work(self):
        full = {
            "raw_news": [self.public_raw, self.quarantine_raw],
            "structured_event": [self.public_record, self.quarantine_record],
            "entity": [], "economic_action": [], "event_cluster": [],
        }

        def fake_partition(groups, excluded):
            return {
                kind: [row for row in rows if row.get("document_id") not in excluded]
                if kind in ("raw_news", "structured_event") else rows
                for kind, rows in groups.items()
            }

        with patch.object(portable_rebuild, "assemble", return_value=(full, [], [])) as assembly, \
                patch.object(portable_rebuild, "partition", side_effect=fake_partition), \
                patch.object(portable_rebuild, "validate", return_value={"valid": True}) as validation:
            report, rebuilt = portable_rebuild.rebuild(self.root)
            self.assertEqual(report["status"], "match")
            self.assertEqual(report["counts"]["published_structured"], 1)
            self.assertEqual(report["counts"]["quarantined_structured"], 1)
            self.assertEqual(assembly.call_args.args[3], "2026-09-29T01:02:03Z")
            self.assertEqual(validation.call_count, 3)
            self.assertEqual(len(rebuilt["all"]["structured_event"]), 2)

        # A publisher may validate a draft with a hash-pinned in-memory
        # manifest before writing its final manifest and rebuild receipt.
        draft_manifest = json.loads((self.root / "manifest.json").read_text(encoding="utf8"))
        draft_manifest["release_status"] = "validation_only"
        (self.root / "manifest.json").unlink()
        with patch.object(portable_rebuild, "assemble", return_value=(full, [], [])), \
                patch.object(portable_rebuild, "partition", side_effect=fake_partition), \
                patch.object(portable_rebuild, "validate", return_value={"valid": True}):
            draft_report, _ = portable_rebuild.rebuild(self.root, verification_manifest=draft_manifest)
        self.assertEqual(draft_report["status"], "match")
        with self.assertRaises(FileNotFoundError):
            portable_rebuild.rebuild(self.root)

    def test_canonical_object_comparison_ignores_outer_order_but_not_content(self):
        rows = [{"document_id": "a", "value": 1}, {"document_id": "b", "value": 2}]
        self.assertEqual(compare_by_document(rows, list(reversed(rows)), "test"), 2)
        self.assertEqual(compare_objects(rows, list(reversed(rows)), "test"), 2)
        with self.assertRaisesRegex(ValueError, "canonical record mismatch"):
            compare_by_document(rows, [{"document_id": "a", "value": 99}, rows[1]], "test")

    def test_manifest_hash_and_output_boundary_are_enforced(self):
        reader = ReleaseReader(self.root)
        self.assertEqual(len(reader.read("support/raw_news/20260101.json")), 1)
        with self.assertRaisesRegex(ValueError, "escapes root"):
            reader.read("../outside.json")
        self._add("support/raw_news/20260101.json", [{"record_id": "tampered"}])
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            reader.read("support/raw_news/20260101.json")
        with self.assertRaisesRegex(ValueError, "outside the release"):
            write_output(self.root / "inside", self.root, {}, {})

    def test_optional_output_writes_only_separate_directory(self):
        manifest_before = (self.root / "manifest.json").read_bytes()
        target = Path(self.temp.name) / "independent-rebuild"
        write_output(target, self.root, {"status": "match"}, {
            "published": {"structured_event": [self.public_record]},
        })
        self.assertEqual(json.loads((target / "report.json").read_text(encoding="utf8"))["status"], "match")
        self.assertEqual(json.loads((target / "published/structured_event.json").read_text(encoding="utf8")), [self.public_record])
        self.assertEqual((self.root / "manifest.json").read_bytes(), manifest_before)


if __name__ == "__main__":
    unittest.main()
