"""Offline regressions for appended identities and dated issuer-name evidence."""
from pathlib import Path
import sqlite3

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from finml_market.reference_reconciliation import reconcile_reference
from finml_market.index_aliases import dated_names
from tools.reference_data.core import build_reference_tables
from tools.scope_news.mapping import ScopeMapper, _key
from tests.test_scope_mapping import FixtureReference


def test_ticker_orders_join_permanent_ids_without_row_reordering(tmp_path):
    baseline = build_reference_tables([dict(symbol="600001.SH",name="旧公司",list_date="2020-01-01",
        fetched_at="2026-11-06T09:00:00Z",source="fixture")], [], observed_at="2026-11-06T09:00:00Z")
    old_order = list(baseline["stock_order"])
    source = tmp_path/"data/cnequity_refresh_20261116/reference/lake/curated/instruments/part-merged.parquet"
    source.parent.mkdir(parents=True)
    rows=[dict(symbol="600001.SH",name="旧公司",asset_type="stock",list_date="2020-01-01",
               fetched_at="2026-11-16T09:00:00Z",source="fixture"),
          dict(symbol="688827.SH",name="新公司",asset_type="stock",list_date="2026-11-10",
               fetched_at="2026-11-16T09:00:00Z",source="fixture")]
    pq.write_table(pa.Table.from_pylist(rows),source)
    paths=["data/market_mvp/stock_index/stock_index.sqlite",
           "data/cnequity_refresh_20261116/factor_check/result/stock_index/stock_index.sqlite"]
    for i,relative in enumerate(paths):
        path=tmp_path/relative
        path.parent.mkdir(parents=True)
        with sqlite3.connect(path) as db:
            db.execute("CREATE TABLE rows(row_index INTEGER PRIMARY KEY, stock_id TEXT)")
            db.executemany("INSERT INTO rows VALUES (?,?)",enumerate(["600001.SH","688827.SH"][:i+1]))
    updated, bridge = reconcile_reference(baseline,tmp_path)
    assert updated["stock_order"][:1] == old_order
    assert updated["stock_order"][1]["row_id"] == 1
    assert len(bridge)==3 and {r["status"] for r in bridge}=={"resolved"}
    new=next(r for r in updated["stocks"] if r["symbol"]=="688827.SH")
    assert new["list_date"]=="2026-11-10"
    assert new["name_valid_from"]=="2026-11-16"
    assert new["available_at"].startswith("2026-11-20")
    again, rerun = reconcile_reference(baseline,tmp_path)
    assert again == updated and rerun == bridge


@pytest.mark.parametrize("basis", ["last_disclosed_listing_name", "last_disclosed_issuer_name"])
def test_historical_name_requires_declared_interval_and_retains_observation_clock(basis):
    class Ref:
        def get_stock_registry(self,day):
            return [dict(symbol="688795.SH",stock_id="s",entity_id="e",listed_at="2025-12-05")]
    item=dict(symbol="688795.SH",as_of_date="2026-11-20",security_name_zh="摩尔线程",
              company_legal_name="摩尔线程智能科技（北京）股份有限公司",
              valid_from="2025-12-05",valid_to="2026-11-21",first_seen_at="2026-11-20T06:21:31Z",
              source="exchange_listing_declaration",source_published_at="2025-12-04",evidence="dated_listing_decision")
    with pytest.raises(ValueError,match="Historical alias"):
        dated_names(Ref(),[item])
    entities,aliases=dated_names(Ref(),[dict(item,validity_basis=basis)])
    assert all(r["available_at"]=="2026-11-20T06:21:31Z" for r in entities+aliases)
    assert all(r["valid_from"]=="2025-12-05" for r in entities+aliases)
    assert all(r["source_published_at"]=="2025-12-04" for r in entities+aliases)
    assert {r["alias_type"] for r in aliases}=={"security_short_name","company_legal_name"}


