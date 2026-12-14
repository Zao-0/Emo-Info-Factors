# B站原始内容增量采集

此目录保存原文、原图、当前评论观测和视频基础信息；图片分析与视频笔记独立存放，不覆盖原始证据。当前批次是 `seven_20261102_7d`，固定北京时间窗口为 `2026-10-26T12:37:18+08:00` 至 `2026-11-02T12:37:18+08:00`。最终数量以批次报告及各账号当前 manifest 为准。

## 使用

在 `C:\works\FinML` 运行，Python 可使用 `C:\works\BiliNote\.venv\Scripts\python.exe`。凭据仅在运行时从 BiliNote 的 `backend/config/downloader.json` 读取；不把 Cookie 或请求头写入证据。

1. `discovery.py` 按固定时间窗保存账号动态 feed 和视频列表；核对 UID/原始昵称，审阅完整可见内容后写 `selection.json`。每项包含 `dynamic_id`、`decision`（keep/exclude/pending）、`reason`；仅 keep 进入采集。
2. 执行经过审阅的采集：

   ```powershell
   & C:\works\BiliNote\.venv\Scripts\python.exe -X utf8 -m tools.bilibili_raw.capture_selected --uid 322005137 --run-id seven_20261102_7d --selection data/raw_kol/bilibili/322005137/runs/seven_20261102_7d/selection.json --output data/raw_kol/bilibili/322005137 --skip-comments
   ```

   本批次保留 `--skip-comments`：已观察到评论接口 HTTP 412，不能通过重复调用冒充补齐。未遇到风控的新批次可省略该参数；脚本遇到首个评论 412 后暂停该账号本批后续评论请求。跨账号批处理应保留已知风控状态。
3. 对 `source_has_more=true` 的长文，使用正常 Opus 网页补充全文：

   ```powershell
   & C:\works\BiliNote\.venv\Scripts\python.exe -X utf8 -m tools.bilibili_raw.opus_full_text --root data/raw_kol/bilibili/2233213 --run-id seven_20261102_7d
   ```

   `entry.content` 仍为原始详情摘要；`entry.full_body` 是独立的网页全文修订，包含 HTML 哈希、完整段落 JSON、字面文本投影和正文图片。读取图片时合并 `images` 与 `full_body.images`，按 `image_path` 去重。纯文本按段落插入 LF，原始样式、链接及图片位置由 HTML/JSON 保留；预览、权限阻挡或未知节点不会宣称完整。
4. 使用本地只读校验：

   ```powershell
   & C:\works\BiliNote\.venv\Scripts\python.exe -X utf8 -m tools.bilibili_raw.validate_selected --root data/raw_kol/bilibili/322005137 --run-id seven_20261102_7d
   ```

   产出 `validation_selected.json`。passed 表示已保存部分的结构、字面来源、时间和哈希一致；评论缺口、权限限制、尚未分析图片仍列 warnings，不能将 passed 解释为无缺失。

## 存储与重复执行

### 用 Codex 子代理生成视频笔记

在已有 BiliNote 转写和网格截图的情况下，可以从本地归档生成新笔记。先运行 `python -m tools.bilibili_raw.video_notes --root <该作者的videos目录> prepare-agent --bvid <BV号> --stage <已归档任务目录名> --output <本次笔记目录>`。新任务将[默认提示词](prompts/subagent_note_v2.md)保存为输出目录的 `prompt.md`，并在 `inputs.json` 中记录其 SHA256、全部截图和带时间的 `source_transcript.json`。早期任务内嵌在结果中的字幕也会单独导出。

在 Codex 会话中将本次输出目录的 `prompt.md` 和输入材料交给 `gpt-6.2-sol` 子代理，推理强度设为 `high`。提示词要求逐个对象保留 UP 主的观点、理由、适用条件和语气，并单列画面可核实的内容。子代理逐图查看、通读转写，产出 `note.md` 和 `evidence_refs.json`。证据文件记录 `bvid`、`viewed_grids` 文件名列表、`segments_read` 和 `claims`。每项观点包含 `claim`、引用的完整原文片段 `segments`（start、end、text）以及相关的 `grids`。如同时提供本地音轨转写 `local_asr.json`，可用 `audio_check` 列出实际核对的音频片段。

调用 `python -m tools.bilibili_raw.video_notes verify-agent --output <本次笔记目录>` 核对视频、文件哈希、字幕引文与图像引用，并生成 `validation.json`。含提示词的任务还会核对本次冻结的提示词，将其 SHA256 写入验证记录。历史任务可按当时的输入包回放。这两个命令均离线执行，子代理由当前会话调度。

每 UID 独立使用 `data/raw_kol/bilibili/<UID>/`。`dynamics/<ID>` 与 `videos/<BV>` 各自保存不可变内容修订、原始对象和观测；run 目录保存来源响应、筛选决定、当前 `capture_manifest.json` 及历史版本。按当前 manifest 引用统计，旧修订不能当作额外样本。

