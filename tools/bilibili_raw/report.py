"""Render readable views of saved evidence; performs no collection or analysis."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def link(root, relative, label):
    return f"[{label}](<{(root / relative).resolve().as_posix()}>)"


def quote(text):
    return "\n".join("> " + line for line in text.split("\n"))


def render(root, run_id):
    root = Path(root).resolve()
    run = root / "runs" / run_id
    manifest = read(run / "run_manifest.json")
    image_index_path = run / "image_analysis_index.json"
    analyses = read(image_index_path)["items"] if image_index_path.exists() else []
    image_by_id = {}
    for item in analyses:
        image_by_id.setdefault(item["dynamic_id"], []).append(item)
    count_members = 0
    unique_comments = set()
    index = ["# 史诗级韭菜 · B站原始采集测试", "",
             f"UID：{manifest['author_uid']}。发布时间窗口：**{manifest['window']['start']} 至 {manifest['window']['end']}**。",
             "", "按过去48小时口径。当前评论、点赞与其他互动均使用实际观察时刻，未补造T+6h/12h/24h快照。",
             "", "下表的‘无标题’提示属于浏览索引，结构化记录中的原标题仍为空。", "",
             "| 发布时间（北京时间） | 内容 | 原图 | 当前评论样本 |",
             "| --- | --- | --- | --- |"]
    for entry in manifest["records"]:
        cid = entry["id"]
        record = read(root / entry["content"]["record_path"])
        metadata = record["metadata"]
        text = (root / record["original_text_path"]).read_text(encoding="utf-8")
        snapshot = read(root / entry["snapshot"]["snapshot_path"])
        raw_snapshot = read(root / snapshot["raw_path"])
        content_view = Path("dynamics") / cid / "view.md"
        title = metadata["title"] or "无标题：" + text.split("\n")[0][:36]
        header = [f"# {title}", "", f"作者：{metadata['author_nickname']}（UID {metadata['author_uid']}）",
                  f"\n动态ID：{cid}  \n发布时间：{metadata['published_at']}  \n正文取得时间：{record['first_seen_at']}",
                  f"\n[来源动态]({metadata['url']}) · {link(root,entry['content']['record_path'],'结构化记录')} · {link(root,entry['content']['raw_path'],'原始数据')}",
                  "", "## 完整正文（未改写）", "", text, "", "## 原图与独立分析", ""]
        for i, img in enumerate(entry["images"], 1):
            header += [f"### 原图 {i}", "", f"![原图 {i}]({(root/img['image_path']).as_posix()})", ""]
            analysis_ref = next((x for x in image_by_id.get(cid, []) if x["position"] == i), None)
            if analysis_ref:
                data = read(root / analysis_ref["analysis_path"])["analysis"]
                header += [link(root, analysis_ref["analysis_path"], "图片分析JSON（客观内容与推断分开）"), "",
                           "```json", json.dumps(data, ensure_ascii=False, indent=2), "```", ""]
        if not entry["images"]:
            header += ["本条没有附图。", ""]
        header += ["## 当前互动快照", "", f"互动计数观察时间：{raw_snapshot['engagement_observed_at']}。采样结束时间：{snapshot['sampled_at']}。", "",
                   "| 指标 | 数值 | 状态 |", "| --- | --- | --- |"]
        for label, name in [("点赞", "like_count"), ("收藏", "favorite_count"), ("转发", "share_count"), ("评论总数", "comment_count")]:
            metric = snapshot["metrics"][name]
            header += [f"| {label} | {metric['value'] if metric['value'] is not None else '未提供'} | {metric['status']} |"]
        header += ["", "热门排名采用平台返回顺序；最新评论按时间倒序。采集顶层评论，未将子回复或置顶插入结果。", ""]
        for sort, label in [("hot", "热门 Top 5"), ("latest", "最新 3 条")]:
            header += [f"### {label}", ""]
            for member in [x for x in snapshot["comment_memberships"] if x["sort"] == sort]:
                comment = read(root / member["comment_record_path"])
                count_members += 1
                unique_comments.add(comment["comment_id"])
                header += [f"**#{member['rank']} · {comment.get('author_nickname') or '昵称未提供'}**（UID {comment['author_uid']}，评论ID {comment['comment_id']}）",
                           f"\n发布：{comment['published_at']}；采样：{member['sampled_at']}；点赞：{member['like_count']['value']}",
                           "", quote(comment["text"]), ""]
        header += [link(root, entry["snapshot"]["snapshot_path"], "完整评论快照记录"), ""]
        (root / content_view).write_text("\n".join(header), encoding="utf-8")
        index += [f"| {metadata['published_at']} | {link(root,content_view,title.replace('|','/'))} | {len(entry['images'])} | {entry['comment_counts']['hot']} 热门 + {entry['comment_counts']['latest']} 最新 |"]
    index += ["", f"合计：{len(manifest['records'])} 条动态（包括视频发布动态）、{sum(len(x['images']) for x in manifest['records'])} 张原图、{count_members} 个采样席位、{len(unique_comments)} 条去重评论。", "",
              "重复出现在热门和最新列表中的同一评论保留两个采样席位，正文实体去重。", "",
              "## 视频两阶段笔记", ""]
    video_ids = manifest.get("video_inventory", {}).get("selected_video_ids", [])
    for bvid in video_ids:
        index += [f"### {bvid}", "", f"[原视频](https://www.bilibili.com/video/{bvid})", ""]
        notes = root / "videos" / bvid / "notes"
        for stage in sorted(notes.glob("*")) if notes.exists() else []:
            if stage.is_dir() and (stage / "note.md").exists():
                index += [f"- {link(root,(stage/'note.md').relative_to(root),stage.name+' Markdown')} · {link(root,(stage/'request.json').relative_to(root),'请求参数和备注')} · {link(root,(stage/'result.json').relative_to(root),'完整返回/转写')}"]
        review = notes / "quality_review.json"
        reviewed_note = notes / "note.reviewed.md"
        if reviewed_note.exists():
            index += ["", link(root, reviewed_note.relative_to(root), "推荐阅读：独立校阅版（原稿未修改）")]
        if review.exists():
            index += ["", link(root, review.relative_to(root), "两阶段笔记质检与未解决项")]
    index += ["", "## 可追溯性与边界", "",
              "- 原文、原始响应、原图均独立保存；分析和笔记不覆盖来源内容。",
              "- 仅代表采集时可见内容；已删除、私密或被平台隐藏的内容无法还原。",
              "- 当前试采没有调度历史三时点采样，没有情绪评分、预测或事件提取。",
              "- 平台未返回的动态收藏数为null，不当作0。截图中的数字属于图片内容，不代替当前API互动或已核验市场行情。",
              "- 原始笔记中的识别错误仍保留，补充笔记与质检单独保存。",
              "", link(root, (run/'run_manifest.json').relative_to(root), "运行清单"), "",
              link(root, (run/'image_analysis_index.json').relative_to(root), "10张图片分析索引"), ""]
    (run / "index.md").write_text("\n".join(index), encoding="utf-8")
    (root / "README.md").write_text("# B站原始采集\n\n" + link(root, (run/'index.md').relative_to(root), "打开本次采集结果") + "\n", encoding="utf-8")
    print(str(run / "index.md"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default="data/raw_kol/bilibili/322005137")
    parser.add_argument("--run-id", default="pilot_20261101_48h")
    args = parser.parse_args()
    render(args.root, args.run_id)
