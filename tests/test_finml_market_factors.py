"""All observations in this module are synthetic. No local lake or network needed."""
import json

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import pytest

from finml_market.pool import MarketDataPool
from finml_market.provider import FactorConfig, MarketFactorProvider
from finml_market.stock_index import StockIndex


A, B, C, D = "600001.SH", "000002.SZ", "920003.BJ", "688004.SH"
SESSIONS = pd.bdate_range("2025-07-01", periods=25).strftime("%Y-%m-%d").tolist()
T = SESSIONS[-2]
LAST = SESSIONS[-3]


@pytest.fixture
def frames():
    inst = [
        dict(symbol=A, list_date="2020-01-01", delist_date=None),
        dict(symbol=B, list_date="2020-01-01", delist_date=LAST),
        dict(symbol=C, list_date="2020-01-01", delist_date=None),
        dict(symbol=D, list_date=SESSIONS[-1], delist_date=None),
    ]
    bars, adjustments, states, indices = [], [], [], []
    for n, day in enumerate(SESSIONS):
        eod = day + "T07:30:00Z"
        for symbol in (A, B, C):
            if symbol == B and day > LAST:
                continue
            multiplier = 2 if n >= 15 else 1
            adj_close = 12 * (1.01 ** n if symbol == A else 1)
            close = adj_close / multiplier
            keys = dict(trade_date=day, symbol=symbol)
            bars.append(dict(**keys, high=1.02*close, low=0.98*close, open=close, close=close,
                             volume=100*(n+1), amount=2000*(n+1), fetched_at=eod,
                             data_version="v2", source="synthetic"))
            adjustments.append(dict(**keys, adjust_type="hfq", factor=multiplier, fetched_at=eod))
            halted = symbol == C and day == T
            states.append(dict(**keys, status="suspended" if halted else "normal",
                               risk_warning=symbol == A, is_trading=not halted, source="exchange",
                               fetched_at=day + "T01:20:00Z"))
        indices.append(dict(trade_date=day, symbol="000300.SH", frequency="1d",
                            close=1000+n, fetched_at=eod))
    instruments = pd.DataFrame(inst).assign(fetched_at="2025-06-01T00:00:00Z", name="Fixture",
                                             exchange=lambda x: x.symbol.str[-2:],
                                             asset_type="stock", source="synthetic")
    calendar = pd.DataFrame({"trade_date": SESSIONS, "is_trading": True,
                             "fetched_at": "2025-06-01T00:00:00Z"})
    return dict(instruments=instruments, daily_bars=pd.DataFrame(bars),
                trading_status=pd.DataFrame(states), adj_factors=pd.DataFrame(adjustments),
                trading_calendar=calendar, index_bars=pd.DataFrame(indices))


def make(frames, directory, **config):
    pool = MarketDataPool.from_frames(frames, mode="strict")
    index = StockIndex.update(directory, (A, B, C, D))
    return MarketFactorProvider(pool, index, FactorConfig(**config))


def value(batch, symbol, name):
    return batch.values[batch.stock_ids.index(symbol), batch.factor_names.index(name)]


def test_fixed_rows_adjustment_and_formulae(frames, tmp_path):
    provider = make(frames, tmp_path)
    batch = provider.get_factors(T)
    assert batch.values.dtype == np.float32 and batch.values.shape == (4, 16)
    for repeated in (provider.get_factors(T), list(provider.get_range(LAST, T))[1]):
        np.testing.assert_equal(batch.values, repeated.values)
        assert repeated.stock_ids == batch.stock_ids
    assert provider.get_factors(LAST).stock_ids == batch.stock_ids
    growth = 1.01
    n = SESSIONS.index(LAST)
    expected = {
        "ret_1d": .01, "ret_5d": growth**5-1, "ret_20d": growth**20-1,
        "momentum_20d_ex5d": growth**15-1, "realized_vol_5d": 0, "realized_vol_20d": 0,
        "max_drawdown_20d": 0, "high_low_range_20d": 1.02/.98*growth**19-1,
        "log_avg_amount_20d": np.log1p(2000*(n+1-9.5)),
        "amount_ratio_5d_20d": (n+1-2)/(n+1-9.5), "volume_ratio_5d_20d": (n+1-2)/(n+1-9.5),
        "amihud_illiquidity_20d": np.mean(.01 / (2000*np.arange(n-18,n+2))),
        "market_equal_weight_ret_1d": .01/3, "market_breadth_ratio": 1/3,
        "market_total_amount_change": (n+1)/n-1, "benchmark_index_ret_5d": (1000+n)/(995+n)-1,
    }
    for name, exp in expected.items():
        np.testing.assert_allclose(value(batch, A, name), exp, atol=1e-12, rtol=2e-6)
        assert {"formula","input_datasets","description","units","lookback_days",
                "available_at_rule","missing_value_rule"} <= batch.factor_metadata[name].keys()
    for name in batch.factor_names[-4:]:
        assert np.unique(batch.values[:, batch.factor_names.index(name)]).size == 1
    np.testing.assert_equal(batch.data_valid_mask, np.isfinite(batch.values))
    assert np.isnan(value(batch, D, "ret_1d"))


