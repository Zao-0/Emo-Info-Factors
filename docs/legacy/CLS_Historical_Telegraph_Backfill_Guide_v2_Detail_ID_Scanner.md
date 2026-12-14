# 财联社历史电报全量补全方案（Detail ID Scanner 版）

> 用途：交给 Codex 在当前设备、网络、Python 与浏览器环境中分析并实现。
>
> 核心目标：从财联社 `https://www.cls.cn/detail/{idx}` 的历史详情页中，识别并保存“电报”，跳过“文章”、已删除内容和其他未知类型，最终构建从 2020-01-01 开始的历史电报数据库。
>
> 当前已知：
>
> - 已找到能够覆盖 2020-01-01 的较小可用 ID：`421259`（约 2019 年圣诞节附近）。
> - detail ID 持续递增，并非电报专属 ID。
> - `/detail/{idx}` 中可能混有：
>   - 电报；
>   - 文章；
>   - 已删除/失效内容；
>   - 其他未知类型。
> - 当前页面的 `__NEXT_DATA__` 中存在可直接用于分类的结构化字段：
>   - `props.pageProps.articleDetail.column.columnName`
> - 已观察到：
>   - `"电报"` → 电报；
>   - `"文章"` → 长文章。
> - 当前 ID 上限不能硬编码，必须运行时动态发现。
>
> 日期：2026-09-15

---

# 1. 为什么重构旧方案

旧方案主要基于：

```text
get_roll_list
→ last_time
→ 向历史翻页
```

这个方案的问题：

- 历史翻页能力是否存在时间窗，需要持续验证；
- 接口参数和签名可能变化；
- 很难证明“历史完整”；
- 如果某个接口未来收紧，历史回填再次失效。

现在已经发现：

```text
https://www.cls.cn/detail/{idx}
```

构成了一个近似递增的全站内容 ID 空间。

因此新的主方案改为：

```text
detail ID space
        ↓
读取页面结构化数据
        ↓
分类：
电报 / 文章 / 删除 / 未知 / 错误
        ↓
仅保存电报
```

这样可以直接绕过：

```text
24h / 6mo / historical pagination window
```

的限制。

---

# 2. 目标架构

推荐最终流程：

```text
                    财联社 detail ID 空间
                            │
                            ▼
                  /detail/{idx}
                            │
                            ▼
                  尝试提取结构化数据
                            │
             ┌──────────────┴──────────────┐
             │                             │
      页面 / JSON API 有效           页面无有效内容
             │                             │
             ▼                             ▼
      articleDetail                 DELETED / MISSING
             │
             ▼
      articleDetail.column
             │
    ┌────────┼─────────┐
    │        │         │
   电报      文章      其他
    │        │         │
   SAVE     SKIP      UNKNOWN
    │
    ▼
Raw JSON / Normalized
    │
    ▼
Parquet / DuckDB
```

---

# 3. 最重要原则

## 3.1 不通过正文长度判断类型

不要用以下启发式规则作为主分类逻辑：

```text
正文短 → 电报
正文长 → 文章
包含“财联社X月X日电” → 电报
没有记者署名 → 电报
没有图片 → 电报
```

这些规则只能用于异常检查。

主分类必须优先使用机器可读字段：

```python
article_detail["column"]["columnName"]
```

目前已知：

```text
columnName == "电报"  → TELEGRAPH
columnName == "文章"  → ARTICLE
```

---

## 3.2 不把 HTTP 200 当作内容有效

网站可能对：

```text
已删除
不存在
错误页面
```

仍返回：

```text
HTTP 200
```

因此必须解析页面内容。

---

## 3.3 不把当前最大 ID 写死

当前用户曾观察到：

```text
2472479
```

但 detail ID 仍持续更新。

因此：

```text
MAX_IDX
```

必须在运行时自动发现，或者作为配置传入。

---

## 3.4 不要一开始就扫描 200 万个 ID

必须先完成：

```text
页面结构验证
→ 更轻量 API 侦察
→ ID 密度抽样
→ 请求成本评估
→ 小规模运行
```

然后才允许进行全量扫描。

---

# 4. Phase 0 — 环境检查

