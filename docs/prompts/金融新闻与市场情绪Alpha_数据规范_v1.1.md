# 金融新闻与市场情绪 Alpha：当前数据源与结构化中间层规范（v1.1）

> 2026-11-02 更新。取代 v1.0 中“20位跨微博/B站/格隆汇全量采集”的范围叙述。**当前工作是原始资料 → 规范化文本 → 结构化中间数据；因子和因子前体是下一步。**

## 1. 已确认当前范围

| 状态 | 来源 | 获取方式 | 对象 | 主要下一步用途 |
|---|---|---|---|---|
| 已有 | 金十数据、财联社 | 已实现的新闻采集与 Structured Events | 经济事件与预期 | News Alpha |
| API可用/待按实际响应映射 | CnOpenData 东方财富股吧 | 已取得 API | 个股散户帖子 | Retail Sentiment Alpha |
| API可用/待按实际响应映射 | CnOpenData 雪球 | 已取得 API | 投资者观点、研究帖、转发、新闻（须分类） | Professional / Narrative Alpha |
| **采集中** | B站七个固定账号 | 已有 Codex 采集动态、视频数据，视频派生 Markdown | 账号观点与市场信心 | Expectation Alpha |
| **拟加入、尚未抓取** | 格隆汇深度文章 | 以已认可的四名作者为候选，待确认实际可得数据与权限 | 研究型财经作者观点 | Professional / Narrative Alpha |
| **明确未启用** | 微博 | 无 | 不接入 | 不生成微博特征 |

**B站当前唯一账号白名单：**

| 作者 | UID |
|---|---|
| 只做核心的道士 | `476737284` |
| 战国时代-姜汁汽水 | `1039025435` |
| 星话大白 | `2233213` |
| 李大霄 | `2137589551` |
| 趋势天哥 | `1372241958` |
| 点金小侯 | `731771` |
| 史诗级韭菜 | `322005137` |

格隆汇此前认可的候选署名作者：**哥吉拉、沧海一土狗、林春木、弗雷迪**。仅限他们在格隆汇的合格署名文章；`depthRss` 是深度列表页面而非确定的 XML RSS 端点。不把格隆汇算作已经取得的完整数据。过去认可的其他大V不在**当前**采集名单里。

## 2. 输入资料的真实属性

- **B站动态**：可能是原创文字、带图片动态、转发、视频通知；应保存原文及对象关系，不把转发内容无条件算作作者自己的观点。
- **B站视频元数据**：BV号、标题、简介、发布时间、UP主UID、原始链接、捕获时间；若视频后来改题目要记录版本。
- **B站视频 Markdown**：可能为 AI 生成的笔记/总结，也可能包含实际字幕；必须识别 `ai_summary` 与 `transcript`。**前者不是UP主逐字稿**，不推断它具有视频没提到的完整观点、语气、精确价位或时间戳。
- **CnOpenData 股吧/雪球**：实际输入字段依照真实 API 响应；不先假设有评论全文、完整历史、作者身份或 PIT。雪球中公告/新闻等不计作投资者自己的立场。
- **金十/财联社**：保留原项目事件语义与映射规则，新数据先关联、去重，不修改已有事件标签体系。
- **格隆汇**：只有获准使用、作者署名确认的文章才进入正文处理；新闻整理、引用的专家判断和作者本人观点需分离。

## 3. 总体数据流

```text
采集器既有 raw 文件/JSON/Markdown
       ↓ 只读清点、去重和版本登记
raw_index + provenance（不修改原文）
       ↓ 可重复清洗与格式归一
normalized_documents + document_segments + observations
       ↓ 资产候选关联（不强制给看多/看空）
content_asset_links + document_relations
       ↓ 下一步独立 LLM/分类器提取
semantic_annotations（作者观点/引用/叙事/情绪/不确定性）
       ↓ 更后续的聚合与预测
factor_precursors → 日频四组因子 → 模型/回测
```

## 4. 中间层最低数据契约

### 4.1 Documents（内容对象）

```json
{
  "schema_version": "1.1",
  "document_id": "bilibili:video:BVxxxx",
  "platform": "bilibili",
  "source_kind": "bilibili_video",
  "source_content_id": "BVxxxx",
  "author_id": "731771",
  "author_name": "点金小侯",
  "canonical_url": null,
  "content_type": "video",
  "title": "示例标题（非真实采集）",
  "body_text": null,
  "published_at": null,
  "first_seen_at": null,
  "observed_at": null,
  "available_at": null,
  "material_type": "platform_metadata",
  "content_completeness": "title_only",
  "raw_file_path": "raw/bilibili/example.json",
  "content_hash": "sha256:example",
  "quality_flags": ["sample_only"],
  "parse_status": "success"
}
```

