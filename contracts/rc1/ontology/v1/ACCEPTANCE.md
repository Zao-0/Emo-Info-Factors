# RC1 验收索引

最终定版说明见 ../../FINALIZATION.md，准确测试数量和包哈希见 release.json。

| 要求 | 永久回归入口 |
| --- | --- |
| 分层/六方向/混合需求/结构品牌/客户/原料成本 | tests/test_ontology.py 与 tests/test_rc1_finalization.py |
| narrative_sentiment 与正式分析师/信用/ST 动作 | test_rc1_finalization 中 narrative、analyst、credit 测试 |
| 比较/前值/一致预期/同比与 derived 数学输入 | test_rc1_finalization 中 cpi、derived、comparison 测试 |
| 保守 ESG 与 subtype 候选门槛 | test_rc1_finalization 中 routine、esg 测试 |
| 对象/其他参与者 direct 与七关联方法 | test_rc1_finalization 中 object、related、exposure、graph 测试 |
| 规范 action 身份、报道计数、episode 与 provisional | test_ontology 与 test_rc1_finalization 的 action/count 测试 |
| h=1..20 子集、重复、0/21、t+1 标签公式 | test_rc1_finalization 与 test_schema_contracts |
| schema / registry 一致性、跨层投影 | test_registry_alignment、test_every_ontology_event_projects_to_storage_contract |
| 正负样例统一主门禁、干净异常与时点 | schema_validation/check.py、test_invalid_inputs_clean_errors、既有 PIT 测试 |
| 旧版本保留、候选冻结与可复现包 | pre_rc1_contracts.zip、ontology/release.py 的独立解压校验 |

JSON Schema 约束形状和 horizon 唯一性；语义验证器处理注册表、数学复算、范围、身份、跨记录与时间。验证器不宣称能够自动证明文字是否真实，实际标注质量需后续语料验收。
