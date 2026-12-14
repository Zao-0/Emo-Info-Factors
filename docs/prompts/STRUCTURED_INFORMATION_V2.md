# FinLM v2.1 共享结构与语义合同设计

状态：当前 prompts 共用的逻辑合同设计，2026-10-29。采集阶段的最小 provider_response、raw_retail_post 和 engagement_snapshot 机器合同已落在仓库根相对路径 `contracts/information-v2.1/`；其余语义层不因这些文件存在就视为已实现。本设计用于防止各模块独立发明字段含义；实施时复用已落地合同，并对尚缺部分统一完成扩展、registry、adapter 与验证器，在 manifest 中记录实际路径。

## 1. RC1 兼容与记录粒度

冻结的 raw news / structured event / action / cluster / episode 仍按原合同读取和验证。尤其保留“一份来源文档修订对应一个 RC1 文档级记录，内部为 events[]”的封装。统一索引通过精确的子事件引用访问原子事实，不把同一文档级记录复制成多个互不相干的 canonical 记录。

新增信息基座可由外层索引/adapter 实现；不把所有公共字段强塞入旧 RC1 对象。新社交 raw、opinion、KOL、narrative、mapping、reference、factor coverage 使用独立版本命名空间。对旧数据的升级创建新版本及 ID 映射，不覆盖原始记录。

逻辑主类型：`news_event`、`retail_opinion`、`kol_statement`。新闻另关联 `news_narrative_observation`，其事实、记者叙事和被引用者观点保持独立。具体枚举字符串在共享 registry 落地时统一，不要求一个逻辑实体对应一个物理文件或表。

原始文档、修订、原子观点、原子事件、作者和标签是不同计数单位。一个帖子涉及 A/B 两个目标时可拆观点；一个观点含多个功能标签时不能计为多次发言。程序生成稳定身份、修订和重复内容关联，LLM 不生成 ID 或时间元数据。

## 2. 公共信息基座

| 逻辑字段 | 含义与要求 |
| --- | --- |
| record_id / information_type | 结构化记录身份与类别，配合 schema 版本 |
| source_id / source_document_id / source_revision_id | 实际来源及精确内容版本，不能只引用会变化的 URL |
| author_reference / speaker_reference | 发布者身份与实际表达主体；引用他人时分开，作者未知允许保留未知 |
| published_at / known_from / first_seen_at / available_at | 按第 3 节分别处理 |
| mentioned_entities / mentioned_securities | 原文提及与解析结果，未消歧提及可保留，不凭简称猜股票 |
| industry_scope / theme_scope / market_scope | 原文范围及映射依据，不自动展开到所有证券 |
| target_refs / mapping_status | 指向 03 的目标映射；允许暂未解析，不以股票代码作为唯一目标 |
| content_summary / evidence_refs | 摘要与原文证据分开，摘要不能替代原文 |
| provenance / extraction_version | observed、inferred、enriched、derived 按真实来源区分；保存模型、prompt、registry 版本 |
| quality / missing_reason / coverage_ref | 原文覆盖、提取状态、无法判断原因和采集覆盖引用；精确字段按新合同实现 |

公共字段可按类型条件必填。缺乏历史发布时间证据时不得编造时间以通过验证，保留时间精度/状态并限制其回放资格。

证据至少定位原文文档修订、字段/段落或字符范围；视频文本还保留字幕/转写来源及可用的时间段。数值派生保存公式、输入引用和方法版本，不能把 enriched 或 inferred 伪装成原文 observed。

## 3. 时间语义与可用性

- `published_at`：该内容/修订的来源发布时间。原帖时间与编辑时间分别保留，不能把新正文放回原帖时刻。
- `known_from`：该具体信息最早有证据证明已公开的时点，可能晚于页面最初发布日期。推导信息须考虑全部必要证据的公开时间。
- `first_seen_at`：采集系统首次观察该内容版本的实际时间，不能回填为发布时间。
- `available_at`：当前数据对象实际可被下游使用的时间；raw 到达、语义提取、链接和因子各有自身可用时间。结构化结果不能早于处理完成或任何必要输入。
- `observed_at`：互动快照、删除状态等被实际观察到的时间。观察到删除不证明准确删除发生时间。

operational replay 同时约束内容公开资格和实际可用时间。historical reconstruction 只对具有同期内容版本证据的公开信息做明确标记的重建，保留晚采集/晚提取时间与方法版本；不得利用未来收益、新闻、修订、作者表现或无法还原的滚动页状态。两种模式分开产物和报告，不能以 reconstructed 数据宣称已实时可得。

