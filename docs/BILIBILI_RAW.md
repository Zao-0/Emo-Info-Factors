# B站财经大V原始采集

本模块把B站原文、图片、评论观察和BiliNote笔记分别保存到 `data/raw_kol/bilibili/<UID>/`。首个授权测试账号为史诗级韭菜（UID `322005137`）。本轮不运行情绪评分、预测或Structured Event提取，也没有创建定时任务。

## 已验证样本

发布时间窗口：`2026-10-30T00:41:38+08:00` 至 `2026-11-01T00:41:38+08:00`，即过去48小时。因开始时已跨到11月1日，若采用“昨天00:00至今”的自然日口径，则只包含10月31日的5条文字/图文动态，最近视频在10月30日23:17。

- 动态流中取得13条内容：12条文字/图文动态、1条视频发布动态；独立视频投稿列表核验窗口内只有1条视频。
- 10张原图均下载并由Codex直接查看；分析使用独立JSON，区分客观内容、模型推断与不确定性。
- 每条动态当前热门5条、最新3条，共104个采样席位，按评论ID去重100条；同一评论在两个榜单出现时保留两条membership。
- 视频 `BV1Y7xi6oEYA` 以 `video_understanding=true`、`style=minimal`、初次备注为空生成；补充问题与二次结果使用独立任务保存。

结果入口：[本次采集索引](../data/raw_kol/bilibili/322005137/runs/pilot_20261101_48h/index.md)。结果只证明当时可见内容，不宣称恢复已删内容或私密内容。

## 运行

在 `C:\works\FinML` 运行。复用已安装BiliNote的Python环境（含requests、yt-dlp、jsonschema）；Cookie仅运行时读取 `C:\works\BiliNote\backend\config\downloader.json`，不复制到数据文件或命令参数。

```powershell
# 相同run-id与窗口直接复用已完成结果；新观察应使用新run-id。
C:\works\BiliNote\.venv\Scripts\python.exe -X utf8 -m tools.bilibili_raw.collector `
  --uid 322005137 `
  --start "2026-10-30T00:41:38+08:00" `
  --end "2026-11-01T00:41:38+08:00" `
  --run-id pilot_20261101_48h `
  --output data/raw_kol/bilibili/322005137

# 从存档生成可读索引和逐条原文/评论视图，不联网、不做语义改写。
C:\works\BiliNote\.venv\Scripts\python.exe -X utf8 -m tools.bilibili_raw.report

# BiliNote服务状态
C:\works\BiliNote\.venv\Scripts\python.exe -X utf8 -m tools.bilibili_raw.video_notes health

# 初次笔记：先提交，再等待导出。重复submit不会创建重复任务。
C:\works\BiliNote\.venv\Scripts\python.exe -X utf8 -m tools.bilibili_raw.video_notes submit `
  --bvid BV1Y7xi6oEYA --provider qwen --model qwen3.8-omni-flash
C:\works\BiliNote\.venv\Scripts\python.exe -X utf8 -m tools.bilibili_raw.video_notes wait `
  --bvid BV1Y7xi6oEYA --timeout 1800
