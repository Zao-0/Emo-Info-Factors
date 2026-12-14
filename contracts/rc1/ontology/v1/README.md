# Ontology / Schema v1.0.0-rc1

本体与主 Schema 已按最终定版要求统一。概念边界、固定语义、比较/派生、动作身份、关联方法和迁移规则见 [FINALIZATION.md](../../FINALIZATION.md)。

根目录 `registries/` 是主存储词表入口，本目录对应注册表由同一生成源构建。`release.json` 固定版本、哈希和验证结果。机器结构见两个 `schemas/` 目录；`examples/` 是完整可验证的合成场景。

运行全部门禁：

```sh
python -m pip install -r requirements-schema.txt
python -m schema_validation.validate
```

无效 fixture 意外通过也会导致失败。`python -m ontology.validate` 无参数运行相同完整门禁；带 JSON 路径时校验指定 bundle。

程序调用：`Ontology().validate(bundle)` 或 `validate_bundle(records, calendars)`。独立 JSON Schema 只负责结构，必须同时执行语义/引用/时点校验。`schema_validation/projection.py` 明确转换本体与存储事件封装；全体样例事件有跨层测试。

本次是固定的发布候选版本，原版本保存在 `releases/pre_rc1_contracts.zip`，生产历史数据未重写。原始研究依据保留在 [SOURCES.md](SOURCES.md)；本次不重新展开广泛研究。
