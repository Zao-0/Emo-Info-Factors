# 03 — 轻量目标映射与事件回指（FinLM v2.1）

执行前完整阅读同目录 `00_PROJECT_SPEC.md`、`INFORMATION_SOURCE_REGISTRY.md`、`STRUCTURED_INFORMATION_V2.md`。本文件替代旧 `03_EVENT_ASSET_BUILDER.md` 的执行职责。本轮范围由 `run_manifest` 固定；阅读 prompt 不等于启动采集或全量重算。

## 目的

把新闻事实、散户观点、大 V 发言及新闻叙事观察关联到其明确讨论的实体、证券、行业、主题或市场，并识别观点是否引用某个当时已知的新闻事件。

本模块不建设企业关系图，不要求弄清合作、竞争、供应链、政商关系或经济传导。不得调用旧图谱任务作为前置步骤，不通过 relationship graph、exposure、父子公司传导或多跳路径扩散事件。原文明示的合作等事实仍由新闻事件记录保存。

## 输入

- 01C 的新闻事件及叙事观察、02A 的散户观点、02B 的大 V 发言，及原文证据、源修订和共同时间字段。
- 有来源与版本的轻量名称/别名索引、证券身份映射、行业/主题/市场词表；缺失身份允许 unresolved。
- 截止查询时点可用的事件/action/cluster/episode 索引；无法确定身份时保留 provisional。
- `run_manifest` 的样本范围、回放模式、时区、决策截止、候选检索窗口、引用判断阈值及配置版本。

## 输出

- `information_target_mapping`：信息记录与目标的映射、范围、方法、证据、消歧状态、可得时间、映射版本。
- `event_reference`：观点或后续报道对新闻事件的引用，保留引用的事件层级与准确 ID。
- 按截止时点查询的统一信息索引，以及 unresolved、候选冲突、时间排除、覆盖报告。
- 确定性重跑和版本迁移说明；不输出股票收益方向或目标公司经济影响。

## 依赖与 Schema 引用

共享逻辑合同以 `STRUCTURED_INFORMATION_V2.md` 为准。复用仓库根目录 `contracts/rc1/schemas/entity.schema.json`、`contracts/rc1/schemas/security_mapping.schema.json`、`contracts/rc1/schemas/structured_event.schema.json`、`contracts/rc1/schemas/economic_action.schema.json`、`contracts/rc1/schemas/event_cluster.schema.json`、`contracts/rc1/schemas/event_episode.schema.json` 中适用的冻结字段与身份语义。

v2 映射和 callback 使用独立扩展合同；不得把新字段或新方法塞进冻结 RC1 `event_asset`。需要 RC1 兼容视图时，仅对真正满足该合同的直接证券关联显式适配并记录版本。旧 relationship、exposure、图快照和 impact_output 均不是依赖。

## 实施步骤

1. 校验输入的记录版本、证据、源修订和时间字段，固定本轮索引快照、检索配置及确定性排序。
2. 按每条观点/发言自己的 target 消歧。明确讨论公司时可根据当时有效且已知的发行人映射找到证券；同名无法消歧时保留原始 mention 和 unresolved。提到公司不代表对其每种证券表达同一立场。
3. 保留原始范围：行业、主题或整个 A 股市场观点直接关联相应 scope，无须强配股票代码。明确参与者映射不构成沿企业关系的传播。
4. 为 callback 构造时间受限候选集，再检索明确标题/公告/事件 ID 或语义候选；仅共享公司名、话题或发布时间不足以证明同一事件。
5. 比较参与者、发生锚点、动作、对象、范围及原文引用，形成 `explicit_reference`、`semantic_reference` 或 `unresolved`。LLM 可提候选；最终结果必须有证据和版本化判定规则。
6. 保存 `event_reference_id`、被引用事件/action/cluster/episode ID、`reference_method`、`reference_confidence`、`evidence`、`reference_time`、`reference_cutoff` 及方法版本，实际字段名称服从共享合同。RC1 文档级 events[] 必须定位具体原子事件，不能只凭文档 ID 指代其中任意事件。置信度表示引用可靠程度，不表示经济影响强度。
7. 一个内容明确引用多个事件时可保留多个关联和对应证据跨度；输出记录/事件去重键供聚合使用。无法可信关联时仅保留目标映射。
8. 输出可按时点查询的索引和 QA。行业/市场特征向股票的广播留给 06，不能在此复制成多条公司独立事件。

## 时间规则

- `reference_time` 是实际建立或修订链接的时间；`reference_cutoff` 是被解释内容版本当时的历史信息边界。不得用今天的链接时间或未来批次结束时间替代 reference_cutoff。具体时间字段和操作/重建两种模式服从共享合同。
- 操作回放按实际可用时间过滤；历史公开信息重建另建视图，使用有历史修订证据的公开可得时间，保留实际采集、提取和映射时间，不能声称后建结构化记录当年已在系统中可用。
- 原文、事件证据、身份映射及 callback 版本必须满足本轮回放的可得性约束。候选事件证据不得晚于被解释内容的引用截止，不得用后来发生的事件解释早先帖子。
- 历史上对未来事项的预测只能关联当时存在的预测/计划事件，不能关联后来的实际结果。原帖子被修改时按各修订自己的时间建立引用。
- 后续消歧和新证据生成新映射版本，不能覆盖旧快照。过去截止重放时必须得到当时的映射状态。

## 质量检查

- 覆盖公司同名、证券更名/多上市地、无股票代码的市场观点、多目标相反观点、行业趋势无事件、明确引用、相似但不同事件、未来事件干扰等样本。
- 核验映射主体是否为原文讨论对象；quoted speaker 和 publisher 不得替代观点 target。
- 分来源/记录类型报告 callback 准确率、未解决率、错误合并率、时间排除数，不通过强制绑定降低 unresolved。
- 使用无企业图、无 exposure 数据的输入完成闭环；隐藏图查询视为范围回归。
- 核验重复引用的幂等、证据可追溯和聚合去重键。

## 验收标准

每条 admitted 映射与 callback 可追溯到源修订、证据、身份和方法版本，无依据记录明确 unresolved。未来事件和后来映射修订不能改变旧截止结果。三类信息均可在无企业图条件下进入 04，行业/主题/市场范围保持完整。提交有限样本、缺口清单、确定性重跑和时间泄漏检查，不以回报表现证明关联正确。
