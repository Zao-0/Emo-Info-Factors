"""Native observations from reviewed public texts, with separately typed membership links."""
import hashlib
import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from tools.scope_news.processor import effective_session, stamp


@dataclass(frozen=True)
class Example:
    publication_day: str
    document: str
    target: str
    scope: str
    member_lookup: str
    metric: str
    value: float
    unit: str
    period: str
    evidence: str


# The designated fact is checked against the original body on every build.
# Subject identity (province, product, or theme named by the wire) is preserved.
EXAMPLES = (
    Example("20261028", "2517382", "theme:CN:算力租赁", "board", "概念/886050",
            "THEME_UP_MOVE_REPORTED", 1, "indicator", "2026-10-28 morning",
            "早盘算力租赁概念震荡拉升，润建股份、直真科技涨停"),
    Example("20261119", "2538549", "theme:CN:光刻胶", "board", "概念/885864",
            "THEME_UP_MOVE_REPORTED", 1, "indicator", "2026-11-19 morning",
            "早盘光刻胶概念逆势拉升，格林达、红宝丽直线涨停"),
    Example("20261120", "2539712", "theme:CN:PCB", "board", "概念/885959",
            "THEME_UP_MOVE_REPORTED", 1, "indicator", "2026-11-20 morning",
            "PCB概念盘中再度拉升，超声电子、澳弘电子涨停"),
    Example("20261123", "2541201", "theme:CN:人形机器人", "board", "概念/886069",
            "THEME_UP_MOVE_REPORTED", 1, "indicator", "2026-11-23 morning",
            "人形机器人概念震荡拉升，宁波东力涨停"),
    Example("20261123", "2541240", "theme:CN:人形机器人", "board", "概念/886069",
            "THEME_UP_MOVE_REPORTED", 1, "indicator", "2026-11-23 morning",
            "人形机器人概念持续拉升，十余只成分股涨停"),
    Example("20261118", "2537483", "CN-HA", "region", "地域/882013",
            "REGION_INDUSTRIAL_VALUE_ADDED_YOY", 9.3, "pct", "2026-10",
            "10月份，规模以上工业增加值同比增长9.3%"),
    Example("20261118", "2537486", "CN-HA", "region", "地域/882013",
            "REGION_RETAIL_SALES_GROWTH", 2.9, "pct", "2026-10",
            "10月份，社会消费品零售总额2751.08亿元，增长2.9%"),
    Example("20261118", "2537550", "指数/000688", "index", "指数/000688",
            "CASH_INDEX_MIDDAY_RETURN", 0.48, "pct", "2026-11-18 morning",
            "科创50指数冲高回落涨0.48%"),
)


@dataclass
class SharedDemo:
    observations: list
    links: list
    strict_links: list
    days: list

    def write(self, out):
        out = Path(out)
        out.mkdir(exist_ok=True, parents=True)
        string_fields = ("trade_date observation_id native_scope native_target_id lookup_type lookup_id "
                         "lookup_basis metric unit measurement_period first_evidence_available_at "
                         "last_evidence_available_at evidence_json membership_coverage "
                         "research_membership_evidence_json strict_membership_evidence_json").split()
        observations = pa.schema([(f, pa.string()) for f in string_fields] + [
            ("value", pa.float64()), ("source_count", pa.int64()),
            ("research_member_count", pa.int64()), ("strict_member_count", pa.int64())])
        links = pa.schema([(f, pa.string()) for f in (
            "trade_date observation_id native_target_id lookup_type lookup_id stock_id symbol relation_type "
            "membership_mode membership_basis membership_scope_id membership_version membership_effective_date "
            "membership_available_at membership_source membership_source_family membership_coverage"
        ).split()] + [("membership_age_days", pa.int64()), ("strict_at_noon", pa.bool_())])
        pq.write_table(pa.Table.from_pylist(self.observations, schema=observations),
                       out / "shared_scope_observations.parquet", compression="zstd")
        pq.write_table(pa.Table.from_pylist(self.links, schema=links),
                       out / "shared_scope_stock_links.parquet", compression="zstd")
        pq.write_table(pa.Table.from_pylist(self.strict_links, schema=links),
                       out / "shared_scope_strict_stock_links.parquet", compression="zstd")
        counts = Counter(r["native_scope"] for r in self.observations)
        coverage = dict(sample="fixed reviewed CLS cases, incomplete source coverage", days=self.days,
            observations=len(self.observations), source_documents=len({e["document_id"] for row in self.observations
                for e in json.loads(row["evidence_json"])}), observations_by_scope=dict(counts),
            research_stock_links=len(self.links), strict_at_noon_stock_links=len(self.strict_links),
            research_membership_bases=dict(Counter(r["membership_basis"] for r in self.links)),
            strict_membership_bases=dict(Counter(r["membership_basis"] for r in self.strict_links)),
            clock="first session noon after max(publication, first receipt). Retrospective interpretation of then-visible source.",
            source_count_definition="Number of supporting documents, including same-source updates. No increment to the thematic indicator.",
            aggregation="Theme indicator=1 when this selected evidence reports an upward price move in the named theme. No return, emotional tone, economic impact or population claim is inferred. Units/periods of numerical metrics retained.",
            linkage="THS names select concept or regional baskets for retrieval. Cash-index observations use the publisher's dated constituent file on the decision day. Client versions remain effective under the reference policy. Each selected version records its age in calendar days.",
            files_by_mode={"reconstructed": "shared_scope_stock_links.parquet",
                           "strict": "shared_scope_strict_stock_links.parquet"},
            missing="No zero fill on unmatched days or unreviewed scopes.")
        (out / "shared_coverage.json").write_text(json.dumps(coverage, ensure_ascii=False, indent=2), "utf8")


