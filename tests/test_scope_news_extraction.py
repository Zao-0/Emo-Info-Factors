from copy import deepcopy
import json
from pathlib import Path

import pytest

from tools.news_comparison.inputs import digest
from tools.scope_news.extraction import extract_batch


def _doc(key, text, source="cls"):
    return dict(news_id=key, source=source, published_at="2026-11-12T09:01:00+08:00",
                title=None, full_text=text, content_hash=digest(text))


def _fact(key, status, key_quote):
    return dict(event_key="plant", fact_key=key, summary=key_quote, level_hint="stock",
                target_labels=["甲公司", "乙公司"], status=status, reason="双方联合声明",
                spans=[dict(news_id=key, quote=key_quote)], confidence=.75, dimensions=None)


def test_joint_corrections_and_deterministic_replay(tmp_path):
    text = "据传甲公司与乙公司将关闭合资工厂。"
    denial = "甲公司与乙公司否认关闭合资工厂。"
    docs = [_doc("r", text), _doc("copy", text, "jin10"), _doc("d", denial), _doc("x", "周末快乐。")]
    rumor = _fact("r", "rumor", text)
    rumor["spans"].append(dict(news_id="copy", quote=text, relation="same_fact"))
    refuted = dict(_fact("d", "refuted", denial), supersedes_fact_key="r", correction_status="refutation")
    response = dict(facts=[rumor, refuted],
                    without_facts=[dict(news_id="x", disposition="boring", reason="仅有问候")])
    def annotated(prompt):
        assert text in prompt and denial in prompt
        return response
    annotated_docs, facts = extract_batch(docs, backend=annotated, cache_dir=tmp_path, backend_id="test/v1")
    assert annotated_docs[-1]["boring"]
    assert facts[0]["event_key"] == facts[1]["event_key"] and facts[1]["supersedes_fact_key"] == "r"
    assert facts[0]["target_labels"] == ["甲公司", "乙公司"] and len(facts[0]["spans"]) == 2
    assert extract_batch(docs[::-1], cache_dir=tmp_path, backend_id="test/v1")[1] == facts
    with pytest.raises(FileNotFoundError):
        extract_batch(docs, cache_dir=tmp_path, backend_id="another/version")
    with pytest.raises(ValueError, match="cyclic"):
        bad = deepcopy(response)
        bad["facts"][1]["supersedes_fact_key"] = "d"
        extract_batch(docs, backend=lambda _: bad)


@pytest.mark.parametrize("patch", [dict(news_id="unknown"), dict(quote="篡改引文"), dict(start=111)])
def test_reject_unverifiable_evidence(patch):
    text = "甲公司与乙公司联合建厂。"
    fact = _fact("a", "confirmed", text)
    fact["spans"][0].update(patch)
    with pytest.raises(ValueError, match="original|offset"):
        extract_batch([_doc("a", text)], backend=lambda _: dict(facts=[fact], without_facts=[]))


def test_replay_real_source_with_archived_semantic_evidence():
    """Exercise the batch contract with original evidence from a prior model run."""
    root = Path(__file__).resolve().parents[1] / "data/news/comparison_v1"
    if not (root / "selected_records.json").exists():
        pytest.skip("original CLS/Jin10 comparison corpus not installed")
    sample = json.loads((root / "selected_records.json").read_text(encoding="utf8"))
    by_id = sample if isinstance(sample, dict) else {r["news_id"]: r for r in sample}
    archive = json.loads((root / "graph_reviewed/information_units.json").read_text(encoding="utf8"))
    u = next(row for row in archive if row["unit_id"] == "doc_cls_detail_2483071/full_text/0")
    spans = [dict(news_id=s["news_id"], start=s["start"], quote=s["quote"],
                  relation=s.get("relation", "primary")) for s in u["source_evidence"]]
    response = dict(facts=[dict(event_key=u["cluster_id"], fact_key=u["unit_id"],
                        summary=u["unit_description"], level_hint="market", target_labels=["中国A股"],
                        reason="国家统计局全国固定资产投资统计", dimensions=u["information_dimensions"],
                        status="confirmed", confidence=u["extraction_confidence"], spans=spans)],
                    without_facts=[])
    docs = [by_id[i] for i in sorted({s["news_id"] for s in spans})]
    _, facts = extract_batch(docs, backend=lambda _: response)
    assert len(docs) == 2 and len(facts) == 1
    assert len(facts[0]["spans"]) == 2
