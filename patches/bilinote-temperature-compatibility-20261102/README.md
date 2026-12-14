# BiliNote 温度兼容补丁（已应用并完成后端重启）

2026-11-02 已在空闲窗口应用，实际仓库 18 项离线测试通过。通过 `local-start.ps1 -NoBrowser` 只恢复本项目后端，8483 新监听 PID 为 32356（venv 启动父进程 29000）；前端 PID 23484 保持不变。`/api/sys_health` 返回 HTTP 200、code 0，backend、ffmpeg、db 均为 `ok`。未发出模型请求。应用与重启记录分别见 `application.json` 和 `restart.json`，前后源码完整副本及 SHA-256 位于 `backups/` 与审计记录。

实际错误：`Parameter 'temperature'=0.7 is not supported for kimi-k3 model`。现有判定需要同时出现 `temperature` 与已知不支持措辞，但漏掉了 `is not supported`。

补丁只给 `UniversalGPT._is_temperature_unsupported_error` 新增这一种措辞。它复用现有 `_do_create`：首次仍传原 temperature（默认 0.7）；明确温度不支持后删掉该参数、让服务商选择默认值，原 model 和 messages（包含图片）不变，并且只进行一次兼容重试。没有将全部模型改成 1.0，没有添加纯文本降级，也没有修改服务商配置。

`temperature-unsupported.patch` 包含一行运行代码改动和新增回归测试。`staged/` 是应用前的离线验证副本。祖先及仓库内未发现适用的 AGENTS.md。已有下载器未提交改动保持原状；包括数据库、`.env` 和后端配置在内的 7 个保护文件，应用前后及重启后字节哈希一致，审计只保存哈希、不输出 API/Cookie 值。

验证：原代码在新增 6 个测试中复现 1 个错误、1 个失败；暂存补丁后新增 6 项及原有 12 项相关测试全部通过。覆盖 Kimi 原始错误、默认 0.7、显式自定义值、原有兼容措辞、不相关错误不重试、第二次失败直接抛出，以及图片 messages 不变。使用 fake client，没有任何网络或模型请求。`git apply --check` 已通过，准备记录见 `preparation.json`。

主代理确认当前生成任务结束后，已在 `C:\works\BiliNote` 执行以下步骤（勿重复应用）：

```powershell
git apply --check C:/works/FinML/patches/bilinote-temperature-compatibility-20261102/temperature-unsupported.patch
git apply C:/works/FinML/patches/bilinote-temperature-compatibility-20261102/temperature-unsupported.patch
```

应用前已重新检查运行源码与 `preparation.json` 的基准 SHA-256 一致，应用后源码与暂存测试版本一致。`preparation.json` 保留准备阶段事实，不覆写为应用记录。`restart_backend.ps1` 是本次绑定已核验旧 PID 的操作记录，不应直接重复执行。

首次 PowerShell `Get-FileHash` 读取运行中的 SQLite 文件时因共享模式报占用错误；启动与健康检查当时已成功。随后以 Python 只读共享方式完成全部哈希复核，没有再次重启。原始校验异常保留在 `restart_initial_verification_attempt.json`，最终健康确认见 `restart_health_verification.json` 与 `restart.json`。真实 Kimi 兼容重试由视频执行代理另行记录，离线测试通过本身不代表云端重试已成功。
