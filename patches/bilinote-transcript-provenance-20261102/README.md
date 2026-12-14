# BiliNote 转录来源透传补丁：已应用，后端已恢复健康

补丁修复已有来源信息被丢弃的问题。主代理确认本轮 LLM 任务全部结束并明确授权后，已在 2026-11-02 应用两个源码文件的补丁，并仅重启 BiliNote 后端。新后端监听 PID 为 37716；前端 PID 23484 及进程创建时间不变。`/api/sys_health` HTTP 200、code 0，backend、ffmpeg、db 均为 `ok`；转写配置仍是 `fast-whisper/tiny`。未下载模型、调用模型或重新生成笔记。

实际源码的 8 项离线测试通过，137 个保护文件（包括 Cookie/API 配置、转写配置、数据库、其他已有源码修改、旧转录及比较输入）在应用和重启前后哈希全部一致。详见 `application.json`、`restart.json`、`protected_files_after_restart.json` 和 `applied_offline_tests.log`。`preparation.json` 与 `validation.json` 保留准备阶段证据，未覆盖为应用结果。

## 改动范围

- `backend/app/services/note.py`：三个缓存读取入口（`generate`、`_get_transcript`、`_transcribe_audio`）恢复字典形式的 `TranscriptResult.raw`。旧缓存缺失来源、`raw=null` 或非字典时仍为 `None`，不推断来源。
- `backend/app/routers/note.py`：`_persist_prefetched_transcript` 保留调用者明确提供的字典 `raw`，包括嵌套 JSON 内容；在打开缓存文件前验证 JSON 序列化及有限数值。未提供或非字典 `raw` 保持旧行为，不补造来源。验证异常由该函数抛出，现有路由的异常处理未改变。

没有增加 `force_asr`，没有改变“任务缓存 → 平台字幕 → 本地 ASR”的优先级，没有修改正文、时间段、摘要提示词或模型请求。此补丁只传递已有来源；它不会自动为所有本地 ASR 结果补充模型名或 revision。未来由独立 ASR 产生的预取转录应明确附带真实来源字段。

## 文件与适用性

- `transcript-provenance.patch`：仅上述两个运行文件的补丁。
- `original/`：运行文件准备时的完整原始字节副本。
- `staged/`：已打补丁的独立副本。
- `preparation.json`：两个适用文件的原始 SHA-256、暂存 SHA-256，以及 130 个保护文件的路径和哈希。仅记录配置哈希，不复制或显示 Cookie/API 密钥。
- `validation.json`、`original_offline_tests.log`、`staged_offline_tests.log`：验证结果。
- `test_transcript_provenance.py`：直接提取上述实际函数的 AST 执行离线行为测试，避免导入完整应用、下载器、模型或数据库。

应用前已再次核对 `preparation.json.files[*].original_sha256`。应用后源码内容与暂存测试版本一致（换行风格归一化比较），实际文件哈希另存于 `application.json.source_files[*].applied_sha256`。不要重复应用此补丁。测试里的 `support/` 仅包含原始转录数据类，不是运行补丁的一部分；`backups/before` 与 `backups/after` 保存实际应用前后源码字节。

## 验证结果

同一组 8 个行为测试：原始源码复现 12 个子用例失败；暂存补丁全部通过。覆盖三处缓存的两种真实来源结构、旧缓存兼容、预取到生成的往返、无来源不猜测、无效 JSON 在写缓存前被拒绝、平台字幕仍优先、缺字幕仍回退 ASR，以及 FinML 请求与结果归档保留 `raw`。Fake client 代替所有服务请求，下载器/ASR 均为桩。正文、段落、原缓存文件字节保持不变。

130 个保护文件在验证前后哈希完全一致：运行源码、`.env`、后端配置、已有 BiliNote 转录缓存、FinML 已保存请求/转录、比较计划和相关客户端代码。动态任务状态、日志及数据库不纳入“不得变化”断言，因为当前服务仍可能正常写入这些文件；本补丁准备过程不访问这些文件进行写操作。

可重复检查应用后保护文件及源码哈希（输出仅落到本补丁目录）：

```powershell
& 'C:\works\BiliNote\.venv\Scripts\python.exe' -B -X utf8 C:/works/FinML/patches/bilinote-transcript-provenance-20261102/verify_after_restart.py
```

`validate.py` 用于应用前的原始/暂存回归比较；应用后不要用它覆盖准备阶段审计。`restart_backend.ps1` 是绑定本次已核实旧 PID 的操作记录，不应重复执行。

## FinML 链路核查

准备时检查了 38 份已保存的 `request.json`，均未传 `prefetched_transcript`；当前基线来源仍以保存的 B 站字幕证据为准。`tools/bilibili_raw/video_notes.py::submit` 对传入请求整体持久化并发送，不筛除 `prefetched_transcript.raw`；`batch_video.py::archive_transcript` 完整保存返回的转录字典，不筛除 `raw`。离线请求→保存→归档测试已验证这一点，因此暂不需要修改 FinML 客户端。

未来独立 ASR 输入可在 `prefetched_transcript.raw` 附带实际的 `source`、`model`、`revision`、`compute_type`、`audio_sha256`、`created_at` 和解码 `options`。使用新任务 ID，并独立保存 ASR 输出及来源 sidecar；不要把模型选择设置当成该任务实际执行过 ASR 的证据。现有历史记录不会被本补丁回填或改写。
