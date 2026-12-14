# 02A 历史实体数据产品

本模块生成 RC1 正式记录、冻结快照和历史查询接口。**结构及 PIT 验证通过与 scope 完整性通过是两个独立条件。** 未完成的 release 在 `manifest.json` 中保持 `ready_for_03_production=false`，`GraphProduct` 默认拒绝作为 03 的生产输入。

## 契约

根目录 RC1 文件不变。用户批准的 `contracts/1.0.0-rc1-official.2` 仅扩充官方来源及兼容版本标识；没有新增关系、实体或语义通道。`contract_manifest.json` 固定原始及兼容文件的 SHA-256。注册表中的官方组织来源必须结合实际发布机构和 URL 理解，不能据此推断企业的政府所有权。

## 时间

- `known_from`：对应断言的可验证公众可知时间；日期只有日粒度时保守使用日末。Microsoft 公告未解析可靠时区，保守使用翌日 12:00 UTC。
- `available_at`、`recorded_at`：2026 年实际加工和写入时间，不回填为历史日期。
- `valid_from`、`valid_to`：经济有效区间；未知使用 null。公司成立日期不自动等于某项股权关系成立日期。
- 季度采用期初快照，2024Q1 的知识截止为 2023-12-31 日末，2026Q2 为 2026-03-31 日末。季度内后续披露通过 lookup/replay 查询。
- 版本以 `supersedes_record_id` 追加，SQLite 触发器阻止覆盖、删除。已发布快照及 JSONL 不覆写。
- 查询先选择知识时点可见的修订，再检查经济区间，避免已过期修订让旧状态重新出现。完整记录审计可用 `record` 命令。

## 来源与范围

`source_cache` 保留下载内容、真实接收时间、URL 和 SHA-256。未完成的大文件仅为 `.partial`，不能入库。基金持仓用于确定企业候选范围，不充当经营供应链证据。CN 持仓的原始简称和证券代码不自动映射为猜测的 LEI。

