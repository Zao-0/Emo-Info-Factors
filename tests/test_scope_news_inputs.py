import json
from pathlib import Path

import pytest

from tools.scope_news.inputs import load_demo


@pytest.fixture(scope="module")
def sample():
    root = Path(__file__).resolve().parents[1]
    if not (root / "data/news/normalized_v1/news_records.jsonl.gz").exists():
        pytest.skip("bounded real-news validation needs the locally retained archive")
    raw, facts = load_demo(root)
    return {r["news_id"]: r for r in raw}, facts


def test_real_text_and_event_refs(sample):
    rows, facts = sample
    assert 50 <= len(rows) <= 100
    assert {r["source"] for r in rows.values()} == {"cls", "jin10"}
    linked = [r for r in rows.values() if r["provenance"]["structured_event_refs"]]
    assert {r["source"] for r in linked} == {"cls", "jin10"}
    root = Path(__file__).resolve().parents[1]
    evidence = linked[0]["provenance"]["structured_event_refs"][0]
    event = json.loads((root / evidence["source_file"]).read_text("utf-8-sig"))[evidence["array_index"]]
    assert event["document_id"] == evidence["event_document_id"]
    for f in facts:
        for s in f["spans"]:
            raw = rows[s["news_id"]]
            assert raw["full_text"][s["start"]:s["end"]] == s["quote"]
            assert raw["content_hash"] == s["content_hash"]


def test_real_subjects_and_duplicate_reports(sample):
    rows, facts = sample
    by_key = {f["fact_key"]: f for f in facts}
    assert len(by_key) == len(facts)
    pair = by_key["oct_wealth_balance"]
    assert pair["level_hint"] == "industry_l1" and pair["target_labels"] == ["银行"]
    assert {rows[s["news_id"]]["source"] for s in pair["spans"]} == {"jin10", "cls"}
    assert [s["relation"] for s in pair["spans"]] == ["primary", "same_fact"]
    assert by_key["huawei_starmarks"]["level_hint"] is None
    assert by_key["159915_nov10_inflow"]["level_hint"] is None
    assert by_key["jinqi_established"]["target_labels"] == ["金固股份", "上纬新材"]
    assert by_key["beijing_robot_service"]["event_key"] == by_key["beijing_robot_target"]["event_key"]
    for fact_key, explicit in [("doc_cls_detail_2483713/full_text/0", "300878.SZ"),
                               ("doc_cls_detail_2329318/full_text/0", "688809.SH")]:
        fact = by_key[fact_key]
        assert fact["target_labels"] == [explicit]
        assert any(explicit in s["quote"] for s in fact["spans"])
    # Same date's retained articles contain no explicit name/code pair.
    assert by_key["doc_cls_detail_2328310/full_text/0"]["target_labels"] == ["炬芯科技"]