def test_spacing_normalization_preserves_distinct_latin_tokens():
    assert _key("苏　美 达") == _key("苏美达")
    assert _key("ＭＯＯＲＥ　ＴＨＲＥＡＤＳ") == _key("Moore Threads")
    assert _key("A  B") == "a b" and _key("A B") != _key("AB")
    mapper=ScopeMapper(FixtureReference())
    fact=dict(summary="甲 公 司公布扩产",spans=[dict(quote="甲 公 司公布扩产")],
              level_hint="stock",target_labels=["甲 公 司"])
    assert mapper.resolve(fact,"2025-12-31")["scope_targets"]==["stock:0"]


def test_unlisted_direct_identity_uses_explicit_unique_target(tmp_path):
    import json
    extra=tmp_path/"entities.json"
    extra.write_text(json.dumps(dict(observed_at="2026-01-01T00:00:00Z",entities=[
        dict(entity_id="u",entity_type="unlisted_company",canonical_name="测试未上市公司",
             aliases=["Unlisted Co"],valid_from="2025-01-01",source="fixture",evidence="fixture")])),encoding="utf8")
    mapper=ScopeMapper(FixtureReference(),nonmarket_path=extra)
    fact=dict(summary="测试未上市公司公布产品",spans=[dict(quote="测试未上市公司公布产品")],
              level_hint=None,target_labels=["测试未上市公司"])
    result=mapper.resolve(fact,"2026-01-02")
    assert result["direct_unlisted_entity_ids"]==["u"]
    assert result["scope_targets"]==[]
    fact["target_labels"]=[]
    assert mapper.resolve(fact,"2026-01-02")["direct_unlisted_entity_ids"]==[]


def test_reconstructed_names_and_reviewed_edges_respect_strict_known_at(tmp_path):
    from finml_market.etf_reference import MarketReferenceProvider, write_reference
    from tests.test_etf_reference import objects, I2, DAY

    catalog, profiles, edges, members = objects()
    observed="2025-04-01T09:00:00+08:00"
    names=[dict(symbol="600001.SH",as_of_date="2025-04-01",security_name_zh="历史简称",
        company_legal_name="有据公司全称",valid_from="2025-01-01",valid_to="2025-04-02",
        validity_basis="last_disclosed_listing_name",first_seen_at=observed,
        source="dated_listing_declaration",source_published_at="2024-12-31",evidence="fixture:listing-decision")]
    edges=[dict(e,first_seen_at=observed) for e in edges]
    reconstructed=write_reference(tmp_path,catalog,profiles,edges,members,name_observations=names)
    assert any(r["alias"]=="历史简称" for r in reconstructed.get_entity_aliases())
    assert reconstructed.get_stock_registry(DAY)[0]["company_legal_name"]=="有据公司全称"
    strict=MarketReferenceProvider(tmp_path,known_at=observed)
    assert not any(r["alias"]=="历史简称" for r in strict.get_entity_aliases())
    assert strict.get_stock_registry(DAY)[0]["company_legal_name"] is None
    assert all(r["relation_type"]!="tracks_industry_index" for r in strict.get_industry_etfs(I2,DAY))
    visible=MarketReferenceProvider(tmp_path,known_at="2025-04-01T09:00:01+08:00")
    assert visible.get_stock_registry(DAY)[0]["company_legal_name"]=="有据公司全称"
    assert any(r["relation_type"]=="tracks_industry_index" for r in visible.get_industry_etfs(I2,DAY))


def test_foreign_scope_retains_mentions_and_candidates_without_direct_targets():
    mapper=ScopeMapper(FixtureReference())
    fact=dict(summary="日本银行业贷款增长",spans=[dict(quote="日本银行业贷款增长，甲公司评论")],
        level_hint="industry_l1",target_labels=["银行"])
    result=mapper.resolve(fact,"2025-12-31")
    assert result["scope_level"] is None and result["scope_targets"]==[]
    assert result["mentioned_stock_ids"]==["stock:0"]
    assert "sw:0" in result["candidates"]