def _membership_view(reference, day, scope, lookup, mode, stocks):
    selected = reference.membership_evidence(day, scope, lookup, mode=mode)
    active = set(reference.members(day, scope, lookup, mode=mode)) & stocks.keys()
    effective = selected.get("effective_date")
    age = (date.fromisoformat(day) - date.fromisoformat(effective)).days if effective else None
    if active and (age is None or age < 0 or not selected.get("source")):
        raise ValueError(f"Members lack dated source provenance: {mode} {lookup} {day}")
    available = selected.get("available_at")
    if active and mode == "strict" and (
            not available or stamp(available) >= stamp(day + "T12:00:00+08:00")):
        raise ValueError(f"Strict membership was unavailable at noon: {lookup} {day}")
    return active, dict(selected, age_days=age)


def build_shared(days, root, reference):
    root = Path(root)
    days = sorted(set(days))
    sessions = json.loads((root / "config/calendars/xshg-2019-2026.json").read_text("utf8"))["sessions"]
    inputs = {}
    groups = defaultdict(list)
    for spec in EXAMPLES:
        rel = f"data/raw_news/cls/tele_{spec.publication_day}.json"
        if rel not in inputs:
            inputs[rel] = {r["document_id"]: r for r in json.loads((root / rel).read_text("utf-8-sig"))}
        doc = inputs[rel]["doc_cls_detail_" + spec.document]
        loc = doc["body"].index(spec.evidence)
        published = stamp(doc["published_at_utc"])
        received = stamp(doc["first_received_at"])
        available = max(published, received)
        day = effective_session(available, sessions)
        if day not in days:
            continue
        evidence = dict(document_id=doc["document_id"], source_url=doc["source_url"], raw_path=rel,
                        field="body", start=loc, end=loc + len(spec.evidence), quote=spec.evidence,
                        body_sha256=hashlib.sha256(doc["body"].encode("utf8")).hexdigest(),
                        published_at=published.isoformat(), first_received_at=received.isoformat(),
                        available_at=available.isoformat())
        groups[day, spec.scope, spec.target, spec.member_lookup, spec.metric, spec.period].append((spec, evidence))
    rows, links, strict_links = [], [], []
    for (day, scope, target, lookup, metric, period), entries in sorted(groups.items()):
        spec = entries[0][0]
        if any((s.value, s.unit) != (spec.value, spec.unit) for s, _ in entries):
            raise ValueError("Conflicting readings need separate or versioned observations")
        evidence = sorted((e for _, e in entries), key=lambda e: e["available_at"])
        basis = "publisher_index_context" if scope == "index" else "same_name_ths_lookup_proxy"
        stocks = {s["stock_id"]: s["symbol"] for s in reference.stock_days(day)}
        research, research_ref = _membership_view(reference, day, scope, lookup, "reconstructed", stocks)
        strict, strict_ref = _membership_view(reference, day, scope, lookup, "strict", stocks)
        observation = f"{day}/{target}/{metric}/{period}"
        rows.append(dict(trade_date=day, observation_id=observation, native_target_id=target,
            native_scope="theme" if scope == "board" else scope, lookup_type=scope, lookup_id=lookup,
            lookup_basis=basis, metric=metric, value=spec.value, unit=spec.unit, measurement_period=period,
            first_evidence_available_at=evidence[0]["available_at"], last_evidence_available_at=evidence[-1]["available_at"],
            evidence_json=json.dumps(evidence, ensure_ascii=False), source_count=len(evidence),
            research_member_count=len(research), strict_member_count=len(strict),
            membership_coverage=research_ref["basis"],
            research_membership_evidence_json=json.dumps(research_ref, ensure_ascii=False),
            strict_membership_evidence_json=json.dumps(strict_ref, ensure_ascii=False)))
        for mode, members, ref, dest in (("reconstructed", research, research_ref, links),
                                         ("strict", strict, strict_ref, strict_links)):
            for sid in sorted(members):
                dest.append(dict(trade_date=day, observation_id=observation, native_target_id=target,
                    lookup_type=scope, lookup_id=lookup, stock_id=sid, symbol=stocks[sid],
                    relation_type=basis, strict_at_noon=sid in strict, membership_mode=mode,
                    membership_basis=ref["basis"], membership_scope_id=ref["scope_id"],
                    membership_version=ref.get("source_version"), membership_effective_date=ref["effective_date"],
                    membership_age_days=ref["age_days"], membership_available_at=ref.get("available_at"),
                    membership_source=ref.get("source"), membership_source_family=ref.get("source_family"),
                    membership_coverage=ref.get("coverage")))
    return SharedDemo(rows, links, strict_links, days)
