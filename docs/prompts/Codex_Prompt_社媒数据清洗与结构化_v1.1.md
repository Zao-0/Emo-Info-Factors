# Codex 执行 Prompt：金融新闻与社交舆情数据清洗、标准化、结构化中间层（v1.1）

> 本 Prompt 用于**当前工程的一次独立开发任务**。请先检查仓库与真实样本，再研究、论证并实现适合现有文件组织方式的清洗与数据标准化方案。无需重建已有采集器；不要在本任务开发交易因子、收益预测或回测。日期：2026-11-02。

## 1. 当前确定的来源与边界

**当前正在采集的B站账号（白名单，必须严格按 UID 匹配；过去讨论的20人名单不再作为采集范围）：**

| 作者 | B站 UID |
|---|---|
| 只做核心的道士 | `476737284` |
| 战国时代-姜汁汽水 | `1039025435` |
| 星话大白 | `2233213` |
| 李大霄 | `2137589551` |
| 趋势天哥 | `1372241958` |
| 点金小侯 | `731771` |
| 史诗级韭菜 | `322005137` |

- 已有或正在采集：这些账号的**文字动态**、**视频元数据**，且**每个视频已有一篇派生 Markdown 文档**。先检查真实文件的样式及路径，不假设文件内容是逐字稿；不得擅自重新抓取、转录或总结视频，也不自动抓评论、弹幕。
- 继续使用：已有**金十、财联社新闻**及 Structured Events 工程；现有 **CnOpenData 东方财富股吧帖子 API、雪球帖子 API**。先复用已有输入和接口，不猜测字段或偷偷替换采集方式。
- 候选新增：**格隆汇**，重点考虑此前认可的四位署名作者：**哥吉拉、沧海一土狗、林春木、弗雷迪**。目前尚未正式采集；请仅预留 Adapter 与作者过滤规范，先检查页面/授权与字段可行性，不将其伪装成已运行来源。`https://www.gelonghui.com/depthRss` 为深度文章列表页，不预设是 XML RSS 接口。
- **微博当前不启用**。禁止为微博开发/运行采集器，也不要把过去的微博大V名单误认为当前采集名单。
- **不增加其他平台或账号**；对所有来源按既有授权和平台规定处理，不绕过访问限制；绝不发布、点赞、评论、私信、关注或作任何平台写入操作。

## 2. 本轮真正目标

将各来源不一致、可能缺失或包含派生内容的原始文件，整理成**无损可追溯、可重复处理、适于后续语义提取及因子构造的中间数据层**。

严格分离四层：

1. `raw`：已有抓取响应、原始文本、Markdown、HTML或其他原文件，**只读，不修改，不覆盖**。
2. `normalized`：确定性的清洗、字段标准化、时间标准化、内容分段、身份与资产候选链接；文本含义不得被清洗过程重写。
3. `semantic_annotations`：**下一步**可由LLM/分类器从规范化文本抽取的观点、叙事、情绪与事件关联；本轮只定义接口和可选小样本示范，不全量跑LLM。
4. `factor_precursors / daily_factors`：**更后续阶段**按市场/行业/个股/商品及决策时间聚合；本轮定义数据契约和候选指标，不进行训练、回测或宣称 Alpha。

## 3. 先研究方案，再做实现

请阅读仓库文档、当前数据样本、现有新闻结构化/schema、CnOpenData真实API响应或已有缓存、B站7个账号的视频 Markdown及动态数据。对于每个输入类别，统计真实字段、编码、可得时间、缺失和重复情况。优先寻找现有代码可以复用的处理环节。

请**自行调研和对比合适的数据清洗方法**（本地可查的技术文档、已有依赖、常见ETL实践），在 `docs/cleaning_design.md` 简述至少两种可实施方案的优劣：如以 JSONL/Parquet/SQLite 哪种作为主格式、Markdown 怎样分块、如何做原文去重和跨文档引用。依据当前数据规模、依赖、维护成本作选择。不追求复杂技术栈、不做无用途的大型知识图谱。外部资料仅用于技术参考，不新增数据来源。

调研结束**直接完成可执行实现与测试**。仅在遇到无法根据仓库或样本确定、且会造成数据不可逆损失的关键问题时，列为 `open_questions`，采用保守且可逆的默认处理，不要凭空发明字段。