Codex 首先输出：

```text
cls_environment_report.md
```

检查：

## 4.1 系统

记录：

```text
OS
shell
CPU
RAM
磁盘可用空间
网络环境
代理
VPN
公司内网限制
```

Linux：

```bash
uname -a
cat /etc/os-release
df -h
```

Windows：

```powershell
systeminfo
```

---

## 4.2 Python

检查：

```bash
python --version
python3 --version
which python
which python3
pip --version
```

检查是否已有：

```text
requests
httpx
aiohttp
beautifulsoup4
lxml
pandas
pyarrow
duckdb
sqlite3
tenacity
orjson
```

分类输出：

```text
available
missing
optional
```

不要未经确认修改公司生产环境。

---

## 4.3 浏览器

检查：

```text
Chrome / Chromium / Edge
```

确认：

```text
https://www.cls.cn/detail/421259
```

是否能直接访问。

---

# 5. Phase 1 — 页面结构验证

先选择一组样本 ID。

至少包括：

```text
已知电报
已知文章
已删除/不存在
老年份页面
近期页面
```

建议最少：

```text
20~50 个样本
```

输出：

```text
cls_detail_schema_report.md
```

---

# 6. 页面结构化数据提取

优先检查：

```html
<script id="__NEXT_DATA__" type="application/json">
...
</script>
```

实现：

```python
def extract_next_data(html: str) -> dict | None:
    ...
```

然后：

```python
data = json.loads(script_text)

page_props = (
    data
    .get("props", {})
    .get("pageProps", {})
)

article = page_props.get("articleDetail")
```

不要依赖 CSS class。

---

# 7. 推荐分类器

建议状态枚举：

```text
TELEGRAPH
ARTICLE
DELETED
UNKNOWN
NETWORK_ERROR
PARSE_ERROR
BLOCKED
```

参考逻辑：

```python
def classify_detail(response):
    if response.status_code in {403, 429}:
        return "BLOCKED"

    if response.status_code >= 500:
        return "NETWORK_ERROR"

    next_data = extract_next_data(response.text)

    if next_data is None:
        return "PARSE_ERROR"

    page_props = next_data.get("props", {}).get("pageProps", {})

    article = page_props.get("articleDetail")

    if not article:
        # 仍需结合 error/status 字段进一步判断
        return "DELETED"

    column = article.get("column") or {}

    column_name = column.get("columnName")

    if column_name == "电报":
        return "TELEGRAPH"

    if column_name == "文章":
        return "ARTICLE"

    return "UNKNOWN"
```

---

# 8. 不要过早把 DELETED 与 UNKNOWN 合并

需要分别记录：

```text
DELETED
UNKNOWN
PARSE_ERROR
```

原因：

### DELETED

真正不存在或已删除。

### UNKNOWN

页面有效，但：

```text
columnName
```

不是目前认识的：

```text
电报 / 文章
```

这可能意味着网站存在第三种类型。

### PARSE_ERROR

页面结构发生变化。

如果把三者都直接 skip：

```text
未来可能漏掉大量数据
```

---

# 9. Phase 2 — 优先寻找轻量 JSON API

这是新方案里非常重要的一步。

不要直接默认：

```text
每个 ID 都 GET 整个 HTML
```

Codex 应该打开：

```text
/detail/{idx}
```

并观察浏览器 Network。

目标是寻找类似：

```text
article/detail
detail/get
content/detail
telegraph/detail
api/article
```

之类 JSON 请求。

检查：

```text
XHR
Fetch
document
Next.js data
```

重点回答：

```text
页面正文是否已经由 HTML SSR 返回？
还是页面加载后又请求 JSON API？
```

---

# 10. 如果存在 detail JSON API

如果发现类似：

```text
GET /api/.../{idx}
```

或：

```text
GET /...detail?id={idx}
```

优先使用 JSON API。

原因：

```text
响应体更小
解析更快
减少服务器带宽
更容易判断 missing
```

但必须确认：

```text
是否需要 sign
是否需要 cookie
是否需要 referer
是否需要 token
```

禁止绕过明确访问控制。

输出：

```text
cls_detail_api_report.md
```

---

