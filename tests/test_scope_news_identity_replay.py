"""Regression evidence for identity, scoring and strict/retrospective cutoffs."""
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path

import pytest

from tools.news_comparison.inputs import DIMS, digest
from tools.scope_news.extraction import extract_batch
from tools.scope_news.processor import NewsProcessor, StructuredNewsStore, remap_evidence_refs
from test_news_scope_pipeline import ReviewedMapper, SESSIONS, article, claim, span, at


def run(records, facts, **kwargs):
    return NewsProcessor(ReviewedMapper(), SESSIONS, scorer=lambda f: f.get("dimensions"), reference_available_at=at(12, "08:00"),
                         reference_revision="test-reference", **kwargs).process(records, facts, completed_at=at(13, "10:30"))


def fact(doc, key="f", **extra):
    return claim("plant", key, doc["full_text"], "stock", ["甲公司"], [span(doc, doc["full_text"])],
                 dimensions={"BUSINESS_GROWTH": 1}, **extra)


def test_exact_repost_paraphrase_merge_preserves_aliases_and_is_order_independent():
    one = article(1, "cls", "甲公司公布扩产计划。", at(13, "09:00"), at(13, "09:01"))
    two = article(2, "jin10", one["full_text"], at(13, "09:10"), at(13, "09:11"))
    a, b = fact(one), fact(two, "copy")
    b.update(event_key="wire-b-event", summary="甲公司计划扩大产能。")
    left, right = run([one,two], [a,b]), run([two,one], [b,a])
    assert len(left["news_units"]) == len(left["news_clusters"]) == 1
    assert left == right
    unit = left["news_units"][0]
    assert len(unit["input_aliases"]) == len(unit["evidence_news_ids"]) == 2
    assert len(unit["summary_variants"]) == 2


def test_semantic_keys_merge_two_sources_and_survive_unrelated_batch_changes():
    one = article(1, "cls", "甲公司公布扩产计划。", at(13, "09:00"), at(13, "09:01"))
    two = article(2, "jin10", "甲公司将新增生产线。", at(13, "09:10"), at(13, "09:11"))
    a, b = fact(one), fact(two, "wire-b-key")
    for f in (a,b):
        f.update(canonical_event_key="甲公司/扩产/2026-11-13", canonical_fact_key="新增生产线")
    b["event_key"] = "wire-b-event"
    alone = run([one],[a])["news_units"][0]
    together = run([one,two],[b,a])["news_units"][0]
    assert alone["canonical_fact_id"] == together["canonical_fact_id"]
    assert alone["unit_id"] == together["unit_id"]
    assert len(together["evidence_news_ids"]) == 2


def test_two_explicit_distinct_assertions_in_one_paragraph_are_not_merged():
    doc=article(1,"cls","甲公司扩产并发布新产品。",at(13,"09:00"),at(13,"09:01"))
    first=fact(doc,"capacity",canonical_event_key="company-update",canonical_fact_key="capacity")
    second=fact(doc,"product",canonical_event_key="company-update",canonical_fact_key="product")
    second["summary"]="甲公司发布新产品。"
    assert len(run([doc],[first,second])["news_units"])==2


def test_split_metric_provenance_round_trips_without_dynamic_columns(tmp_path):
    doc=article(1,"cls","甲公司收入上升、净利润下降。",at(13,"09:00"),at(13,"09:01"))
    a=fact(doc,"revenue",distinct_assertion_key="revenue",source_fact_key="compound",
           source_audit_unit_id="audit-1",metric_observation={"metric":"revenue","actual":1.5,"period":"2026Q1"},
           metric_observations=[{"metric":"revenue","comparison":"year_on_year","actual":1.5}],
           issuer_expectation={"metric":"profit","direction":"lower","actual_outcome":False,"range":[1,2]})
    b=fact(doc,"profit",distinct_assertion_key="profit",source_fact_key="compound",
           source_audit_unit_id="audit-1",metric_observation={"metric":"profit","change":{"direction":"down","rate":None}})
    tables=run([doc],[a,b]); assert len(tables["news_units"])==2
    store=StructuredNewsStore(tmp_path); store.write(tables)
    rows=store.read("news_units")
    assert {r["source_fact_key"] for r in rows}=={"compound"}
    assert all(r["source_audit_unit_id"]=="audit-1" for r in rows)
    assert {r["metric_observation"]["metric"] for r in rows}=={"revenue","profit"}
    assert next(r for r in rows if r["metric_observations"])["metric_observations"][0]["actual"]==1.5
    assert next(r for r in rows if r["issuer_expectation"])["issuer_expectation"]["actual_outcome"] is False


