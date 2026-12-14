# 自研金融 AI 工具：CNEquity 基础因子库与 Structured News Data（Codex 任务书 v0.1）

## 0. 目标与边界

请在**当前自研项目仓库**中，基于公开的 [CNEquity](https://github.com/rootSunc/CNEquity) 项目及其本地数据湖，完成独立的 A 股证券主数据、三级行业历史映射、结构化新闻存储与**日期 → 因子矩阵**的基础接口。先认真检查本仓库、现有 CNEquity 安装与数据、财联社和金十的历史数据文件；优先兼容已有结构，避免覆盖或重做。

本任务是搭建可测试、可迭代的**数据基础设施**，不是训练收益预测模型。首个交付应能以真实的 CNEquity 数据（存在时）或可复现的离线 fixture（数据源不可用时）完成端到端演示。

**硬性边界：**

1. 自研项目与任何公司内部代码、因子接口、私有数据库、私有行业分类及专有依赖**完全解耦**。不得引用、搜索、导入、模拟公司私有数据接口（特别是 ZXF/ZFS/ZFT）。文中的 F/S/T 仅代表**自行采集的公开行业体系**的一级/二级/三级节点。
2. CNEquity 用作上游数据源、格式和字段参考。优先通过其公开 Python 查询 API 访问，不要直接改动 CNEquity 项目代码，也不要在自研库中耦合上游内部实现。
3. 原始公开数据的授权与代码的 Apache-2.0 许可分别检查；CNEquity 代码开源不意味着其采集的所有数据可以不受限制地分发。不得将未获授权的数据打包进代码仓库。
4. 本轮**不做** LLM 新闻抽取流水线的生产化、不做情绪/预期管理内容抽取、不做模型训练、不做自动交易、不做大规模历史回填。为这些后续步骤提供稳定的数据契约、示例、测试。
5. 大规模 `cne init`、历史全量 backfill、付费数据获取和不可逆的数据覆盖，都要先说明规模、现有数据状态并征求用户同意。不可悄悄运行。

## 1. 先核对 CNEquity 并做数据源审计

官方参考（遇到版本不一致，以安装版本与代码实测为准，记录版本）：

- 仓库：https://github.com/rootSunc/CNEquity
- 数据 schema：https://rootsunc.github.io/CNEquity/datasets/schema/
- Python API：https://rootsunc.github.io/CNEquity/reference/python-api/
- 数据集目录：https://rootsunc.github.io/CNEquity/datasets/catalog/

优先确认：

| CNEquity 数据集 | 可利用的基本信息 | 本库需要的额外处理 |
|---|---|---|
| `instruments` | `symbol`, `name`, `exchange`, `asset_type`, `list_date`, `delist_date`, `prev_symbol` 等 | 企业法定全称与商品/公司别名不能臆造；建立自有主数据、别名表 |
| `industry_members` | `symbol`, `classification_system`, `industry_code/name`, `l1/l2/l3_code/name`, `as_of_date` | 单一分类体系、层级父子关系、定时快照、历史可用性、最近 IPO 覆盖率 |
| `trading_status` | `symbol`, `trade_date`, `is_trading`, `status`, `risk_warning` | 分离停牌、ST/风险警示、研究投资域和策略是否允许交易 |
| 交易日历与 `daily_bars` | 交易日期及日频行情 | 守住中午 12:00 信息截止线：**当日收盘价不能进入当日午前因子** |

使用 `cnequity.query.load(dataset, start=..., end=..., symbols=..., as_of=..., ...)` 一类的公开 API（具体签名以实测为准），封装 `CNEquityAdapter`。注意 CNEquity 并不为所有数据集保证同等的 point-in-time 严格性；不能简单把 `industry_members.as_of_date` 等同于当时已经公开可获取的精确时刻。

输出 `data_source_audit.md`：当前库是否已安装、版本、数据湖路径、各数据集日期范围/行数/字段、最近 2025—2026Q3 IPO 覆盖、缺口和下一步增量更新方案。若不存在可用 CNEquity 数据，则使用受控小样本 fixture 完成程序和测试，**标注 demo，不得将模拟行业归属当成真实数据**。

## 2. 唯一证券索引：Stock Order 与股票基础表

### 2.1 稳定的 stock_id 与行顺序

- 全库使用确定且稳定的 `stock_id`（以 CNEquity 证券标识规范为上游依据，建立证券代码变更/历史别名映射）；不能用公司简称作主键。
- 维护 `stock_order`：`row_id: int64`、`stock_id: string`、`first_seen/list_date`、`created_at`。已有记录**永不重排或复用 row_id**，新上市股票追加；退市股票保留历史位置。
- 为全局股票顺序生成可校验的 `stock_order_version` 与 `stock_order_hash`。每个矩阵、年度缓存和行业索引共享并验证这一标识。
- 一个查询可以返回全部 stock_order 行，也可按确定的顺序取子集；**只要对矩阵做行筛选/重排，就必须同步处理股票 ID、行业索引、交易掩码以及所有行对齐的数组**。
- 不假设所有未来上市股票在历史日都已经属于当日研究域；上市日期和历史有效期必须应用于当日掩码。

### 2.2 基础参考表（统一规范存储，提供可读的扁平视图）

1. `stocks`：`stock_id`, `symbol`, `stock_name`, `company_legal_name`（可空）, `exchange`, `asset_type`, `list_date`, `delist_date`, `source`, `observed_at`。
2. `entities`：`entity_id`, `entity_type`（listed_company / unlisted_company / subsidiary / brand / government / other）, `canonical_name`, `source`。企业与股票不是一一等价：一个集团、旗下产品或品牌可以有单独实体。
3. `entity_aliases`：`entity_id`, `alias`, `alias_type`（证券简称/证券曾用名/公司全称/英文名/品牌/简称/其他）, `valid_from`, `valid_to`, `source`, `evidence`, `verification_status`。**名称相近并不等于已证实关联**；有歧义返回多个候选或 `needs_review`，不能强行映射股票。
4. `stock_entity_links`：`stock_id`, `entity_id`, `relation`, `valid_from`, `valid_to`, `source`；允许对未上市企业的行业归属建立独立链接。
5. `industry_nodes`：`taxonomy_id`（如 `sw_2021`）, `level`（MARKET/F/S/T）, `industry_id`, `industry_name`, `parent_id`, `source`, `taxonomy_version`。
6. `stock_industry_history`：`stock_id`, `taxonomy_id`, `f_id`, `s_id`, `t_id`, `valid_from`, `valid_to`, `snapshot_date`, `observed_at`, `source`, `assignment_quality`。支持历史回看及对月度快照不确定性的表达。

提供用户真正需要的宽表/查询视图：

```text
stock_reference(as_of_date):
  Stock ID | Stock Name | Company Name | Other Names
  | Industry F ID | Industry F Name
  | Industry S ID | Industry S Name
  | Industry T ID | Industry T Name
  | Classification System | Mapping Date | Mapping Quality
```

`Other Names` 由有据可查的别名表聚合而成；缺失就保留空。行业名称通过行业节点表 join，不能通过名称字符串猜行业代码。

### 2.3 行业历史和增量更新

- 研究范围为 **2022 年至今**。优先保持单一公开分类体系（建议申万 2021 版作为主体系；东方财富体系仅作独立备选，不要将不同供应商代码暗中混合）。
- CNEquity 的历史行业样本可能是按月采集的申万分类，不代表每个交易日都有观察快照；用**最近的在当时可见的有效快照**生成 as-of 行业映射，并保留时间精度和来源质量，不得用今天的归属无条件回填 2022 年。
- 检查和补充 **2025 年至 2026 年第三季度** IPO 的行业覆盖率（含科创板，但不限于科创板）；逐一列出缺分类与原因，不要仅针对某两个公司硬编码。
- 设计定期更新 CLI：每日增量 `instruments`/交易状态、定期更新 `industry_members` 和别名证据；新证券自动 append 到 stock_order；行业变更形成新时间段记录而非改写历史。

## 3. 交易日、投资域和市场数据

本项目使用北京时间 `Asia/Shanghai` 的交易日历，且需要维护**研究投资域**与**当日可交易性**两个不同概念：

- `universe_mask[d, i]`：证券在交易日 d 是否属于指定研究域；上市前、退市后必须为 false；研究域是否包含北交所、ST 等由可追踪的配置决定。
- `is_trading_mask[d, i]`：该日是否有正常交易能力；来源优先为 CNEquity `trading_status.is_trading`。
- `risk_warning_mask[d, i]`：独立风险警示标志，未知不能冒充 false。
- `status_known_mask[d, i]`：必要状态是否已查明；缺失状态时采用**保守 false** 的 allowed-to-trade 结果，且记录未知原因。
- `allowed_to_trade_mask = universe_mask & is_trading_mask & policy_mask & status_known_mask`；其中 `policy_mask` 可按策略开关排除 ST/新股等。切勿把 ST 与停牌写成同一个变量。

首版可提供 `YYYY.pt` 年度缓存，**内部最好存放交易日维度的 tensor（如 `[num_trade_days, num_global_stocks]` 的 bool 数组）+ `trading_dates`、`stock_order_hash`、`mask_policy_id` 等元数据**。`stock_id → date → 0/1` 应由查询 API 表现，不要求在磁盘上采用嵌套 dict 这种低效结构。历史事实与 provenance 应仍有可查询的 Parquet 明细。

市场日度源数据提供规范接口 `get_daily_source_data(date, source=...)`，可将当天数据缓存为 `yyyymmdd_source_data.pt`；优先使用二维张量、列名/数据项注册表与固定行索引，不要在数千股票下生成深层嵌套 Python dict 作为唯一存储。

## 4. Structured News Data：从文档到单位信息

**只处理事实性新闻**，不要把股民情绪、大 V 观点、政策解读或对股价的看涨看跌混入新闻维度。政府/监管**政策本身**属于新闻；其后的宣传解读、舆论反应分别交由未来的预期管理、情绪模块。

数据要能完整表达：

```text
Raw Document  (original text, links, timestamps, source)
    ↓
Information Cluster (把多文/多段中同一件事情合并，交叉引用)
    ↓
Information Unit (一个有独立经济含义、可去重的事实)
    ↓
Scope + Sparse Dimension Scores
    ↓
News Factor Aggregation
```

- 一篇新闻可产生 **0、1、多个**信息单位；0 个则标记 `boring`，保留原始归档。
- 不同消息源报道同一事实，聚合成一个 cluster/unit，保留所有原始证据；一条新闻同时讲销售情况和未来研发规划，按独立事实分两个单位。
- 一条 unit 恰好只有**一个最直接的归属层级** `scope_level ∈ {MARKET, F, S, T, STOCK}`，且有该层级唯一节点 ID；如果一项政策对多个行业具有不同方向的作用，创建相关联、可独立评分的多个 unit/effect，不能违背单单位单归属层级的原则。
- `scope` 定义**事实直接作用对象**，不是推荐股票，也不是所有最终可能受到影响的股票清单。微观消息只沿 F/S/T/市场树**向上广播**；宏观政策不会因此被重新标记为每个股票自己的直接事件。
- 保留 `boring_reason`、`needs_review`、原文证据和审核状态；尤其公司名字模糊、无股票对应、产业链间接关系模糊时不要制造精确关联。

### 4.1 建议最小表结构

| 表 | 核心字段 |
|---|---|
| `news_documents` | `document_id`, `source`（CLS/Jin10 等）, `source_url`, `title`, `body/raw_path`, `published_at`, `first_seen_at`, `ingested_at`, `content_hash`, `is_boring`, `parse_status` |
| `information_clusters` | `cluster_id`, `canonical_summary`, `first_publication_at`, `cluster_status`, `created_at`, `updated_at` |
| `cluster_document_links` | `cluster_id`, `document_id`, `evidence_spans`, `relation`（same/continuation/correction/refutation 等） |
| `information_units` | `unit_id`, `cluster_id`, `canonical_fact`, `scope_level`, `scope_id`, `available_at`, `novelty`, `confidence`, `status`, `revision_id` |
| `news_unit_effects` | `unit_id`, `dimension_id`, `impact`, `rationale`, `evidence`, `scoring_version`（同一 unit 可有 1 至 12 个非零维度） |
| `unit_revisions` | `revision_id`, `unit_id`, `recorded_at`, `supersedes_revision`, `revision_type`, `evidence_id`，append-only |

新闻正文和源链接要可回溯；Parquet/JSONL 均可作为规范化存储，但不得只保留数值和丢失原文。

### 4.2 固定 12 个新闻语义维度

1. `BUSINESS_GROWTH`（业务增长/收缩）
2. `PROFITABILITY`（利润与盈利能力）
3. `COMPETITIVE_POSITION`（竞争格局/市场地位）
4. `INNOVATION_PRODUCT`（创新研发/产品进度）
5. `OPERATIONS_SUPPLY`（生产经营/供应链）
6. `CASH_LIQUIDITY`（现金流与流动性）
7. `BALANCE_SHEET`（资本结构、偿债与资产负债）
8. `CAPITAL_ALLOCATION`（投融资、资本配置/回报）
9. `ACCOUNTING_INTEGRITY`（会计可信度/异常）
10. `GOVERNANCE`（治理、管理层和内控）
11. `LEGAL_REGULATORY`（法律、诉讼和监管约束）
12. `POLICY_MACRO`（经济政策/宏观经营环境）

每个适用维度仅保存一个有理数等级的**经济影响方向和程度**，例如 `impact ∈ {-2,-1,+1,+2}`；没有影响的维度不存记录、聚合后记 `0`。单元 `confidence ∈ {0.25,0.5,0.75,1.0}`、`novelty ∈ {0,0.5,1.0}`；未经证实的消息可不进入因子计算并待审核。

**经济事实变好/变坏不等于预期收益涨跌；不要在本 schema 中引入预测涨跌方向的 LLM 标签。**

### 4.3 时点、传闻与修订

- `published_at`、`first_seen_at`、`ingested_at`、`effective_available_at`（或 `available_at`）、`revision_at` 的语义必须分别明确。历史回填的当前采集时间不能伪装为新闻原来的公开时间；若使用文章发布时间作为回测可用时间的代理，应明确 `availability_quality=publication_proxy`。
- 北京时间交易日 **12:00 之前**可得并已准备好的信息进入当天因子；**12:00 及以后**进入下一交易日；非交易日按下一交易日处理。严格实时路径以实际数据可得及解析完成时间为准，历史回填用经过标注的历史时点代理。
- 谣言 → 辟谣是 `refutation`；企业/政府口径改变是后续新事实或 `stance_change`。二者不得合并成“先前消息错误”。任何修订应保留旧版本，在历史 as-of 回放时只看到当时可见的版本。

## 5. 新闻因子：首版 24 列、两个信息通道

实现 12 个 `NEWS_SELF_*` + 12 个 `NEWS_CONTEXT_*`，不创建四层 48 列；暂不加入情绪或预期管理列。之后市场因子、情绪因子和预期管理因子注册在同一 `factor_registry`，彼此隔离。

对每个有效 unit u、维度 d，首版定义可配置的基础贡献：

\[
v_{u,d}=\operatorname{impact}_{u,d}\times\operatorname{confidence}_u\times\operatorname{novelty}_u.
\]

`H_node,d` 为**直接归属该节点及其后代**的去重 unit 贡献之和（每个 `unit_id + revision_id + dimension_id` 在指定时点至多贡献一次），其归属节点必须位于股票所属的行业树中。允许有只在 MARKET 层直接归属的信息单位。

给定个股 i 的路径 `i → T → S → F → MARKET`：

\[
\begin{aligned}
\mathrm{SELF}_{i,d} &= H_{i,d},\\
\mathrm{CONTEXT}_{i,d} &=
 w_T(H_{T,d}-H_{i,d}) + w_S(H_{S,d}-H_{T,d})\\
 &\quad+ w_F(H_{F,d}-H_{S,d}) + w_M(H_{M,d}-H_{F,d}).
\end{aligned}
\]

差分分别代表同三级行业的其他信息、同二级其他三级行业/二级直接信息、同一级其他二级行业/一级直接信息、更广泛市场信息。这样避免了一个原始事件在多个祖先层级被重复计数。

- 首版演示固定权重可取 `(w_T,w_S,w_F,w_M)=(1.0,0.6,0.4,0.2)`，**仅作为工程默认值，非经验证的 Alpha**，支持配置、版本记录和随后实验。不能让 4 个权重全为 1，否则表达退化为 `H_MARKET-H_STOCK`，丢掉层级差异。
- `H` 的线性求和、按 unit 去重在前，若要裁剪/标准化在差分计算后完成，确保树上的代数关系成立。
- 未出现的维度是 `0`，但**当日新闻源根本没被抓取或处理失败**应有 `coverage_status` 并可输出 `NaN`，不能当成当日完全没有新闻。
- 同一单位信息不能仅因财联社、金十重复报道而强化分数。对重复新闻要保留 `source_count` 作为审计量；以后可独立研究新闻热度因子。

## 6. FactorStore API：日期 → 可重排矩阵

Python 首版主接口建议：

```python
@dataclass(frozen=True)
class FactorBatch:
    trade_date: date
    as_of: datetime
    values: torch.Tensor             # float32, shape [N, K], may contain NaN
    stock_ids: tuple[str, ...]        # values 的行对应关系，N
    factor_names: tuple[str, ...]     # values 的列对应关系，K
    industry_ids: ...                 # [N, 3] 或强类型对应映射，保留各层 ID
    universe_mask: torch.Tensor      # torch.bool, [N]
    is_trading_mask: torch.Tensor    # torch.bool, [N]
    status_known_mask: torch.Tensor  # torch.bool, [N]
    allowed_to_trade_mask: torch.Tensor  # torch.bool, [N]
    news_coverage_mask: torch.Tensor # 至少能分辨新闻源缺失与真零
    stock_order_hash: str
    factor_schema_version: str
    data_revision: str

def get_factor_batch(
    trade_date: date | str,
    *,
    as_of: datetime | None = None,  # 默认当日北京时间 12:00 的严格截止
    stock_ids: Sequence[str] | None = None,
    factor_names: Sequence[str] | None = None,
    universe_policy: str = "default",
) -> FactorBatch:
    ...
```

注意：`as_of` 的判断采用 **`available_at < 12:00`** 的业务口径，避免 12:00:00 边界含糊；若暴露 `as_of` 时间戳，必须明确采用左闭/右开区间等边界规则。`get_factor_batch` 的股票顺序默认稳定 `stock_order`；显式请求的子集可以改变 N，但必须保证所有返回数据同步重排。基于市场因子/新闻因子还没准备好的列，可先利用演示 provider、返回 NaN 并记录可用性，不能捏造真实市场数据。

对外提供小的 `FactorSource` / `FactorRegistry` 协议，支持多个 `.py` 因子提供者按 `factor_names` 做**列对齐**、按 `stock_ids` 做**行对齐**，不是假定每个 provider 恰好同顺序。未来 Cython 编译为 `.so` 属于可选加速：只有测试覆盖、接口稳定、基准测出瓶颈后才做；与 Python 实现保持同一公开 API，避免绑定平台特定二进制。

## 7. 存储层与目录布局（可按照当前仓库实际情况微调）

推荐采用**Parquet/JSONL 作为可查询、可审核的规范数据**，而 `.pt` 作为按日期读取快、可以重建的 tensor 缓存，不能以 `.pt` 二进制作为唯一的事实记录。至少保持：

```text
project/
  src/<your_package>/
    adapters/cnequity_adapter.py
    reference/{stock_master,aliases,industry_history,stock_order}.py
    news/{schemas,store,aggregate}.py
    factors/{batch,registry,store,providers}.py
    cli.py
  data/                         # 大型数据、原始付费/第三方数据不提交 git
    reference/                 # Parquet: 股票、公司别名、行业节点和历史映射
    news/raw/                  # 原文、源链接及不可变原始记录
    news/normalized/           # documents/clusters/units/effects/revisions
    cache/daily/20261106_source_data.pt
    cache/universe/2026.pt
    cache/factors/20261106_factors.pt
  tests/fixtures/              # 少量明确标记为模拟的离线数据
  tests/
  docs/data_contract.md
  docs/data_source_audit.md
```

缓存至少携带 `schema_version`, `stock_order_hash`, `ordered_stock_ids`（或经过验证的 row id）、`factor_names`、`trade_date`、`source_revision`、`built_at`、`availability_policy`。支持原子写入与失效重建；只加载本项目可信的 `.pt` 文件，使用 PyTorch 安全加载选项，防范把不可信 pickle 作为数据打开。

## 8. 测试与验收：先保证数据对齐、时点正确

写 pytest 的小型、有确定性、不需网络和账号的测试，至少覆盖：

1. 新上市证券只追加到 stock_order，历史证券行不漂移；退市股票保留位置但被掩码排除；重复证券 ID 拒绝。
2. 行/列重排操作把 `values`、`stock_ids`、所有行业 ID、mask 和 `factor_names` 同步处理；`stock_order_hash` 不匹配时报错或显式转换。
3. 有简称变更、有歧义企业别名、有独立未上市实体；对未证实匹配做 `needs_review`。
4. 2022—2026Q3 行业历史用当时能获得的版本；缺失行业映射要标记，不可拿最新行业补假历史；不同分类体系不混用。
5. 停牌、ST、策略排除与数据缺失互不混淆；缺失状态不得放行。
6. 北京时间 11:59:59、12:00:00、交易日收市后、周末/节假日，分别落入正确的因子日期；当日 15:00 收盘价无法进入当天午前查询。
7. 同一事件由多个媒体报道、文章中有多个独立事件、同一事件后续更新/辟谣；去重后不会重复放大分数。
8. 一条 STOCK 信息沿树向上广播但不作为其他股票的 SELF；F/T/MARKET 信息直接归属正确层级；`SELF/CONTEXT` 差分无重复计数。
9. `impact=0` 的未出现维度、可靠无新闻日的 0 与源数据缺失/未处理日的 NaN 正确区分；不制造情绪或预期管理维度。
10. `.pt` 缓存与规范化 Parquet 结果等价、重建结果一致，旧缓存/版本冲突安全拒绝。

提供两个清晰演示：

```python
ref = stock_reference(as_of_date="2026-09-30")
batch = get_factor_batch("2026-09-30")
assert batch.values.shape[0] == len(batch.stock_ids)
assert batch.values.shape[1] == len(batch.factor_names)
assert batch.allowed_to_trade_mask.shape == (len(batch.stock_ids),)
```

另提供一个**可人工审核的 structured news 样例**：输入 5—10 条历史财联社/金十新闻（存在就取真实本地文件，不存在则明确以模拟句子标注），输出文档、cluster、unit、影响层级、12 维稀疏评分、24 列因子及每个值的证据链。重点展示一条新闻多单位、多篇新闻同单位、不同层级的信息传播、无新闻与数据缺失。

## 9. 交付阶段与工作方式

分三段执行，每段完成后写清测试结果与问题，不要一次性展开庞大工程：

**阶段 A（必须先完成）：** 对仓库和 CNEquity 做只读审计，确立目录、字段契约、证券索引/行业历史接口；用真实数据或 fixture 完成 `stock_reference(as_of_date)` 宽表与覆盖率报告。

**阶段 B：** 实现交易日历、年度投资域缓存、市场数据适配器、`FactorBatch`、Provider Registry；演示 `[N,K]`、交易掩码、股票顺序和缓存重建。

**阶段 C：** 实现新闻 document/cluster/unit/effect 的数据结构与 12×2 新闻因子聚合、时间截止与去重的单元测试；展示小样本可追溯 demo，不部署 LLM 批处理。

每段均需提交：实际修改的文件清单、调用方式、运行测试的命令/结果、来源与数据覆盖缺口、尚未解决的假设。**保留已有用户数据和未提交改动，禁止无批准的覆盖、删除与大范围下载**。

原则：先实现稳定的 `stock_id ↔ row ↔ industry ↔ mask ↔ factors` 关系，再逐步扩充数据供给。任何时候都必须能从 `values[i,j]` 反查股票、因子、数据截止时点、信息单位及其原始出处。