股吧研究日池使用主帖的 `post_time` 和回复自己的 `reply_time`，统一换算为北京时间。交易日 T 的窗口从上一交易日 12:00（含）至 T 日 12:00（不含），周末发布的评论进入下一交易日午前池。每条原文保留版本、实际收件时间与晚收标记。读取父帖上下文时分别检查父帖的发布时间、版本和可用时间；实盘回放额外检查收件与处理完成时间。

公共信息重建可以重新测量过去可见的文本；模型/标签规则的拟合区间仍必须可审计，不能用测试期收益校准语义。互动、作者粉丝数和修改状态只可用于其有证据的观察时点。

## 4. 原始社交内容

`raw_retail_post` 与 `raw_kol_content` 至少表达：来源/平台/账号/作者稳定引用、平台内容 ID、文档修订、URL、公开与采集时间、允许保存的正文及标题/简介/字幕/转写、内容类型、语言、原文 hash、内容覆盖、采集版本。

明确 original / repost / quote / reply 及父帖/被引内容引用；不可取得的父帖或视频正文标缺失，不补写。原文编辑、删除/不可访问状态与提取版本分别保存。采集幂等：相同内容修订不重复写为新帖；新的互动观察不伪装成正文修订。

互动快照独立保存计数、指标名、observed_at、来源及缺失状态。0 表示观察到真实零，未获取不填零。跨平台作者身份或内容等价关系需要证据；否则保留平台内 ID 与覆盖限制。

## 5. Structured News Event 与新闻叙事

01C 保留 RC1 的 event taxonomy、economic actors、action、event status、lifecycle、source-perspective channels / economic direction、measurements、comparisons / surprise、evidence，以及 economic_action_id / event_cluster_id / event_episode_id 的现有语义。

事实陈述的经济方向不代表股票看多/看空，原文有指控/计划/否认时保留断言状态。来源确实说过，不等于所声称的事实已经被证实。

独立 `news_narrative_observation` 至少包含：原文与表达主体引用、target、叙事方向/强度、引述状态、证据、时间、提取版本。客观利润下降不自动生成负面记者情绪；被引机构的看法不能冒充编辑部观点。事实记录与叙事记录共享原文身份以支持防重复计分。

NEW / UPDATED / CARRIED 表示本次报道相对于截至当时已知事件的新增/更新/重复事实状态，不等于事件生命周期或报道数量。沿用已验证的等价 sidecar 语义即可；如果历史上下文不足，保留 context_missing/unknown 候选状态，不一律判 NEW 或恢复全历史重跑。

## 6. Structured Retail Opinion

逻辑专属字段：opinion_id、post_id、author_id、speaker_reference、target、textual_sentiment、investment_stance、stance_intensity、subjective_certainty、event_fact_stance、claimed_trading_action、event_reference_candidates、evidence。

必须分别回答：文字情感如何；对目标投资方向持何立场；如何看待某事件的真实性/意义；声称采取或计划采取什么交易行为。交易动作附 `self_reported_unverified` 等明确状态，不转换成成交、持仓或资金流。

registry 必须区分可判断的 neutral、mixed、没有表达立场、无法判断 unknown。主观确信是作者的表达，extraction confidence 是模型识别可信程度，不能混用。数值分数必须由有锚点的标签映射产生，原标签和证据保留。

因子先按作者×目标×窗口聚合同一作者有效观点，再按作者合成；不同平台未解析身份只能得到平台内独立作者数。拆分出多个观点不能增加作者计数。

## 7. Structured KOL Statement

逻辑专属字段：statement_id、author_id、account_reference、speaker_reference、target、market_outlook、outlook_intensity / outlook_score、management_functions[]、subjective_certainty、event_reference_candidates、evidence。

outlook 的看多/看空/中性/混合/未表达/未知，与 management function 分轴。`cautious` 等修饰需在 registry 中明确为条件或强度，不无条件压成 bearish 或另造不兼容方向。

management function 候选及语义边界：

| 候选 | 需要文本支持的语言功能 |
| --- | --- |
| confidence_promotion | 主动鼓励或维持信心 |
| reassurance | 针对已表达的担忧、负面变化或恐慌进行安抚 |
| optimism_amplification | 强化、放大已有乐观或看涨叙事 |
| risk_warning | 明确提醒风险或不确定性 |
| sentiment_cooling | 劝阻狂热、追涨或过度乐观 |
| expectation_reframing | 改变理解某信息/市场预期的解释框架 |
| neutral_analysis | 可判断的分析表达，未呈现上述明显管理功能 |
| unknown | 证据或语境不足，无法判断 |

