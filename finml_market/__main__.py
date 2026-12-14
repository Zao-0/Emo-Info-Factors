"""Run a dated factor query against a read-only CNEquity lake."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
import tracemalloc

import numpy as np

from .pool import MarketDataAdapter, MarketDataPool
from .provider import FactorConfig, MarketFactorProvider
from .stock_index import StockIndex


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lake", required=True, type=Path)
    parser.add_argument("--reference-lake", type=Path, help="Separate CNEquity instruments/calendar/industry lake")
    parser.add_argument("--reference-store", type=Path, help="Optional existing FinML Stage A release store")
    parser.add_argument("--index-dir", type=Path, required=True)
    parser.add_argument("--date", required=True)
    parser.add_argument("--as-of", help="Defaults to local noon")
    parser.add_argument("--mode", choices=["strict", "reconstructed"], default="strict")
    parser.add_argument("--benchmark", default="000300.SH")
    parser.add_argument("--exclude-st", action="store_true")
    parser.add_argument("--stock-master", action="store_true")
    parser.add_argument("--output", required=True, type=Path, help="New run directory")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new output directory")
    refs = {d: args.reference_lake for d in ("instruments", "trading_calendar", "industry_members")
            if args.reference_lake}
    pool = MarketDataPool(MarketDataAdapter(args.lake, dataset_roots=refs),
                          reference_store=args.reference_store, mode=args.mode)
    index = StockIndex.update(args.index_dir, pool.stock_ids())
    config = FactorConfig(benchmark_symbol=args.benchmark, exclude_st=args.exclude_st)
    provider = MarketFactorProvider(pool, index, config)
    tracemalloc.start()
    begin = perf_counter()
    batch = provider.get_factors(args.date, args.as_of)
    seconds = perf_counter() - begin
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    stats = dict(trade_date=batch.trade_date, as_of=batch.as_of, mode=args.mode,
                 shape=list(batch.values.shape), dtype=str(batch.values.dtype),
                 stock_index_version=batch.stock_index_version, listed=int(batch.listed_mask.sum()),
                 tradeable=int(batch.tradeable_mask.sum()),
                 tradeability_unknown=int((~batch.eligibility.tradeability_known).sum()),
                 review_status_counts=batch.eligibility.review_status.fillna("unknown").value_counts().to_dict(),
                 finite={n:int(batch.data_valid_mask[:,i].sum()) for i,n in enumerate(batch.factor_names)},
                 seconds=seconds, traced_peak_mib=peak/2**20, matrix_bytes=batch.values.nbytes,
                 diagnostics=batch.diagnostics, sources=batch.data_sources)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=args.output.parent) as tmp:
        run = Path(tmp) / "result"
        run.mkdir()
        file = run / f"{batch.trade_date.replace('-', '')}_market_factors.parquet"
        batch.to_parquet(file)
        import pyarrow.parquet as pq
        check = pq.read_table(file)
        metadata = json.loads(check.schema.metadata[b"finml.market"])
        assert metadata["stock_index_version"] == index.version
        assert check["stock_id"].to_pylist() == list(index.stock_ids)
        np.testing.assert_equal(check.select(batch.factor_names).to_pandas().to_numpy(), batch.values)
        if args.stock_master:
            master = pool.stock_master(batch.trade_date, batch.as_of).set_index("stock_id").reindex(index.stock_ids)
            master.to_parquet(run / "stock_master.parquet")
            stats["master_l3_id_count"] = int(master.industry_l3_id.notna().sum())
            stats["master_l3_name_count"] = int(master.industry_l3_name.notna().sum())
        (run / "metrics.json").write_text(json.dumps(stats, indent=2, default=str), encoding="utf-8")
        run.rename(args.output)
    print(f"{args.output}  {batch.values.shape} {batch.values.dtype}  {seconds:.2f} s")


if __name__ == "__main__":
    main()
