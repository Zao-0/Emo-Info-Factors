"""Offline synthetic checks of reference clocks, historical membership, and row identity."""
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import pytest

from finml_market import MarketDataAdapter, MarketDataPool, StockIndex


STOCK = "688001.SH"


def synthetic_inputs():
    instruments = pd.DataFrame([
        dict(symbol=STOCK, list_date="2025-02-03", delist_date="2025-05-05",
             name="later snapshot", exchange="SH", asset_type="stock", source="fixture",
             fetched_at="2025-05-08T01:00:00Z"),
        dict(symbol="510050.SH", list_date="2014-01-01", delist_date=None,
             name="ETF", exchange="SH", asset_type="etf", source="fixture",
             fetched_at="2025-02-01T01:00:00Z"),
    ])
    industries = pd.DataFrame([
        dict(symbol=STOCK, as_of_date=day, fetched_at=observed, classification_system="sw",
             l1_code=code, l2_code=code + "10", l3_code=code + "1001", source="fixture")
        for day, observed, code in [
            ("2025-02-05", "2025-02-05T09:00:00Z", "01"),
            ("2025-04-01", "2025-04-01T09:00:00Z", "02"),
        ]
    ])
    return dict(instruments=instruments, industry_members=industries)


def test_lifecycle_industries_and_snapshot_names_have_independent_clocks():
    raw = synthetic_inputs()
    strict = MarketDataPool.from_frames(raw)
    reconstructed = MarketDataPool.from_frames(raw, mode="reconstructed")
    assert strict.stock_ids() == [STOCK]
    assert strict.stock_master("2025-02-12").empty
    old = reconstructed.stock_master("2025-03-01").iloc[0]
    assert pd.isna(old.stock_name)
    assert old.industry_l1_id == "01" and pd.isna(old.industry_l1_name)
    assert old.industry_observation_date == "2025-02-05"
    assert reconstructed.stock_master("2025-04-01").iloc[0].industry_l1_id == "02"
    for day, listed in [("2025-01-31", False), ("2025-02-03", True),
                        ("2025-05-05", True), ("2025-05-06", False)]:
        result = reconstructed.eligibility(day, day + " 12:00", [STOCK]).iloc[0]
        assert result.listed_mask == listed
        assert result.delisted_mask == (day > "2025-05-05")


def test_names_at_exclusive_end_and_missing_input_timestamps():
    raw = synthetic_inputs()
    raw["name_history"] = pd.DataFrame([
        dict(symbol=STOCK, name="first", valid_from="2025-02-03", valid_to="2025-02-20",
             fetched_at="2025-02-03T00:00:00Z"),
        dict(symbol=STOCK, name="second", valid_from="2025-02-20", valid_to=None,
             fetched_at="2025-02-19T08:00:00Z"),
        dict(symbol=STOCK, name="unobserved", valid_from="2025-02-18", valid_to=None,
             fetched_at=None),
    ])
    pool = MarketDataPool.from_frames(raw, mode="reconstructed")
    before = pool.stock_master("2025-02-19").iloc[0]
    assert before.stock_name == "first"
    row = pool.stock_master("2025-02-20").iloc[0]
    assert row.stock_name == "second" and row.name_valid_from == "2025-02-20"
    assert {r["alias"] for r in row.alias_history} == {"first", "second"}


def test_commit_revision_as_of_excludes_exact_cutoff_and_preserves_old_version(tmp_path):
    adapter = MarketDataAdapter(tmp_path)
    receipts = tmp_path / "meta/revisions/daily_bars"
    receipts.mkdir(parents=True)
    adapter._heads["daily_bars"] = dict(number=2, revision="new", revision_at="2025-05-08T04:00:00Z")
    old = dict(dataset="daily_bars", revision=1, revision_id="old", committed_at="2025-05-07T07:00:00Z",
               content_digest="day1")
    (receipts / "00000001-old.json").write_text(json.dumps(old))
    cutoff = pd.Timestamp("2025-05-08T04:00:00Z")
    assert adapter._generation("daily_bars", tmp_path, cutoff)["revision"] == "old"
    assert adapter._generation("daily_bars", tmp_path, cutoff + pd.Timedelta(seconds=1))["revision"] == "new"
    assert adapter._generation("daily_bars", tmp_path, cutoff - pd.Timedelta(days=2))["missing"]


def test_strict_observation_clock_and_reconstructed_status():
    rows = pd.DataFrame([dict(trade_date="2025-05-05", symbol=STOCK, status="normal", is_trading=True,
                              risk_warning=True, source="baostock", fetched_at="2025-05-05T08:00:00Z")])
    for mode in ("strict", "reconstructed"):
        pool = MarketDataPool.from_frames(dict(synthetic_inputs(), trading_status=rows), mode=mode)
        row = pool.eligibility("2025-05-05", "2025-05-05 12:00", [STOCK]).iloc[0]
        assert pd.isna(row.is_trading) and pd.isna(row.is_st)
        assert row.review_status == "normal" and row.review_is_st and row.review_source == "baostock"


def test_code_change_does_not_double_count_inherited_listing_date():
    raw = synthetic_inputs()
    first = raw["instruments"].iloc[[0]].assign(symbol="600111.SH", list_date="2020-01-01",
                                                 delist_date="2025-02-12")
    second = first.assign(symbol="600112.SH", delist_date=None)
    raw["instruments"] = pd.concat([first, second], ignore_index=True)
    pool = MarketDataPool.from_frames(raw, mode="reconstructed")
    pool.adapter.identifier_changes = [dict(old_symbol="600111.SH", new_symbol="600112.SH",
        effective_date="2025-02-13", source_published_at="2025-02-12T10:00:00Z", source_ref="synthetic")]
    for day, expected in [("2025-02-12", [True, False]), ("2025-02-13", [False, True])]:
        state = pool.eligibility(day, day + " 12:00", pool.stock_ids())
        assert state["listed_mask"].tolist() == expected
    master = pool.stock_master("2025-02-13").set_index("stock_id")
    assert master.loc["600111.SH", "valid_to"] == master.loc["600112.SH", "valid_from"] == "2025-02-13"


def test_index_transactional_append_and_restore(tmp_path):
    original = StockIndex.update(tmp_path, [STOCK])
    with ThreadPoolExecutor(max_workers=2) as executor:
        list(executor.map(lambda ids: StockIndex.update(tmp_path, ids), [["000001.SZ"], ["920010.BJ"]]))
    current = StockIndex.load(tmp_path)
    assert current.stock_ids[0] == STOCK and len(current.stock_ids) == 3
    assert StockIndex.load(tmp_path, original.version) == original
    assert StockIndex.update(tmp_path, reversed(current.stock_ids)) == current
    with pytest.raises(ValueError):
        StockIndex.update(tmp_path, ["600001"])
    with sqlite3.connect(tmp_path / "stock_index.sqlite") as db:
        db.execute("UPDATE rows SET stock_id='600111.SH' WHERE row_index=0")
    with pytest.raises(ValueError, match="version"):
        StockIndex.load(tmp_path, original.version)