```

上述时间和BV是复现本次测试的明确范围，不是新的回填授权。扩展账号时需传对应 `--uid` 和 `--output`；视频笔记模块的全局 `--root <该账号videos目录>` 放在子命令前。

补充解析先由人或Codex阅读初稿及可用转写，写UTF-8问题文件，再用 `submit --bvid ... --provider ... --model ... --extras-file <问题文件>`。按返回的 `stage=supplement-...` 执行 `wait --bvid ... --stage ...`。不能用关键词判断替代对论述的实际检查，也不能自行补写视频未证实的内容。

## 存储格式

```text
322005137/
  runs/<run_id>/
    run_manifest.json        当前运行索引、时间窗口、覆盖、失败和准确文件引用
    responses/               请求的实际时间、公开URL及原始返回（无Cookie）
    manifest_history/        归一化修正之前的索引证据
    image_analysis_index.json
    index.md                 可读结果
    validation.json          派生验证报告
  dynamics/<dynamic_id>/
    content/<revision>/record.json
    content/<revision>/original.txt
    raw/<sha256>.json
    observations/            正文实际取得时点
    images/<sha256>.<ext>     原始图片字节
    image_observations/      原图URL、顺序、下载时间、哈希
    image_analysis/          客观内容、推断、分析时间与producer
    comments/<comment_id>/   评论原文修订，按ID去重
    snapshots/               评论排名/点赞/每次采样时间、动态互动和存活观察
    view.md                  从原始记录生成的可读视图
  videos/<BV>/
    content/、raw/、observations/
    notes/initial/           request/task/result/response及最终Markdown
    notes/supplement-<hash>/  独立补充任务和笔记
    notes/quality_review.json
```

具体合同为 [bilibili-raw-v0.1](../contracts/bilibili-raw-v0.1/record.schema.json)，版本 `finml.bilibili_raw/0.1.0`。运行索引使用独立 `finml.bilibili_run/0.1.0`。不改写冻结RC1或CnOpenData合同。

原文修订由原文与来源内容元数据共同哈希，包含按序图片信息；点赞变化不生成正文修订。原文、raw和图片按不可覆盖方式写入。评论身份/正文与每次观察到的点赞/排名分开。`--reprocess-cached`只用于从原始缓存重建规范记录，会保留旧索引及旧文件；统计必须遵循当前manifest引用，不能扫描目录后把旧修订当成新增采样。

## 时间、完整性与缺失

- 所有规范时间带时区；发布时间与实际获取时间分开。互动的准确请求时间在快照原始证据中，评论成员保留各排序请求自己的时间，快照主时间是采样结束时间。
- 正文使用详情中的原始text并保留换行，富文本节点另留原JSON。`has_more=false`标为来源报告完整；未知不能自动视为完整。未实现对所有长专栏的全文展开，应据状态识别缺口。
- 动态列表忽略旧置顶对截止边界的影响，最多4页/40条；独立视频列表只检查最新30条。没有越过窗口起点则报范围未覆盖，不宣称完整。
- 热门使用 `/x/v2/reply` 的 `sort=2`返回顺序，不自行按点赞排序。最新使用 `sort=0`并检查时间倒序。范围为顶层评论；不把置顶或子回复塞入Top 5。
- 动态接口未提供的收藏数为 `null / not_reported`，不会填写0。可见评论总数可能包含回复，不等于本次抽样条数。
- 本轮仅 `sampling_point=current`，历史三个时点均未采集。没有把当前数据冒充T+6h/12h/24h。
- 存储层能保存存活状态变化；请求失败表示未知或访问错误，不能直接判删除。未来三时点调度、迟到阈值及对已知ID的定时详情复查尚未启用。
- 图片分析接口是 `RawKolStore.save_analysis(...)`：传 `objective_content`、`model_inferences`、`image_type`、producer/model及分析时间。未来视觉模型可写同一接口；本轮没有额外多模态API脚本。
- BiliNote导出读取成功任务的最终 `result.markdown`，保留完整转写；不把其过程文件当最终结果。模型识别错误保留在原稿，校对写入独立补充或质检文件。

## 验证

```powershell
C:\works\BiliNote\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -p "test_bilibili*.py"
C:\works\BiliNote\.venv\Scripts\python.exe -X utf8 -m tools.bilibili_raw.validate `
  --root data/raw_kol/bilibili/322005137 --run-id pilot_20261101_48h --scan-all
```

离线测试针对去重、时间、缺失、原文保持、排名、范围约束、原始证据保护、视频任务恢复及两阶段结果隔离。真实采集另按manifest核对正文、评论、原图哈希及字段，不以HTTP200作为采集成功的唯一标准。