## 4. 建议的逻辑对象与最低字段

允许调整物理存储和文件布局，但必须保证以下逻辑结构可导出为 JSONL，且提供 schema/示例与转换方法：

### A. `documents`：一条来源内容一条记录

- `document_id`：由 `platform + source_content_id` 等稳定标识确定；历史版本不得更改对象身份。
- `platform`, `source_kind`：枚举，例如 `bilibili_dynamic`, `bilibili_video`, `cnopendata_guba`, `cnopendata_xueqiu`, `jin10`, `cls`, `gelonghui_article`。
- `source_content_id`, `canonical_url`, `author_id`, `author_name`, `author_registry_id`（可空，B站按UID准确映射）。
- `content_type`（动态/视频/帖子/新闻/专栏）、`title`, `body_text`（如有）、`language`、`content_hash`、`raw_file_path` / 原始响应索引。
- `published_at`, `updated_at`, `source_observed_at`, `first_seen_at`, `processed_at`, `available_at`；以 **UTC+显式时区信息**保存，缺失为 `null`，不得把采集日臆造为发布日期。
- `material_type`: `original_text|platform_metadata|transcript|ai_summary|article_body|unknown`。当原文与 AI 生成 Markdown 并存时明确区分。
- `source_reliability` / `completeness`：客观记录例如 `title_only`, `description_only`, `summary_only`, `full_text`, `unknown`；不得用模型猜测补齐原文。
- `ingestion_run_id`, `schema_version`, `quality_flags`, `parse_status`。

### B. `document_segments`：细粒度可追溯文本块

- `segment_id`, `document_id`, `segment_index`, `text`, `segment_type`（title, body, markdown_heading, markdown_paragraph, bullet, blockquote, image_caption, transcript_chunk, summary_chunk 等）。
- `source_span`（原文字符范围、Markdown行号或标题层级；能提供多少算多少）、`video_time_start/end`（**仅真实存在时填写**）、`text_origin`（作者原文/转述/第三方引用/模型摘要/不确定）。
- `parent_segment_id`、`section_path`（若有）、`segment_hash`、`quality_flags`。

### C. `content_asset_links`：一个文档或分段关联多个目标

- `document_id`, `segment_id`（可空）、`target_type`（stock/industry/market/commodity/index/unknown）、`target_id`、`surface_text`, `link_method`, `confidence`, `evidence_span`。
- 匹配优先复用现有资产字典和行业分类 ZXF/ZFS/ZFT，保持代码和市场命名空间，避免“黄金”无条件绑定某一只黄金股。**清洗阶段可以仅输出资产候选，不强制判定作者在看多该资产**。

### D. `observations`：多次观测/互动快照

- `document_id`, `observed_at`, `like_count`, `reply_count`, `repost_count`, `view_count`（有则存）、`visibility_status`, `raw_snapshot_ref`；只追加，绝不把当前互动量覆盖到旧时刻。

### E. `processing_provenance`：派生路径与可重现性

- `document_id`, `source_file_hash`, `parent_document_id`（视频笔记对应哪个BV号）, `extractor`, `extractor_version`, `llm_model`（已知则填）、`llm_prompt_version`（已知则填）、`transform_version`, `processed_at`, `errors`。
- 如果一个视频 Markdown 来自 BiliNote/LLM 的**精简笔记**，它就是**二次加工的摘要**；不能把摘要中的话冒充视频的逐字引用。保留 `summary_only` 和不确定性。没有真实时间戳就不生成时间戳；不得编造遗漏的视频论点。

### F. 下一步接口 `semantic_annotations`（本轮只定义契约）

预留 `unit_id`, `document_id`, `segment_ids`, `target_id`, `speaker_attribution`, `speech_role`（作者本人观点/第三方引用/新闻转述/疑问/摘要/未知）、`fundamental_stance`, `price_stance`, `emotion`, `conviction`, `communication_function`, `horizon`, `action_claim`, `narrative_ids`, `linked_event_ids`, `evidence_spans`, `annotation_status`, `model_version`, `prompt_version`。

不要把“作者表达看多”直接转化为“预测未来正收益”；不要在本轮生成未来收益标签。B站视频 Markdown 如果是AI摘要，后续的作者立场只能标记为基于二级材料推断，不能标为可核实逐字原话。