重复运行复用已有动态 ID 的原内容和原评论快照，不重新采样。旧采集时间原样保留；本批没有尝试重建 T+6h/12h/24h。评论 ID 去重与各排序/采样成员分开保存；热门按平台返回顺序，最新按时间降序验证。平台未返回收藏数时记 null，不填零。

详情被 412 阻挡时，`preserve_failed_details_from_feed(...)` 可从同批先前成功 feed 原始项补存正文和图片，记录 `source_observation.kind=dynamic_feed`、原 feed 时间及失败详情引用；不重试 API，不将失败解释为删除。独立视频列表中发现的市场视频可通过 `archive_inventory_video(...)` 保存 `inventory_metadata_only` 记录，`linked_dynamic_id=null`，不虚构动态关系。

图像由 Codex 直接查看后调用 `RawKolStore.save_analysis`，`objective_content` 和 `model_inferences` 分开；`producer` 预留 `codex_direct/cloud_vision/local_vision`。本批不使用额外视觉 API，不做情绪评分、市场预测或 Structured Event 提取。

多位审阅者完成后，用 `index_image_analyses.py --root <UID目录> --run-id <批次> --source-index <索引路径>` 合并既有分析索引；可重复传入 `--source-index`。它只读取本地证据，按动态 ID 和源图位置关联，保留不同关联中的重复图片，拒绝缺失/冲突。生成标准 `image_analysis_index.json` 后重跑校验，`image_analyses` 才会计入活动索引中的分析。

## 已知限制

- 评论接口在采集过程中返回 HTTP 412；失败响应保留为 access_error，后续暂停请求为 not_collected。两者均不表示评论数量为零。之后若获准补采，应新建真实当前观测，保留旧缺口。
- 史诗级韭菜存在未授权充电专属动态，原始权限提示已保存为 access_restricted；不会把空正文当完整内容。
- 用户更正道士 UID 为 `476737284`；早期 `76737284` discovery 仅保留身份核查证据，不作为该作者内容入库。
- 标题筛选不足以证明视频全部内容相关；模糊视频先保留元数据并记录待复核。视频是否可播放与是否能生成 BiliNote 属于后续流程，基础元数据成功不等于付费访问验证成功。
- 图片中的财报、新闻和评论仅按可见内容记录，不认证其真实性；截图中的“分享日期”、点赞数与当前 API 评论观测分开。

离线回归：`python -m unittest discover -s tests -p test_bilibili_capture_selected.py`。

## 在 Codex 中按批核验视频观点

每个 BV 交给一个 `gpt-6.1-sol` 子代理，推理强度设为 `medium`。输入为该视频的带时间字幕、采样画面和已有 BiliNote 初稿。当前同组试验使用 `qwen3.8-flash` 和 `deepseek-v4.1-flash-1017` 的初稿。子代理从原始材料独立列出观点，再核对每份初稿。分段处理长视频时保留相邻段上下文，并在合并时检查跨段的指代、否定和立场修正。

1. 按时间检查整段来源，包括两份初稿均未提及的部分。优先找出会改变研究解读的观点，以及只在图表中出现的主体、比较口径和更正。分别记录观点归属、评价对象、受影响方、方向、时限和触发条件。行情回顾、举例、第三方引述和作者当前预期分别表述。
2. 将每项对齐到原视频秒数，记录两份初稿各保留或改动了什么。来源能同时支持长线看好和短线防风险时，两层观点均保留。金额末位或日期存疑时，保留有依据的表述并记录疑点。原文或画面自相矛盾时保留两侧证据。
3. 若歧义可能翻转观点、误认关联方、改变归属或丢失决定性条件，先回看上下文及相应画面。有原音频时可针对争议片段用已有 Whisper medium 复听转写。仍有实质疑问且有可判别材料时，将问题、可选解释、带时间原文和关键帧交给 `kimi-k3.1-pro` 作一次独立复核。记录返回结果或服务错误。仍无法判别的字段留空，其他有证据的观点照常交付。
4. 每个 BV 在独立的批次核验目录保存 JSON，列出 `sources`、`limitations` 和 `claims`。每条观点含 `start_s`、`end_s`、`speaker`、`target`、`stance`、`statement`、`qwen`、`deepseek`、`decision`、`reason`。`keep` 保留有来源支撑的表述，`keep_partial` 只保留已厘清的部分，`escalate` 待 Kimi 复核，`unresolved` 单列存疑。附上有用的画面时间和证据标识。原始字幕、图片和两份原始笔记继续独立归档。

子代理提交结果后，运行以下本地命令检查来源文件、视频 ID、时间范围和必填字段，并按时间排列生成带跳转链接的 Markdown 核验稿。JSON 文件按 BV 号命名。`section` 可选填 `context` 或 `third_party_claims`，分别展示背景和第三方观点。每次新审阅使用独立的批次目录。

```powershell
$reviewFiles = (Get-ChildItem data/raw_kol/bilibili/batches/seven_20261102_7d/sol_medium_review_20261110/BV*.json).FullName
python -X utf8 -m tools.bilibili_raw.render_claim_review @reviewFiles --write
```