# 11. 如果不存在轻量 API

则使用：

```text
GET https://www.cls.cn/detail/{idx}
```

并解析：

```text
__NEXT_DATA__
```

推荐请求头最小化：

```text
User-Agent
Accept
Accept-Language
Referer（仅当实际需要）
```

不要复制整套浏览器 fingerprint。

---

# 12. Phase 3 — ID 空间特征分析

在扫描约 200 万个 ID 前，先研究 ID 空间。

创建：

```text
cls_id_space_probe.py
```

---

# 13. 分层抽样

建议在：

```text
421259
→ 当前上限
```

之间均匀抽样。

例如：

```text
500
1000
或 2000
```

个 ID。

记录：

```text
idx
status
published_at
column_name
content_type
http_status
response_bytes
latency_ms
```

---

# 14. ID 密度分析

统计：

```text
TELEGRAPH ratio
ARTICLE ratio
DELETED ratio
UNKNOWN ratio
```

例如：

```text
TELEGRAPH  48%
ARTICLE    27%
DELETED    22%
UNKNOWN     3%
```

不要提前假定真实比例。

---

# 15. ID 与时间关系分析

对有效页面记录：

```text
idx
ctime
```

分析：

```text
corr(idx, ctime)
```

更重要的是检查：

```text
idx 增加时，ctime 是否基本单调增加
```

允许：

```text
局部乱序
```

但需要测量乱序程度。

输出：

```text
cls_id_time_mapping_report.md
```

---

# 16. 时间映射的用途

如果：

```text
idx ~ time
```

高度单调，则可以建立：

```text
date → approximate idx
```

索引。

例如：

```text
2020-01-01 → ~421xxx
2021-01-01 → ...
2022-01-01 → ...
...
```

未来如果只想抓：

```text
2024 年
```

就不需要从 2020 开始扫描。

---

# 17. 当前起始 ID

用户已经找到：

```text
421259
```

发布时间大约：

```text
2019 年圣诞节附近
```

因此本项目默认：

```text
SCAN_START_IDX = 421259
```

但最终保存数据时再严格过滤：

```text
published_at >= 2020-01-01 00:00:00 Asia/Shanghai
```

不要假设：

```text
421259
```

本身就是 2020-01-01 第一条新闻。

---

# 18. 当前结束 ID 的发现

不要手工固定。

推荐优先方法：

## 方法 A — 从最新电报/文章列表提取

访问财联社近期页面：

```text
/telegraph
```

获取最近若干 detail ID。

取：

```python
max(observed_ids)
```

作为：

```text
observed_max_idx
```

---

## 方法 B — 最新首页内容

如果首页提供更大的 article ID，也一起取最大值。

---

## 方法 C — 用户指定

允许：

```bash
--end-idx
```

手动覆盖。

---

# 19. 不推荐直接“向上试到 404”

因为：

```text
某些中间 ID 可能缺失
```

所以：

```text
N 不存在
```

不能说明：

```text
N+1 不存在
```

不能用第一次 missing 判断上限。

---

# 20. Phase 4 — 请求成本估计

假设：

```text
START_IDX = 421259
END_IDX   ≈ 2.48M+
```

需要检查约：

```text
~2.0M IDs
```

如果：

```text
1 request / second
```

理论上需要：

```text
~23 days
```

如果：

```text
2 requests / second
```

也需要：

```text
~11.5 days
```

因此必须先判断：

```text
是否存在更轻量 API
是否存在更高效索引方法
是否能够只扫描可能有效的 ID
```

不要为了速度直接提高并发。

---

# 21. Phase 5 — 探索更优的 ID 枚举方法

在暴力扫描前，Codex 应主动寻找：

```text
列表接口
站点地图
Next.js 数据接口
搜索接口
文章列表接口
电报列表接口
日期归档
```

目标：

```text
先得到有效 detail ID 集合
```

再请求 detail。

理想结构：

```text
历史列表 API
    ↓
有效 IDs
    ↓
detail
```

这样可以跳过大量：

```text
deleted / invalid IDs
```

---

# 22. get_roll_list 的新定位

旧方案的：

```text
/v1/roll/get_roll_list
```

