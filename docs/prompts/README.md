# FinLM v2.1 当前执行 Prompt Pack

更新日期：2026-10-29。当前目录为 `docs/prompts/`，执行内容已按 v2.1 更新。后续分任务从本页选择有效模块，并先读 00 总规范及两份共享约束。

## 先读

- [00_PROJECT_SPEC.md](00_PROJECT_SPEC.md)：当前目标、无企业图依赖的主流程、模块边界、运行范围与验收。
- [INFORMATION_SOURCE_REGISTRY.md](INFORMATION_SOURCE_REGISTRY.md)：来源白名单、账号清单待绑定项、CnOpenData API / Chrome 验证状态。
- [STRUCTURED_INFORMATION_V2.md](STRUCTURED_INFORMATION_V2.md)：三类记录、新闻叙事、时间、目标/事件引用、缺失和扩展合同设计。

`V2.1_prompt.md` 保留原文作为需求依据，不作为启动其全部交付或长期运行的独立命令。`contracts/rc1/` 冻结 RC1 合同继续约束既有数据格式；其中旧图谱/暴露设计不再是当前主线的依赖。共享逻辑设计不代表新 JSON Schema 已实现。

## 有效模块

| 模块 | 职责 | 主要输入/依赖 |
| --- | --- | --- |
| [00_PROJECT_SPEC.md](00_PROJECT_SPEC.md) | 项目边界与最小共享合同落地步骤 | 当前用户任务、认可来源、RC1兼容 |
| [01A_HISTORICAL_NEWS.md](01A_HISTORICAL_NEWS.md) | 复用新闻历史存档，有限补缺 | 金十、财联社；run_manifest |
| [01B_LIVE_NEWS_AGENT.md](01B_LIVE_NEWS_AGENT.md) | 有限增量与修订跟踪 | 已验证新闻渠道、断点、run_manifest |
| [01C_EVENT_EXTRACTOR.md](01C_EVENT_EXTRACTOR.md) | 新闻事实与独立叙事提取 | 01A/01B 或现有合格 raw |
| [01D_RETAIL_COLLECTOR.md](01D_RETAIL_COLLECTOR.md) | 散户渠道验证与有限采集 | CnOpenData 股吧、雪球 |
| [01E_KOL_COLLECTOR.md](01E_KOL_COLLECTOR.md) | 认可大 V 账号内容采集 | 认可账号、已验证渠道 |
| [02A_STRUCTURED_OPINION_EXTRACTOR.md](02A_STRUCTURED_OPINION_EXTRACTOR.md) | 散户观点及自报行为提取 | 01D 或现有认可 raw 样本 |
| [02B_KOL_EXPECTATION_EXTRACTOR.md](02B_KOL_EXPECTATION_EXTRACTOR.md) | KOL outlook 与管理功能分离提取 | 01E 或现有认可 raw 样本 |
| [03_ENTITY_TOPIC_EVENT_LINKER.md](03_ENTITY_TOPIC_EVENT_LINKER.md) | 轻量实体/证券/行业/主题/市场映射及 PIT callback | 三类结构化记录、必要身份索引 |
| [04_INFORMATION_FACTOR_ENGINE.md](04_INFORMATION_FACTOR_ENGINE.md) | 确定性信息因子与覆盖统计 | 结构化记录及03链接；部分交互可用05行情 |
| [05_MARKET_FACTOR_ENGINE.md](05_MARKET_FACTOR_ENGINE.md) | 市场因子与当时市场状态 | 行情、日历、PIT证券范围 |
| [06_QUANT_MODEL.md](06_QUANT_MODEL.md) | 数据组装、显式scope广播与收益模型接口 | 04、05；通过小闭环后按任务训练 |
| [07_EVALUATION.md](07_EVALUATION.md) | 分层质量、消融与时间顺序验证 | 各层产物；预测评估使用06结果 |

## 执行顺序

先按 00 落实最小共享合同与具体来源细则，再并行进行新闻复用、散户/KOL 小样本接入和标注。将三类记录经 03、04 生成日频因子及质量报告；05 可独立推进。07 的语义与工程质量检查贯穿小闭环，06 训练和07预测评估在数据与样本条件满足后按后续任务运行。

三条内容分支不互相等待全部覆盖。实际账号表或API能力未绑定时继续设计与其他已具备输入的分支，不编造样本或来源。小闭环不是全平台抓取、全历史重标、全部作者每日齐备或百因子工程。

每次分派提供该模块全文、本页先读文件、有限输入清单、run_manifest 和适用的实际合同路径。当前任务授权范围与用户后续调整优先；不附带旧图谱任务或历史 round 命令作为执行前置。

## 旧入口迁移

| 旧入口 | 当前处理 |
| --- | --- |
| 02A_ENTITY_GRAPH_HISTORY.md / 02A_SCOPE_2024Q1_2026Q2.md / 02B_ENTITY_GRAPH_UPDATE.md | 已退役；无企业图补齐或增量维护任务。目标识别看03，新的02A/02B是社交语义模块 |
| 03_EVENT_ASSET_BUILDER.md | 已退役；改读03_ENTITY_TOPIC_EVENT_LINKER.md，无图传播与暴露传导 |
| 04_IMPACT_FRAMEWORK.md | 已退役；改读04_INFORMATION_FACTOR_ENGINE.md，收益拟合归06 |
| Astra Corrective Re-run Prompt — Structured Event Smoke Test v2.md | 历史纠错轮次已退役；当前新闻抽取看01C，质量评估看07 |

这些旧文件仅保留退役说明和新路径，已移除其旧执行内容，防止从旧文件名进入时重启旧设计。更新前15份原文件及 SHA-256 清单保存在 `_archive/pre_v2_1_20261029/`，原文以 `.md.bak` 保存，仅用于历史对照或恢复，不纳入当前prompt执行和批量拼接。

## 本次更新范围

Prompt修订阶段更新了执行文档与共享设计。其后的工作区整理将本目录移至 `docs/prompts/`，冻结RC1合同移至 `contracts/rc1/`，并实现了CnOpenData有界采集与帖子规范化；具体已验证能力见仓库根相对路径 `docs/CNOPENDATA.md`。20位作者的具体账号表、其他来源细则及Chrome新增用途仍按来源清单标记为待绑定/待验证，不能把CnOpenData样本成功推广到其他渠道。

文档验收检查有效入口、引用文件、跨模块字段和时间语义、旧设计残留以及原文备份完整性；下游代码测试和真实访问验证由对应实施任务完成。
