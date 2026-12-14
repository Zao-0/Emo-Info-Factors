# 新闻对照实验与市场因子 MVP

从项目根目录运行以下 PowerShell 命令。本次使用现有的 Python 环境及固定来源版本。离线回放读取已经落盘的数据。

```powershell
$py = '.\.venv-reference\Scripts\python.exe'
$env:PYTHONUTF8 = '1'
& $py -c "import importlib.metadata as m; print(m.version('cnequity'))"
```

环境中的 CNEquity 版本为 0.22.0；安装来源、环境清单和证券参考发布说明见[参考层文档](reference_stage_a.md)。市场查询用到 NumPy、pandas、PyArrow、CNEquity 的公开读取接口和 Python 标准库。归档新闻回放另外读取 JSON 与 gzip；已有模型响应可以离线复用。[数据位置与覆盖](../reports/data_inventory.md)

## 市场日期查询

```powershell
& $py -m finml_market --date 2026-11-12 --as-of "2026-11-12 18:25:00" --lake data/market_mvp/lake --reference-lake data/cnequity --reference-store data/reference --index-dir data/market_mvp/stock_index --stock-master --output data/market_mvp/replay_close_01
```

`--lake` 指向 CNEquity 数据湖根目录；原有完整湖可只提供这一个参数作为数据源。试采环境用 `--reference-lake` 从原湖读取证券、日历与行业，其余输入来自独立试采湖。`--reference-store` 可连接现有永久身份、别名、申万代码及名称。每次导出选新的 `--output`，同一研究投资域持续使用同一个 `--index-dir`。

省略 `--as-of` 默认交易日中午。默认 `strict` 按历史提交和实际观测时间截断输入，`--mode reconstructed` 允许使用后来取得的历史行情进行明确标记的重建。两种模式都只使用 T 之前的完整日线。可交易资格的未知状态在 `tradeable_mask` 中为 False，读取时同时检查 `eligibility.tradeability_known`。日后补取的 `review_*` 仅供复核。

```python
from finml_market import MarketDataAdapter, MarketDataPool, StockIndex, MarketFactorProvider, FactorConfig

reference = {s: "data/cnequity" for s in ("instruments", "trading_calendar", "industry_members")}
pool = MarketDataPool(MarketDataAdapter("data/market_mvp/lake", dataset_roots=reference),
                      reference_store="data/reference")
index = StockIndex.update("data/market_mvp/stock_index", pool.stock_ids())
provider = MarketFactorProvider(pool, index, FactorConfig(exclude_st=False))
batch = provider.get_factors("2026-11-12", as_of="2026-11-12 18:25:00")
print(batch.values.shape, batch.stock_index_version, batch.factor_names)
print(batch.eligibility.loc["600519.SH"], batch.data_valid_mask[index.row_by_id["600519.SH"]])
for noon_batch in provider.get_range("2026-11-10", "2026-11-12"):
    print(noon_batch.trade_date, noon_batch.data_valid_mask.sum())
```

Parquet 内有 `stock_id`、`row_index`、各资格字段和逐因子列。读取页脚元数据可以恢复版本、列顺序、公式、数据源修订和查询参数。每个因子的有效掩码等于该列的 `isfinite`。给定页脚里的版本可用 `StockIndex.load(directory, version)` 取回相同的行序，新增代码不影响旧版。

## 小范围取数记录

试采配置为 `config/cnequity_market_mvp.toml`，其中数据根目录相对该 TOML。复现实验可以直接复用两个已存在的湖。若要建立另一份试采，复制该配置到同目录的新文件，将其 `data.root` 指向新的空目录，并将原湖的三个 `curated` 参考表目录 `instruments`、`trading_calendar`、`industry_members` 复制到新湖的 `curated` 下。本次执行的有界命令如下。