不要删除。

现在把它降级为：

```text
辅助数据源
```

用途：

### 1. 获取近期电报 ID

可用于：

```text
发现当前最新 detail ID
```

### 2. 验证 detail scanner

例如：

```text
get_roll_list 返回 100 条电报
```

检查 scanner 是否都能正确分类为：

```text
TELEGRAPH
```

### 3. 增量归档

未来实时增量更适合列表接口，而不是不断扫描新的 ID。

---

# 23. 推荐最终架构

历史：

```text
Detail ID Scanner
```

实时：

```text
Telegraph List API
```

即：

```text
                  ┌─ historical backfill
/detail/{idx} ────┤
                  │
                  └─ audit / recovery


get_roll_list ──── real-time incremental
```

---

# 24. Phase 6 — 小规模 Scanner

创建：

```text
cls_detail_probe.py
```

先只跑：

```text
1000 IDs
```

例如：

```bash
python cls_detail_probe.py \
    --start-idx 421259 \
    --end-idx 422259
```

输出：

```text
probe_results.parquet
probe_report.md
```

---

# 25. Probe 必须统计

```text
total_ids
telegraph
article
deleted
unknown
network_error
parse_error
blocked

avg_latency
p50_latency
p95_latency
avg_response_bytes

telegraph_ratio
valid_ratio
```

---

# 26. Phase 7 — 并发设计

默认：

```text
低并发
```

不要一开始设置：

```text
50 / 100 / 500 workers
```

推荐测试：

```text
workers = 1
workers = 2
workers = 4
```

观察：

```text
403
429
latency
error rate
```

如果：

```text
workers=4
```

已经明显提高：

```text
429 / 403
```

立即降低。

---

# 27. 推荐限速

配置：

```yaml
request:
  concurrency: 2
  min_interval_ms: 500
  timeout_seconds: 15
  max_retries: 5
  backoff_base_seconds: 2
  jitter: true
```

这里只是初始建议。

最终必须根据实测调整。

---

# 28. 不允许的做法

不要实现：

```text
验证码绕过
IP 轮换规避封锁
代理池绕过频控
cookie 窃取
绕过付费权限
模拟大量用户
```

如果出现明确技术限制：

```text
停止
→ 降速
→ 记录
→ 人工评估
```

---

# 29. Phase 8 — 全量 Backfill

推荐程序：

```text
cls_detail_backfill.py
```

接口：

```bash
python cls_detail_backfill.py \
    --start-idx 421259 \
    --end-idx AUTO \
    --start-date 2020-01-01 \
    --output ./data/cls
```

---

# 30. 内部模块建议

```text
cls_detail_backfill.py
│
├── discover_current_max_idx()
├── fetch_detail()
├── extract_next_data()
├── extract_article_detail()
├── classify_detail()
├── normalize_telegraph()
├── save_raw()
├── save_scan_result()
├── load_checkpoint()
├── save_checkpoint()
├── retry_policy()
└── run_scan()
```

---

# 31. Scanner 核心伪代码

```python
idx = checkpoint.next_idx

while idx <= end_idx:

    result = fetch_and_classify(idx)

    save_scan_result(result)

    if result.type == "TELEGRAPH":
        save_raw(result.article_detail)

        if result.published_at >= start_date:
            save_normalized(result.article_detail)

    elif result.type == "UNKNOWN":
        save_unknown_payload(result)

    elif result.type == "PARSE_ERROR":
        save_debug_html(result)

    update_checkpoint(idx)

    idx += 1
```

---

# 32. Checkpoint

推荐：

```json
{
  "scan_start_idx": 421259,
  "scan_end_idx": 2482000,
  "last_completed_idx": 1045123,
  "next_idx": 1045124,
  "telegraph_count": 152431,
  "article_count": 82211,
  "deleted_count": 38920,
  "unknown_count": 3,
  "error_count": 17,
  "updated_at": "2026-09-15T12:00:00+08:00"
}
```

---

# 33. 写入顺序

每个 ID：

```text
fetch
↓
classify
↓
write scan result
↓
write raw data（如果需要）
↓
flush
↓
update checkpoint
```

避免：

