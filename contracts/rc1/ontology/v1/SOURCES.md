# 设计依据

下表区分外部材料提供的依据和本项目的设计选择。本次通道集合、6个方向和映射规则是面向本项目的设计，不是声称某一外部标准已经定义了同一套金融因子本体。访问日期均为2026-09-11。

| 原始来源 | 可采用的依据 | 本项目采用方式与边界 |
| --- | --- | --- |
| W3C，Alistair Miles、Sean Bechhofer 编，2009-08-18，[SKOS Reference](https://www.w3.org/TR/skos-reference/)，§3、§5、§7–10 | 区分概念、标签、定义、层级及概念间映射 | 稳定ID、独立版本词表、definition/exclusion/related/mapping；不要求引入RDF服务，也不把映射当作因果关系 |
| IPTC，[NewsCodes Guidelines](https://iptc.org/std/NewsCodes/guidelines/)，Media Topics与扩展/映射章节；[2026-07-02词表快照](https://www.iptc.org/std/NewsCodes/treeview/mediatopic/mediatopic-en-GB.html) | 新闻主题分类与稳定标识；主题与其他描述维度分开 | 用于检查财经、行业、政策和地缘主题覆盖；主题标签本身不能代替经济动作及语义方向 |
| W3C，Dave Reynolds 编，2014-01-16，[The Organization Ontology](https://www.w3.org/TR/vocab-org/)，组织单元与ChangeEvent | 组织、单元、职位和结构变更是不同概念 | 业务单元范围、治理/组织结构通道，以及层级路径；组织单元增设不设定一个“结构变好”数轴 |
| W3C，2013-04-30，[PROV-O](https://www.w3.org/TR/prov-o/)，Starting Point / Expanded Terms | 可表达派生、引用、原始来源、修订及同一实体的不同版本 | 原始证据、转载根来源、推断依赖和追加版本分别留痕；源与推断可追溯，但溯源并不证明内容真实 |
| Shun Zheng、Wei Cao、Wei Xu、Jiang Bian，2019，[Doc2EDAG](https://aclanthology.org/D19-1032/)，EMNLP-IJCNLP，pp.337–346 | 金融文档级事件抽取面对跨句角色和一文多事件 | 文档下多个事件、独立动作角色与证据；该论文的有限任务类型不是覆盖宏观和地缘事件的通用词表，未直接复制其标签体系 |
| EDM Council，[Financial Industry Business Ontology](https://spec.edmcouncil.org/fibo/index.html) 与[本体模块目录](https://spec.edmcouncil.org/fibo/ontology/master/latest/tree.html) | 金融对象和关系的明确定义，实体、控制、所有权、工具等模块化表达 | 区分经济实体、证券、所有权和交易关系；没有引入整个OWL体系，也没有使用其关系推导证券收益符号 |
| QUDT，2022-08，[QUDT Schema v2.1](https://www.qudt.org/doc/2022/08/DOC_SCHEMA-QUDT-v2.1.html)，Quantity / QuantityValue / QuantityKind | 量值、单位及量的种类需要分别表达 | 数值、unit、metric/value_type与scope分开；物理量模式用于工程建模参考，不冒充一个现成的金融语义通道标准 |
| ISO 20022，[Securities Events / Corporate Actions消息定义目录](https://www.iso20022.org/iso-20022-message-definitions?business-domain%5B0%5D=6&search=seev)，页面列示2026-03更新 | 通知、状态、指令、确认、撤销存在不同消息角色 | 保留动作、阶段和通知报道的区别；它面向证券事件操作消息，不能直接覆盖一般企业、宏观、技术和媒体叙事 |

比较后的具体决定：用轻量的版本化JSON注册表表达本体，以稳定结构约束交换记录；用证据和固定正轴决定经济方向，保留真正机制不同的动作分类；关系和暴露独立；同动作去重与持续episode独立。外部材料没有提供对这套通道覆盖率或预测效果的实证保证，这些应在后续真实语料标注和模型实验中度量。
