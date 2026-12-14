# 新闻实验运行说明

从 FinML 根目录执行。离线回放只读已归档的输入和应答。pyarrow 用于有数据的 CNEquity Parquet 分区，本项目的 .venv-reference 已安装该依赖。

~~~powershell
$py = ".\.venv-reference\Scripts\python.exe"
$out = "data/news/comparison_v1"
& $py -m tools.news_comparison.extract --out $out
& $py -m tools.news_comparison.evaluate --out $out
& $py -m tools.news_comparison.graph --out $out
& $py -m tools.news_comparison.review --out $out
~~~

[实验报告](../reports/news_comparison_report.md)给出独立复核的结果，复核后的聚类在 graph_reviewed 目录。归档中的 info unit ID 在其输入快照及模型配置下稳定。其他模型的输出需在新的版本目录生成。原始文件、正文位置和事件版本链接保持可追溯。

## 新数据与匹配

~~~powershell
& $py -m tools.news_comparison.archive --root . --out data/news/normalized_next
& $py -m tools.news_comparison.match --lake data/cnequity --normalized data/news/normalized_next/news_records.jsonl.gz --out data/news/candidates_next.json
~~~

archive 从 data/raw_news 的按日文件流式写出 gzip JSONL。root 是带 data/raw_news 的项目根目录。match 只读取 lake/curated/news_headlines；按同一发布日期和标题相似度生成候选，URL 完全相同可识别同一文章。按实体、动作、时间和指标口径审阅候选；标题相似度不构成事件或文章身份凭证。

新样本选择文件示例为 `{"cls/tele_20260915":"2483713 2483876"}`。键为 raw_news 下的日期文件路径（省略 .json），值为归档 document_id 的尾段，按空格分隔。已核对的 CNEquity 匹配文件是对象，每一项的键为完整归档 document_id，值包括 id（cnequity: 加源新闻 ID）、relation（same_article 或 same_event）和 basis（证据说明）。样本可按需超出已冻结的试验日期。原文与真实摘要之间存在作者差异的配对须按 same_event 组解释。

~~~powershell
& $py -m tools.news_comparison.extract --root . --lake data/cnequity --selection selection.json --verified-matches verified_matches.json --out data/news/new_run --infer --workers 2
& $py -m tools.news_comparison.evaluate --out data/news/new_run --reviews reviewed_facts.jsonl --infer --workers 2
& $py -m tools.news_comparison.graph --out data/news/new_run --infer
~~~

新推理需要本机可用的 codex CLI 及已登录账户。--infer 启用有限批量调用。首次写入选择全新的输出目录，已有快照按其原输入重放；缺少应答时默认报出缺失的调用。新批次的审查文件格式见 config/news_comparison_review_v1.jsonl。独立的 second-pass review 命令专用于本次已复核批次，校验输入及输出哈希；它不会替新样本创建参考答案。默认复用项目已定义的 12 维词表；在契约变更后需使用新的实验版本、同一提取说明和审阅口径跑全组三种输入。

最终的 graph_reviewed/information_units.json 包括 cluster_id、unit_id、linked_news_ids、source_evidence、entity_ids、unit_description、scope_level、scope_id 和 information_dimensions。source_evidence 对应输入文本中的零起点、右开 Unicode 字符偏移；未精确定位的模型引用会标记待审。行业作用域暂保留名称，股票仅在参考表精确且唯一匹配时写入证券代码。输入证据、单位图与市场因子接口分开储存。