```text
checkpoint 前进
但数据没落盘
```

---

# 34. 建议保留完整扫描索引

不要只保存电报。

创建：

```text
scan_index.parquet
```

至少保存：

```text
idx
content_type
http_status
published_at
column_name
column_id
status
response_bytes
latency_ms
retry_count
scanned_at
```

这样未来可以知道：

```text
某个 ID 为什么没有进入数据集
```

---

# 35. 原始电报存储

推荐：

```text
data/
└── cls/
    ├── scan/
    │   └── scan_index.parquet
    │
    ├── raw/
    │   └── telegraph/
    │       ├── 2020/
    │       ├── 2021/
    │       ├── ...
    │
    ├── normalized/
    │   └── telegraph.parquet
    │
    ├── unknown/
    │
    ├── debug/
    │
    ├── checkpoint.json
    │
    └── logs/
```

---

# 36. Raw 数据

建议原封不动保存：

```text
articleDetail
```

而不是只保存：

```text
title + content
```

未来可能需要：

```text
stocks
subjects
level
brief
author
readingNum
associatedFastFact
confirmed
```

---

# 37. 标准化 Schema

推荐：

```text
source
id
idx
content_type
published_at
ctime
title
brief
content
level
stocks
subjects
author
reading_num
confirmed
url
retrieved_at
```

例如：

```json
{
  "source": "cls",
  "id": 1234567,
  "idx": 1234567,
  "content_type": "telegraph",
  "published_at": "2024-01-01T09:30:01+08:00",
  "ctime": 1704072601,
  "title": "...",
  "brief": "...",
  "content": "...",
  "level": "B",
  "stocks": [],
  "subjects": [],
  "author": null,
  "reading_num": 12345,
  "confirmed": true,
  "url": "https://www.cls.cn/detail/1234567",
  "retrieved_at": "2026-09-15T12:00:00+08:00"
}
```

---

# 38. 时间处理

统一使用：

```text
Asia/Shanghai
```

保存：

```text
原始 ctime
timezone-aware datetime
```

最终历史训练数据范围：

```text
published_at >= 2020-01-01 00:00:00+08:00
```

---

# 39. UNKNOWN 处理

只要出现：

```text
UNKNOWN
```

就不要直接忽略。

至少保存：

```text
idx
HTML
__NEXT_DATA__
column object
pageProps keys
```

如果 UNKNOWN 比例超过：

```text
0.1%
```

暂停全量扫描并检查。

阈值可配置。

---

# 40. PARSE_ERROR 处理

如果：

```text
连续 20 个有效页面
```

都无法解析：

```text
__NEXT_DATA__
```

认为：

```text
页面结构可能发生变化
```

暂停任务。

不要继续扫描几十万条。

---

# 41. DELETED 页面判断

不要只看：

```text
articleDetail is None
```

Codex 应在样本中确认：

```text
pageProps
error
status
errno
message
```

最终形成：

```python
is_deleted_page(page_props)
```

明确规则。

---

# 42. Phase 9 — 完整性验证

全量扫描完成后输出：

```text
cls_backfill_validation_report.md
```

---

# 43. 按日期计数

统计：

```sql
SELECT
    DATE(published_at),
    COUNT(*)
FROM telegraph
GROUP BY 1
ORDER BY 1;
```

寻找：

```text
异常为 0
突然暴跌
连续空白
```

---

# 44. 与近期列表 API 对照

随机选近期日期。

从：

```text
get_roll_list
```

取得电报 ID 集合：

```text
A
```

从 detail scanner：

```text
B
```

比较：

```text
A - B
B - A
```

目标：

```text
近期公开电报应高度一致
```

---

# 45. 时间连续性

按：

```text
published_at
```

排序。

计算：

```text
delta_t
```

寻找异常超长空档。

---

# 46. ID 连续性

检查：

```text
DELETED / MISSING
```

是否存在异常连续区间。

例如：

```text
连续 5000 IDs 全部 missing
```

这通常意味着：

```text
接口被封
解析失败
ID 空间结构变化
```

而不是正常删除。

---

# 47. 内容类型统计

按年份统计：

