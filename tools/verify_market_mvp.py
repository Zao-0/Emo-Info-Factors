"""Read-only replay and an independent price check for the November 2026 pilot."""
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from finml_market.pool import MarketDataAdapter, MarketDataPool
from finml_market.provider import FactorConfig, MarketFactorProvider
from finml_market.stock_index import StockIndex


def main():
    base = Path("data/market_mvp")
    lake = base / "lake"
    reference = {name: Path("data/cnequity") for name in ("instruments", "trading_calendar", "industry_members")}
    results = {}
    for folder in sorted((base / "runs").iterdir()):
        spec = json.loads((folder / "metrics.json").read_bytes())
        index = StockIndex.load(base / "stock_index", spec["stock_index_version"])
        pool = MarketDataPool(MarketDataAdapter(lake, reference), mode=spec["mode"])
        provider = MarketFactorProvider(pool, index)
        batch = provider.get_factors(spec["trade_date"], spec["as_of"])
        table = pq.read_table(next(folder.glob("*_market_factors.parquet")))
        df = table.to_pandas()
        assert tuple(df.stock_id) == index.stock_ids
        np.testing.assert_equal(df[list(batch.factor_names)].to_numpy(), batch.values)
        np.testing.assert_equal(df.tradeable_mask.to_numpy(), batch.tradeable_mask)
        np.testing.assert_equal(df.tradeability_known.to_numpy(), batch.eligibility.tradeability_known.to_numpy())
        assert batch.diagnostics["last_session"] < batch.trade_date
        results[folder.name] = {"shape":list(batch.values.shape), "last_close":batch.diagnostics["last_session"]}
        if folder.name == "observed_close":
            def read_parquet(pattern):
                return pd.concat([pq.ParquetFile(p).read().to_pandas() for p in sorted(lake.glob(pattern))],
                                 ignore_index=True)
            prices = read_parquet("curated/daily_bars/**/*.parquet")
            adj = read_parquet("derived/adj_factors/**/*.parquet").query("adjust_type == 'hfq'")
            joined = prices.merge(adj, on=["trade_date", "symbol"], validate="one_to_one")
            panel = (joined.close * joined.factor).groupby([joined.trade_date, joined.symbol]).first().unstack()
            panel = panel.loc[panel.index < pd.Timestamp(batch.trade_date).date()].sort_index()
            returns = panel.iloc[-1] / panel.iloc[-2] - 1
            np.testing.assert_allclose(df.set_index("stock_id").loc[returns.index, "ret_1d"],
                                       returns, rtol=1e-6, atol=1e-9)
            results[folder.name]["adjusted_returns_independently_checked"] = len(returns)
        if folder.name == "next_session":
            days = list(provider.get_range("2026-11-11", "2026-11-13"))
            assert [b.trade_date for b in days] == ["2026-11-11", "2026-11-12", "2026-11-13"]
            assert all(b.stock_ids == batch.stock_ids for b in days)
            results[folder.name]["real_range_sessions"] = [b.trade_date for b in days]
    # Additional isolated, real daily status rows collected after close.
    status_roots = {**reference, "trading_status": base / "status_check" / "lake"}
    pool = MarketDataPool(MarketDataAdapter(lake, status_roots))
    index = StockIndex.load(base / "stock_index")
    probes = ["600185.SH", "688270.SH"]
    indices = [index.row_by_id[code] for code in probes]
    close_time = "2026-11-12 18:39:00"
    default = MarketFactorProvider(pool, index)
    noon = default.get_factors("2026-11-12")
    assert not noon.eligibility.loc[probes, "tradeability_known"].any()
    close = default.get_factors("2026-11-12", close_time)
    assert close.eligibility.loc[probes, "suspended_mask"].tolist() == [True, False]
    assert close.eligibility.loc[probes, "is_st"].tolist() == [False, True]
    screening = MarketFactorProvider(pool, index, FactorConfig(exclude_st=True))
    screened = screening.get_factors("2026-11-12", close_time)
    assert close.tradeable_mask[indices].tolist() == [False, True]
    assert screened.tradeable_mask[indices].tolist() == [False, False]
    results["status_controls"] = {
        "symbols": probes, "as_of": close.as_of,
        "noon_known": noon.eligibility.loc[probes, "tradeability_known"].tolist(),
        "observed_status": close.eligibility.loc[probes, "review_status"].tolist(),
        "observed_st": close.eligibility.loc[probes, "is_st"].tolist(),
        "tradeable": close.tradeable_mask[indices].tolist(),
        "tradeable_excluding_st": screened.tradeable_mask[indices].tolist(),
        "source": close.data_sources["trading_status"],
    }
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