def test_dedup_alias_can_be_superseded_and_changes_are_not_merged(tmp_path):
    docs = [article(i,"cls",text,at(13,clock),at(13,clock)) for i,text,clock in
            [(1,"甲公司计划扩产。","09:00"),(2,"甲公司计划扩产。","09:01"),
             (3,"甲公司更正扩产数字。","10:00"),(4,"甲公司决定取消扩产。","14:00")]]
    facts = [fact(docs[0],"original"), fact(docs[1],"duplicate"),
             fact(docs[2],"corrected", supersedes_fact_key="duplicate", correction_status="correction"),
             fact(docs[3],"changed", supersedes_fact_key="corrected", correction_status="stance_change")]
    facts[-1]["status"] = "changed"
    result = run(docs,facts[::-1])
    assert len(result["news_units"]) == 3
    units = {u["correction_status"]:u for u in result["news_units"]}
    assert units["correction"]["supersedes_unit_id"] == units["none"]["unit_id"]
    assert units["stance_change"]["supersedes_unit_id"] == units["correction"]["unit_id"]
    assert units["stance_change"]["revision"] == 3
    store=StructuredNewsStore(tmp_path); store.write(result)
    early=store.available_units(at(13,"12:00"),allow_legacy_reconstruction=True)
    late=store.available_units(at(16,"12:00"),allow_legacy_reconstruction=True)
    assert [r["unit_id"] for r in early] == [units["correction"]["unit_id"]]
    assert [r["unit_id"] for r in late] == [units["stance_change"]["unit_id"]]


def test_canonical_refutation_across_source_event_keys_keeps_old_version():
    a=article(1,"cls","据传甲公司关厂。",at(13,"09:00"),at(13,"09:01"))
    b=article(2,"jin10","甲公司否认关厂。",at(13,"10:00"),at(13,"10:01"))
    first=fact(a,canonical_event_key="plant-rumor",canonical_fact_key="rumor")
    first["status"]="rumor"
    denial=fact(b,canonical_event_key="plant-rumor",canonical_fact_key="denial",
                supersedes_canonical_fact_key="rumor",correction_status="refutation")
    denial.update(event_key="wire-b",status="refuted")
    units=run([a,b],[denial,first])["news_units"]
    assert len(units)==2 and len({r["cluster_id"] for r in units})==1
    assert next(r for r in units if r["status"]=="refuted")["supersedes_unit_id"]


@pytest.mark.parametrize("old_status,new_status,correction",[("confirmed","confirmed","correction"),
                                                            ("rumor","refuted","refutation")])
def test_superseded_unknown_assessment_stays_null(old_status,new_status,correction):
    a=article(1,"cls","甲公司发布未经确认的利润预估。",at(13,"09:00"),at(13,"09:01"))
    b=article(2,"jin10","甲公司更新此前利润声明。",at(13,"10:00"),at(13,"10:01"))
    first,second=fact(a,"old"),fact(b,"new",supersedes_fact_key="old",correction_status=correction)
    first.update(status=old_status,dimensions=None)
    second.update(status=new_status,dimensions={"PROFITABILITY":0})
    rows=run([a,b],[first,second])["news_units"]
    old=next(r for r in rows if r["status"]==old_status and not r["supersedes_unit_id"])
    assert old["dimension_values"]["PROFITABILITY"] is None
    assert old["assessed_dimension_values"]["PROFITABILITY"] is None
    assert not old["scoring_eligible"]


@pytest.mark.parametrize("field,value", [("dimensions",{"BUSINESS_GROWTH":-1}),
                                         ("level_hint","industry_l1"), ("etf_roles",{"x":"product_activity"})])
def test_conflicts_fail_identically_in_both_orders(field,value):
    doc=article(1,"cls","甲公司公布扩产计划。",at(13,"09:00"),at(13,"09:01"))
    a=fact(doc); b=deepcopy(a); b[field]=value
    for inputs in ([a,b],[b,a]):
        with pytest.raises(ValueError,match="Conflicting"):
            run([doc],inputs)


