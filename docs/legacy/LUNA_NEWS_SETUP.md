# Luna 中文历史新闻：本地控制配置

已完成配置和浏览器预检，尚未开始新闻回填。正式执行采用 Codex 原生子 agent，
GPT-5.6 Luna / reasoning medium；主 agent 仅派发指令与按时检查。
本地负责调度、浏览器和落盘，推理使用 Codex 当前登录服务，并非离线模型权重。

## 验证结果

原生 Luna 子 agent `/root/luna_browser_preflight` 已连接内置浏览器，成功读取财联社
首页的渲染页面。预检完成，新闻保存0条。证据：`.luna-news/native-browser-preflight.md`；
状态：`.luna-news/native-active.json`。子 agent 的内置浏览器需要 visible=false。

独立 codex exec 的 Luna 调用和文件读取正常，但浏览器返回 No browser is available。
因此 CLI 仅保留为诊断工具，禁止通过它启动正式采集。失败日志在
`.luna-news/runs/20260913T025549Z-546953f1/`。不修改插件内部代码来绕过环境差异。

## 配置文件

- 本轮参数：`config/luna_news_round.json`，backend=native_subagent。
- 执行指令：`FinLM_00-07_prompts_RC1_aligned/01A_LUNA_WORKER.md`。
- 原01A已补充当前轮次条款。
- CLI profile：`C:\Users\mika_\.codex\finml-luna.config.toml`，Luna / medium。
  当前 CLI 用 -p finml-luna 加载它，保留基础模型配置。
- 原生子 agent **不会自动读取 CLI profile**，模型和 reasoning 必须通过派发参数指定。
- CLI 诊断脚本：`tools/luna_news_control.py`；运行摘要格式：
  `config/luna_news_result.schema.json`。摘要与原始新闻 schema 相互独立。

## 主 agent 的派发与监测

1. 读取本说明和 worker 指令，准备已授权的一轮日期、来源/栏目/搜索策略、完成标准、
   真实版本化 A 股日历路径及独立轮次指令。目前 configuration_only，日期和日历工件
   尚未准备，不得误启动整个研究期。
2. 使用 collaboration.spawn_agent，显式指定 model="gpt-5.6-luna"、
   reasoning_effort="medium"、fork_turns="none"。提供绝对项目路径、worker 指令和
   轮次指令路径、checkpoint/coverage/result 路径。不要复制主 agent 大段会话。
   不创建另一个用户可见任务代替子 agent。当前任务同模型 agent 空闲时，可用
   followup_task 继续下一轮；保留其模型设置，不给正在运行的模型重复派发。
3. 将真实返回的 agent_name、模型、reasoning、模式、派发时刻和结果路径写入
   `.luna-news/native-active.json`，首次检查时刻=派发后120秒。先核查没有其他活跃
   采集者，不能双重派发。
4. 用 automation_update 启用当前任务 heartbeat `finml-luna`，初始周期2分钟。
   先读取现有自动化并保留其他字段；每次新轮次重置时钟。派发后静默，等满120秒
   才首次检查。模型早于此时完成也无需提前反复检查或重发指令。
5. 首次用 collaboration.list_agents 做一次快照，结合必要 checkpoint/错误/结果
   判断健康。仍运行时写 checked_at、next_check_at=实际检查时刻+3600秒，并将同一
   heartbeat 改成60分钟周期。之后每次检查再静默60分钟，不每2分钟空转。
6. 区分 agent 存在、工具活动、checkpoint 进展与已验证完成。无进展不武断说正常
   或直接重启。状态未变时静默；仅在完成、报错、有意义变化或需要输入时通知。
   完成先查验覆盖/校验报告再暂停自动化；partial/blocked/失败也报告并暂停，
   不无限重试或启动下一轮。agent 无法寻址时如实报告，不能相信旧状态文件。
7. 当前预检已完成，自动化处于 PAUSED。下一轮派发才重启上述周期。
   电脑休眠或 Codex 调度器未运行时不能保证墙钟准点检查；恢复后先核查断点。

主 agent 不搜集新闻、不代替 Luna 工作。Luna 自行按原文保存、校验和记录缺口。

## 本轮规则及与原 prompt 的差异

来源为同花顺、财联社、金十数据、格隆汇；只接受中文文章中明确的英文媒体引述，
不主动搜索 Reuters/Bloomberg 等，不用被引用英文报道的时间回溯中文报道可知时间。
浏览器逐条操作，每条保存后实际随机等待2–8秒再操作下一条，不用爬虫或隐藏接口。

北京时间为 Asia/Shanghai / UTC+08:00，CET 不是北京时间。用户选择 A 股上交所/
深交所交易日历；必须真实、可核验、带版本，不能以工作日或仓库合成 fixture 代替。
窗口为 [前一交易日12:00, 当前交易日12:00)，包含周末和节假日，恰好12时进入下一窗口。
日历需包括轮次起点前的前一交易日。

新规则 cn-a-share-noon-v1 不冒用 local-eod-v1。market_day_labels 仍是新闻发布日期，
窗口归属存独立 manifest；UTC、美东、北京时间字段均保留。known_from 使用对应版本
可靠的公开时间，其余检索/收到/处理/记录时间保持真实本次时点，不伪造历史处理时间。
尽可能原样保留全文，仍遵守原 prompt 的许可/版权、站点访问及工具内容保留限制。

原01A是通用模块实现 prompt，包含英文媒体与完整历史范围；本次加了中文浏览器轮次
约束。配置预检完成不表示历史采集模块、真实日历或完整数据集已经实现。

## 本地诊断

以下命令仅检查独立 CLI，不用于检查原生子 agent：

```powershell
python tools/luna_news_control.py status
python -m unittest discover -s tests -p test_luna_news_control.py -v
```

5项状态判定测试已通过；CLI 正式采集入口会拒绝当前原生 backend，避免走错通道。
参考：[Luna模型文档](https://developers.openai.com/api/docs/models/gpt-5.6-luna)支持 medium；
[Codex配置](https://learn.chatgpt.com/docs/config-file/config-reference)。CLI profile 的具体
加载方式以本机 codex --help 为准。
