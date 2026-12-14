# CnOpenData 股吧接入

## 2026-11-04：按接口独立续采

前轮回帖网络错误使共用控制器提前退出。本轮不再把回帖、主帖和雪球放在同一工作进程。
`config/cnopendata_incremental_20261104.json`记录每个接口的连续已完成边界、窗口、预算与独立job_id。
主帖与雪球从2026-10-30 15:35:33续采，回帖从14:35:33续采；本轮固定终点为北京时间2026-11-04 10:03:12。
主帖/雪球时间片15分钟，回帖5分钟；每个进程仍逐页保存、有限重试并记录失败，不把网络失败或未采集视为无数据。
新job目录为`sentiment-20261104-posts`、`sentiment-20261104-replies`、`sentiment-20261104-xueqiu_posts`。
后续计算断点应扫描`sentiment-*/checkpoint.json`（含旧`sentiment-window-*`与新独立job），按endpoint合并无间隙的completed_slices，不能只取目录名称最新或配置end。
主帖进程继续写公共normalized存储；回帖与雪球保存完整provider raw及时间和哈希证据。

## 2026-11-02：按真实完成断点续采

上轮`sentiment-window-20261030-20261101`因网络错误停止；三个接口共同完成边界为北京时间2026-10-30 14:35:33，原配置终点不是已完成断点。
新轮`sentiment-window-20261030-20261102`从该边界采至2026-11-02 12:56:39；边界计算、原checkpoint引用和预算保存于`config/cnopendata_incremental_20261102.json`。
保留旧轮原始响应和部分结果，新轮对尚未完成的时间片重新查询，跨观察的正文与互动版本仍按既有规则保存。
新增控制器`--direct`选项，只对本进程禁用系统代理，继续验证HTTPS证书、拒绝重定向并遵守既有权限/限流处理。运行配置记录传输方式，不修改系统代理设置。

## 2026-11-01：股吧续采与雪球接入

新增官方 `https://apiopendata.com/api/xueqiu_posts`，技术参数证据存于
`data/raw_retail/cnopendata/docs-20261101/xueqiu-posts-technical.json`。
雪球使用 `create_time_start/create_time_end` 毫秒时间戳与 `page/pageSize`。
真实一分钟窗口（2026-10-30 13:35:33—13:36:33 北京时间）验证：20条小页是1000条页返回50条的前缀；第2页为空；返回create_time为整数毫秒，所有记录均在请求窗口内。

控制器可用 `--endpoints xueqiu_posts posts replies` 在每个时间片依次采集三种接口。
本轮从上次已完成股吧窗口终点2026-10-30 13:35:33续采至2026-11-01 00:19:52。
雪球此前没有采集断点，使用同一起点作为本轮明确边界。
所有来源保存不可变provider raw，按endpoint标明xueqiu/eastmoney_guba；响应合同已增加相互绑定的雪球endpoint与platform。
股吧主帖继续规范化，雪球和股吧回帖目前保留完整provider raw，不冒充已完成raw_retail_post规范化，也不生成情绪分值。
正文、作者、转发引用和互动字段均保留在原始响应中；采集及可用时间为实际运行时间。

实现位置：`tools/cnopendata/`。默认从项目根 `cnOpenDataAPI.txt` 读取凭证；不要把凭证写进示例、命令参数、请求计划或日志。HTTP 客户端使用标准库，规范化与合同检查复用项目已有的 jsonschema。

## 已核对的官方资料与实测