这些是待校准并统一发布的类别，不是对真实动机或实际影响的认证。功能项记录 category、intensity、evidence、assessment status，允许多标签/主次标签且共享原子 statement/span 身份。无相应功能可计 0 的前提是已明确评估为 absent；缺少该标签、文本不全或 unknown 不能自动给 0。neutral_analysis 和 unknown 不作为正向管理强度相加。

强度可从 0 无、1 弱、2 中、3 强的序数锚点起步；具体文本锚点、正反例、重复标注与跨样本一致性先落 registry，再批量评分。outlook [-1,1] 也必须可追溯至校准定义，不制造无依据精度。

作者自身历史 outlook 和功能基线、方向变化、群体 regime 由 04 计算，不在单条提取时猜测。历史不足时允许缺失，不强求每天有 regime，不用粉丝数直接当预测能力权重。

## 8. 目标映射与事件引用

`information_target_mapping`：原始信息引用、target_scope（security / industry / theme / market）、目标 ID 或 unresolved 状态、明确提及/范围依据、证据、映射方法与版本、known_from / available_at。非证券实体提及可以保留为 mention，尚无上述目标时不强制制造证券。

只做直接身份和文本范围映射。不读取关系图路径来推断客户/竞争者影响，不用行业相同证明两个企业相关，不以模糊相似度伪装因果。行业/市场广播留给 06 并保留 PIT 成员和源范围。

`event_reference`：引用内容记录/版本、被引用 event/action/cluster 的精确身份、reference_method（explicit_reference / semantic_reference / unresolved）、reference_confidence、evidence、reference_time、reference_cutoff、linker_version 和链接可用时间。

reference_time 是实际建立或修订链接的时间；reference_cutoff 是被解释内容版本当时的历史信息边界，不能以今天为 cutoff 搜索未来事件。候选事件的公开证据须不晚于该边界；operational 模式还受实际输入可用性限制。在决策 cutoff 下只使用当时符合该 replay 模式的链接版本。后来的修订不回写旧引用。

允许多个有依据的事件引用，也允许没有事件引用。仅主题相同不能强制 callback；事件发生时间早不证明它当时已经公开。callback 表示文本讨论对象，不表示企业间经济传导。用于统计的每个链接须达到事先设定的质量阈值，未解决项单列覆盖。

## 9. 因子表与覆盖

逻辑产物为 daily_fact_factors、daily_sentiment_factors（按 retail / kol / news_narrative / cross_source 等分组）及 factor_coverage，可共享一张带 family/group 的表。

每行至少可还原：factor_id/version、目标 scope/ID、决策 session/cutoff、窗口、值或缺失状态、有效帖子/作者/事件数、来源与输入版本、coverage 引用、replay 模式、available_at。定义存 registry，行保留定义引用。

factor_definition 至少包含 factor_id、factor_family、source_group、target_scope、input_fields、aggregation_window、aggregation_method/formula、normalization、missing_policy、effective_sample_count 定义、coverage_requirement、point_in_time_rule、interpretation 和版本。确切最低样本数在运行前设置，不把玩具例子的 4 人或 100 人当普遍阈值。

coverage 记录采集范围/采样框、预期与成功观察单元、缺失原因、标签有效率和 callback 有效率。无法知道平台全量分母时报告本采样框覆盖，不虚报全市场覆盖率。共同样本对比需明确覆盖条件，数据源变化不能被误认成情绪变化。

具体数学定义由 `04_INFORMATION_FACTOR_ENGINE.md` 统一。经济数值、文本情绪、投资立场和管理功能不跨量纲直接相减；交互保留分量与标准化依据。功能多标签计数与总体强度必须有各自去重口径。

## 10. 合同落地与质量门禁

由共享合同实施步骤统一输出：版本声明、最小 schema/registry、RC1 adapter、旧到新字段/ID映射、正反例、跨记录与时间检查、变更说明。各模块在 manifest 引用这一个版本；冲突在共享合同解决，不在单模块静默覆盖。

最低边界样例覆盖：无股票代码、同帖多目标、引述归属、事实负面但投资看多、未知与中性、KOL 同方向不同功能、多标签重复计数、原帖编辑/删除、晚采互动、缺失覆盖、未来事件误链接、旧事重提、客观新闻无叙事情绪、单位/期间不同不可直接聚合。

旧 RC1 数据按旧验证器继续通过，新记录按扩展验证器校验。机器结构通过不等于语义正确；抽样证据审阅和一致性评估另行报告。只有已验证字段才进入正式因子；未实现 schema 的候选示例留在隔离区。
