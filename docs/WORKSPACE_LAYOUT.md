# 工作区整理记录（2026-10-29）

整理后普通一级目录由18个减少为10个；另保留3个既有隐藏运行环境目录。原始数据与历史交付内容未被删除或重新标注。

## 主要迁移

| 原位置 | 新位置 |
| --- | --- |
| `FinLM_00-07_prompts_RC1_aligned/` | `docs/prompts/` |
| `Web_GPT_REVIEW/` | `docs/reviews/` |
| 根级项目说明与旧采集指南 | `docs/legacy/` |
| `schemas/`、`registries/`、`examples/` | `contracts/rc1/` 下的同名目录 |
| `ontology/v1/` | `contracts/rc1/ontology/v1/` |
| `releases/` 和根级历史 ZIP | `archive/releases/` |
| `research/` | `archive/research/` |
| `scripts/` | `tools/scripts/` |
| 空的 `新建文件夹/`、`revised_20261013/` | `archive/empty_directories/` |
| 根级临时 HTML、样例和构建日志 | `archive/samples/`、`archive/logs/` |

API 凭证仍在用户指定的根级 `cnOpenDataAPI.txt`，不复制到归档或代码。`data/` 内约28万文件的历史发布与验证目录未在本轮扁平化，以保留其证据、相对引用和可重放性。

## 可恢复性与验证

`archive/workspace_cleanup_20261029/moves.json` 保存25项旧新路径、299个迁移文件的长度和 SHA-256；移动完成时逐文件核对通过。后续可编辑文档按新路径更新，因此其当前哈希不必等于迁移瞬间哈希；冻结合同和历史数据保持原内容。

整理前运行代码与配置保存在同目录 `code_and_config_before.zip`，不含 API 密钥。`archive/workspace_cleanup_20261029/layout_code_changes.json` 记录路径适配代码的前后哈希。上一轮 prompt 原文备份随目录移至 `docs/prompts/_archive/pre_v2_1_20261029/`。

路径适配覆盖验证器、构建/打包代码、调用工具、日期脚本、配置和相关测试。`python -m schema_validation.validate` 仍为统一验证入口；旧 `SchemaSuite(显式合同目录)` 及自包含旧解压包继续支持。构建脚本没有在整理时运行，冻结发布包没有被重新生成。

历史文档和 ZIP 仍可能描述旧路径，它们属于历史证据。当前执行入口是根 README 和 `docs/prompts/README.md`。不得将历史说明中的旧图谱任务重新引入当前主流程。

最终统一入口通过465项测试，70份正例通过、5份负例被正确拒绝；日志为 `archive/workspace_cleanup_20261029/validation_final.log`。其中CnOpenData客户端、规范化及合同的50项离线测试也单独通过。221个迁移后的冻结合同与历史档案文件再次核验哈希无变化；活跃代码中已迁移目录的旧绝对路径扫描无命中。
