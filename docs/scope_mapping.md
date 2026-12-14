# 行业 ETF 与结构化新闻 Demo

在项目根目录使用现有的 `.venv-reference` 环境。下面的命令只读已落盘的市场来源与财联社、金十原文。第一步会重建参考表并实际查询日期边界，通过后再运行新闻 Demo。

```powershell
$py = '.\.venv-reference\Scripts\python.exe'
$env:PYTHONUTF8 = '1'
& $py -m tools.build_scope_reference
& $py -m tools.etf_mapping_demo --as-of 2026-10-30
& $py -m tools.scope_news.demo
& $py -m tools.scope_news.compare_v2
& $py -m pytest tests/test_etf_reference.py tests/test_etf_source.py tests/test_sw_history.py tests/test_scope_mapping.py tests/test_scope_news_inputs.py tests/test_news_scope_pipeline.py tests/test_scope_news_extraction.py -q
```

## 按日期查询

```python
from finml_market.etf_reference import MarketReferenceProvider

ref = MarketReferenceProvider("data/scope_mapping/reference")
day = "2026-10-30"
member = ref.get_etf_constituents("512800.SH", day)[0]
industries = ref.get_stock_industries(member["stock_id"], day)
related = ref.get_stock_related_etfs(member["stock_id"], day)
bank = "sw:2021:480000"
bank_stocks = ref.get_industry_stocks(bank, day)
bank_etfs = ref.get_industry_etfs(bank, day)
exposures = ref.get_etf_industry_exposures("512800.SH", day)
parent = ref.get_industry_parent(bank, day)
children = ref.get_industry_children(bank, day)
```

默认查询重建业务日的事实。传入 `known_at="2026-10-30T12:00:00+08:00"` 可进一步限制为该时刻之前已观察到的参考资料。2026-11-16 才获取的收盘权重会从这次查询中排除。行业区间采用左闭右开，指数名单和权重只对文件中的单日有效。股票使用 Stage A 永久 ID，代码和简称按日期另行解析。

市场目录快照来源为 CNEquity 0.22.0 的沪深交易所 ETF 档案，中证发布的同日目录提供指数类别。当前基准和历史产品条款分别保存。发行人申明的跟踪基准、编制方案中的选样行业、指数样本与申万行业的交集各自带有独立证据。原始来源、SHA-256、数据范围、资格分布和覆盖率可从[第一阶段检查报告](../reports/etf_mapping_report.md)复核。

## 新闻输入和提取

样本集合固定在既有的 33 篇原文和 32 篇补充原文，均保留日文件、记录位置、正文及哈希。已有的审阅版全文提取和同事件报道的对齐记录用于恢复第一组事实，补充组使用绑定到原文位置的语义标注。原文中的代码只能在明确指向所述公司时绑定；历史简称、公司全称和英文别名通过同一参考接口解析。样本清单与补充标注见[取样配置](../config/scope_news_demo.json)。

还可将其他保留的 RC1 事件文件连回原始文档。适配器核对经济行为 ID、参与者角色、引文及其位置，不能独立支持直接作用对象的断言进入待审结果。以下单独的有界样本可复现这一入口。

```powershell
& $py -m tools.scope_news.events --events data/structured_events/jin10/20260916/structured_event_20260916_v3.json --raw data/raw_news/jin10/flash_20260915.json data/raw_news/jin10/news_20260915.json data/raw_news/jin10/flash_20260916.json data/raw_news/jin10/news_20260916.json
```

上述单独验证读取 1,158 条事件断言，16 条具备适配器要求的主体与原文证据；其余需复核。原始事件对象可传给 `typed_event_facts`，交付视图的已绑定记录可传给 `event_facts`。两个函数都返回可处理的事实和待审原因。新闻处理器仅接收规范化的来源记录、事实及注入的作用域映射器。映射器通过 `MarketReferenceProvider` 获取股票、行业和 ETF。

## 读取和回放

对于新批次，`tools.scope_news.extraction.extract_batch(records, backend=..., backend_id=..., cache_dir=...)` 接收归一化的财联社和金十原文。提取器校验引文、直接主体和逐篇覆盖。不同报道的规范事件键和事实键应表达同一主体、行动、对象和期间；依靠这些经证据核对的键归并近义表述。精确引文也能识别同正文转载。更正、辟谣与真实声明变更保留不同版本及前驱。跨批重建时将先前及新增断言一起传给处理器。

新闻事实使用 MAPPED、NEEDS_REVIEW、OUT_OF_UNIVERSE、MARKET_OBSERVATION 路由。经审阅确无经济断言的原文可标 BORING。仅 MAPPED 具有五级之一的直接作用等级；ETF 自身资金/交易活动可以独立保留为市场观察。新事实可用 `tools.scope_news.semantics.assess_fact` 提交逐维原文引用及理由，未可靠评估的内容保留空值。已知预告和修订记录公司预期，实际盈利的确认状态单列。

```python
from tools.scope_news.processor import StructuredNewsStore

store = StructuredNewsStore("data/scope_mapping/news")
units = store.read("news_units")
targets = store.read("news_unit_targets")
links = store.read("news_unit_etf_links")
pending = store.read("news_unresolved")
strict_pool = store.available_units("2026-11-16T12:00:00+08:00")
research_pool = store.available_units("2026-11-16T12:00:00+08:00", allow_legacy_reconstruction=True)
```

市场和新闻分别使用 `CURRENT.json` 指向不可变发布。新闻的七张 Parquet 均在 `store.release` 下。作用域固定为五级；`news_units` 每行只有一个直接等级，同等级多个直接对象落入 `news_unit_targets`。ETF 辅助链接另存，含证据等级和作用日期。未决事实、未核验的 ETF 提及以及更正关系保留原文凭据。以后按层汇总应先按 `unit_id` 与目标层去重，事件补充报道和同属一个行业的多目标均有共同的去重键。

每个 Unit 的来源可通过 `evidence_spans` 和 `news_records` 重查。字符区间为 Python Unicode 码点的左闭右开区间。默认严格回放要求原文、参考发布、提取、语义审核及映射结果均已可得，并按北京时间交易日中午切分。研究回放显式使用截止时刻可见的证据快照，返回 `replay_mode=retrospective_research`。旧发布缺少足以安全截断的字段证据时会排除该记录。单纯的发布时间代理须另行显式选择。

新闻语义评分沿用[项目表达与 12 维定义](prompts/CNEquity_factor_and_news_Codex_task_v0.1.md)。`NewsProcessor(..., scorer=...)` 支持替换评分函数。每个单位保留同一套维度，未评分为 null，已经评估且未出现为 0。按来源、作用层级、ETF 关联和未决原因的统计以及完整人工检查示例见[新闻映射报告](../reports/news_mapping_report.md)。