> JSON 仅展示字段与类型，不是实际采集样本。真实系统时间戳必须有时区，不明值使用 null。视频对应的 AI Markdown 应作为**派生内容对象或版本化附属材料**，其 `material_type=ai_summary` 和 `parent_document_id=bilibili:video:BVxxxx` 必须可追踪。

### 4.2 Segments（长文本切分）

`segment_id, document_id, segment_index, text, segment_type, markdown_line_range/char_span, section_path, time_span_if_real, text_origin, segment_hash, quality_flags`

Markdown 按标题、正文段、列表、引用区分；不能整篇截断。视频 Markdown 摘要的分段只能作为“二次材料中的语义线索”，不要冒充原声逐字引述。

### 4.3 Asset links（关联目标）

`document_id, segment_id?, target_type, target_id, surface_text, evidence_span, match_method, confidence`

市场/行业/个股/指数/商品独立标识。资产候选匹配不等于作者观点。复用已有资产字典、ZXF/ZFS/ZFT行业映射。一个文本可对应多个资产与多个观点。

### 4.4 Observations（时点与传播）

`document_id, observed_at, engagement_counts?, content_version, visibility, raw_snapshot_ref`

仅追加，不覆盖旧互动量。`published_at` 是内容发布时间，`first_seen_at` 是我们首次实际取得，`available_at` 是经过处理可用于策略的时刻；历史补录不能伪造早期可用性。缺失、零、失败和不适用要分别编码。

### 4.5 Processing provenance（处理过程）

`source_file_hash, parent_document_id, extractor_name/version, model_and_prompt_if_known, transform_version, processed_at, parse_errors`

包含对 Markdown 内容来源的审计：是否是原字幕、自动转录、LLM摘要、人工笔记或未知。必要时保留视频 Markdown 与视频元数据之间的联结，也保留相同内容在动态里的转发关系。

## 5. 下一步结构化语义与因子的接口，而非本轮执行任务

**语义层的一条记录建议定义为一个观点 × 一个目标：**

`unit_id, document_id, segment_ids, speaker_attribution, speech_role, target_id, price_stance, fundamental_stance, emotion, conviction, communication_function, action_claim, horizon, evidence_spans, material_type, confidence, annotation_status, annotation_version`

- **语义方向**：表达“看多、看空、震荡、谨慎、安抚、风险警示、没有明确方向”等；反问句/新闻引用/作者自己观点应分离。
- **未来收益方向**：需要下一步做时间对齐、构造因子与回测/监督学习才能判断，不能在清洗时直接生成“Alpha多空标签”。
- **四组候选因子**：`news`（事件信息、预期差）、`retail`（股吧看多看空/恐慌/关注）、`expectation`（固定7位UP主的观点变化、标题与视频笔记反映的方向，标明证据等级）、`professional`（雪球与将来格隆汇的叙事、独立论点、观点分歧）。
- **交叉研究方向**：新闻 → 研究型解释 → 大V传播 → 散户反应；叙事饱和、观点分歧、情绪—价格背离仅作为候选，不能预设极端乐观必定见顶。
- **表级契约**：输出需支持 `decision_date, cutoff, target_type, target_id, source_group, precursor_name, value, sample_count, effective_coverage, available_at, pipeline_version`。

## 6. 当前清洗开发的验收

1. 严格以七个UID映射作者，不用已失效的旧ID；当前没有微博数据，也不产生微博缺失零值。
2. 动态、视频元数据和视频 Markdown 可以关联，视频摘要标为 `ai_summary` 而不假冒逐字稿。
3. Raw 不被覆盖；重复运行幂等；同帖多次观测保留版本与时点；API快照与历史可用性区分。
4. 长文章、Markdown章节、多个资产、转发、引用、嵌套列表可正确分段；没有内容的图片不凭空编描述。
5. 有数据质量报告：来源覆盖、段落数、作者数、丢失/错误/重复与时区异常。
6. 能逐条追溯每个规范化字段来自哪个文件/帖子/Markdown段及处理版本。
7. 本轮**不做模型训练，不输出预测收益，不强行计算日频情绪因子**；下一轮再定义语义抽取与因子前体处理。

## 7. 给 Codex 的执行原则

可以要求 Codex **自己研究、比较并选择清洗方法**，但不能只说“找个好的清洗方案”。必须先列输入数据真实字段和问题，再评价可复现性、信息损失、时间正确性、成本与未来扩展，并实现可运行代码、schema校验与测试。在不可确认的地方用 `null + quality_flag`，不要让模型补全事实。

完整可执行指令另见：`Codex_Prompt_社媒数据清洗与结构化_v1.1.md`。
