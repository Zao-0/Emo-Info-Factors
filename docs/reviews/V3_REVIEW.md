# FinLM Structured Event v3 审查
审查输入：structured_event_20260916_v3.json；对照：structured_event_20260916_v2.json。
合同：用户此前提供的 FinLM_v1.0.0-rc1.zip，未修改其中 schema/registry/validator。

## 结论
可以把 v3 作为后续模块的联调数据，开始实体/关系/暴露维护、Event–Asset Builder、RuleImpact、市场因子、训练与评价框架开发。
尚不适合把整份数据标为语义金标准，或据此批准不经质检的全量历史生产。开发放行与数据质量最终验收分开。

## 本次实际执行
- 严格 JSON 解析：无重复对象键、无 NaN/Infinity。
- 对全部 1157 条记录执行 RC1 SchemaSuite.validate('structured_event', record) 和 semantic(...)：0 错误。
- v2/v3 的 document_id 集合相同，document_meta 均相同；没有以更换样本造成表面改善。
- 753 份文档可从文件内部得到与记录 hash 一致的完整文本；这些文档的 3427 个去重证据项，其切片与 quote、hash 内部比对未发现不一致。这不是独立原始新闻核验。
- 固定 seed=20260922，从 371 条 no_events 中抽取 50 条查看标题/文件内原文；另复查指定回归案例和长文本。不据此宣称总体召回率或精确率。
- 没有执行原始新闻/实体/关系/动作等外部记录组成的闭合 bundle 验证，因为本次 v3 文件没有包含这些配套数据。

## 全量指标
| 指标 | v2 | v3 |
|---|---:|---:|
| 文档数 / 唯一 document_id | 1157 / 1157 | 1157 / 1157 |
| 事件数 | 799 | 1158 |
| 无事件文档 | 697 (60.2%) | 371 (32.1%) |
| 有 semantic channel 的事件 | 181 (22.7%) | 408 (35.2%) |
| reports_reviewed_development | 495 (62.0%) | 203 (17.5%) |
| 有任意 measurement 的事件 | 603 | 713 |
| 有实际 JSON 数字 measurement 的事件 | 284 | 358 |
| measurement 总数 | 1148 | 1372 |
| JSON 数字 measurement 数 | 664 | 835 |
| categorical measurement 数 | 484 | 537 |
| 不同 metric 名称 | 582 | 649 |
| 多参与者事件 | 493 | 749 |
| known_from 等于本来源 published_at | 1157 | 1157 |

326 份原 no_events 文档现有事件；没有原有事件文档被改成无事件。
有 measurement 不等于有数值，也不等于抽取准确。v2 的“约18% generic”口径若包含 attributed_digest_assertion，不能与仅 reported_* 的口径混用。

## 已改好的回归案例
- Meta ARKE 文档 doc_jin10_20260915220907721800：5 个事件，分别描述部署计划、测试、下一代部署、降本预期和效率声明；没有把规划直接变成完成事实。
- Anthropic 产品发布 evt_9fc2fa1febf22ea08574344c：product_portfolio / not_applicable。
- Oracle 裁员 evt_b27fdb851c65d54fd3de9c83：layoffs + reduces_workforce + workforce / decrease，未编造精确裁员幅度。
- 纽约联储制造业指数 doc_jin10_20260915203002189800：保留 actual=7.6、consensus=15、previous=20.6，派生差值 -7.4、-13，引用可追踪。

## 保留问题
### 单位词表缺口（已复现实验）
RC1 registries/vocabulary_v1.json 的 units 没有 barrel、tonne。
库存例 doc_jin10_20260916045156686800 将“714.4万桶”存为 inventory_change + category 字符串，方向 unknown。
在内存中将该测量改为 value=7144000、unit.code=barrel、value_type=absolute_change：
- JSON Schema 结构检查通过；
- semantic 检查拒绝，报 unregistered unit。
因此必须补充分版本的单位词表和换算测试，不能只反复要求 LLM 输出数字，也不能把物理量伪装成 count、category 或无单位 ratio。
只修改 metric 名称而将 tenor/比较角色/原名留在自由文本中的 canonicalization 仍未完成。

### channel 家族覆盖不均
- 16 个 demand_update 事件全部无 channel。
- demand、narrative_sentiment、narrative_intensity 均零输出。
- macro_activity 51 条全部 unknown，inflation 15 条全部 unknown，inventory 6 条全部 unknown。
unknown 本身合法；不能因为有正数或负数就忽略经济轴/比较口径。但已明确标为周度库存变化的正负值不应机械 unknown。
不将覆盖率当准确率，不要求所有事件硬输出 channel。

### 仍有明确漏事件
- doc_jin10_20260916063309506800：Anthropic 与政府官员讨论 AI 安全，文件有正文但 events=[]。
- doc_jin10_20260916025050083800：JPM 管理层表示交易活动依然强劲，events=[]。
报价、日历、图示可按明确规则路由到其他数据层，但不应与未处理/漏抽混为一类。
没有配套 no_events 审查 sidecar，不能计算整体漏检率。

### 实体和参与者问题
- doc_jin10_20260915122508347800 的 PETRONAS 中文名和括号英文名被赋予两个 resolved entity_id。
- doc_jin10_20260915122748820800 的合作伙伴包含 JGC 和日本金属与能源安全组织，但 participants 保留“日本”等，遗漏完整合作主体。
- AI 摘要中三星电机/高通合作只保留“三星”，且“消息称”被标为 confirmed。
多参与者计数上升不等于实体召回/消歧已通过。
在真正写入关系图或计算关系传播之前修正；不能从共现或重复别名造关系。

## 建议的开发边界
- 02 实体/关系/暴露：可以开发；实体别名和 scope 质量是本阶段要解决的任务，候选关系不得直接当成已证实事实。
- 03 Event–Asset：可以开发；必须加载版本化实体/证券/关系/暴露依赖，不能仅凭 JSON 中的 ID 字符串完成有效关联。
- 04 RuleImpact：可以开发；区分零值、无事件、漏抽/未审、无方向证据、单位暂不支持；不得对不同单位/metric直接加总。
- 05 Market Factor：可以独立推进。
- 06/07 训练与评价框架：可以开发并做短期接口测试；本文件不是充分的历史训练/回测样本。
- 全量历史自动生产、SFT 金标准、最终 alpha 结论：暂不验收。

建议固定 v3 为可追溯的 integration baseline，保留审查 sidecar 并并行修单位词表、实体消歧及家族级 semantic completion。
