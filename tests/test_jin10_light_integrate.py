"""Mechanical integration invariants; synthetic fixtures, never extraction tests."""
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

SPEC = importlib.util.spec_from_file_location("jin10_light_integrate", Path(__file__).resolve().parents[1] / "tools/jin10_light_integrate.py")
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def source(number, published, action="act_confirmed", text="原文数字为10。", value=10, available="2026-10-19T01:00:00Z"):
    return {
        "record_id": f"structured_{number}",
        "source_document": {"record_id": f"source_{number}", "document_id": f"document_{number}"},
        "document_meta": {"published_at": published},
        "availability": {"known_from": published, "available_at": available},
        "events": [{"event_id": f"event_{number}", "economic_action_id": action,
                    "taxonomy": {"event_family": "test", "event_type": "test", "event_subtype": "test"},
                    "participants": [{"role": "subject", "mention": "测试主体", "entity_id": "entity_test"}],
                    "action": {"description": text},
                    "quantitative_evidence": [{"metric": "test", "measurement": {"value": value}}],
                    "event_status": {"assertion_type": "statement", "status": "reported"},
                    "time": {"known_from": published, "available_at": available}}],
    }


class IntegrationTests(unittest.TestCase):
    def test_noon_boundary(self):
        self.assertEqual(MODULE.noon_window("2026-10-15T03:59:59Z"), "20261015")
        self.assertEqual(MODULE.noon_window("2026-10-15T04:00:00Z"), "20261016")
        self.assertEqual(MODULE.noon_window("2026-10-15T12:00:00+08:00"), "20261016")

    def test_confirmed_group_moves_to_latest_window_without_reconciling_numbers(self):
        early = source(1, "2026-10-15T03:59:59Z")
        later = source(2, "2026-10-15T04:00:00Z", text="后续原文数字为12。", value=12, available="2026-10-19T02:00:00Z")
        repeated = source(3, "2026-10-15T04:01:00Z", text=later["events"][0]["action"]["description"], value=12)
        docs, summary = MODULE.integrate([repeated, later, early])
        self.assertEqual(len(docs), 1)
        doc = docs[0]
        self.assertEqual(doc["delivery_window"], "20261016")
        self.assertEqual(doc["body"], "原文数字为10。\n\n后续原文数字为12。")
        self.assertEqual([s["source_record_id"] for s in doc["sources"]], ["source_1", "source_2", "source_3"])
        self.assertEqual(len(doc["statements"][1]["source_event_refs"]), 2)
        self.assertEqual([m["value"]["measurement"]["value"] for m in doc["quantitative_evidence"]], [10, 12])
        self.assertEqual(len(doc["quantitative_evidence"][1]["source_event_refs"]), 2)
        self.assertEqual(doc["availability"], {"known_from": "2026-10-15T04:01:00Z", "available_at": "2026-10-19T02:00:00Z"})
        self.assertEqual(summary["confirmed_shared_action_groups"], 1)
        self.assertFalse(doc["is_rc1_source_document"])

    def test_unconfirmed_same_text_time_and_missing_ids_stay_separate(self):
        records = [source(1, "2026-10-15T03:00:00Z", action="act_one"),
                   source(2, "2026-10-15T03:00:00Z", action="act_two"),
                   source(3, "2026-10-15T03:00:00Z", action=None),
                   source(4, "2026-10-15T03:00:00Z", action=None)]
        docs, summary = MODULE.integrate(records)
        self.assertEqual(len(docs), 4)
        self.assertEqual(summary["confirmed_shared_action_groups"], 0)
        self.assertEqual(summary["unlinked_singleton_documents"], 2)

    def test_exact_duplicate_event_is_not_emitted_twice(self):
        record = source(1, "2026-10-15T03:00:00Z")
        docs, summary = MODULE.integrate([record, copy.deepcopy(record)])
        self.assertEqual(summary["source_events"], 1)
        self.assertEqual(len(docs[0]["source_event_refs"]), 1)
        changed = copy.deepcopy(record)
        changed["events"][0]["action"]["description"] = "冲突副本。"
        with self.assertRaises(ValueError):
            MODULE.integrate([record, changed])

    def test_no_events_remain_outside_the_reading_view(self):
        record = source(1, "2026-10-15T03:00:00Z")
        record["events"] = []
        docs, summary = MODULE.integrate([record])
        self.assertEqual(docs, [])
        self.assertEqual(summary["input_records_without_events"], 1)

    def test_missing_timezone_and_early_availability_are_rejected(self):
        with self.assertRaises(ValueError):
            MODULE.noon_window("2026-10-15T12:00:00")
        with self.assertRaises(ValueError):
            MODULE.integrate([source(1, "2026-10-15T03:00:00Z", available="2026-10-14T03:00:00Z")])

    def test_build_keeps_earlier_window_empty_after_later_source_arrives(self):
        with tempfile.TemporaryDirectory() as directory:
            delivery = Path(directory)
            output = delivery / "integrated_events"
            early = source(1, "2026-10-15T03:59:59Z")
            later = source(2, "2026-10-15T04:00:00Z", text="后文。")
            first_file = delivery / "structured_event_20261015_v2.json"
            first_file.write_text(json.dumps([early]), encoding="utf-8")
            (delivery / "manifest.json").write_text(json.dumps({"status": "complete", "pending_sources": 0}), encoding="utf-8")
            MODULE.build(delivery, output)
            self.assertEqual(len(json.loads((output / "event_documents_20261015_v2.json").read_text(encoding="utf-8"))), 1)
            (delivery / "structured_event_20261016_v2.json").write_text(json.dumps([later]), encoding="utf-8")
            manifest = MODULE.build(delivery, output)
            self.assertEqual(json.loads((output / "event_documents_20261015_v2.json").read_text(encoding="utf-8")), [])
            current = json.loads((output / "event_documents_20261016_v2.json").read_text(encoding="utf-8"))
            self.assertEqual(len(current), 1)
            self.assertEqual(current[0]["source_count"], 2)
            self.assertEqual(manifest["delivery_input_status"], "complete")
            self.assertEqual(manifest["delivery_pending_sources"], 0)
            self.assertEqual(len(json.loads((output / "integration_examples.json").read_text(encoding="utf-8"))), 1)


if __name__ == "__main__":
    unittest.main()
