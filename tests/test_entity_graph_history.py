from workspace_paths import workspace_path
import json
from copy import deepcopy
from pathlib import Path
import sqlite3
import tempfile
import unittest

from entity_graph.store import GraphStore, GraphError, economic_active, load_bundle
from schema_validation.validate import ROOT


def entity(identity="ent_test_company", known="2023-12-01T00:00:00Z", recorded="2026-09-22T00:00:00Z"):
    r = json.loads((workspace_path('examples/valid/entity.huawei.json', root=ROOT)).read_text(encoding="utf-8"))
    r.update(entity_id=identity, record_id="rec_" + identity + "_one", recorded_at=recorded)
    r["temporal"] = {"valid_from": None, "valid_to": None, "known_from": known, "available_at": recorded}
    for p in [r["provenance"], r["profile"]["provenance"], r["profile"]["description"]["provenance"]]:
        p["external_sources"][0].update(known_from=known, retrieved_at=recorded)
    return r


def revision(r, known="2024-04-01T00:00:00Z"):
    n = deepcopy(r)
    n.update(record_id=r["record_id"] + "_rev", supersedes_record_id=r["record_id"], recorded_at="2026-09-22T00:00:01Z")
    n["temporal"].update(known_from=known, available_at=n["recorded_at"])
    return n


class HistoryStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = GraphStore(Path(self.tmp.name) / "graph.sqlite")

    def tearDown(self):
        self.store.close(); self.tmp.cleanup()

    def add(self, r):
        with self.store.transaction(): self.store.append("entity", r)

    def test_future_public_disclosure_excluded(self):
        self.add(entity(known="2024-03-20T00:00:00Z"))
        self.assertEqual(self.store.select("entity", known_at="2024-01-01T00:00:00Z"), [])

    def test_known_at_boundary_is_inclusive(self):
        self.add(entity())
        self.assertEqual(len(self.store.select("entity", known_at="2023-12-01T00:00:00Z")), 1)

    def test_operational_backfill_not_available_in_past(self):
        self.add(entity())
        self.assertEqual(self.store.select("entity", known_at="2024-01-01T00:00:00Z", mode="operational_replay"), [])

    def test_late_correction_does_not_rewrite_prior_knowledge(self):
        r = entity(); n = revision(r)
        n["canonical_name"] = "Corrected public name"
        self.add(r); self.add(n)
        self.assertEqual(self.store.select("entity", known_at="2024-03-31T23:59:59Z")[0]["record_id"], r["record_id"])
        self.assertEqual(self.store.select("entity", known_at="2024-04-02T00:00:00Z")[0]["record_id"], n["record_id"])

    def test_expiration_does_not_resurrect_old_record(self):
        r = entity(); n = revision(r)
        n["temporal"]["valid_to"] = {"precision": "date", "value": "2024-05-01"}
        self.add(r); self.add(n)
        self.assertEqual(self.store.select("entity", known_at="2024-06-01T00:00:00Z"), [])

    def test_economic_time_and_knowledge_time_independent(self):
        r = entity(); n = revision(r)
        n["temporal"]["valid_to"] = {"precision": "date", "value": "2024-05-01"}
        self.add(r); self.add(n)
        self.assertEqual(len(self.store.select("entity", known_at="2024-06-01T00:00:00Z", valid_at="2024-04-15T00:00:00Z")), 1)

    def test_valid_interval_half_open(self):
        r = entity(); r["temporal"]["valid_to"] = {"precision": "date", "value": "2024-01-01"}
        self.assertFalse(economic_active(r, "2024-01-01T00:00:00Z"))

    def test_future_effective_record_excluded(self):
        r = entity(); r["temporal"]["valid_from"] = {"precision": "date", "value": "2024-05-01"}
        self.add(r)
        self.assertEqual(self.store.select("entity", known_at="2024-01-01T00:00:00Z"), [])

    def test_unknown_valid_start_does_not_bypass_known_time(self):
        r = entity(known="2025-01-01T00:00:00Z"); self.add(r)
        self.assertEqual(self.store.select("entity", known_at="2024-01-01T00:00:00Z"), [])

    def test_destructive_record_rewrite_rejected(self):
        r = entity(); self.add(r); n = deepcopy(r); n["canonical_name"] = "changed"
        with self.assertRaises(GraphError): self.add(n)

    def test_sql_mutations_rejected(self):
        self.add(entity())
        with self.assertRaises(sqlite3.IntegrityError): self.store.db.execute("DELETE FROM records")
        with self.assertRaises(sqlite3.IntegrityError): self.store.db.execute("UPDATE records SET known_from='2020-01-01T00:00:00Z'")

    def test_missing_supersession_rejected(self):
        r = entity(); self.add(r); n = deepcopy(r); n["record_id"] += "_other"
        with self.assertRaises(GraphError): self.add(n)

    def test_forked_revision_rejected(self):
        r = entity(); self.add(r); self.add(revision(r)); n = revision(r); n["record_id"] += "_fork"
        with self.assertRaises(GraphError): self.add(n)

    def test_historical_manifest_immutable_after_late_correction(self):
        r = entity(); self.add(r)
        args = dict(quarter="2024Q1", knowledge_cutoff="2023-12-31T23:59:59Z", first_decision_cutoff="2024-01-02T15:59:59Z", release_id="test", recorded_at="2026-09-22T01:00:00Z", registry_versions=r["registry_versions"])
        original = self.store.freeze(**args)
        self.add(revision(r))
        self.assertEqual(self.store.freeze(**args), original)

    def test_same_release_changed_membership_rejected(self):
        r = entity(); self.add(r)
        args = dict(quarter="2024Q1", knowledge_cutoff="2023-12-31T23:59:59Z", first_decision_cutoff="2024-01-02T15:59:59Z", release_id="test", recorded_at="2026-09-22T01:00:00Z", registry_versions=r["registry_versions"])
        self.store.freeze(**args); self.add(entity("ent_second_company"))
        with self.assertRaises(GraphError): self.store.freeze(**args)

    def test_bundle_export_deterministic_and_closed_format(self):
        self.add(entity()); path = Path(self.tmp.name) / "bundle.jsonl"
        self.assertEqual(self.store.export_bundle(path), self.store.export_bundle(path))
        self.assertEqual(len(list(load_bundle(path))), 1)

    def test_direct_entity_lookup(self):
        r = entity(); self.add(r)
        result = self.store.get_entity(r["entity_id"], valid_at="2024-01-02T00:00:00Z", known_at="2024-01-02T00:00:00Z")
        self.assertEqual(result["record_id"], r["record_id"])


if __name__ == "__main__": unittest.main()
