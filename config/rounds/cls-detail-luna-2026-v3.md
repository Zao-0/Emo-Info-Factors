# 当前覆盖规则：文章回补与电报共同采集
用户要求保存文章。2245570至2248866重扫只补文章，2248867起电报和文章均保存。
文章保存data/raw_news/cls/article_yyyymmdd.json；同一raw_news schema与双校验。
工作目录data/cls_detail_scanner_2026_articles；保留旧任务与电报文件不回写。
起止编号、0.1～0.3秒间隔和990～1010请求后暂停3～5秒均不变。
受限/缺正文材料进入pending，不伪造完整文章。下面旧范围与删除规则继续适用，旧“文章跳过”及命令工作目录不再适用。
执行命令：
python -B tools/cls_detail_scanner.py --start-idx 2245570 --end-idx 2561244 --request-budget 315675 --work-directory data/cls_detail_scanner_2026_articles --publication-start 2026-01-01T00:00:00+08:00 --include-start-idx --min-interval 0.1 --max-interval 0.3 --article-backfill-before 2248867 --direct

# 财联社 2026 补齐

GPT-5.6 Luna / medium；不派生 agent。使用 config/cls_detail_luna_round.json。
本轮替代旧2020扫描；保留旧文件和断点，工作目录为data/cls_detail_scanner_2026。
固定起点2245570，包含该条2025-12-31 17:04:09电报作为用户指定例外。
其余只保存2026-01-01起电报。终点已按用户要求扩展为2561244。
共315675个编号，不沿用60000预算。删除页跳过不留专门记录，文章跳过，未知栏目隔离。
单并发，每次请求间隔随机0.1～0.3秒；每批随机990～1010个编号，之后随机暂停3～5秒，再抽下一批。
网络错误最多3次尝试，等待5秒/10秒；403/429立即停止，无绕过。
每条必须通过SchemaSuite.validate与semantic，使用版本化XSHG日历，按发布日期写
data/raw_news/cls/tele_yyyymmdd.json。保留旧有效记录，去重原子合并。
实际执行命令：
python -B tools/cls_detail_scanner.py --start-idx 2245570 --end-idx 2561244 --request-budget 315675 --work-directory data/cls_detail_scanner_2026 --publication-start 2026-01-01T00:00:00+08:00 --include-start-idx --min-interval 0.1 --max-interval 0.3
缺失正式日文件以空数组开始原子创建，不是阻塞。不改Jin10文件或schema。
父agent负责此次启动，后续检测读取新目录checkpoint/result及实际进程。

2026-11-01 网络修复：系统本地回环代理握手失败，--direct 仅本进程直连公开HTTPS，保持TLS验证和403/429停止规则。
