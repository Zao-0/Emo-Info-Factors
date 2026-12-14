"""Read back the research close archive, check its exact stock-day partition, and write the release receipt."""
import json
from pathlib import Path
import re

import pandas as pd

from tools.market_history import KEY, OHLC, ROOT, SOURCE, dates, sha, valid


def check_release():
    bars=pd.read_parquet(ROOT/"daily_bars.parquet").set_index(KEY,verify_integrity=True)
    status=pd.read_parquet(ROOT/"stock_day_status.parquet").set_index(KEY,verify_integrity=True)
    expected=pd.read_parquet(ROOT/"universe/expected_stock_days.parquet").set_index(KEY,verify_integrity=True)
    ix=pd.read_parquet(ROOT/"indices/index_bars.parquet").set_index(KEY,verify_integrity=True)
    if not status.index.sort_values().equals(expected.index.sort_values()):
        raise ValueError("Status ledger differs from the dated research universe")
    admitted=status[status.status.eq("有成交日线")].index.sort_values()
    if not admitted.equals(bars.index.sort_values()) or not valid(bars).all():
        raise ValueError("Daily prices differ from the keys with verified trading")
    if not bars.stock_id.eq(expected.loc[bars.index,"stock_id"]).all():
        raise ValueError("Prices keyed to a different permanent stock")
    if not (pd.to_datetime(bars.available_at,utc=True).dt.date>
            pd.to_datetime(bars.index.get_level_values("trade_date")).date).all():
        raise ValueError("Backfilled prices incorrectly marked as observed on the trading day")
    if not ix[OHLC].gt(0).all().all() or len(ix)!=9*len(dates()) or not ix.groupby("symbol").size().eq(len(dates())).all():
        raise ValueError("Benchmark price coverage failed")
    results=json.loads((ROOT/"stock_validation.json").read_bytes())
    if len(bars)!=results["bars"] or len(status)!=results["expected"]:
        raise ValueError("Stored counts differ from independently loaded data")
    from tools.info_factor_demo.monthly_single import FINAL as info_month
    info=pd.read_parquet(info_month/"stock_info_daily.parquet",columns=KEY+["stock_id"]).set_index(KEY)
    matched=status.reindex(info.index)
    if not info.index.is_unique or not matched.stock_id.eq(info.stock_id).all():
        raise ValueError("Common research month differs from v8 stock identity")
    archive=SOURCE/"hsjday.zip"
    length=re.findall(r"(?im)^Content-Length:\s*(\d+)",(SOURCE/"tdx_download_headers.txt").read_text())
    if not length or archive.stat().st_size!=int(length[-1]):
        raise ValueError("Downloaded TDX archive is incomplete")
    artifacts=["daily_bars.parquet","stock_day_status.parquet","每日行情覆盖.csv","无成交或待核股日.csv",
               "名单外有成交记录.csv","stock_validation.json","universe/expected_stock_days.parquet",
               "universe/validation.json","beijing/bars.parquet","beijing/summary.json","indices/index_bars.parquet",
               "indices/manifest.json","halt_review/summary.json","halt_review/zip_vs_historical_sources.csv"]
    scope_result=json.loads((ROOT/"index_coverage/manifest.json").read_bytes())
    catalog=pd.read_parquet(ROOT/"index_coverage/index_bars.parquet")
    full=catalog[catalog[OHLC].gt(0).all(axis=1)].groupby("symbol").size().eq(len(dates())).sum()
    if (catalog.duplicated(KEY).any() or len(catalog)!=scope_result["rows"] or not catalog.close.gt(0).all()
            or int(full)!=scope_result["complete"] or not set(catalog.trade_date.astype(str)).issubset(dates())):
        raise ValueError("Extended index data inconsistent with its coverage receipt")
    artifacts.extend(["index_coverage/manifest.json","index_coverage/index_bars.parquet","index_coverage/scope_coverage.csv"])
    receipt=dict(start=dates()[0],end=dates()[-1],coverage=results,benchmark_bars=len(ix),
                 verified_exact_universe_partition=True,market_factors_materialized=False,
                 matched_v8_stock_days=len(info),matched_v8_traded=int(matched.status.eq("有成交日线").sum()),
                 complete_scope_index_series=scope_result["complete"],eligible_scope_indices=scope_result["eligible"],
                 data_files={k:sha(ROOT/k) for k in artifacts},
                 stock_sources={p.name:sha(p) for p in sorted(SOURCE.iterdir()) if p.is_file()},
                 tdx_url="https://data.tdx.com.cn/vipdoc/hsjday.zip")
    (ROOT/"manifest.json").write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding="utf8")
    table=status.reset_index()
    last=table.loc[table.trade_date.eq(receipt["end"])]
    counts=last.groupby(["exchange","status"]).size().unstack(fill_value=0)
    lines=[]
    for ex,row in counts.iterrows():
        priced=int(row["有成交日线"])
        halted=int(row.get("已核全日停牌",0))
        lines.append(f"| {ex} | {int(row.sum()):,} | {priced:,} | {halted} | {int(row.sum())-priced-halted} |")
    guide=f"""# 沪深京普通 A 股日行情

研究区间 {receipt['start']} 至 {receipt['end']}，{len(dates())} 个交易日，{results['expected']:,} 个预期股日，{len(bars):,} 条实际成交日线。每日在市名单和实际行情以股票永久 ID 与证券代码双重核验，已确认停牌的股日保留在状态表中。[每日行情覆盖](每日行情覆盖.csv) · [无成交或待核股日](无成交或待核股日.csv)

| 11 月 27 日 | 在市 | 有成交日线 | 已核全日停牌 | 其他 |
|---|---:|---:|---:|---:|
{chr(10).join(lines)}

`daily_bars.parquet` 包含交易日期、永久股票 ID、证券代码、未复权的开高低收、成交股数、人民币成交额、来源和研究入库时刻。沪深使用通达信日线，缺口由深交所当日报表补录。深交所价格有分歧时采用交易所值。北交所采用交易所逐股日 K 线。深交所公开报表中的成交总量、总额另外保存在 `exchange_reported_volume` 和 `exchange_reported_amount`，报表以万股和万元保留两位小数，含大宗等统计差异。北交所这两列为交易所原值。沪市常规日线没有交易所昨收字段，`pre_close` 留空。复权因子、分时行情及同花顺板块日线不在此批。

`stock_day_status.parquet` 逐股日记录是否有成交、停牌证据及未决项。历史收盘行情在本次补取时入库。与 v8 午前信息因子做当日预测时，应以此前已收盘的行情作输入。当日收盘可作为事后评估的价格端点，按交易日与永久 ID 对齐。v8 信息因子仍保留原发布版本。

[九个基准指数日线](indices/index_bars.parquet) 采用中证指数和国证指数官方历史日线。申万、同花顺的成分名单仍属于独立的参考数据。有行情并不证明该日已取得对应的完整成分。

[扩展指数日线](index_coverage/index_bars.parquet) 按已核指数代码和市场取数。研究目录共 {scope_result['eligible']} 个范围内的指数，其中 {scope_result['complete']} 个取得完整的 25 日开高低收。[逐指数覆盖](index_coverage/scope_coverage.csv)

[行情核验](stock_validation.json) · [名册依据](universe/validation.json) · [北交所每日核对](beijing/exchange_daily_comparison.csv) · [基准指数核验](indices/manifest.json) · [文件指纹与来源](manifest.json)
"""
    (ROOT/"README.md").write_text(guide,encoding="utf8")
    return receipt


if __name__=="__main__":
    receipt=check_release()
    print(receipt["coverage"])