def test_lifecycle_st_universe_and_postclose_status(frames, tmp_path):
    batch = make(frames, tmp_path).get_factors(T)
    assert dict(zip(batch.stock_ids, batch.tradeable_mask)) == {A:True, B:False, C:False, D:False}
    assert not batch.eligibility.loc[D, "listed_mask"]
    assert batch.eligibility.loc[B, "delisted_mask"] and batch.eligibility.loc[C,"suspended_mask"]
    restricted = make(frames, tmp_path, exclude_st=True).get_factors(T)
    assert not restricted.tradeable_mask.any()
    restricted = make(frames, tmp_path, universe_stock_ids=(C,)).get_factors(T)
    assert not restricted.tradeable_mask.any()
    states = frames["trading_status"]
    states.loc[(states.trade_date == T) & (states.symbol == A),"fetched_at"] = T+"T08:00:00Z"
    reviewed = make(frames, tmp_path).get_factors(T).eligibility.loc[A]
    assert pd.isna(reviewed.is_trading) and not reviewed.tradeability_known
    assert reviewed.review_status == "normal"


def test_missing_short_windows_late_revisions_and_market_coverage(frames, tmp_path):
    short = make(frames, tmp_path).get_factors(SESSIONS[2])
    assert np.isfinite(value(short, A, "ret_1d"))
    assert np.isnan(value(short, A, "ret_5d"))
    base = make(frames, tmp_path).get_factors(T)
    bars = frames["daily_bars"]
    bars.loc[bars.trade_date >= T, ["close","amount"]] = 1e9
    altered = make(frames, tmp_path).get_factors(T)
    np.testing.assert_equal(base.values, altered.values)
    factors = frames["adj_factors"]
    factors.loc[(factors.trade_date == LAST) & (factors.symbol == A),"fetched_at"] = T+"T09:00:00Z"
    late = make(frames, tmp_path).get_factors(T)
    assert np.isnan(value(late, A, "ret_1d")) and np.isnan(value(late,A,"market_breadth_ratio"))
    assert np.isfinite(value(late, A, "amount_ratio_5d_20d"))
    bars.loc[bars.symbol == A, "data_version"] = "v1"
    older = make(frames, tmp_path).get_factors(T)
    assert np.isnan(value(older, A, "volume_ratio_5d_20d"))
    bars.loc[bars.symbol == C, "amount"] = np.nan
    assert np.isnan(value(make(frames, tmp_path).get_factors(T), A, "market_total_amount_change"))


def test_index_append_and_parquet_roundtrip(frames, tmp_path):
    provider = make(frames,tmp_path)
    batch = provider.get_factors(T)
    expanded = StockIndex.update(tmp_path, ["000001.SZ"])
    assert expanded.stock_ids[:-1] == batch.stock_ids
    assert expanded.version != batch.stock_index_version
    path = batch.to_parquet(tmp_path/"batch.parquet")
    with pytest.raises(FileExistsError):
        batch.to_parquet(path)
    table = pq.read_table(path)
    meta = json.loads(table.schema.metadata[b"finml.market"])
    assert tuple(meta["factor_names"]) == batch.factor_names
    assert StockIndex.load(tmp_path, meta["stock_index_version"]).stock_ids == batch.stock_ids
    assert table.column("stock_id").to_pylist() == list(batch.stock_ids)
    assert table.column("tradeable_mask").to_pylist() == list(batch.tradeable_mask)
    np.testing.assert_equal(table.select(batch.factor_names).to_pandas().to_numpy(), batch.values)


def test_market_context_independent_of_requested_rows(frames, tmp_path):
    full = make(frames, tmp_path/"all")
    index = StockIndex.update(tmp_path/"subset", [A])
    subset = MarketFactorProvider(full.pool, index).get_factors(T)
    assert subset.stock_ids == (A,)
    assert value(subset, A, "market_breadth_ratio") == np.float32(1/3)
    # A later append-only index may contain tickers unknown at the historical cutoff.
    # Their placeholder rows cannot alter the contemporaneous coverage/filter decision.
    expanded = StockIndex.update(tmp_path/"all", ["000001.SZ"])
    future_index = MarketFactorProvider(full.pool, expanded).get_factors(T)
    np.testing.assert_allclose(future_index.values[0,-4:], subset.values[0,-4:])
    assert future_index.diagnostics["market_calendar_universe_size"] == 4
    # Restricting physical bar coverage to a single name must make market statistics unavailable.
    frames["daily_bars"] = frames["daily_bars"].loc[frames["daily_bars"].symbol == A]
    limited = MarketFactorProvider(MarketDataPool.from_frames(frames), index).get_factors(T)
    assert np.isnan(value(limited, A, "market_breadth_ratio"))
    assert np.isnan(value(limited, A, "market_total_amount_change"))