def test_quantitative_and_qualitative_share_scores_but_keep_additional_facts():
    a=article(1,"cls","甲公司收入增长。",at(13,"09:00"),at(13,"09:01"))
    b=article(2,"jin10","甲公司收入增长20%，创新产品实现量产。",at(13,"10:00"),at(13,"10:01"))
    qualitative=fact(a,"qualitative",score_group_key="revenue-growth",score_priority=1)
    quantitative=fact(b,"quantitative",score_group_key="revenue-growth",score_priority=2)
    quantitative["dimensions"]={"BUSINESS_GROWTH":1,"INNOVATION_PRODUCT":1}
    left=run([a,b],[qualitative,quantitative])["news_units"]
    right=run([b,a],[quantitative,qualitative])["news_units"]
    assert left==right and len(left)==2
    assert sum(u["dimension_values"]["BUSINESS_GROWTH"] for u in left)==1
    assert sum(u["dimension_values"]["INNOVATION_PRODUCT"] for u in left)==1
    assert all(len(u["related_fact_ids"])==1 for u in left)
    assert all(u["assessed_dimension_values"]["BUSINESS_GROWTH"]==1 for u in left)


class MentionMapper(ReviewedMapper):
    def resolve(self, fact, day):
        result=super().resolve(fact,day)
        text=" ".join(s["quote"] for s in fact["spans"])
        result.update(mentioned_entity_ids=[x for x in ("甲公司","乙公司") if x in text],
                      mentioned_stock_ids=[x for x in ("甲公司","乙公司") if x in text],
                      mentioned_etf_ids=["ETF-X"] if "ETF-X" in text else [],
                      candidates=["later-candidate"] if "乙公司" in text else [])
        return result
    def relevant_etfs(self,fact,resolution,day):
        return [dict(etf_id=e,role="incidental_mention") for e in resolution["mentioned_etf_ids"]]


def test_research_rebuilds_all_derived_fields_and_strict_requires_completion(tmp_path):
    a=article(1,"cls","甲公司公布扩产。",at(13,"09:00"),at(13,"09:01"))
    b=article(2,"jin10","乙公司点评，ETF-X资金流入；甲公司预计利润增长。",at(13,"14:00"),at(13,"14:01"))
    f=fact(a); f["spans"].append(dict(span(b,b["full_text"]),relation="partial_support"))
    f.update(summary="甲公司扩产，乙公司点评且ETF-X流入。", etf_roles={"ETF-X":"incidental_mention"},
             dimension_evidence={"BUSINESS_GROWTH":dict(value=1,basis="observed_change",reason="later claim",evidence_refs=[1])},
             assertion_type="company_statement",
             issuer_expectation={"asserted_by":"issuer","issuer":"甲公司","expectation_type":"performance_outlook",
                                 "metric":"净利润","period":"2026全年","actual_dimension":"PROFITABILITY",
                                 "expected_level":{"lower":None,"upper":None,"unit":"CNY","text":"预计净利润增长"},
                                 "comparison_basis":{"kind":"not_provided"},
                                 "prior_guidance":None,"revision_direction":"not_established","evidence_refs":[1]})
    result=NewsProcessor(MentionMapper(),SESSIONS,reference_available_at=at(13,"08:00"),
                         reference_revision="test").process([a,b],[f],completed_at=at(16,"10:00"))
    store=StructuredNewsStore(tmp_path); store.write(result)
    assert store.available_units(at(13,"12:00"))==[]
    noon=store.available_units(at(13,"12:00"),allow_legacy_reconstruction=True)[0]
    assert noon["mentioned_entity_ids"]==noon["mentioned_stock_ids"]==["甲公司"]
    assert noon["mentioned_etf_ids"]==noon["candidates"]==noon["relevant_etf_links"]==[]
    assert noon["auxiliary_etf_mentions"]==[] and noon["scope_targets"]==["甲公司"]
    assert "乙公司" not in noon["unit_summary"] and "ETF-X" not in noon["unit_summary"]
    assert noon["dimension_values"]["BUSINESS_GROWTH"] is None
    assert noon["issuer_expectation"] is None
    assert noon["replay_mode"]=="retrospective_research"
    assert store.available_units(at(16,"10:00"))==[] # completion is exclusive
    assert len(store.available_units(at(16,"12:00")))==1


