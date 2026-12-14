# RC1 验证报告

版本：Ontology / Schema `1.0.0-rc1`。验证日期：2026-09-11。

**114 项回归通过；18 组本体场景、70 条主存储连接记录通过；5 个无效 fixture 全部拒绝。**

统一入口 `python -m schema_validation.validate` 同时运行正负样例、注册表、跨记录/PIT 与对抗测试。全部 ontology 样例事件另投影到主 structured_event，验证两层结构和语义一致。

覆盖 mixed 稳定/微增总量、品牌/招聘/客户维度、叙事分离、CPI 前值与一致预期、派生输入/单位/时间、正式分析师/信用/ST、ESG 审查门槛、对象关联、七方法、图边/暴露/快照、正式 action 身份与 provisional 计数、horizon 1–20/重复/越界、回报公式和 OOS 约束。

结构与数学通过不等同自然语言证据真实性或真实语料覆盖率已经实证验收。设计定版无未决阻塞；后续真实标注质量评估见 FINALIZATION.md。

完整运行包：`FinLM_v1.0.0-rc1.zip`。包含两层 Schema、词表、验证器、合成样例、全部测试和旧契约归档；不含安装依赖。

独立解压门禁：passed。
