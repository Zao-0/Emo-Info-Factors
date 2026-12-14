# 财联社 Luna：公开详情页历史电报扫描

执行模型为 GPT-5.6 Luna / medium，不再派生 agent。项目根目录 C:/works/FinML。
本轮读取 config/cls_detail_luna_round.json 和用户提供的 v2 Detail ID Scanner 建议。
该文档是设计参考；本轮配置和下列覆盖规则优先。不依赖已删除的 01A_LUNA_WORKER.md，
不沿用旧桌面滚动方法、2026年单年范围或 Jin10 任务配置。

## 本次派发范围

实现并验证 scanner，随后只做最多1000个详情页请求的首次试跑，样本请求计入预算。
从421259开始；这个ID和约2019年12月的日期关联是用户线索，必须实测。
未来目标从北京时间2020-01-01开始，结束时间在运行开始时冻结并写入 checkpoint。
本轮样本不足以覆盖2020年时应如实报告，不为了产出记录扩大预算。
当前上限从真实首页/电报页可见链接或返回数据中发现，保存 observed_max_idx，
不可把文档示例2472479当作当前最大ID。发现失败时报告，不能以第一个404推断上限。
试跑结束即报告，不能自动进行百万ID扫描。不得宣称 observed_max 就是全站完整上限。

## 用户对删除编号的明确覆盖

确认删除或缺失的编号直接跳过。不保存对应HTML、payload、扫描索引行、日志、
墓碑记录或专门删除计数；只正常推进通用 next_idx 断点。
文档要求逐ID记录 deleted 的部分不适用。
必须先实测删除页特征：404/410或明确“删除/不存在”信号可作为证据；
HTTP 200、articleDetail缺失、空响应、403、429、5xx、登录页或验证码都不能
直接视为删除。网络/解析错误不推进 next_idx；UNKNOWN 保留待核查材料。

## 接入方式与实现

允许用已安装 requests/httpx 顺序访问公开 https://www.cls.cn/detail/{idx}，
读取服务器返回HTML中的 script#__NEXT_DATA__：
props.pageProps.articleDetail.column.columnName。
使用HTML解析器读取JSON脚本，不靠CSS class或正文长度分类，不执行页面脚本。
columnName为电报才进入标准化；文章跳过正文；其他值为UNKNOWN。
这是对之前“仅桌面UI”的本轮变更。访问公开页不意味着可绕过付费、登录或封锁。
不要调用未验证私有接口、猜签名、改代理/浏览器指纹或在明确拒绝后继续探测。
如有已验证的更轻量公开接口可报告；浏览器工具不可用时如实记录限制，
可以验证并使用当前公开HTML回退，不编造Network观察结果。

优先新建 tools/cls_detail_scanner.py 或小型模块，不改现有 cls_probe.py 的旧接口实验。
实现 extract_next_data、分类、运行时上限发现、明确删除判断、原始材料保存、
schema标准化、幂等合并、原子落盘和checkpoint恢复。使用本地程序执行重复工作，
不要由模型手写成百上千条新闻或哈希。程序参数必须有请求预算和起止范围。
一个请求至少间隔1秒，每随机7–10个请求后实际等待随机5–10秒；删除页也计入限速批次。
403/429或访问挑战停止本轮；临时网络故障最多有限重试，记录原因，不无限循环。

## 标准化契约（必须实际执行校验）

读取 schemas/raw_news.schema.json、common.schema.json、registries/sources_v1.json、
registries/vocabulary_v1.json，以及 schema_validation/validate.py。
文档的新字段清单不替换冻结schema。idx、column、ctime等源结构仅保存到独立的
data/cls_detail_scanner/source/ 或待核查层，不向 raw_news 记录添加未知字段。
合格电报进入 data/raw_news/cls/tele_yyyymmdd.json，每日JSON数组，发布日期取BJT。
article_yyyymmdd.json/report_yyyymmdd.json仍为保留命名，本轮不生成。

- source=cls、publisher=财联社、market=cn；稳定ID基于真实源ID和修订内容，不只用分钟。
- 用源页面明确发布时间字段；ctime若为Unix秒，用UTC instant转换BJT和America/New_York。
  保留原始时间表示，不能把UTC钟点直接加-04:00后缀。
- 不把源发布时间和本次接收/检索/写入时间混用。available_at >= retrieved_at_utc，
  available_at <= recorded_at。历史known_from要有版本公开依据；有修订疑点的记录待核查。
- market_day_labels 是发布日期，不是交易决策日。使用可核查且版本化的交易日历，
  不把工作日直接当交易日，不以采集规则名称充当calendar_version。
- full_text_status/retention_basis据实际可留存范围填写，不以“公开可读”冒充授权。
- 程序对最终UTF-8 body/headline/permitted_excerpt计算SHA-256，严格对应basis。
- 不补写缺失正文、不总结代替原文、不添加投资判断或跨来源事件去重。
- 每条运行 SchemaSuite.validate('raw_news', record) 和 semantic('raw_news', record)，
  检查哈希、日期、唯一ID、UTC/ET/BJT一致性。JSON可解析不等于校验通过。
- 所需字段无法可靠确定时保留非删除的源材料到 pending，并说明原因，不能造数据过校验。
- 合并旧文件前检查现有记录，不能因为旧财联社文件有availability错误而静默改旧记录
  或替换整个文件。必要时将新记录暂存并报告冲突；旧记录只读，修订采用真实引用。

先写材料和校验通过的记录，原子替换并持久化成功后才推进checkpoint。
重启不重复采集已完成ID，禁止跳过失败ID伪称连续扫描完成。

## 验证与报告

测试电报、文章、明确删除、200空内容、未知类型、网络/访问错误、断点恢复、去重，
以及记录时区/哈希。合成fixture须标明测试数据，不当作真实网页验证证据。
删除样本只在内存判断，不另存真实删除ID样本；合成删除fixture允许。
先验证一小组真实页面结构，再继续预算内试跑。若阻塞，应持久化具体错误并退出。
记录实际扫描范围、合格电报数、输出文件数、校验计数、未知/失败、请求大小/时间
和预估全量成本；不写删除记录。状态写到 data/cls_detail_scanner/result.json，
明确区分 bounded_probe_complete、partial、blocked，试跑成功不等于全历史完成。
启动后简短报告已开始，继续执行到该轮终态，无需等待控制者逐步批准。