def test_missing_reference_clock_or_legacy_projection_fails_closed(tmp_path):
    a=article(1,"cls","甲公司公布扩产。",at(13,"09:00"),at(13,"09:01"))
    b=article(2,"jin10","乙公司点评。",at(13,"14:00"),at(13,"14:01"))
    f=fact(a); f["spans"].append(dict(span(b,b["full_text"]),relation="partial_support"))
    tables=NewsProcessor(MentionMapper(),SESSIONS).process([a,b],[f],completed_at=at(13,"10:00"))
    for row in tables["news_units"]:
        row.pop("reconstruction_snapshots") # legacy release has no historical derivations
    store=StructuredNewsStore(tmp_path); store.write(tables)
    assert store.available_units(at(16,"12:00"))==[]
    assert store.available_units(at(13,"12:00"),allow_legacy_reconstruction=True)==[]
    assert len(store.available_units(at(16,"12:00"),allow_legacy_reconstruction=True))==1


def test_extraction_identity_independent_of_batch_and_cache_retains_actual_clock(tmp_path):
    a=article(1,"cls","甲公司公布扩产。",at(13,"09:00"),at(13,"09:01"))
    b=article(2,"jin10","周末问好。",at(13,"10:00"),at(13,"10:01"))
    response=fact(a); response.update(reason="原文公司声明",canonical_event_key="甲公司/扩产/2026-11-13",
                                      canonical_fact_key="扩产计划")
    response["spans"][0]["field"]="full_text"
    one=lambda _:dict(facts=[response],without_facts=[])
    many=lambda _:dict(facts=[response],without_facts=[dict(news_id=b["news_id"],disposition="boring",reason="问候")])
    _,first=extract_batch([a],backend=one,backend_id="clock-test",cache_dir=tmp_path)
    _,second=extract_batch([a,b],backend=many)
    _,cached=extract_batch([a],backend_id="clock-test",cache_dir=tmp_path)
    assert first==cached and first[0]["extraction_completed_at"]
    assert first[0]["extraction_batch_id"] != second[0]["extraction_batch_id"]
    assert run([a],first)["news_units"][0]["canonical_fact_id"]==run([a,b],second)["news_units"][0]["canonical_fact_id"]
    before=datetime.now(timezone.utc)
    tables=NewsProcessor(ReviewedMapper(),SESSIONS).process([a],[fact(a)])
    after=datetime.now(timezone.utc)
    assert before<=datetime.fromisoformat(tables["news_units"][0]["mapping_completed_at"])<=after


def test_later_batch_canonical_correction_resolves_only_with_retained_previous_inputs():
    a=article(1,"cls","甲公司公布收入数字。",at(13,"09:00"),at(13,"09:01"))
    b=article(2,"jin10","甲公司更正收入数字。",at(16,"09:00"),at(16,"09:01"))
    original=fact(a,"source-a-key",canonical_event_key="甲公司/2026Q3收入",canonical_fact_key="original")
    correction=fact(b,"source-b-key",canonical_event_key="甲公司/2026Q3收入",canonical_fact_key="correction",
                    supersedes_canonical_fact_key="original",correction_status="correction")
    for value in (original,correction):
        value["reason"]="有原文公司声明"
    first_docs,first=extract_batch([a],backend=lambda _:dict(facts=[original],without_facts=[]))
    later_docs,later=extract_batch([b],backend=lambda _:dict(facts=[correction],without_facts=[]))
    assert later[0]["supersedes_canonical_fact_key"]=="original"
    with pytest.raises(ValueError,match="Missing previous fact version"):
        run(later_docs,later)
    initial=run(first_docs,first)["news_units"][0]
    joined=run(first_docs+later_docs,later+first)["news_units"]
    previous=next(r for r in joined if not r["supersedes_unit_id"])
    revised=next(r for r in joined if r["supersedes_unit_id"])
    assert previous["canonical_fact_id"]==initial["canonical_fact_id"]
    assert revised["supersedes_unit_id"]==initial["unit_id"]
    assert run(later_docs+first_docs,first+later)["news_units"]==joined


