"""Synthetic articles, including duplicates, multi-event reports, and later corrections."""
from datetime import datetime
import hashlib

import pytest

from tools.scope_news.processor import NewsProcessor, StructuredNewsStore


SESSIONS = ["2026-11-12", "2026-11-13", "2026-11-16", "2026-11-17", "2026-11-18"]


class ReviewedMapper:
    """Treat the labels in these authored facts as pre-resolved fixture IDs."""

    entity_rows = []

    def resolve(self, fact, day):
        level = fact["level_hint"]
        ids = fact["target_labels"]
        return dict(scope_level=level, scope_targets=ids,
                    mentioned_entity_ids=[], mentioned_stock_ids=ids if level == "stock" else [],
                    mentioned_etf_ids=[], candidates=[], reason="reviewed fixture",
                    evidence_level="verified")

    def relevant_etfs(self, fact, resolution, day):
        return []


def article(number, source, full_text, published, observed):
    return dict(news_id=f"{source}:{number}", source=source, full_text=full_text, title=f"人工样本{number}",
                published_at=published, first_seen_at=observed,
                content_hash=hashlib.sha256(full_text.encode()).hexdigest(),
                source_file="synthetic_fixture", provenance="synthetic_test")


def span(article, quotation):
    start = article["full_text"].index(quotation)
    return dict(news_id=article["news_id"], start=start, end=start+len(quotation), quote=quotation)


def claim(event, key, summary, level, targets, spans, **updates):
    return dict(dict(event_key=event, fact_key=key, summary=summary, level_hint=level, target_labels=targets,
                     spans=spans, dimensions=None, confidence=1., status="confirmed", source="authored_test"),
                **updates)


def at(day, clock):
    return f"2026-11-{day}T{clock}:00+08:00"


def process(records, facts):
    return NewsProcessor(ReviewedMapper(), SESSIONS).process(records, facts)


def test_multiple_events_discontinuous_evidence_and_cross_wire_reposts():
    main = article(1, "cls", "甲、乙公司签署协议。\n汽车产业获政策支持。\n该协议为期三年。",
                   at(13,"10:00"), at(13,"10:01"))
    duplicate = article(2, "jin10", main["full_text"], at(13,"10:05"), at(13,"10:06"))
    update = article(3, "jin10", "甲、乙公布了履约保证金。", at(13,"14:00"), at(13,"14:01"))
    quote = "甲、乙公司签署协议。"
    term = "该协议为期三年。"
    policy = "汽车产业获政策支持。"
    events = [claim("agreement", "term", quote+term, "stock", ["s1","s2"],
                    [span(main, quote), span(main, term), span(duplicate, quote), span(duplicate, term)]),
              claim("policy", "funding", policy, "industry_l1", ["auto"], [span(main, policy), span(duplicate, policy)]),
              claim("agreement", "deposit", update["full_text"], "stock", ["s1","s2"], [span(update,update["full_text"])])]
    documents = [main, duplicate, update]
    result = process(documents, events)
    assert len(result["news_records"]) == 3
    assert len(result["news_units"]) == 3 and len(result["news_clusters"]) == 2
    by_summary = {r["unit_summary"]: r for r in result["news_units"]}
    agreement, policy_unit = by_summary[quote+term], by_summary[policy]
    assert agreement["scope_level"] == "stock" and set(agreement["scope_targets"]) == {"s1", "s2"}
    assert policy_unit["scope_level"] == "industry_l1" and policy_unit["scope_targets"] == ["auto"]
    assert agreement["cluster_id"] == by_summary[update["full_text"]]["cluster_id"] != policy_unit["cluster_id"]
    assert set(agreement["evidence_news_ids"]) == {main["news_id"], duplicate["news_id"]}
    texts = {r["news_id"]: r["full_text"] for r in documents}
    for unit in result["news_units"]:
        for s in unit["evidence_spans"]:
            assert texts[s["news_id"]][s["start"]:s["end"]] == s["quote"]
    replay = process(documents, events)
    assert [r["unit_id"] for r in replay["news_units"]] == [r["unit_id"] for r in result["news_units"]]


def test_rumor_denial_and_amended_statement_are_separate_versions():
    statuses = [("初步传闻", "rumor", "rumor"), ("公司已辟谣", "refuted", "refutation"),
                ("公司公布方案", "confirmed", "original"), ("公司修改方案", "changed", "statement_change")]
    records, facts = [], []
    for i, (text, status, correction) in enumerate(statuses):
        day, time = (13 if i < 2 else 16), ("09:00" if i % 2 == 0 else "14:00")
        record = article(i, "cls", text, at(day,time), at(day,time))
        records.append(record)
        edges = {"supersedes_fact_key": str(i-1)} if i % 2 else {}
        facts.append(claim(f"event_{i//2}", str(i), text, "stock", ["s1"], [span(record,text)],
                           status=status, correction_status=correction, **edges))
    result = process(records, facts)
    assert len(result["news_clusters"]) == 2
    units = {u["unit_summary"]: u for u in result["news_units"]}
    for old, new in [(statuses[0],statuses[1]), (statuses[2],statuses[3])]:
        earlier, later = units[old[0]], units[new[0]]
        assert earlier["cluster_id"] == later["cluster_id"]
        assert later["supersedes_unit_id"] == earlier["unit_id"]
        assert later["event_version"] > earlier["event_version"]
        assert later["correction_status"] != earlier["correction_status"]