## 5. 文本清洗与去重原则

- 保留 raw bytes 与原始 Markdown；对 HTML 实体、空白、无意义页面控件文本、编码错误、无关模板进行可重复的清洗；**保留否定词、疑问、百分比、金额、股票代码、emoji、标点、引用范围**，不能为了清爽删掉影响金融语义的内容。
- 不能把长文只截前800字符；Markdown 按标题/段落/列表/引用分段，不在清洗时丢掉结论。保留图片、图表和外链占位及原引用，图像未解析时标 `unparsed_media`，不要猜测图像内容。
- 建立精确去重和近似重复检测：**同一平台同一内容ID的版本**、不同动态转发同一视频、文章被新闻转载、相近标题不同文章，要分别识别，保留传播及版本信息；不可把高度相似的独立作者观点粗暴合并。
- B站视频与动态如果指向同一BV号，应保留两个来源曝光记录及 `related_document_id`，避免同一个观点被无意算两票。
- 时间解析必须明确原始格式、时区、失败原因；历史补录不应因为发布时间较早而被当作当时可用。`available_at` 不能早于真实进入本系统的可用时刻。
- 缺失 `null`、真实零 `0`、不适用 `not_applicable`、解析失败 `failed` 区分开；异常进入隔离列表，绝不静默赋中性、0互动量或假时间。
- 来源中的营销内容、转发、媒体新闻、普通投资者帖子保留 `content_role_candidate`（可空），但不靠平台名称将雪球帖子全部标成专业情绪。

## 6. 质量检查与验收

请基于仓库真实文件建立自动化测试与小型人工审查报告；至少覆盖：

1. 七个B站UID的白名单匹配：必须准确，尤其 `476737284` 与旧UID、`731771` 与旧UID不能混淆。
2. 动态纯文本、带图片说明、转发、视频标题/简介、长篇视频Markdown、Markdown只有摘要没有逐字稿。
3. 原文跨段、列表、引用、带否定的看涨/看跌、含多个资产或行业、黄金与黄金股歧义。
4. 同一BVID出现在动态和视频、同一内容多次采集、帖文修改、缺时间戳、不同互动快照。
5. API字段缺失、不同日期采样失败、Unicode/HTML转义、重复新闻、非法或不完整输入。
6. 同一输入重复运行结果幂等，变更某篇 Markdown 后只影响其派生对象；原文件和既有新闻文件不被覆盖。

输出数量与质量统计：来源文档总量、有效量、重复/跨发量、解析失败量、字段缺失率、B站作者覆盖、Markdown可追溯率、时间解析成功率、资产候选匹配率，以及对应异常样本路径。**不能把未采到的日期解释成“无人讨论”。**

## 7. 本轮交付物与工作方式

请在仓库内交付：

- `docs/source_inventory.md`：实际输入路径、来源、真实字段、样例与缺失情况；
- `docs/cleaning_design.md`：你自主研究的清洗方案比较、最终选择、折衷及不确定性；
- `docs/normalized_schema.md` 和 JSON Schema / Pydantic 定义；
- 清洗/归一化的可运行代码与 CLI（支持 `--input`, `--output`, `--dry-run`, `--incremental` 或项目中相应接口；路径按实际仓库调整）；
- `samples/` 中的脱敏标准化结果与若干特意保留的异常样本；
- 测试、数据质量报告、增量运行与失败恢复说明；
- `docs/next_stage_contract.md`：下一步 LLM观点抽取、新闻事件/叙事关联及因子前体所需的字段约定，**不要提前实际回测或训练价格方向模型**。

先说明发现的真实数据组织情况，再实现。最终总结应列出：已处理的真实数据量、最重要的清洗规则、无法保证的内容（尤其视频摘要的语义完整性）、未开通的格隆汇、明确未启用的微博，以及接下来可以直接交给“语义抽取 Agent”的输入目录/调用方式。

**禁止事项**：不新增数据源，不自作主张修改新闻 Structured Events 语义体系，不从摘要编造视频原话，不将网站当前点赞量回填成历史点赞，不使用未来收益进行清洗打标，不上传内部数据或 API Key，不为已登录账号执行任何平台写入行为。