def test_unreviewed_raw_scores_do_not_become_confirmed_assessments():
    a=article(1,"cls","甲公司公布扩产。",at(13,"09:00"),at(13,"09:01"))
    result=NewsProcessor(ReviewedMapper(),SESSIONS).process([a],[fact(a)])
    row=result["news_units"][0]
    assert set(row["dimension_values"].values())=={None}
    assert row["needs_review"] and row["semantic_review_completed_at"]
    positive,negative=fact(a),fact(a)
    negative["dimensions"]={"BUSINESS_GROWTH":-1}
    for batch in ([positive,negative],[negative,positive]):
        unresolved=NewsProcessor(ReviewedMapper(),SESSIONS).process([a],batch)["news_units"][0]
        assert unresolved["canonical_fact_id"]==row["canonical_fact_id"]
        assert set(unresolved["dimension_values"].values())=={None}


def test_validated_semantic_conflict_is_rejected_in_both_input_orders():
    a=article(1,"cls","甲公司收入上升。",at(13,"09:00"),at(13,"09:01"))
    positive,negative=fact(a),fact(a)
    for item,value in ((positive,1),(negative,-1)):
        item.update(all_dimensions_reviewed=True,dimension_evidence={"BUSINESS_GROWTH":dict(
            value=value,basis="observed_change",reason="Contradictory backend assessments must be reviewed",evidence_refs=[0])})
    for batch in ([positive,negative],[negative,positive]):
        with pytest.raises(ValueError,match="Conflicting assessment"):
            NewsProcessor(ReviewedMapper(),SESSIONS).process([a],batch)


def test_partial_abstract_target_is_not_retained_from_later_mapping(tmp_path):
    a=article(1,"cls","相关设备订单上升。",at(13,"09:00"),at(13,"09:01"))
    b=article(2,"jin10","行业定义为自动化设备。",at(13,"14:00"),at(13,"14:01"))
    f=fact(a); f.update(level_hint="industry_l2",target_labels=["自动化设备"])
    f["spans"].append(dict(span(b,b["full_text"]),relation="partial_support"))
    tables=run([a,b],[f]); store=StructuredNewsStore(tmp_path); store.write(tables)
    assert store.available_units(at(13,"12:00"),allow_legacy_reconstruction=True)==[]


def test_real_guidance_recursive_references_follow_published_span_order(tmp_path):
    from tools.scope_news.validation_samples import load_validation
    root=Path(__file__).resolve().parents[1]
    records,facts=load_validation(root)
    facts=[deepcopy(f) for f in facts if f["fact_key"] in {"jan-projection","apr-revised"}]
    revised=next(f for f in facts if f["fact_key"]=="apr-revised")
    assert revised["spans"][0]["news_id"]=="doc_cls_detail_2341543" # April current guidance
    assert revised["spans"][1]["news_id"]=="doc_cls_detail_2262354" # January comparison
    revised["metric_observation"]={"metric":"归母净利润","new_value":154000000,"evidence_refs":[0],
                                   "comparison_basis":{"evidence_refs":[1]}}
    revised["metric_observations"]=[deepcopy(revised["metric_observation"])]
    calendar=json.loads((root/"config/calendars/xshg-2019-2026.json").read_text("utf8"))["sessions"]
    tables=NewsProcessor(ReviewedMapper(),calendar).process(records,facts)
    store=StructuredNewsStore(tmp_path); store.write(tables)
    unit=next(r for r in store.read("news_units") if any(a["fact_key"]=="apr-revised" for a in r["input_aliases"]))
    published=unit["evidence_spans"]
    assert [s["news_id"] for s in published]==["doc_cls_detail_2262354","doc_cls_detail_2341543"]
    e=unit["issuer_expectation"]
    assert e["evidence_refs"]==[1] and e["prior_guidance"]["evidence_refs"]==[0]
    assert e["comparison_basis"]["evidence_refs"]==[1,0]
    assert published[e["evidence_refs"][0]]["published_at"][:7]=="2026-04"
    assert published[e["prior_guidance"]["evidence_refs"][0]]["published_at"][:7]=="2026-01"
    for metric in [unit["metric_observation"],*unit["metric_observations"]]:
        assert metric["evidence_refs"]==[1] and metric["comparison_basis"]["evidence_refs"]==[0]
    # September 25 is an exchange holiday; the eligible session is September 28.
    research=store.available_units("2026-09-28T12:00:00+08:00",allow_legacy_reconstruction=True)
    snapshot=next(r for r in research if r["unit_id"]==unit["unit_id"])
    assert snapshot["issuer_expectation"]==e
    assert remap_evidence_refs(revised["issuer_expectation"],revised["spans"],published[1:]) is None
