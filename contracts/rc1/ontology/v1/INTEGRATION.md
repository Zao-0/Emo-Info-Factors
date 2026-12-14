# RC1 接入与迁移

本体和主 Schema 同时固定为 `1.0.0-rc1`。完整规则与字段迁移表以 [FINALIZATION.md](../../FINALIZATION.md) 为准，避免多份文档重复定义发生漂移。

## 接入顺序

1. 固定 raw document 版本与证据时间，按主体、动作、对象拆分事件。
2. 按 subtype 检索候选通道，再检查证据、正轴、scope 和 state；候选不自动产生 effect。
3. 保存原数值、类别、比较对象与派生输入。mixed 不被稳定总量覆盖。
4. 确认 economic_action 身份，每个动作一个 cluster，持续发展由 episode 表达；仅 resolved 动作进入独立计数。
5. 用截止时间之前的固定实体/关系/暴露/证券快照关联目标资产；非图方法省略 graph 字段。
6. 目标 effect 单独保留推断规则、假设和依赖；Impact 分开语义量、信息状态、可选预测，Quant 固定目标、因子、快照和数据版本。

本体 bundle 是封闭交接集合，主存储是带完整 raw record pin 的持久化封装。不能直接把 bundle 对象冒充主存储记录。事件表示适配器仅转换字段，完整持久化仍须重建支持记录引用及 action scope fingerprint，并记录跨表示 ID 映射。

旧数据用旧版本回放；迁移创建新版本，不能静默覆盖历史。不同作用域、模糊旧标签、无法确认的动作身份需按原证据复核，不能填默认值掩盖信息不足。`provisional` 候选单独保留，尚未计入 resolved independent_action_count。