```text
TELEGRAPH
ARTICLE
DELETED
UNKNOWN
```

如果某个日期后突然：

```text
TELEGRAPH ratio → 0
```

说明可能发生结构变化。

---

# 48. Phase 10 — 增量模式

历史 backfill 完成后，不再使用：

```text
扫描所有新 ID
```

作为第一选择。

推荐：

```text
get_roll_list / 当前电报列表接口
```

作为增量入口。

流程：

```text
latest feed
↓
detail ID
↓
必要时补 detail
↓
source+id 去重
↓
append
```

---

# 49. 增量 fallback

如果列表接口失效：

```text
last_known_max_idx + 1
→ current observed max idx
```

做小范围 ID 扫描。

所以 detail scanner 仍然保留为：

```text
长期兜底能力
```

---

# 50. 最终推荐工程结构

```text
cls_archive/
│
├── README.md
├── config.yaml
│
├── cls/
│   ├── client.py
│   ├── detail_parser.py
│   ├── classifier.py
│   ├── list_client.py
│   ├── models.py
│   └── storage.py
│
├── scripts/
│   ├── cls_environment_check.py
│   ├── cls_detail_probe.py
│   ├── cls_id_space_probe.py
│   ├── cls_detail_backfill.py
│   ├── cls_incremental.py
│   └── cls_validate.py
│
├── data/
│   └── cls/
│
└── tests/
    ├── test_parser.py
    ├── test_classifier.py
    └── fixtures/
```

---

# 51. 单元测试样本

固定保存：

```text
已知电报 HTML
已知文章 HTML
已删除 HTML
未知 HTML
```

测试：

```python
assert classify(telegraph_fixture) == "TELEGRAPH"
assert classify(article_fixture) == "ARTICLE"
assert classify(deleted_fixture) == "DELETED"
```

这样网站解析逻辑以后改变时可以快速发现。

---

# 52. 推荐配置

```yaml
scan:
  start_idx: 421259
  end_idx: auto
  start_date: "2020-01-01"

request:
  concurrency: 2
  timeout_seconds: 15
  min_interval_ms: 500
  max_retries: 5
  backoff_base_seconds: 2
  jitter: true

storage:
  raw: true
  parquet: true
  duckdb: true
  save_unknown_html: true

safety:
  stop_on_repeated_403: true
  stop_on_repeated_429: true
  max_consecutive_parse_errors: 20
  unknown_ratio_stop_threshold: 0.001
```

这些参数是初始建议。

必须允许 Codex 根据当前环境修改。

---

# 53. 与 Structured Event Pipeline 的关系

抓取层只负责：

```text
historical raw news
```

不要在 crawler 里做：

```text
event extraction
company mapping
sentiment
tendency
factor
```

正确架构：

```text
CLS Detail Scanner
        ↓
Raw Telegraph Archive
        ↓
News Normalizer
        ↓
Deduplication
        ↓
LLM Structured Event Extraction
        ↓
Company Mapping
        ↓
Event Factor
```

---

# 54. 不要在 crawler 中做跨源去重

财联社和金十可能报道同一事件。

raw 层应该保留：

```text
CLS version
Jin10 version
```

跨来源事件去重放在：

```text
News Normalizer / Event Layer
```

之后进行。

---

# 55. 合规边界

本方案仅用于：

```text
个人 / 内部研究
历史分析
模型训练准备
```

不要默认允许：

```text
公开转载全文
公开建立财联社镜像
对外销售原始新闻数据库
```

不要实现：

```text
绕过登录
绕过付费墙
验证码破解
代理池规避限制
IP 轮换规避封锁
```

---

# 56. Codex 严格执行顺序

## Phase 0

```text
环境检查
```

输出：

```text
cls_environment_report.md
```

---

## Phase 1

```text
页面 schema 验证
```

输出：

```text
cls_detail_schema_report.md
```

---

## Phase 2

```text
寻找轻量 detail JSON API
```

输出：

```text
cls_detail_api_report.md
```

---

## Phase 3

```text
实现 parser + classifier
```

输出：

```text
detail_parser.py
classifier.py
tests/
```

---

## Phase 4

```text
ID 空间随机抽样
```

