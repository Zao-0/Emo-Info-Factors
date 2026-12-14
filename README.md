# FinLM v2.1

**[浏览数据示例](data_demo/README.md)** · 6 个新闻处理案例、31 个申万一级行业和 10 条人工情绪评阅，附[离线交互页](data_demo/index.html)。

金融新闻事实、散户观点与财经大 V 公开表达的信息因子研究工作区。当前任务入口为 [开发 prompts](docs/prompts/README.md)。企业关系图不是 v2.1 主流程依赖。

## 目录

| 目录 | 用途 |
| --- | --- |
| `docs/` | 当前 prompts、接入说明、审查材料与历史文档 |
| `contracts/` | 全部机器合同的统一入口；具体版本见 [合同索引](contracts/README.md) |
| `data/` | 原始新闻、结构化结果与新增散户数据，历史交付结构保持不变 |
| `config/` | 明确版本的实验和运行配置，不保存明文 API 凭证 |
| `tools/` | 运行工具；CnOpenData 包位于 `tools/cnopendata/`，旧日期脚本位于 `tools/scripts/` |
| `tests/` | 离线单元测试、合同和路径兼容回归 |
| `archive/` | 旧发布包、旧研究和工作区整理的恢复清单 |
| `schema_validation/`、`ontology/` | 现有合同验证/构建代码，保留 Python 命令兼容；合同数据已集中到 contracts |
| `entity_graph/` | 保留的旧版代码包，用于历史兼容，不是当前开发入口或强制前置 |

隐藏的已有运行环境目录保留原位。工作区整理说明、旧新路径及哈希验证见 [目录说明](docs/WORKSPACE_LAYOUT.md)。

## CnOpenData

默认在运行时读取项目根 `cnOpenDataAPI.txt`，无需把密钥写进 Python、命令参数或配置。接口说明、已验证范围及限制见 [CnOpenData 接入](docs/CNOPENDATA.md)。从项目根运行：

```powershell
python -m tools.cnopendata --help

# 先检查参数；dry-run 不读取凭证、不联网、不写数据
python -m tools.cnopendata probe --endpoint posts --start "2026-10-28T14:00:00+08:00" --end "2026-10-28T14:00:01+08:00" --dry-run

# 有界请求；相同 run-id 和计划可断点恢复，新观察使用新 run-id
python -m tools.cnopendata collect --endpoint posts --start "2026-10-28T14:00:00+08:00" --end "2026-10-28T14:00:01+08:00" --run-id my-posts-sample --max-retries 0
```

时间示例仅用于展示已验证的小窗口，不代表自动回填范围。原始响应默认写入 `data/raw_retail/cnopendata/`；来源覆盖和分页完整性单独记录，不将成功 HTTP 或空数据解释为历史完整。

## B站财经大V原始采集

有限试采已接入史诗级韭菜（UID `322005137`），保存原文、原图、当前评论快照、独立图片分析和BiliNote两阶段笔记。说明及命令见 [B站原始采集](docs/BILIBILI_RAW.md)，实际结果见 [采集索引](data/raw_kol/bilibili/322005137/runs/pilot_20261101_48h/index.md)。本轮未启用定时采样、情绪评分或事件提取。

## 新闻完整性与市场因子实验

真实快讯的标题、全文及受控摘要对照，以及输入范围、复核结果和 CNEquity 新闻缺口，见[新闻实验报告](reports/news_comparison_report.md)。按交易日查询股票资格和固定行序的 16 列矩阵，见[市场因子报告](reports/market_factor_report.md)。[数据清单](reports/data_inventory.md)与[运行说明](docs/news_market_mvp.md)列出已有数据湖、试采配置和复验命令。

## 验证

按日查询申万行业、ETF 跟踪指数与成分，以及财联社和金十新闻的直接作用范围，见[行业 ETF 与结构化新闻 Demo](docs/scope_mapping.md)。

```powershell
python -m unittest discover -s tests -p "test_cnopendata*.py"
python -m schema_validation.validate
```

现有合同验证依赖见 `requirements-schema.txt`。CnOpenData HTTP 客户端使用 Python 标准库；规范化层使用项目已有的 JSON Schema 校验依赖。运行生产采集或训练前，遵守当前任务范围及 `docs/prompts/00_PROJECT_SPEC.md` 的有限运行规则。