def test_strict_noon_weekend_and_research_only_visibility(tmp_path):
    # Friday before noon, published early but observed exactly at noon, Saturday,
    # and historical data for which only a publication time exists.
    clocks = [(13, "11:59", 13, "11:59"), (13, "09:00", 13, "12:00"),
              (14, "09:00", 14, "09:01"), (13, "10:00", None, None)]
    records, facts = [], []
    for i,(pd,pt,sd,st) in enumerate(clocks):
        text = f"人工宏观事件{i}"
        doc = article(i, "cls", text, at(pd,pt), at(sd,st) if sd else None)
        records.append(doc)
        facts.append(claim(f"e{i}", "fact", text, "market", ["CN_A"], [span(doc,text)]))
    result = process(records, facts)
    units = {u["unit_summary"]: u for u in result["news_units"]}
    assert [str(units[r["full_text"]]["effective_trade_date"]) for r in records] == [
        "2026-11-13","2026-11-16","2026-11-16","2026-11-13"]
    store = StructuredNewsStore(tmp_path)
    store.write(result)
    assert len(store.read("news_units")) == 4
    friday = datetime.fromisoformat(at(13, "12:00"))
    assert store.available_units(friday) == []  # Offline structure did not exist then.
    pool = {r["unit_summary"] for r in store.available_units(friday, allow_legacy_reconstruction=True)}
    assert pool == {records[0]["full_text"]}
    research = {r["unit_summary"] for r in store.available_units(friday, allow_publication_proxy=True,
                                                                allow_legacy_reconstruction=True)}
    assert research == {records[0]["full_text"], records[3]["full_text"]}


def test_reject_misaligned_evidence_before_store():
    doc = article(1, "cls", "行业政策。", at(13,"11:59"), at(13,"11:59"))
    bad = {"news_id": doc["news_id"], "start": 0, "end": 1, "quote": "未经证实"}
    with pytest.raises(ValueError):
        process([doc], [claim("e", "f", "行业政策。", "industry_l2", ["test"], [bad])])


def test_later_evidence_needed_to_complete_the_same_assertion(tmp_path):
    before = article(1, "cls", "甲公司计划扩产。", at(13,"09:00"), at(13,"09:01"))
    later = article(2, "jin10", "该扩产规模为20%。", at(13,"14:00"), at(13,"14:01"))
    r = claim("project", "size", "甲公司计划扩产20%。", "stock", ["s1"],
              [span(before, before["full_text"]), span(later, later["full_text"])])
    result = process([before,later],[r])
    unit = result["news_units"][0]
    assert str(unit["effective_trade_date"]) == "2026-11-16"
    store = StructuredNewsStore(tmp_path)
    store.write(result)
    assert store.available_units(datetime.fromisoformat(at(13,"12:00"))) == []
    assert [row["unit_id"] for row in store.available_units(datetime.fromisoformat(at(16,"12:00")),
                                                          allow_legacy_reconstruction=True)] == [unit["unit_id"]]


def test_typed_events_with_verified_original_spans_and_no_guessed_scope():
    from tools.scope_news.events import typed_event_facts

    doc = article(3, "jin10", "甲公司公布了新药研发计划。", at(13,"10:00"), at(13,"10:01"))
    text = doc["full_text"]
    ev = dict(economic_action_id="upstream_action", event_id="upstream_event", participants=[
        dict(role="subject",mention="甲公司",provenance={"evidence_ids":["q"]}),
        dict(role="related",mention="乙公司",provenance={"evidence_ids":[]})],
        action=dict(description=text,provenance={"evidence_ids":["q"]}), taxonomy={"event_type":"research_action"},
        event_status={"status":"planned"}, evidence=[dict(evidence_id="q", document={"document_id":doc["news_id"]},
            content_sha256=doc["content_hash"], quote=text, locator=dict(start_char=0,end_char=len(text)))])
    events = [ev, dict(ev, event_id="bad",action=dict(description="错误",provenance={"evidence_ids":["missing"]}))]
    facts, pending = typed_event_facts([doc],[dict(document_id=doc["news_id"],events=events)],"typed.json")
    assert len(facts) == len(pending) == 1
    assert facts[0]["target_labels"] == ["甲公司"] and facts[0]["event_key"] == "upstream_action"
    assert facts[0]["source"] == "typed.json#upstream_event" and facts[0]["status"] == "planned"
    assert pending[0]["event_ids"] == ["bad"]
