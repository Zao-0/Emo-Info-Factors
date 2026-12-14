# 06 — Quant 数据组装与预测模型（FinLM v2.1）

执行前完整阅读同目录 `00_PROJECT_SPEC.md`、`INFORMATION_SOURCE_REGISTRY.md`、`STRUCTURED_INFORMATION_V2.md`。本模块消费已验证的信息测量，未来收益不得作为新闻事件、散户立场或大 V 预期管理的抽取依据。

## 目的

以严格时间顺序检验市场因子与独立信息因子组的预测关系。先实现有界数据组装、标签和简单可复现基线接口；小闭环通过后，训练按单独 `run_manifest` 执行。阅读 prompt 不等于启动训练、超参数搜索或全量回填。

## 输入

- 04 的 `X_fact / X_retail / X_kol / X_news_narrative / X_cross_source`，含 scope、覆盖、缺失与定义版本。
- 05 的 `X_market`、市场状态、交易日历、证券 universe、公司行动与标签价格。
- 有版本的轻量证券/行业/主题归属、市场映射及其当时可得时间。
- `run_manifest` 的截止、回放模式、目标、horizons、时间划分、变换、模型、样本和资源上限。

## 输出

- 按时点 join 的 Quant Dataset，保存来源范围、因子组、值、缺失掩码、覆盖、筛选原因与 lineage。
- 可复算标签和标签可得时间；配置化训练/推理接口、模型及变换状态、实验清单。
- 若本轮仅做接口/小闭环，交付数据检查与有限验证，不以没有大规模训练为未完成。
- 若本轮运行研究实验，输出可重现预测给 07，不自行宣称 Alpha 已证实。

## 依赖与 Schema 引用

读取仓库根目录 `contracts/rc1/schemas/quant_dataset.schema.json`、`contracts/rc1/schemas/factor_definition.schema.json`、`contracts/rc1/schemas/market_context.schema.json`、`contracts/rc1/schemas/security_mapping.schema.json`、`config/default_experiment.json`。新因子组与 scope 使用共享 v2 扩展合同，通过显式适配消费 RC1，不改其既有语义。

不依赖旧 Impact Model、`impact_output`、`learned_predictions`、企业图或完整暴露档案，输入仅需可验证的目标映射与因子。

## 实施步骤

1. 先验小闭环合同、覆盖、时间有效性与因子复算。缺输入时报告具体缺口，不用全零矩阵伪造成功。
2. 以 security 与交易日组装市场因子，按各因子的可得时间和本轮模式加入信息组；不同回放模式不得混入同一实验。
3. 行业/主题/市场因子只在配置要求时广播到股票，使用当时有效且已知的成员关系，保留原 scope、父因子 ID、归属版本与广播规则。共享上下文不新增公司独立事件，不增加独立信息样本数；无可靠成员关系时保留 scope 或缺失，不猜经济传导。
4. 在版本化交易日历上生成标签，固定下一交易日收盘进入：

```text
information date = t
entry = close[t+1]
horizon_sessions ∈ {1, ..., 20}
default horizons = [1, 3, 5]
return[t,h] = close[t+1+h] / close[t+1] - 1
```

`t+1` 与 `t+1+h` 均为交易 session 偏移。决策截止须早于 entry；休市、停牌、价格不可得或不可成交按明确规则处理，不悄悄改入场时间。复权 convention 保持一致。

5. 按时间划分训练/验证/测试。训练只能用已成熟标签，根据各 horizon 的标签区间剔除跨边界重叠样本，记录 purge/embargo 配置。最终实验不得按股票日随机切分。
6. 需拟合的归一化、缺失填补、异常裁剪阈值、筛选、降维、作者预测权重及其他学习变换，只在对应训练折拟合，验证/测试复用冻结状态。填补保留掩码，未知立场不解释为中性。
7. 先提供简单基线（如正则化线性预测）与 M-only 对照，再按本轮范围实现 LSTM 接口。序列长度、隐藏维度、层数、dropout、loss 和输入组配置化；有 LSTM 接口不代表小闭环必须训练深模型。其他模型留作后续实验，不强制引入依赖。
8. 提供 M/F/R/K/N/C 组别开关，在一致样本上消融；N 新闻叙事与 F 新闻事实分开，K outlook 和 management 可进一步拆分。
9. 保存 dataset/schema/registry/source/extraction/mapping/factor/model/config 版本、随机种子、训练时间、样本数与资源使用。旧 residual-learning 和 learned impact 不进入默认流程；未来另行研究须独立定义，不能恢复为隐藏前置。

## 质量检查

- 用合成交易日历和已知价格核验 next-close 公式及实际配置的 horizon，不能按自然日偏移。
- 未来新闻、互动观察、作者观点、后改行业归属、未来标准化状态和未成熟标签不能进入过去样本。
- 同一市场因子广播多股票后保留同一来源身份，不误算为多个独立市场观察。
- 检查缺失/零/中性/无讨论、覆盖变化、冷启动、输入组消融和每步 fitted-on 区间。
- 训练服从当前范围与资源上限，不因候选模型多就自动运行搜索。

## 验收标准

无企业图、无旧 Impact Model 也能生成时点正确的分组 Quant Dataset；标签、缺失、广播身份和拟合区间可审计。有限训练任务可重现基线与推理，非训练阶段仅验收接口/数据闭环。未来收益完全留在标签与评估侧，不反向改写语义字段。交付 07 独立时间验证。