```powershell
$cne = '.\.venv-reference\Scripts\cne.exe'
$env:CNE_CONFIG = 'config/cnequity_market_mvp.toml'
$symbols = '600519.SH,000001.SZ,601318.SH,300750.SZ,688981.SH,688256.SH,000858.SZ,600036.SH'
& $cne backfill daily_bars --symbols $symbols --start 2026-09-28 --end 2026-11-12 --plan
& $cne backfill daily_bars --symbols $symbols --start 2026-09-28 --end 2026-11-12
& $cne backfill trading_status --symbols $symbols --start 2026-11-09 --end 2026-11-12
& $cne backfill index_bars --start 2026-09-28 --end 2026-11-12
```

这个版本的日线回填自动派生 `derived/adj_factors`。试采选择 8 个沪深代码和 29 个交易日；完整代码索引照常导出，覆盖不足处保留 NaN。一次新闻试采使用 `cne run events --group news_wire --trade-date 2026-11-12`，配置只启用了 `news_headlines`，来源返回 HTTP 403。过去日期的历史积累仍需核对实际分区。

## 新闻实验

主样本、原始输入、真实摘要匹配状态和各模式响应集中在 `data/news/comparison_v1`。所有抽取模式共享同一 12 维提示词和模型标识。受控摘要取同篇文章的短导语；真实摘要来自获核验的 `news_headlines` 配对。各实际调用的原始提示、配置、CLI 事件和响应位于 `calls/`。人工式独立复核采用单独的审阅过程，结果留有逐条依据。

```powershell
# 在已冻结的调用上离线回放。如需试改分析，先将该实验目录复制到新位置。
$run = 'data/news/comparison_v1'
& $py -m tools.news_comparison.extract --out $run
& $py -m tools.news_comparison.evaluate --out $run
& $py -m tools.news_comparison.graph --out $run
& $py -m tools.news_comparison.review --out $run

# 重建新闻归一化存档到新目录
& $py -m tools.news_comparison.archive --root . --out data/news/normalized_replay_01
```

全新推断通过 `extract --infer --out <新目录> --lake <湖根目录>` 启动，随后 `evaluate` 和 `graph` 的同名开关允许补齐新调用。运行需要可执行的 `codex` CLI、已配置的模型访问和网络。正式比较采用冻结输入和归档输出回放；同一模型别名的新运行可能产生不同答案。

若有新的真实摘要，先使用 `tools.news_comparison.match --help` 查看候选导出参数并复核；给 `extract` 传入 `--verified-matches`。JSON 以原文的 `news_id` 为键，每项含 `id`（形如 `cnequity:<news_id>`）、`relation`（`same_article` 或 `same_event`）与 `basis`。不同报道的同事件比较保留来源差异。当期实际输入、输出来历和运行结果见[新闻对照报告](../reports/news_comparison_report.md)与[新闻实验运行说明](news_comparison_mvp.md)。

## 扩展与复验

增加个股日线因子时，在 [provider.py](../finml_market/provider.py) 的 `_definitions` 增加稳定列名、公式、输入、单位、窗口、可用时点和缺失规则，并在 `_individual` 返回同名列。当前计算面板最多覆盖 21 个收盘观察值；若新列需要更长窗口，同时扩展面板长度与交易日读取范围。市场公共量在 `_public` 按整个可观察市场核算覆盖率后广播。可在现有有拆股、停牌、IPO 和晚到观测的 fixture 上加入预期值。

未来的 News、Emotion、Expectation Management Provider 可各自读取本分支的输入，按同一 `StockIndex` 版本、`trade_date`、`as_of`、来源可用时间返回独立的命名列与有效掩码。消费层先核对行索引和时间，再沿列拼接批次。新闻单位目前保存直接作用域和来源，跨层传播、舆情评分、回报预测均留待各自模块。

```powershell
& $py -m pytest tests -q
& $py -m tools.verify_market_mvp
& $py -m tools.inventory_market_news --output reports/inventory_replay_01.json
```
