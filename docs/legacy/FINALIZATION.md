# Ontology v1 与 Schema v1 定版记录

发布候选：**Ontology v1.0.0-rc1 / Schema v1.0.0-rc1**。本次按《Astra Prompt — Finalize Ontology v1 and Align Schema v1》修正，保留整体架构与回报公式。准确数量、测试结果与文件哈希见 `ontology/v1/release.json`、`SCHEMA_VALIDATION_REPORT.md`。

## 固定决定

| 事项 | 最终决定 |
| --- | --- |
| mixed/unchanged | 重要相反内部发展优先 mixed；稳定或+1%的总量另存测量；无重要相反发展且明确稳定才 unchanged |
| 通道 | 保留客户三维区分；新增 narrative_sentiment、credit_risk、governance_risk，以及正式研究意见 research_rating、目标估值 valuation；不制造地域需求通道 |
| 正式动作 | 纳入分析师评级/目标价/盈利与收入预测修订、行业展望/研究发布、信用评级/展望/watch、ST/*ST/其他风险警示 |
| ESG | 常规审查不自动提高风险；具体指控、确认违规、整改/解决分别保留；映射按 subtype 缩窄且 default_emission=false |
| measurements | 数值或类别、单位、period、scope、比较类型、reference provenance、difference 与输入引用 |
| provenance | observed 原文、enriched 外部、inferred 经济语义解释、derived 可复算数学派生 |
| 关联 | direct_entity 接受已消歧主体/对象/其他直接参与者；七方法保留，非图方法不要求图字段或关系快照 |
| 去重 | 文档化并验证 action identity；一个 cluster 一个 action；episode 汇总多个动作；独立动作数仅计 resolved 身份 |
| horizons | 结构支持唯一整数1–20；默认[1,3,5]在 config/default_experiment.json；预测/标签可为实验配置的子集 |
| 回报 | 保持 close[t+1+h]/close[t+1]-1，下一交易日收盘进入；偏移以版本化交易日历 session 计算 |

“欧洲订单下降18%，拉美和澳洲销售强劲，总出货+1%”为 demand/mixed。“国内和欧洲订单下降，新设澳洲和美洲渠道，总订单稳定”也保留 mixed；上升组件明确标为渠道覆盖，不能伪造新增订单数。总量和子项不可重复加总。来源冲突用 unknown/conflicting_sources。

品牌数量2是 organizational_structure/not_applicable 的解释测量；招聘70人为 workforce/increase；新研发设施可在证据及假设支持下表示 research_resources/increase。narrative_sentiment 的正轴是对指定经济主体/主题更乐观、有利的语气；narrative_intensity 是关注强度，均不预设证券回报。

## 核心概念

| 概念 | 定义 |
| --- | --- |
| taxonomy | 发生了哪种经济动作或信息发布 |
| channel/direction | 哪个经济维度及沿其固定正轴的绝对变化 |
| measurement | 有单位、期间、范围和来源的值或类别 |
| relationship | 具名实体间有证据、时点有效的经济连接 |
| exposure | 实体业务对经济驱动的范围化敏感性 |
| linkage method | 将事件纳入证券候选集合所依据的证据方法 |
| economic action | 主体、对象、机制、范围和发生锚点定义的独立动作 |
| cluster | 同一动作的多份报道或抽取断言 |
| episode | 多个不同动作组成的持续发展过程 |

## 数值比较与派生

comparisons[] 保存 comparison_type、reference 的 value/unit/period/provenance，以及可选 difference。支持 prior_period、prior_year_same_period、previous_quarter、consensus、company_guidance、analyst_estimate、policy_target、explicit_other_reference。

只有“收入同比+3%”时保留 relative_change 与 reference_period_type=prior_year_same_period，不虚构前期绝对值或外部预期。CPI actual=3.2%、prior=3.4%、consensus=3.0% 时，前值差 -0.2pp 与一致预期差 +0.2pp 同时存在，事件不需要 earnings_beat 等分类。

derived.derivation 固定 operation、两个有序 input_measurement_ids `[actual, reference]` 和 method_version。subtract=actual-reference；relative_change=(actual/reference-1)*100。校验器复算数值、单位、输入与比较引用，拒绝环、零除和缺失引用。类别测量使用 value_type=categorical、unit.code=category；风险等级不可擅自转成百分比。

原料价格 -0.36% 保留源符号。企业 cost/decrease 需要具名投入暴露和假设，只表达条件性成本压力，可用 proxy；不能复制成全公司总成本降幅。

## 身份与关联

action.identity 包含排序 actor/object IDs、event_type/subtype、scope_key、occurrence_key。fingerprint 是 UTF-8 JSON（sort_keys=True、separators=(',',':')、ensure_ascii=False）的 SHA-256；ID 为 act_ 加前24个十六进制字符。发生锚点必须能回到具体决定、合同、公告或时间；数额、转载机构、模型措辞、未来结果不参与身份。

本体 bundle 的 scope_key 是排序 scope JSON；主存储的 scope_key 是其 scope 的规范哈希。两种封装适配时必须重算 action 身份并保留 ID 映射，不能直接混用。不能确认去重时使用 provisional，限制一个事件成员。cluster 始终只含一个 action；independent_action_count 仅计 resolved，provisional cluster 的该值为0。episode 的该计数也只包含 resolved 动作，未解决候选仍保留成员身份。

七方法：direct_entity、entity_hierarchy、relationship_graph、profile_exposure、industry_scope、macro_exposure、regulatory_exposure。只有 relationship_graph 使用 graph path/hop 上限；hierarchy 使用父级链；其余省略并拒绝 graph 字段。政府制裁的对象公司、收购双方均可直接关联自己的证券。所有方法仍须证券映射、适用快照及支持记录；不能把关联当作因果或自动继承源数值。

## 交付与验证

- `ontology/build.py`、`ontology/contracts.py`：规范词表与本体结构生成源。根目录注册表和 ontology/v1/registries 由同源生成并测试一致。
- `schemas/common.schema.json`、`structured_event.schema.json`：比较、派生、完整 effect 与 action 连接。
- 新增 `economic_action.schema.json`、`event_episode.schema.json`、`exposure.schema.json`；修正 cluster、event_asset、snapshot、impact_output、quant_dataset。
- `schema_validation/measurements.py`、`rc1.py`、`projection.py`：数学、方向/映射、动作/关联规则和明确的事件表示适配。
- `schema_validation/check.py`、`tests/test_rc1_finalization.py`：统一正负门禁与永久回归；原 PIT、快照、图方向、标签公式、OOS 测试继续运行。
- `ontology/rc1_examples.py`：CPI/同比、叙事、分析师、信用/ST、ESG、对象关联难例；原区域、品牌/招聘、客户、产能、指引、原料成本例保留并修正。

```sh
python -m pip install -r requirements-schema.txt
python -m schema_validation.validate
```

该主命令同时运行正例、无效 fixtures、所有回归、注册表、跨记录、跨 Schema 投影和 PIT 检查；无效 fixture 意外通过也使命令失败。ontology.validate 无参数运行同一门禁，带路径验证指定 bundle。错误返回可读诊断，不把未处理 KeyError/TypeError 当作校验接口。

重新生成与发布：

```sh
python tools/build_schema_assets.py
python tools/build_schema_examples.py
python -m ontology.examples
python -m ontology.rc1_examples
python -m ontology.release
```

## 迁移与冻结边界

旧契约、工具和样例完整保留于 `releases/pre_rc1_contracts.zip`；原交付包与用户文档没有覆盖。本次只更新契约、工具、文档和合成测试数据，没有批量改写 frozen_historical 数据集。

旧方向性通道需回看原证据：capacity_positive→capacity；demand_deterioration→demand；conditional_tightening→monetary_stance+独立 state；technology_supply 按实际语义重标。development cluster 拆为 episode 与每动作 cluster；随机 action_id 必须补充身份依据；one_hop_* 改为 relationship_graph 并验证角色方向。模糊依赖关系按 registry legacy_aliases 核查，commodity_dependency 通常改为 exposure。

生产迁移创建新 record_id、数据集版本及 old→new event/action/cluster/episode ID 映射，记录拆分/合并理由。主体、对象、scope、发生锚点修订会改变 action 身份；仅金额修订不改变身份。历史回放继续固定旧版本，不把后来重标结果回填成过去已知信息。

本次设计定版没有未解决的阻塞问题。正式去掉 rc1 前应使用真实语料审查覆盖率和标注一致性；机器校验能确认结构、词表、引用、数学与时间一致性，不能自动证明自然语言证据真实或充分。本任务未实现新闻抽取模型、行情源或预测系统。
