# 阶段 A：证券主数据与最新行业宽表

本轮完成可运行的证券参考层，范围为沪深北普通 A 股，历史从 2023 年开始，优先提供最近交易日的当前行业归属。真实数据、模拟样本、历史重建与严格可用性查询分别保存。详细来源见 [数据审计](data_source_audit.md)，字段和时间口径见 [数据合同](data_contract.md)。

## 查看结果

- [可搜索的最新宽表](../data/reference/views/stock_reference_20261106.html)
- [完整 JSON 宽表](../data/reference/views/stock_reference_20261106.json)
- [Parquet 宽表](../data/reference/views/stock_reference_20261106.parquet)
- [当前覆盖报告](../data/reference/reports/coverage_20261106.json)
- [2026-09-30 历史重建示例](../data/reference/views/stock_reference_20260930_reconstructed.json)
- [实际验证结果](../logs/reference_stage_a/validation.json)

当前基准日为 **2026-11-06**，资料在收市后取得，不能用于当天中午因子。5,578 只在市证券中，5,577 只有完整三级行业 ID 与名称；唯一缺口是当天上市的 920085.BJ「N森峰」。2025 年至 2026Q3 的本地目录 IPO 集合为 239 只，均已匹配。公司法定全称没有来源时仍为空。

5,919 条原始代码记录按有据换码连接为 5,917 个永久证券身份；旧代码记录不删除，旧代码终止不视为整个证券退市。规范数据放在 `data/reference/releases/` 下，已有版本不可变，当前指针为 `CURRENT.json`。旧版修订及代码修复前的发布保留用于审计，查看当前结果请走 API 或以上交付文件。

## 调用

所有命令从 `C:\works\FinML` 执行，使用独立环境 `.venv-reference\Scripts\python.exe`。不需要 BiliNote、账号 Cookie 或模型 API。

```python
from tools.reference_data import latest_reference, stock_reference

# 最新已采集并核验的快照；适合查看当前行业宽表。
current = latest_reference()

# 显式的历史归属重建：保留历史名称/代码证据不足等限制。
historical = stock_reference("2026-09-30", mode="reconstructed")

# 默认严格口径：该日12:00前实际可用的发布/资料。
# 本轮数据今天才取得，过去截止下为空是正确的不可用结果。
strict_history = stock_reference("2026-09-30")

# 全局行序保留退市等历史证券；可以按明确的 ID 顺序查询子集。
all_rows = latest_reference(include_inactive=True)
subset = stock_reference("2026-11-06", mode="latest_verified",
                         stock_ids=[current[1]["stock_id"], current[0]["stock_id"]])
```

来源已取得后重复构建不联网：

```powershell
.\.venv-reference\Scripts\python.exe -m tools.reference_data build --input data/reference_sources/stage_a_20261106_inputs.json --store data/reference --dry-run
.\.venv-reference\Scripts\python.exe -m tools.reference_data update --input data/reference_sources/stage_a_20261106_inputs.json --store data/reference
.\.venv-reference\Scripts\python.exe -m tools.reference_data audit-store --store data/reference
.\.venv-reference\Scripts\python.exe -m tools.reference_data query --date 2026-11-06 --mode latest_verified --output data/reference/views/query_latest.json
```

输入和实现均未变时，`update` 返回 `unchanged: true`。数据源确实更新后形成新版本，`stock_order` 已有行不漂移。代码查询日早于 2023-01-01 会被拒绝；`latest_verified` 只适用于最新快照日。

## 有界取数与后续更新

已执行的上游参考取数为：

```powershell
.\.venv-reference\Scripts\cne.exe --config data/reference_sources/cnequity_stage_a.toml backfill instruments
.\.venv-reference\Scripts\cne.exe --config data/reference_sources/cnequity_stage_a.toml backfill trading_calendar --start 2023-01-01 --end 2026-11-06
.\.venv-reference\Scripts\cne.exe --config data/reference_sources/cnequity_stage_a.toml backfill industry_members --start 2023-01-01 --end 2026-11-06
```

本库的刷新入口同时保存官方股票分类文件和名称字典。下面先查看计划，不取数、不创建运行目录；正式运行去掉 `--dry-run`，并使用新的运行目录及明确业务日期：

```powershell
.\.venv-reference\Scripts\python.exe -m tools.reference_data.acquire --config data/reference_sources/cnequity_stage_a.toml --lake-root data/cnequity --output data/reference_sources/new_reference_run --as-of-date 2026-11-06 --history-start 2023-01-01 --certificate-file external/CNEquity/src/cnequity/adapters/sw/geotrust_g2_tls_cn_rsa4096.pem --dry-run
```

证书参数为申万站点缺失的公开中间证书链，HTTPS 校验始终开启。`--skip-lake-update` 复用现有湖，仍重新取得官方分类文件；不能用它假称证券目录也已更新。每次采集输出独立 raw/receipt/inputs，失败保留日志而不覆盖旧运行。上游命令有运行时限，无全湖初始化、行情或财报下载，也没有定时任务。

## 测试与修改范围

离线测试不联网、不读账号凭证：

```powershell
.\.venv-reference\Scripts\python.exe -m pytest tests/test_reference_data.py -q
.\.venv-reference\Scripts\python.exe -m schema_validation.validate
```

参考层测试覆盖证券追加、代码生命周期、名称历史、行业树、当前/历史查询、时区与12点边界、重复/混合输入拒绝、模拟隔离、不可变发布、哈希、CLI 和 Parquet 等实际交付核验。最终计数和命令状态以 `logs/reference_stage_a/validation.json` 为准。旧全套测试第一次在新环境缺少 `requests`，补齐该已有测试依赖后重跑；未修改旧测试。

本轮新增：

- `tools/reference_data/`：核心、上游适配、取数、存储、公共 API 与 CLI。
- `contracts/reference-v0.1/`：JSON Schema 和合同元数据。
- `tests/test_reference_data.py`、`tests/fixtures/reference/demo_reference.json`。
- `docs/data_contract.md`、`docs/data_source_audit.md`、本文件。
- `external/CNEquity/`、`.venv-reference/`、新数据湖/来源/规范数据/验证日志目录。

已有文件仅对 `.gitignore` 追加本轮数据、上游源码及日志目录忽略项。新文件精确清单、摘要及受保护原文件核验写入 `logs/reference_stage_a/delivery_files.json` 与 `validation.json`。旧新闻合同和历史结果不迁移、不重标。

后续阶段 B 可基于该身份/行业查询接入交易日状态、矩阵及缓存；阶段 C 再实现新闻 units/effects 和 24 列聚合。本轮不包含其因子值、训练或预测结果。