输出：

```text
cls_id_space_probe.py
cls_id_time_mapping_report.md
```

---

## Phase 5

```text
1000 IDs 小规模 probe
```

输出：

```text
probe_results.parquet
probe_report.md
```

---

## Phase 6

```text
1万 ~ 5万 IDs 中规模测试
```

验证：

```text
限速
断点
错误恢复
写盘速度
磁盘容量
```

---

## Phase 7

只有前面全部正常才：

```text
421259
→ AUTO current max
```

执行全量历史扫描。

---

## Phase 8

运行完整性检查。

---

## Phase 9

开发：

```text
cls_incremental.py
```

---

# 57. 全量扫描前必须满足

```text
[ ] 已验证 TELEGRAPH / ARTICLE 可稳定分类
[ ] 已验证 deleted 页面结构
[ ] 已确认是否存在轻量 JSON API
[ ] 已完成 ID 空间抽样
[ ] 已知道 TELEGRAPH / ARTICLE / DELETED 大致比例
[ ] 已估算总请求量
[ ] 已估算运行时间
[ ] 已估算磁盘空间
[ ] 已完成 1000 IDs probe
[ ] 已完成中规模运行
[ ] 403 / 429 处理正常
[ ] checkpoint 可恢复
[ ] UNKNOWN 被保存而非直接丢弃
[ ] 当前 max idx 可动态发现
```

---

# 58. 最终成功标准

项目成功不只是：

```text
抓到很多电报
```

而是：

```text
[ ] 覆盖 2020-01-01 至当前日期
[ ] 电报与文章分类可解释
[ ] 每个扫描 ID 都有状态记录
[ ] 删除 ID 不会导致程序中断
[ ] UNKNOWN 可以追踪
[ ] 数据可断点续传
[ ] raw 数据可重新解析
[ ] normalized 数据可直接用于后续 pipeline
[ ] 日期覆盖经过统计验证
[ ] 与近期列表 API 抽样对照
[ ] 增量归档机制已建立
```

---

# 59. 给 Codex 的直接任务指令

```text
请把本文件视为设计要求，而不是要求立即开始全量抓取。

首先检查当前机器、Python、网络、磁盘和浏览器环境，并输出 cls_environment_report.md。

然后针对 https://www.cls.cn/detail/{idx} 做页面结构分析。重点验证 __NEXT_DATA__ 中 props.pageProps.articleDetail.column.columnName 是否可以稳定区分“电报”和“文章”，并收集已删除、无效和未知页面样本。

在实现大规模 scanner 前，必须通过浏览器 Network 检查是否存在比整页 HTML 更轻量的 detail JSON API。如果存在且无需绕过访问控制，应优先使用 JSON API；否则使用 HTML 中的 __NEXT_DATA__。

随后对 421259 到当前 ID 空间做随机抽样，分析：
1. 电报/文章/删除/未知比例；
2. idx 与发布时间的关系；
3. 响应大小和请求延迟；
4. 403/429 频率；
5. 是否存在长段无效 ID。

完成抽样后，只扫描约 1000 个连续 ID，验证 parser、classifier、checkpoint、raw save、Parquet save 和错误恢复。再进行 1万到5万 ID 的中规模测试。

只有小规模和中规模测试都稳定后，才允许从 421259 开始进行完整历史 backfill。

主分类逻辑必须以 articleDetail.column.columnName 为准：
- 电报 → 保存；
- 文章 → 跳过正文存储，但在 scan index 中记录；
- deleted/missing → 记录状态；
- unknown → 保存 payload/HTML，不能直接丢弃；
- parse error / blocked → 按错误策略处理。

当前最大 idx 不得硬编码。优先从当前财联社近期电报/文章列表中动态发现最新 detail ID，并允许用户通过 --end-idx 手工覆盖。

历史 backfill 使用 detail ID scanner；未来实时增量优先使用财联社列表接口，detail scanner 作为补漏和 fallback。

不要通过正文长度、记者署名或“财联社X月X日电”等启发式特征作为主分类依据。

不要绕过验证码、付费墙、登录限制或明确的频控措施；遇到持续 403/429 时停止并报告。
```
