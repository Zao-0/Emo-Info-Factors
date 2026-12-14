from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import pyarrow.parquet as pq

from tools.info_factor_demo.shared import build_shared


ROOT = Path(__file__).resolve().parents[1]


class ReplayReference:
    def __init__(self, strict_clock="2026-11-20T19:15:25+08:00"):
        self.strict_clock = strict_clock

    def stock_days(self, day):
        return [dict(stock_id=sid, symbol=symbol) for sid, symbol in
                (("previous", "000001.SZ"), ("later", "000002.SZ"))]

    def members(self, day, scope, key, mode):
        if key != "概念/886069":
            return set()
        return {"previous"} if mode == "strict" else {"later"}

    def membership_evidence(self, day, scope, key, mode):
        if not self.members(day, scope, key, mode):
            return dict(scope_id=key, basis="no_admissible_membership")
        strict = mode == "strict"
        return dict(scope_id=key, basis="client_version_carried",
                    source_version="old" if strict else "new",
                    effective_date="2026-10-28" if strict else "2026-11-21",
                    available_at=self.strict_clock if strict else "2026-11-24T18:00:00+08:00",
                    source="archived client snapshot", coverage="complete")


class SharedMembershipTest(unittest.TestCase):
    def test_modes_keep_their_independent_constituents_and_clocks(self):
        demo = build_shared(["2026-11-23"], ROOT, ReplayReference())
        with TemporaryDirectory() as temp:
            demo.write(temp)
            path = Path(temp)
            research, = pq.read_table(path / "shared_scope_stock_links.parquet").to_pylist()
            strict, = pq.read_table(path / "shared_scope_strict_stock_links.parquet").to_pylist()
            self.assertEqual((research["stock_id"], research["membership_age_days"]), ("later", 2))
            self.assertFalse(research["strict_at_noon"])
            self.assertEqual((strict["stock_id"], strict["membership_version"]), ("previous", "old"))
            self.assertEqual(strict["membership_age_days"], (date(2026, 11, 23)-date(2026, 10, 28)).days)
            self.assertTrue(strict["strict_at_noon"])
            obs = pq.read_table(path / "shared_scope_observations.parquet").to_pylist()
            robot = next(r for r in obs if r["lookup_id"] == "概念/886069")
            self.assertEqual(robot["research_member_count"], robot["strict_member_count"])
            self.assertEqual(json.loads(robot["strict_membership_evidence_json"])["source_version"], "old")
            uncovered = next(r for r in obs if r["lookup_id"] == "概念/885959")
            self.assertEqual(json.loads(uncovered["research_membership_evidence_json"])["basis"],
                             "no_admissible_membership")
            counts = json.loads((path / "shared_coverage.json").read_text("utf8"))
            self.assertEqual(counts["strict_at_noon_stock_links"], 1)

    def test_at_noon_version_cannot_support_strict_links(self):
        with self.assertRaisesRegex(ValueError, "unavailable at noon"):
            build_shared(["2026-11-23"], ROOT, ReplayReference("2026-11-23T12:00:00+08:00"))
