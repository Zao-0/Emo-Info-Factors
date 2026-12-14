"""Completed-session A-share market factors. All date arithmetic uses the pool calendar."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class FactorConfig:
    benchmark_symbol: str = "000300.SH"
    exclude_st: bool = False
    universe_stock_ids: tuple[str, ...] | None = None
    # A breadth/mean based on a bounded few-stock download is not a market statistic.
    min_return_coverage: float = 0.95

    def __post_init__(self):
        if not 0 < self.min_return_coverage <= 1:
            raise ValueError("min_return_coverage must be in (0, 1]")


def _definitions(config):
    price = ("daily_bars", "adj_factors")
    flow = ("daily_bars",)
    membership = ("instruments", "trading_status")
    definitions = {}

    def add(name, description, formula, days, datasets, unit="fraction",
            missing="NaN if a required observation is missing/invalid or a divisor is zero"):
        definitions[name] = dict(
            name=name, version="1.0", description=description, formula=formula,
            lookback_days=days, input_datasets=["trading_calendar", *datasets],
            available_at_rule="d is the last exchange session before T. Filter observations "
                              "using the pool's declared as-of policy. No T-day bars.",
            units=unit, missing_value_rule=missing,
        )

    for n in (1, 5, 20):
        add(f"ret_{n}d", f"{n}-session HFQ close return", f"C[d]/C[d-{n}] - 1",
            n + 1, price)
    add("momentum_20d_ex5d", "20-session HFQ momentum excluding the last five sessions",
        "C[d-5]/C[d-20] - 1", 21, price)
    for n in (5, 20):
        add(f"realized_vol_{n}d", "Unannualized sample standard deviation of daily HFQ returns",
            f"std(r[d-{n-1}:d], ddof=1)", n + 1, price, "daily return std")
    add("max_drawdown_20d", "Worst peak-to-subsequent-close HFQ drawdown, signed",
        "min_i(C[i]/max_{j<=i} C[j]-1), i,j in [d-19,d]", 20, price)
    add("high_low_range_20d", "20-session HFQ high-low range relative to period low",
        "max(H[d-19:d])/min(L[d-19:d]) - 1", 20, price)
    add("log_avg_amount_20d", "Natural log of one plus mean daily turnover in yuan",
        "ln(1 + mean(A[d-19:d]) / 1 CNY)", 20, flow, "log ratio")
    add("amount_ratio_5d_20d", "Turnover activity relative to its 20-session mean",
        "mean(A[d-4:d])/mean(A[d-19:d])", 20, flow, "ratio")
    add("volume_ratio_5d_20d", "Share volume activity relative to its 20-session mean",
        "mean(V[d-4:d])/mean(V[d-19:d]), V in shares (v2)", 20, flow, "ratio")
    add("amihud_illiquidity_20d", "Mean absolute HFQ return per yuan of turnover",
        "mean(abs(r[i])/A[i]), i in [d-19,d]", 21, price, "1/CNY")
    market_gap = (f"NaN below {config.min_return_coverage:.1%} valid-return coverage of "
                  "listed, not known halted rows (unknown listing counted in denominator).")
    add("market_equal_weight_ret_1d", "Equal-weight one-day return of covered stocks",
        "mean(r[d] for listed non-halted stocks with valid r[d])", 2,
        price + membership, missing=market_gap)
    add("market_breadth_ratio", "Fraction advancing among stocks with valid returns",
        "count(r[d]>0) / count(valid r[d]) in same universe as equal-weight return",
        2, price + membership, missing=market_gap)
    add("market_total_amount_change", "Change in total daily traded yuan of listed A shares",
        "sum(A[d])/sum(A[d-1]) - 1, with confirmed full-session suspensions contributing zero",
        2, flow + membership, missing="NaN unless both listed universes and amounts are complete "
                                      "and previous total is positive.")
    add("benchmark_index_ret_5d", f"Five-session price-index return of {config.benchmark_symbol}",
        f"I[d]/I[d-5]-1, I = {config.benchmark_symbol} 1d index close", 6, ("index_bars",))
    return definitions


@dataclass
class FactorBatch:
    values: np.ndarray
    stock_ids: tuple[str, ...]
    factor_names: tuple[str, ...]
    tradeable_mask: np.ndarray
    listed_mask: np.ndarray
    data_valid_mask: np.ndarray  # stock x factor
    eligibility: pd.DataFrame   # nullable PIT fields and distinctly named retrospective fields
    trade_date: str
    as_of: str
    stock_index_version: str
    data_sources: dict
    factor_metadata: dict
    diagnostics: dict

    def to_parquet(self, path):
        """Publish a self-describing Parquet once. Existing result files are immutable."""
        import pyarrow as pa
        import pyarrow.parquet as pq

        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        frame = self.eligibility.rename_axis("stock_id").reset_index()
        frame.insert(0, "row_index", np.arange(len(self.stock_ids), dtype=np.int64))
        frame["tradeable_mask"] = self.tradeable_mask
        frame[list(self.factor_names)] = self.values
        metadata = {
            "trade_date": self.trade_date, "as_of": self.as_of, "factor_names": self.factor_names,
            "stock_index_version": self.stock_index_version, "data_sources": self.data_sources,
            "factor_metadata": self.factor_metadata, "diagnostics": self.diagnostics,
            "data_valid_mask": "isfinite(values) for each stock and factor",
            "listed_mask": "known true iff listed_mask is true; null means lifecycle unknown",
        }
        table = pa.Table.from_pandas(frame, preserve_index=False)
        attrs = dict(table.schema.metadata or {})
        attrs[b"finml.market"] = json.dumps(metadata, ensure_ascii=False, allow_nan=False,
                                            default=str).encode("utf-8")
        with NamedTemporaryFile(dir=path.parent, delete=False) as f:
            temp = Path(f.name)
        try:
            pq.write_table(table.replace_schema_metadata(attrs), temp, compression="zstd")
            os.link(temp, path)
        finally:
            temp.unlink(missing_ok=True)
        return path


def _ratio(a, b):
    """Positive-denominator ratio, preserving unknown and zero-denominator inputs."""
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(b > 0, a / b, np.nan)


def _panel(rows, field, dates, symbols):
    # Keep market sessions even when a security is suspended. Leading NaNs
    # cover the start of the calendar for which the source has no earlier rows.
    result = np.full((21, len(symbols)), np.nan)
    if rows.empty or not dates:
        return result
    frame = rows.loc[rows.symbol.isin(symbols) & rows.trade_date.isin(dates),
                     ["trade_date", "symbol", field]]
    frame[field] = pd.to_numeric(frame[field], errors="raise")
    wide = frame.pivot(index="trade_date", columns="symbol", values=field)
    result[-len(dates):] = wide.reindex(index=dates, columns=symbols).to_numpy(dtype=float)
    result[~np.isfinite(result)] = np.nan
    return result


def _individual(bars, adjustments, dates, ids):
    hfq = adjustments.loc[adjustments.adjust_type == "hfq"] if not adjustments.empty else adjustments
    factor = _panel(hfq, "factor", dates, ids)
    factor[factor <= 0] = np.nan
    close, high, low = (_panel(bars, x, dates, ids) * factor for x in ("close", "high", "low"))
    close[close <= 0] = np.nan
    bad_range = (low <= 0) | (high < low)
    high[bad_range] = low[bad_range] = np.nan
    amount = _panel(bars, "amount", dates, ids)
    amount[amount < 0] = np.nan
    # MarketDataPool already masks legacy rows whose share unit is unknown.
    volume = _panel(bars, "volume", dates, ids)
    volume[volume < 0] = np.nan
    returns = _ratio(close[1:], close[:-1]) - 1
    out = {f"ret_{n}d": _ratio(close[-1], close[-1-n]) - 1 for n in (1, 5, 20)}
    out["momentum_20d_ex5d"] = _ratio(close[-6], close[-21]) - 1
    for n in (5, 20):
        out[f"realized_vol_{n}d"] = returns[-n:].std(axis=0, ddof=1)
    window = close[-20:]
    out["max_drawdown_20d"] = (_ratio(window, np.maximum.accumulate(window, axis=0)) - 1).min(axis=0)
    out["high_low_range_20d"] = _ratio(high[-20:].max(axis=0), low[-20:].min(axis=0)) - 1
    avg_amount = amount[-20:].mean(axis=0)
    out["log_avg_amount_20d"] = np.log1p(avg_amount)
    out["amount_ratio_5d_20d"] = _ratio(amount[-5:].mean(axis=0), avg_amount)
    out["volume_ratio_5d_20d"] = _ratio(volume[-5:].mean(axis=0), volume[-20:].mean(axis=0))
    out["amihud_illiquidity_20d"] = _ratio(np.abs(returns), amount[-20:]).mean(axis=0)
    return out, amount


def _bool(series):
    return series.fillna(False).to_numpy(dtype=bool)


class MarketFactorProvider:
    def __init__(self, data_pool, stock_index, config=None):
        self.pool = data_pool
        self.index = stock_index
        self.config = FactorConfig(**config) if isinstance(config, dict) else (config or FactorConfig())
        self.factor_metadata = _definitions(self.config)

    def _public(self, dates, cutoff, ids, ret, amount, benchmark):
        out = dict.fromkeys(("market_equal_weight_ret_1d", "market_breadth_ratio",
                             "market_total_amount_change", "benchmark_index_ret_5d"), np.nan)
        diagnostics = {}
        totals = []
        for offset, day in enumerate(reversed(dates[-2:]), 1):
            state = self.pool.eligibility(day, cutoff, ids).reindex(ids)
            listed = _bool(state.listed_mask)
            halted = _bool(state.suspended_mask)
            expected = listed & ~halted
            unknown = int(state.listed_mask.isna().sum())
            obs = amount[-offset]
            # A positive amount during a supposed full-session halt is a conflict.
            complete = (unknown == 0 and listed.any() and np.isfinite(obs[expected]).all()
                        and not ((obs > 0) & listed & halted).any())
            totals.append(obs[expected].sum() if complete else np.nan)
            if offset == 1:
                valid = expected & np.isfinite(ret)
                count = int(expected.sum()) + unknown
                coverage = valid.sum() / count if count else 0
                diagnostics.update(return_denominator=count, valid_returns=int(valid.sum()),
                                   return_coverage=float(coverage), unknown_listing=unknown)
                if coverage >= self.config.min_return_coverage:
                    out["market_equal_weight_ret_1d"] = ret[valid].mean()
                    out["market_breadth_ratio"] = (ret[valid] > 0).mean()
            diagnostics[f"amount_complete_{day}"] = bool(complete)
        if len(totals) == 2 and totals[1] > 0:
            out["market_total_amount_change"] = totals[0] / totals[1] - 1
        if not benchmark.empty:
            daily = benchmark.loc[benchmark.frequency == "1d"]
            idx = _panel(daily, "close", dates, (self.config.benchmark_symbol,))[:, 0]
            if idx[-1] > 0 and idx[-6] > 0:
                out["benchmark_index_ret_5d"] = idx[-1] / idx[-6] - 1
        return out, diagnostics

    def get_factors(self, trade_date, as_of=None):
        day = pd.Timestamp(trade_date).date().isoformat()
        cutoff = pd.Timestamp(as_of if as_of is not None else f"{day} 12:00:00")
        cutoff = cutoff.tz_localize("Asia/Shanghai") if cutoff.tz is None else cutoff.tz_convert("Asia/Shanghai")
        if cutoff.date().isoformat() != day:
            raise ValueError("as_of must fall on trade_date in Asia/Shanghai")
        sessions = self.pool.sessions(end=day, as_of=cutoff)
        if not sessions or sessions[-1] != day:
            raise ValueError(f"{day} is not an available trading session at {cutoff}")
        dates = sessions[-22:-1]
        ids = tuple(self.index.stock_ids)
        start, end = (dates[0], dates[-1]) if dates else (None, None)

        def history(dataset):
            return self.pool.read(dataset, start, end, as_of=cutoff) if dates else pd.DataFrame()

        # A caller can request a subset index. Market context still uses all
        # A shares visible in the pool, including eligible non-output stocks.
        market_ids = tuple(self.pool.instruments(cutoff).index)
        calculation_ids = tuple(dict.fromkeys((*ids, *market_ids)))
        columns, amount = _individual(history("daily_bars"), history("adj_factors"), dates, calculation_ids)
        # Stocks appended after this cutoff are harmless output placeholders.
        # They must not change a past market statistic's coverage denominator.
        market_rows = pd.Index(calculation_ids).get_indexer(market_ids)
        public, diagnostics = self._public(dates, cutoff, market_ids, columns["ret_1d"][market_rows],
                                           amount[:, market_rows],
                                           history("index_bars"))
        columns = {name: values[:len(ids)] for name, values in columns.items()}
        columns.update({name: np.full(len(ids), value) for name, value in public.items()})
        values = np.column_stack([columns[name] for name in self.factor_metadata]).astype(np.float32)
        values[~np.isfinite(values)] = np.nan
        eligibility = self.pool.eligibility(day, cutoff, ids).reindex(ids).copy()
        allowed = self.config.universe_stock_ids
        eligibility["universe_mask"] = True if allowed is None else eligibility.index.isin(allowed)
        permitted = (eligibility.listed_mask.astype("boolean") & eligibility.is_trading.astype("boolean")
                     & ~eligibility.suspended_mask.astype("boolean"))
        permitted &= eligibility.universe_mask
        if self.config.exclude_st:
            permitted &= ~eligibility.is_st.astype("boolean")
        eligibility["tradeability_known"] = permitted.notna()
        diagnostics.update(first_session=start, last_session=end, benchmark=self.config.benchmark_symbol,
                           market_calendar_universe_size=len(market_ids),
                           exclude_st=self.config.exclude_st, min_return_coverage=self.config.min_return_coverage,
                           stock_index_checksum=self.index.checksum,
                           pool_mode=getattr(self.pool, "mode", None))
        return FactorBatch(values, ids, tuple(self.factor_metadata), _bool(permitted),
                           _bool(eligibility.listed_mask), np.isfinite(values), eligibility, day,
                           cutoff.isoformat(), self.index.version, dict(self.pool.sources),
                           self.factor_metadata, diagnostics)

    def get_range(self, start, end):
        """Yield one noon batch per available exchange session, in ascending order."""
        if pd.Timestamp(end) < pd.Timestamp(start):
            raise ValueError("end must be on or after start")
        for day in self.pool.sessions(start=start, end=end):
            yield self.get_factors(day)