GLEIF 2023-12-31 全量归档提供法人基线。其官方 Search 2.0 历史接口提供自 2018 年起的字段旧值、新值及修改日期，参见 [GLEIF 官方说明](https://www.gleif.org/en/newsroom/press-releases/gleif-answers-industry-demand-for-customized-automated-access-to-rich-lei-data-with-lei-search-2-0-and-companion-api)。更新必须与基线/前次旧值吻合；失配进入 unresolved，不能强行覆盖。LEI 注册续期、法人存续、证券上市风险是三个不同概念。

GLEIF 的会计合并关系不自动转换成股权、表决权或实际控制。相关源行单独保留。宇树、吉利的直接股权与子公司事实来自交易所披露；LP、GP、投票和穿透国家所有权没有混算。

企业候选按 650 / 500 / 200 / 150 的配置准备，但候选数不等于已核验且可交易的核心覆盖数。完整性、历史风险 pending、业务关系覆盖、证券映射缺口等均在 QA 中披露。选择规则在 2026 年撰写，不能将其说成 2024 年当时运行过的选股池。

## 查询

```powershell
python -m entity_graph replay --known-at 2024-03-31T23:59:59.999999Z
python -m entity_graph lookup --entity-id <ent_id> --known-at 2025-01-01T00:00:00Z --valid-at 2024-12-31T00:00:00Z
python -m entity_graph neighbors --entity-id <ent_id> --known-at 2026-03-31T23:59:59.999999Z --max-hops 1
python -m entity_graph snapshots --quarter 2026Q2
python -m entity_graph --mode operational_replay replay --known-at 2024-03-31T23:59:59.999999Z
```

默认数据库为 `data/entity_graph_history/2024q1_2026q2/production_work_v18/graph.sqlite`。正式消费应加载 release 中的不可变 `records.jsonl`，而非持续写入的工作库。

```python
from entity_graph.product import GraphProduct

# 不完整 release 默认抛出 GraphError。仅显式检查部分数据时才允许此开关。
with GraphProduct(release_directory, allow_incomplete=True) as product:
    pinned_snapshots = product.snapshot('2026Q2')
    supports = product.support(entity_id, known_at='2026-03-31T23:59:59.999999Z')
```

支持记录同时保留 stable ID 和 immutable record ID，可用于 03 的关联证据固定。查询不生成影响权重、收益预测或不存在的证券映射。

## 构建与验证

依次运行 `production`（仅空工作库）、`curated`、`china_disclosures`、`huawei`、`field_history --download-only`、`field_history --ingest-only`、`release`。源内容及解析中间件已保留，字段历史下载可恢复。冻结后运行 `verify_release` 验证独立重载，`finalize` 汇总实际测试结果及完整性。

`history` 是独立的季度全量归档比较器；不要在同一已追加版本链中混用不同排序的导入流程。`production_work/` 和 `graph_rejected_alias_mapping.sqlite` 是未发布、已隔离的失败 QA 批次，不能用于 admitted 统计或 03 输入。

```powershell
python -m unittest tests.test_schema_contracts tests.test_rc1_finalization tests.test_entity_graph_history tests.test_entity_graph_production
```

`release` 检查契约未改动、schema、source hash、字段历史定位、40 份快照、经济区间、父节点闭包、历史修订及 operational replay 的回填排除。`qa_report.json` 单独列出未解决项及完整性分母；程序不会因为结构测试通过而把 scope 标记完成。

当前部分数据版本：[`02a-2024q1-2026q2-v13`](../data/entity_graph_history/2024q1_2026q2/releases/02a-2024q1-2026q2-v13/manifest.json)。v1–v12 保留供审计，版本差异见 `releases/index.json`。全国工商联使用 `acfic_official` 独立来源；不归类为政府机关。

## v4 批量扩充

`cninfo_reports` 下载 2022–2025 年度摘要，`cninfo_targeted` 补充批量检索遗漏。检索存在页数上限及结果数不一致，不能把检索未返回公告解释为不存在。POST 请求参数、响应和哈希均保留。当前证券目录只用于查找机构 ID，历史名称、上市风险和业务信息来自原始披露。

用带 pypdf 的运行时执行 `entity_graph/pdf_batch.py`，然后依次运行：

```powershell
python -m entity_graph.cninfo_parse
python -m entity_graph.expansion init
python -m entity_graph.expansion markets
python -m entity_graph.expansion profiles
python -m entity_graph.expansion suppliers
python -m entity_graph.shareholders
python -m entity_graph.release
python -m entity_graph.verify_release
```

`init` 从 v3 导入原始事实记录，保留 record ID，不导入旧快照；已有工作库拒绝重新初始化。其余 admission 步骤完成后保存审计清单，防止重复追加。运行完整测试并保存真实日志后执行 `finalize`。

年度摘要必须同时验证原始证券代码和发行人简称。精确法律名称与 GLEIF 历史别名才能建立跨来源链接；含糊品牌保留为辅助组织。苹果 FY2023 名单使用 2024 年 4 月披露的知识边界，制造地只描述苹果相关供货，98% 是名单整体采购覆盖，不能赋给单个供应商。

法人持股只接受列顺序可验证的普通股股东表。基金产品、个人、名义持有人和无法确定列含义的行不入库。年度股权比例是年末观察值；名单缺席不代表减持或退出，国有法人标签不代表已核验最终国家持股比例。供应商与股东记录的未知经济区间不能解释为已证明持续有效；记录 scope 保留观察期间及更新缺口。

哔哩哔哩服务合同的不同签约期限采用不同 relationship ID，旧合同到期与未来生效的新合同分开选择。689009 的旧普通股映射追加失效修订，再建立 CDR 映射。BILI 的 ADS 与 9626 的普通股也使用不同 security ID。

`store.neighbors_many(entity_ids, known_at=..., valid_at=...)` 为 03 批量关联提供同一个闭合 PIT 状态下的邻接查询。默认 1 跳，显式请求才扩展到 2 跳。

## v5 暴露与历史风险增量

v5 从 v4 的全部事实记录构建，净增加 377 条主营业务/原料暴露和 1 条证券映射到期修订。
`operating_exposures` 只接受发行人明确陈述的现有主营业务及具名主要原料；具名子公司、计划业务和页尾截断的句子不自动归入发行人。未匹配到语句不表示没有暴露。

`eligibility_collect` 使用巨潮官方检索应用中列出的“特别处理和退市”“退市整理期”类别，对 650 家境内候选逐一检查结果总数、分页及机构代码。650 个分类目录计数闭合，共 9 份公告；这不等于长期停牌、破产及基线状态审查完成。

`eligibility_evidence.json` 是证券资格证据附表，明确不计入 RC1 graph admitted records。它保留 9 个经核对的实施/撤销/摘牌事实及 2 个年度封面观察，实施日期按上海时区日精度解释。一次 ST 撤销不会撤销其他风险，也不意味着完整资格审查通过。调用：

```python
product.eligibility(entity_id, known_at='2025-05-18T00:00:00Z',
                    valid_at='2025-05-20T02:00:00Z')
```

中航产融 600705 的上交所映射在 2025-05-27 到期，知识时间为 2025-05-22 披露日末；法人节点继续保留。公告日、实施日和加工日没有合并。

`completeness_ledger.jsonl` 固定列出 1,500 × 10 个实体季度，包含可见记录 ID、已知年报、风险事实及七项审查状态。`completeness_gate.json` 按检查结果求合取；仅有计数、unknown 或机器模式扫描不能关闭审查。公共资料无法确定的字段可保留 unknown，但关闭审查必须附证据、方法、范围和缺失原因。

v5 构建顺序：`operating_exposures`、`eligibility_collect`、`eligibility_collect.download()`、PDF 提取、`eligibility`、测试、`release`、`verify_release`、`finalize`。`production_work_v6` 是剔除具名子公司误归属之前的未发布批次，禁止消费；v5 工作库为 `production_work_v7`。可用 `FINLM_02A_WORK`、`FINLM_02A_RELEASE` 指定新的工作目录和版本；不可重写已冻结文件。

## v6 法律身份规范化

`canonical_audit` 形成精确法律全称候选，`canonical_collect` 留存原始披露及发布日期目录，`canonical` 只执行逐项审核的允许清单。9 组身份通过登记代码、原始证券代码及官方法律全称证据合并，三花控股的原页登记代码冲突保留 unresolved。不能把全称候选扫描说成已完成全部跨市场去重。

v6 是 v5 全部 8,356 条事实的规范化投影，并无新增同等数量的事实。6,518 条原字节保留，1,838 条在新 release 重新表示；`record_projection.json` 为每条旧记录保存新 ID、双方哈希和转换原因。旧版本及其记录全部保留。辅助身份不代表发生合并收购，不写虚构 inactive 事件。

合并依赖证据的最晚公开时间构成知识下界，16 条断言因此推迟；未知经济边界和原始测量期间不变。原主体已经有的档案按可知时间保留，具名股东的空档案不覆盖原主体行业等信息。1,805 条普通股持仓统一存为 `investor_in`，从投资方指向发行人；持股比例不变，不代表控制或投票比例。

```python
canonical_id = product.resolve_entity_id(old_entity_id,
    known_at='2024-01-01T00:00:00Z')
facts = product.support(canonical_id, known_at='2024-01-01T00:00:00Z')
```

身份映射尚未知时接口返回原 ID；规范化投影不会提前提供后来的合并证据，原始未决身份记录可在不可变父版本中审计。operational replay 使用本次实际加工时间。v6 工作库为 `production_work_v9`；`production_work_v8` 是未发布的实现验证批次，不用于交付。

新版本顺序为：审核身份证据 → `canonical` → 完整测试 → `release` → `verify_release` → `finalize` → `package_release`。新构建必须指定新的工作目录与 release，禁止改写旧版本。

## v7 历史证券映射

南方标普 500 ETF 的 2023 年中期原始报告提供 499 个发行人序号、502 项证券。`qdii_tables.py` 提取原始表格，`qdii_mapping` 核对跨页续接、双重股票类别、交易场所和计价币种。美元资产总额与全表持仓折人民币金额逐分闭合；人民币披露金额不作为证券交易币种。名称匹配只用当时已公开的精确法律名及法律别名，不用当前 ticker、模糊相似度或品牌名。

新增 385 条映射覆盖 383 家此前无映射的核心候选。`known_from` 取原报告明示送出日期 2023-08-31 日末和法律身份证据的较晚者；持仓观察日不作为上市生效日，未知经济边界保留 null。115 项源行未决，两项证券已有映射。Fiserv、Kimberly-Clark 后续转板证据链尚未闭合，其旧映射暂不发布，避免将已知有冲突的状态延续到后续快照。这是 2026 年资料入库决定，不是历史资格判断。

`mapping_lifecycle` 根据 Walmart 完成公告追加 NYSE 映射到期及 Nasdaq 新映射两条记录，保留同一 security_id；披露时间为 2025-12-09 12:00 UTC，实际转板日仅保留日精度。查询分别验证披露前、披露后但经济日期在转板前、转板后，以及 operational replay。其他发行人的全部证券生命周期仍未完成核验。

v7 工作库是 `production_work_v11`。`production_work_v10` 是发现两项未解决转板前的未发布批次，保留审计，禁止用于交付。新库按 v6 原记录字节导入，再执行 `qdii_mapping --admit`、`mapping_lifecycle`、完整测试、`release`、`verify_release`、`finalize` 和 `package_release`。

## v8 登记身份与完整性审查

三花控股的原始 2021 年法律意见书与补充法律意见书给出相同的 18 位登记代码和住所，与历史 GLEIF 一致；旧年报的 19 位原文保留。`canonical_v8` 将 v7 的 8,743 条事实作一对一可审计投影，只改变 8 条表示，2 条知识下界推迟，累计规范化 10 组身份。此批不是新增 8,743 条事实。

`identity_review` 扫描历史归档全部 2,532,345 行，逐字段核对 757 家核心候选的原始法人行，并在全归档内检查登记机关与登记编号冲突。Ingersoll Rand 和 Roper 的另一代码已由原归档明确标记 DUPLICATE，不能当作另一活跃法人。审查只使用当季已可知的已入库 LEI 身份证据、可闭合的名称/存续字段历史，以及当前法律名与法律别名的冲突检查。

`closed_scope_reviews.json` 关闭 7,137 个实体季度的 canonical_identity 审查，涉及 740 家核心主体的至少一个季度；其余 7,863 个身份审查单元继续 pending，包括未建立登记锚点、17 家登记编号缺失、早期未有已入库 LEI 证据，以及村田的英文法律后缀歧义。登记身份审查不替代上市资格、证券、控制、经营关系或重要性审查。验证器拒绝用未来记录、其他主体记录、快照清单或尚未实际可得的证据关闭历史身份审查。

v8 使用 `production_work_v13`；`production_work_v12` 为未发布的身份证据依赖检查批次，禁止消费。构建顺序：保留三花原文/目录 → `canonical_v8` → `identity_review` → `identity_review --review` → 测试 → `release` → `verify_release`（再次独立扫描原始归档）→ `finalize` → `package_release`。新的 review 决定与旧版文件均不可覆盖。


## v9 境内登记身份与历史插入

286 家境内候选的 302 份原始年报及 286 份历史字段日志已保留。按发行人登记段落核对信用代码、法律全称和证券代码，并与原始 GLEIF 全量归档比较后，新增 184 条正式档案记录；其余 102 家仍 unresolved。184 条证明的 267 个 PDF 原页重新提取后与缓存逐页一致。原文字符、登记号码和发布日期不作静默修改。

v9 共 8,927 条事实、40 份季度快照清单。旧版 8,743 条事实都有审计对照，7,831 条字节不变，912 条因插入历史证据重建修订链；旧事实的公众可知时间和经济时间均未改变。新记录和重新表示的记录采用实际 2026 年加工时间。数据包保留父版本事实供离线对照。

新关闭 1,721 个 canonical_identity 审查单元，累计 8,858 / 15,000，涉及 921 家核心主体的至少一个季度。后续法律名称、登记编号、法律别名变化及未核对的后续年报版本会使相应单元保持 pending。登记身份审查不代替证券资格、控制权、经营关系或暴露审查；完整性门槛仍 FAIL。

新增历史登记号查询（目前覆盖本批经年报/GLEIF 交叉核验的 184 个连接）：

```python
with GraphProduct(release_directory, allow_incomplete=True) as product:
    matches = product.registered_identity(
        "91350900587527783P", authority="RA000092",
        known_at="2024-01-01T00:00:00Z")
    lei_matches = product.registered_identity(
        "300300KINDY1K0E9I032", authority="LEI",
        known_at="2024-01-01T00:00:00Z")
```

接口返回当时已可知的历史法律身份连接，保留所有歧义结果，不据此推断当前登记或上市状态。`operational_replay` 另受真实 `available_at` 约束。读取器重新核验完整性清单与入库证据的对应关系和审查计数，不能仅修改 PASS 标记绕过缺口。

v9 工作库为 `production_work_v14`。构建顺序：`cn_identity_collect` / 补充标题检索 / PDF 提取 → `cn_identity_audit` → `cn_identity_proofs` → `cn_identity_admit` → `cn_identity_review` / `cn_identity_reextract.py` → 测试 → `release` → `verify_release` → `finalize` → `package_release`。所有已发布版本保持不可变。

## v10 完整年报主营活动

从 302 份保留的完整年报中新增 61 条正式收入驱动暴露，覆盖 59 家核心企业；完整事实总数为 8,988。v9 的 8,927 条事实逐字节保留。财务附注中的发行人全称定义、证券代码与既有法律身份共同约束来源连接；原公告日末与身份证据的较晚者构成知识下界。

23 条记录使用 `issuer_and_subsidiaries_disclosed_principal_activities`，38 条使用 `issuer_reported_scope_unspecified_disclosed_principal_activities`。前者保留发行人及子公司的集合披露，后者保留未细分直接经营与合并经营的原文边界。二者均不证明发行人直接经营全部业务，也不新增法律控制、股权或具名供应链断言。`scope.business_segments` 保存披露的活动文字，`scope.description` 保存报告年度和观察性质。

许可经营范围、历史分立、未来布局、未定义集团主体、过长混合清单和无法确认发行人代码的报告继续 unresolved。隆基绿能和巨星科技各有一份后续修订披露，分别形成同一 exposure ID 下的新增观察修订；原报告年度不会变成虚构的业务生效日，后续报告不提及也不作为终止。已有相近活动的其他来源记录不会自动合并为同一范围，消费端应按 driver 和 scope 解释。

`principal_activity_admission.json` 保存入库、排除理由和原页定位；`principal_activity_page_validation.json` 保存对 1,326 个原始 PDF 页的重提取哈希核对。主营业务的定性 structural 暴露不含收入权重、数值敏感度或收益方向。该批仍不能关闭完整经营暴露审查。

v10 工作库为 `production_work_v15`。构建顺序为 `business_notes` → `principal_activity_admit` → `principal_activity_reextract.py` → 测试 → `release` → `verify_release` → `finalize` → `package_release`。历史构建脚本引用的父版本和工作目录守卫保留；重建旧版本须显式配置对应版本，不能向新默认库运行旧 admission。

## v11 暂停前交付与年度查询

650 家境内核心候选的逐公司年报目录已核对计数及分页，共 2,684 份完整报告及修订版。按用户本轮后暂停的安排，原文批次冻结为 361 份；另 2,323 份明确标记 `not_collected_at_user_pause`，不是不存在、已完成审查或无相关业务。完整清单为 `full_annual_download_results.json`，暂停边界为 `full_annual_collection_pause.json`。未完成传输的 `.partial` 文件不入库，恢复时需另建收集批次保留原记录。

v11 新增 4 条正式暴露，覆盖深圳能源 FY2023–FY2025 和川能动力 FY2024，共 8,992 条事实。v10 全部事实保持字节不变。深圳能源 FY2025 年报于 2026-04-17 公开，不能进入 2026Q2 期初；后续日内查询可见。不同年度采用不同 exposure ID，旧年度修订只更新该年度的证据。多年度观察不应当作同一时点可相加的收入权重。

```python
# 默认返回当时已知的最新报告年度；显式 report_year 可检查早期年度。
observations = product.reported_principal_activities(
    entity_id, known_at="2026-03-31T23:59:59.999999Z")
old_period = product.reported_principal_activities(
    entity_id, known_at="2026-03-31T23:59:59.999999Z", report_year=2022)
```

本接口目前只覆盖完整年报附注的入库清单；返回原始记录、报告年度和主体范围。空结果不是没有业务的证明。`operational_replay` 仍受真实加工时间限制。记录仍是来源中的经营描述观察，不推断连续经营区间、直接法律经营主体或控制权。

新增原页缓存使用工作区内 PyMuPDF 1.28.2，现有 pypdf 缓存保留原样。提取方式、缓存文件、版本和哈希见 `full_annual_extraction_results.json`。原页文字顺序按 PDF 内容顺序保留，不做 OCR 或静默文字修正；提取机制参见 [PyMuPDF 官方文档](https://pymupdf.readthedocs.io/en/latest/app1.html)。原文及提取运行时保留在工作区，离线数据包不复制这些大文件。

v11 工作库为 `production_work_v16`。本轮收集停止后，只进行 `full_annual_activities`、`full_annual_reextract.py`、测试、快照、独立验证和打包。02A 仍是未完成产品，用户暂停不改变完整性要求。


## v12 与 2026-10-26 候选关系补充

用户进一步授权主营业务相近、潜在上下游及地域关联的初步推断。`context_candidates.py` 生成独立、可复算的候选层，不改写 RC1 的具名商业关系定义。初步分类没有概率或强度分数；地址只是经营／地方政策背景，不证明献金、补助、国资份额或控制。当前港交所证券目录单独保留，不能回填历史。

```python
from entity_graph.context_candidates import ContextProduct
context = ContextProduct(release_directory / "context")
result = context.lookup(entity_id, known_at="2026-03-31T23:59:59.999999Z",
                        include_hypotheses=True)
```

默认只返回来源观察及地域解释，候选关系必须显式启用。每个候选保留两端观察 ID、规则、最晚可知时间及实际加工时间。每个分组按实体 ID 顺序截取至多五个对手候选，这个顺序不代表经济重要性或概率；完整分组成员保存在季度 `memberships` 中。未匹配不表示没有业务，过去年报只作为最近披露观察，不证明后来持续经营。规则为 2026 年编写的回溯研究方法，不能冒充历史已运行模型。

v12 增加两条明确币种的长城汽车 H 股柜台映射；两柜台共用证券 ID。其余历史港股代码参照保留在 context 层；币种或生命周期证据不齐时，不生成完整 RC1 mapping。FEC PAC 关联、宇树官网地点及吉利项目公示的检索状态见 `context/targeted_evidence.json`，这些不混入已证实供应链边。

当前 v13 使用 context-candidates-v2：产品应用、客户所属行业、制造设备、零部件等不自动归成企业自身制造或服务角色。v12 的候选 v1 已被替代，保留审计；正式 RC1 事实与 v12 全部逐字节一致。原始来源核验结果只在事实内容及父验证报告哈希一致后复用，并独立重放 v13 的 40 个季度／类型状态。
