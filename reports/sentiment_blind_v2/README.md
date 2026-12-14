# 股吧与雪球情绪盲评（阿里云 DeepSeek）

使用阿里云百炼的固定快照 `deepseek-v4.1-flash-1017` 独立评阅 300 条中文投资发言。脚本可在有 Python 3.9 或更新版本的电脑上运行，无需安装第三方包、Excel 或 Node.js。

## 运行

如果使用下载的 ZIP，请先完整解压，在包含 `deepseek_review.py` 和 `input` 的目录打开终端。如果使用 FinML 工作区，可直接打开 PowerShell 并进入项目内目录。

```powershell
cd C:\works\FinML\reports\sentiment_blind_v2
python deepseek_review.py --check
python deepseek_review.py --limit 3
python deepseek_review.py
```

- 第一个命令在本地校验输入，不需要 API Key，也不会产生费用。
- 第二个命令尝试前三条。脚本会在终端提示输入百炼 API Key，输入时不会回显。若已在环境变量 `DASHSCOPE_API_KEY` 设置密钥，会直接使用。不要把密钥写入本文件或发给评阅模型。
- 第三个命令补齐其余样本。试跑后，如果终端再次提示，请重新输入同一个地域的密钥。已保存的样本自动跳过。若中途按 Ctrl+C，可重新运行同一条命令。
- 真实调用会将每一条原文及配套背景发给阿里云百炼，按你账户的模型调用规则计费。若网络中断时服务端已处理请求而本地尚未保存，重试可能再次计费。

## 本轮输出上限和接续旧断点

按本轮评阅设置，每条新请求发送 `max_tokens=32768`。这给模型的推理和最终评分共同留出最多 32,768 个输出 token，模型可以提前结束。客户端默认读取超时为 900 秒，较长的生成有更多时间返回。网络故障、内容截断或无效评分仍可能导致重试。

如果已经用旧版的 4,096 上限开始评阅，请使用原运行目录续跑。旧进程不会因替换磁盘文件而自动采用新参数。切换时先结束旧进程，再运行新版。如果把新版解压在其他目录，请用 `--run-dir` 指向已有 `review.sqlite3` 所在的文件夹，否则脚本会从一个新断点开始。

```powershell
python deepseek_review.py --run-dir "C:\works\FinML\reports\sentiment_blind_v2\runs\deepseek-v4.1-flash-1017"
```

升级会保留已通过校验的旧评分及回执，跳过这些样本。缺失、此前未通过校验和未尝试的样本，均使用 32,768 上限。最终工作簿可以包含两种上限下的评分，断点中会区分各条评分使用的上限，便于之后校准。

## 地域与模型

默认使用北京地域的百炼按量付费兼容接口。若使用业务空间专属地址，请在以下两条命令中传入同一个 Base URL。将示例中的 `你的工作空间ID` 和地域替换为控制台给出的值。API Key 应在对应地域及业务空间有效。

```powershell
$base = "https://你的工作空间ID.cn-beijing.maas.aliyuncs.com/compatible-mode/v1"
python deepseek_review.py --base-url $base --limit 3
python deepseek_review.py --base-url $base
```

脚本不自动切换模型。未指定 DeepSeek 推理强度，采用该快照的服务端默认设置。联网搜索关闭。收到模型不匹配、鉴权、权限或模型不存在的错误时，先检查控制台中的模型 ID、业务空间、地域和密钥，再续跑。[模型调用文档](https://help.aliyun.com/zh/model-studio/deepseek-api)和[兼容接口及地域说明](https://help.aliyun.com/zh/model-studio/compatibility-of-openai-with-dashscope)可供核对。

## 输入与评分

`input/packets.json` 与之前的人评、Astra 盲评以及本轮 Sol 盲评使用同一份 300 条材料。每条只含编号、来源、原文 ID、发帖时间、原文、讨论背景和行情背景。`input/rubric.txt` 为共同量表。每次请求只发送量表和当前一条记录，互不携带历史对话。Excel 模板只在本地导出时使用，人工填写与其他模型评语不在运行包内。

- 未来走势、已有体验各为 −5 至 +5。不能判断时使用量表规定的文字选项。
- 风险提示为 0 至 3 或“信息不足”。判断把握为 1 至 3。
- 每条保留主要对象与简短解读。脚本先核对字段、编号、数值范围和模型返回值，再保存。失败行留待重试，不补默认分。

## 输出与断点

在默认设置下，300 条齐备后输出 `runs/deepseek-v4.1-flash-1017/DeepSeek_盲评_300条.xlsx`。这张表和 Sol 盲评表的列序一致，可按 S001–S300 对照。三个来源各 100 条。

同一目录中的 `review.sqlite3` 保存逐条分数、返回模型、请求标识和服务返回的 token 用量。不记录密钥或模型思考过程。每条评分立即提交，试跑未满 300 条时只保留断点，不生成完整工作簿。

从已完成的断点另行导出不用联网或密钥。

```powershell
python deepseek_review.py --export-only --output ".\DeepSeek_复核用.xlsx"
```

本次允许在原断点从 4,096 升到 32,768，前提是模型、端点、输入、量表和请求模板的其他字段保持一致。若更换模型、端点或使用不同的请求模板，请指定新的 `--run-dir`。更多选项见 `python deepseek_review.py --help`。

## 离线测试

```powershell
python -m unittest discover -p "test_*.py"
```

测试只使用模拟返回，不调用阿里云，不产生真实评分。完整运行后可保留 SQLite 断点，供后续校准和溯源。

