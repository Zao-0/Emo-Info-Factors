# 合同的统一入口

根目录原来的 schemas、registries、examples，以及 ontology/v1 数据，已集中到 `contracts/rc1/`。冻结 JSON 的内容与 schema `$id` 未因目录整理而改动。

| 位置 | 状态与用途 |
| --- | --- |
| `rc1/schemas/` | 冻结 RC1 存储合同；现有新闻与事件的默认验证合同 |
| `rc1/registries/` | 默认 RC1 词表与来源注册表 |
| `rc1/ontology/v1/` | RC1 本体交换封装、样例和历史发布说明；与存储 schema 使用不同 `$id`，不能当成重复副本删除 |
| `rc1/examples/` | RC1 正反例和日历测试数据 |
| `1.0.0-rc1-official.1/`、`1.0.0-rc1-official.2/` | 历史数据引用的正式来源扩展版本，保留明确版本；不自动替代 RC1 或改写历史数据 |
| `information-v2.1/` | 新增信息采集合同，与冻结 RC1 分开；每个文件声明自己的版本和实际适用范围 |

两个 official 版本虽有相同文件，但主 schema 的版本标识、来源约束不同；不能仅保留文件名相同的“最新版”。发布 ZIP 和历史快照统一在 `archive/releases/`，不再另设根 releases 目录。`data/` 内嵌交付及其自包含合同属于不可变历史产物，保留其原有结构。

运行代码使用项目根 `workspace_paths.py`：`CONTRACT_ROOT` 指向当前 RC1，`resolve_contract_root` 接受仓库根、显式版本目录或旧解压包；`ROOT` 的项目根含义保持不变。旧 ZIP 内的路径、schema ID 和历史 manifest 不做字符串替换。

新增散户 raw 合同只描述已实现的采集与规范化层。观点、KOL、事件回指及因子表的完整 v2 机器合同仍由相应开发任务落实，不能因为本目录出现 v2.1 就声称全部层已经实现。