官方 [股吧发帖 API](https://www.cnopendata.com/api-store/guba-posts) 和 [股吧回帖 API](https://www.cnopendata.com/api-store/guba-reply) 分别列出 `https://apiopendata.com/api/guba_posts` 与 `https://apiopendata.com/api/guba_reply`。官网通用示例中的 `api.cnopendata.com/v1/...` 是占位地址，本实现没有使用该地址。

官网说明发帖数据约每30分钟更新、默认近2年历史；回帖采集针对最近7天发布的主帖，约每12小时更新。这是供应商说明，不是本地系统的已测完整覆盖或自动调度安排。互动指标可能延迟，不能按帖子发布日期回填当前累计值。

2026-10-29 进行了有限真实验证，区分官网说明与运行观察：

| 项目 | 实际结果 |
| --- | --- |
| 鉴权 | `Authorization: Bearer <运行时读取的凭证>` 对两接口获得业务成功响应 |
| posts 必填参数 | 服务端错误逐项确认 `post_time_start`、`post_time_end`；13位 Unix 毫秒时间戳成功 |
| replies 必填参数 | 服务端错误逐项确认 `reply_time_start`、`reply_time_end`；毫秒时间戳获得成功空响应 |
| 实际响应结构 | `success`、`data`、`errorMessage`、`errorId`；不能只按官网列出的 code/message 判断成功 |
| posts 样本 | 北京时间2026-10-28 14:00:00至14:00:01返回38条；post_time带UTC偏移，与请求相符 |
| 窗口边界 | posts样本同时包含起点与终点秒的记录，因此不能假设服务端是半开窗口；切片需按post_id去重 |
| replies 样本 | 同一窗口业务成功但data为空；不据此宣称已核验回帖字段、边界或历史覆盖 |
| 当时未确认 | 自动分页参数、页容量/总量、股票筛选参数、精确配额与全量历史覆盖；分页新增实测见下文2026-10-30补充 |

一次一分钟 posts 请求曾超时，保留为失败观察。成功的一秒样本不证明所有窗口稳定可取。无参数、错误时间格式等探测只用于确认合同，不会被计作“无讨论”。

## 常用命令

从项目根 `C:\works\FinML` 运行：

```powershell
python -m tools.cnopendata --help

# 离线检查：不读取密钥、不联网、不写数据
python -m tools.cnopendata probe --endpoint posts --start "2026-10-28T14:00:00+08:00" --end "2026-10-28T14:00:01+08:00" --dry-run

# 单次有界查询，UTC偏移必填；默认milliseconds
python -m tools.cnopendata collect --endpoint posts --start "2026-10-28T14:00:00+08:00" --end "2026-10-28T14:00:01+08:00" --run-id my-posts-sample --max-retries 0 --timeout 45 --max-response-bytes 2097152

# 回帖同样支持明确时间窗；空返回仅描述本次响应
python -m tools.cnopendata probe --endpoint replies --start "2026-10-28T14:00:00+08:00" --end "2026-10-28T14:00:01+08:00" --max-retries 0
```

相同 `run-id` 与相同计划重新执行会校验并复用已保存响应，接续失败请求；查询新观察需新 `run-id`。改变同一 run-id 的计划会被拒绝。旧开发探测记录若缺少后来引入的完整 envelope 哈希，不能冒充新断点直接恢复；原文件保持原样。

多个已明确查询可使用 `collect --plan <计划.json> --run-id <名称> --max-requests <上限>`。计划为显式 `endpoint`、`scope`（start_date/end_date/timezone）、`requests: [{params: {...}}]` 及 `records_path`。scope 是请求计划的声明，不是服务器已经执行过滤的证明；必须结合返回记录核对。程序不会猜测分页、自动扩展窗口或创建监听任务。

## 存储和规范化

原始查询结果保存在 `data/raw_retail/cnopendata/<run-id>/responses/`，对应 manifest 记录计划、请求处置、时间、校验和及覆盖未知状态。HTTP 200 下 `success:false` 仍是失败；未知应用 envelope 与已确认业务成功分开。

用独立规范化命令处理成功的 posts 原始响应：

```powershell
python -m tools.cnopendata.normalize --run-dir data/raw_retail/cnopendata/live-posts-one-second-20261029 --output data/raw_retail/cnopendata/normalized
```

规范化保留原文标题、正文、平台post_id/author_id与证据引用；bar_code仅为原平台目标提示，不自动猜成证券映射。正文修订与阅读/评论/点赞等互动观察分开，互动变化不产生新正文修订。客户端source字段保留为来源提示，不当作作者身份。IP字段不复制进规范化记录，原始响应仍保留来源证据。

源发布时间、供应商crawler_time、本地首次观察和规范化可用时间分别保存。没有历史正文版本证据时不设置虚假的历史known_from，不将今天的结果声称为当时已在线可用。回帖目前可保存provider raw；非空字段尚未实际核验时不猜测规范化映射。

机器合同在 `contracts/information-v2.1/`：provider_response、raw_retail_post、engagement_snapshot。它们不扩写冻结RC1，也不代表观点提取、事件回指或因子层已经实现。

## 失败、预算与完整性

请求有超时、次数、重试和响应字节上限；鉴权失败不重试，重定向被拒绝。服务端Retry-After超过本次允许等待时返回延后状态与期限，不提前重试。`max-requests`限制计划查询数，可能的HTTP尝试上限为查询数×(重试数+1)，dry-run会显示该预算。

同一运行有操作系统排他锁，进程退出自动释放。响应原文与完整envelope哈希共同校验，恢复时检查查询身份、时间和应用状态；不能通过改时间或重复运行把晚到数据搬到历史。

成功空响应、来源覆盖未知、接口失败、权限限制和未采集是不同状态。没有分页规范时不宣称窗口内容穷尽，不自动填补所有缺失指标为零。

## 测试

```powershell
python -m unittest discover -s tests -p "test_cnopendata*.py"
python -m schema_validation.validate
```

离线测试使用合成凭证和注入的HTTP传输，不读取真实API文件，不产生网络调用。真实有界观察位于对应data目录，测试成绩与来源完整覆盖分开报告。

当前验收：CnOpenData的50项离线测试通过；全项目统一入口465项测试通过。两次真实posts响应各有38条相同帖子，规范化后保留38份正文修订、76份不同观察时点的互动快照；重跑已处理运行不会新增文件。所有38条帖子通过机器合同校验且无拒绝行。测试并未证明自动分页、长期稳定性或完整历史覆盖。

## 2026-10-30：时间片分页采集

官网页面的动态技术参数来源为：

- `https://www.cnopendata.com/api/v3/api-store/products/guba-posts/technical`
- `https://www.cnopendata.com/api/v3/api-store/products/guba-reply/technical`

两者当前返回 `defaultPageSize=100`、`maxPageSize=1000`、`maxPage=1000`；响应已归档到 `data/raw_retail/cnopendata/docs-20261030/`。

对同一北京时间2026-10-29 12:00:00—12:01:00 posts窗口实际比较：默认请求仅100条，结束于12:00:24；显式 `page=1&pageSize=1000` 返回261条，覆盖至12:01:00；`page=2&pageSize=1000` 返回成功空数组。默认100条的post_id序列与大页前100条一致。由此确认该样本中的分页参数有效，不把默认100条误作整个查询窗口。

新增控制器复用现有客户端、不可变原始响应和规范化实现：

```powershell
python -m tools.cnopendata.window_collect --start "2026-10-29T12:00:00+08:00" --end "2026-10-30T13:35:33+08:00" --job-id sentiment-window-20261029-noon-20261030 --slice-minutes 60 --page-size 1000 --max-queries 1000 --normalize-posts
```

按时间片交替请求posts/replies；每片逐页读取，短页才终止，满页继续请求。检测重复整页、翻页无新ID、返回时间越界和身份字段缺失。每次请求仍由run_plan保存和校验envelope；控制器在job目录保存checkpoint/result，恢复时复用已保存查询。相邻时间片共享边界，按source ID统计唯一条目，正文修订和不同观察时刻的互动快照仍由既有规范化器分别保存。posts写入公共normalized存储；replies目前保留provider raw。

查询预算为最多1000次不同分页查询，每次最多一次重试。鉴权/权限错误不重试；响应字节、超时和服务端限流仍由原客户端约束。覆盖结论仅是所声明时间片的接口分页观察，不能据此保证上游平台全量或零延迟；空回帖也不等于无人讨论。新控制器不生成情绪分值、不改冻结RC1合同。
