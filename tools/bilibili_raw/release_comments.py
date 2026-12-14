"""Publish Bilibili high-like comments with their observed timestamps and thread context."""
from datetime import datetime
from html import escape
import argparse
import json
import os
import re
import shutil

from .comment_ranks import latest, ranking, time_key, with_context
from .monthly_video_release import BASE, OUT as VIDEO, RANGE, ROOT, TZ, checked, dump, read, write

SOURCE=BASE/os.environ.get("FINML_BILI_COMMENTS_DIR","comments")
IMAGE_DIR=BASE/os.environ.get("FINML_BILI_IMAGES_DIR","comment_images")
OUT=VIDEO.parent/("comments_"+RANGE)


def load_lines(path):
    with path.open(encoding="utf8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def jsonl(name,rows):
    write(OUT/name,"".join(json.dumps(r,ensure_ascii=False)+"\n" for r in rows))


def literal(value):
    value=escape(str(value or ""),quote=False)
    return re.sub(r"([\\`*_{}\[\]|~<>#])",r"\\\1",value).replace("\r\n","\n").replace("\n","<br>")


def stamp(value):
    return time_key(value).astimezone(TZ).strftime("%Y-%m-%d %H:%M:%S")


def speaker(r):
    return (literal(r.get("nickname")) or "昵称未显示")+("（UP 主）" if r.get("is_uploader") else "")


def body(r):
    text=literal(r.get("text")) or "（无文字）"
    for n,pic in enumerate(r.get("pictures") or [],1):
        links=[]
        for label,key in ((f"原图 {n}","path"),("图中文字","ocr_path")):
            path=(pic.get("archive") or {}).get(key)
            if path and (ROOT/path).is_file():
                rel=os.path.relpath(ROOT/path,OUT).replace(os.sep,"/")
                links.append(f"[{label}](<{rel}>)")
        digest=(pic.get("archive") or {}).get("sha256")
        album=IMAGE_DIR/"README.md"
        if digest and album.is_file():
            rel=os.path.relpath(album,OUT).replace(os.sep,"/")
            links.append(f"[画面说明](<{rel}#img-{digest}>)")
        text+="　"+(" · ".join(links) if links else f"〔附图 {n} 未归档〕")
    return text


def render(rows,global_list=False):
    lines=[]
    for r in rows:
        role="回复" if r["is_reply"] else "主评论"
        tie=f" · 同赞 {r['tied_count']} 条" if r["tied_count"]>1 else ""
        lines.extend([f"### {r['position']}. {r['likes']:,} 赞 · {role}{tie}",""])
        if global_list:
            lines.extend([f"[{r['video_author']} · {literal(r['video_title'])}](<{r['bvid']}.md>)",""])
        lines.extend([f"{speaker(r)} · [{stamp(r['published_at'])}]({r['url']}) · 赞数采于 {stamp(r['observed_at'])}","",
                      "> "+body(r),""])
        for key,label in (("root","楼主"),("parent","直接回应")):
            if key=="parent" and r.get("parent_id")==r.get("root_id"):continue
            parent=r.get(key)
            if parent:
                lines.extend([f"**{label}**　{speaker(parent)} · [{stamp(parent['published_at'])}]({parent['url']})",
                              "","> "+body(parent),""])
            elif key in r["missing_context"]:
                lines.extend([f"{label}的内容未取得。",""])
        if r["same_likes_beyond_limit"] and r["position"]==10:
            lines.extend([f"另有 {r['same_likes_beyond_limit']} 条与第 10 条同赞。",""])
    return lines or ["当前没有取得可排名的评论。",""]


def retain(ref):
    """Keep the exact observed rows used by this release as the live month grows."""
    if not ref:return None
    src=ROOT/ref["path"]
    dest=OUT/"observed"/src.parent.name/ref["sha256"]/src.name
    dest.parent.mkdir(parents=True,exist_ok=True)
    if not dest.exists():shutil.copyfile(src,dest)
    copied=checked(dest)
    if copied["sha256"]!=ref["sha256"]:raise ValueError("Source changed during release")
    return copied


def build(freeze=False):
    ranked_at=datetime.now(TZ).isoformat(timespec="seconds")
    inventory=BASE/"video_inventory_closed.json"
    source=read(inventory)
    videos=sorted(source["items"],key=lambda v:v["published_at"],reverse=True)
    cutoff=os.environ.get("FINML_BILI_COMMENTS_BEFORE")
    if cutoff and time_key(cutoff)!=time_key(source["end_exclusive"]):
        raise ValueError("Comment and video publication cutoffs differ")
    image_index=IMAGE_DIR/"index.json"
    images=read(image_index)["images_by_url"] if image_index.exists() else {}
    lookup={}
    per_video={}
    audits={}
    for video in videos:
        bv=video["bvid"]
        folder=SOURCE/bv
        path=folder/"observations.jsonl"
        audit=folder/"audit.json"
        data=read(audit) if audit.is_file() else {}
        visible=[r for r in (load_lines(path) if path.exists() else []) if not r.get("invisible")]
        observed=latest(r for r in visible if not cutoff or time_key(r["published_at"])<time_key(cutoff))
        for r in observed.values():
            if r["bvid"]!=bv:raise ValueError("BV mismatch in "+bv)
            for pic in r.get("pictures") or []:
                pic["archive"]=images.get(pic["img_src"])
            r.update(video_published_at=video["published_at"],video_author=video["author"],video_uid=str(video["uid"]),
                     video_title=video["title"],is_reply=str(r.get("root_id") or "0")!="0")
            if not r.get("url"):r["url"]="https://www.bilibili.com/video/"+bv+"/#reply"+str(r["rpid"])
        lookup.update(observed)
        per_video[bv]=list(observed.values())
        audits[bv]=dict(observations=checked(path) if path.exists() else None,audit=checked(audit) if audit.exists() else None,
                        observed_visible=len(visible),after_cutoff=len(visible)-len(observed),
                        reported=data.get("observed_api_total"),remaining_threads=data.get("remaining_threads"),
                        observed_count_matches=path.exists() and len(visible)==data.get("observed_api_total"),
                        roots_exhausted=bool(data.get("roots_exhausted")),replies_exhausted=bool(data.get("replies_exhausted")))
    def top(rows):
        return [with_context(r,lookup) for r in ranking(rows)]
    # Re-linking images does not create a new observation of likes.
    rank_inputs={bv:(a["observations"] or {}).get("sha256") for bv,a in audits.items()}
    previous=read(OUT/"manifest.json") if (OUT/"manifest.json").exists() else {}
    if previous.get("rank_inputs")==rank_inputs and previous.get("comment_end_exclusive")==cutoff:
        ranked_at=previous["ranked_at"]
    combined=[];primary=[];table=[]
    all_top=top(lookup.values())
    for video in videos:
        bv=video["bvid"];rows=per_video[bv];meta=audits[bv]
        roots=[r for r in rows if not r["is_reply"]]
        selected=top(rows);root_top=top(roots)
        combined.extend(selected);primary.extend(root_top)
        missing_likes=sum(type(r.get("likes")) is not int or r["likes"]<0 for r in rows)
        meta.update(observed=len(rows),roots=len(roots),replies=len(rows)-len(roots),unrankable=missing_likes,
                    selected=len(selected),primary_selected=len(root_top),
                    missing_context=sum(bool(r["missing_context"]) for r in selected))
        scope=("已遍历可见页" if meta["roots_exhausted"] and meta["replies_exhausted"] else
               "数量对齐，未独立遍历全部页" if meta["observed_count_matches"] else
               "主评论已遍历，回复有缺口" if meta["roots_exhausted"] else "仅已采样范围")
        if meta["reported"] is not None:
            meta["observed_minus_reported"]=meta["observed_visible"]-meta["reported"]
            scope+=f"（显示 {meta['reported']:,}，实取差 {meta['observed_minus_reported']:+,}）"
        if missing_likes:scope+=f"，{missing_likes} 条缺赞数"
        if not rows:scope+="，未取得评论"
        meta["coverage_label"]=scope
        for pool,label in ((selected,"video_all"),(root_top,"video_roots")):
            for r in pool:
                r.update(ranking_scope=label,ranked_at=ranked_at,coverage=scope,
                         roots_exhausted=meta["roots_exhausted"],replies_exhausted=meta["replies_exhausted"])
        title=literal(video["title"])
        table.append(f"| {stamp(video['published_at'])[5:16]} | {video['author']} | [{title}](<{bv}.md>) | {len(roots):,} | {len(rows)-len(roots):,} | {len(selected)} | {scope} |")
        note=BASE/"videos"/bv/"reading_note.md"
        note_link=(" · [视频笔记](<"+os.path.relpath(note,OUT).replace(os.sep,"/")+">)") if note.is_file() else ""
        lines=[f"# {title}","",f"{video['author']} · [视频首发 {stamp(video['published_at'])}](https://www.bilibili.com/video/{bv}/)"+note_link+" · [返回目录](README.md)","",
               f"取得 {len(roots):,} 条主评论、{len(rows)-len(roots):,} 条回复。{scope}。时间为北京时间。","",
               "按实测点赞数排列。保留 UP 主发言并单独标注。文中附列的楼主和直接回应对象仅供理解语境。","",
               "## 含楼中楼的前十条","",*render(selected),"## 仅主评论的前十条","",*render(root_top)]
        write(OUT/(bv+".md"),"\n".join(lines))
    observed_times=[time_key(r["observed_at"]).astimezone(TZ) for r in lookup.values()]
    times=[s.isoformat() for s in (min(observed_times),max(observed_times))] if observed_times else []
    period=" 至 ".join(map(stamp,times)) or "尚未采到"
    full=sum(a["roots_exhausted"] and a["replies_exhausted"] for a in audits.values())
    matched=sum(a["observed_count_matches"] for a in audits.values())
    visible_total=sum(a["observed_visible"] for a in audits.values())
    post_cutoff=sum(a["after_cutoff"] for a in audits.values())
    if all(a["reported"] is not None for a in audits.values()):
        reported=sum(a["reported"] for a in audits.values())
        details_count=f"各视频页面显示数合计 {reported:,}，全部可见去重记录与显示数的净差为 {visible_total-reported:+,}。"
    else:
        details_count=""
    for r in all_top:
        r.update(ranking_scope="all_videos",ranked_at=ranked_at,coverage=audits[r["bvid"]]["coverage_label"],
                 videos_exhausted=full,videos_considered=len(videos))
    roots=sum(a["roots"] for a in audits.values())
    short=[(v["author"],v["bvid"],audits[v["bvid"]]["selected"]) for v in videos if audits[v["bvid"]]["selected"]<10]
    ties=sum(r["position"]==10 and r["same_likes_beyond_limit"]>0 for r in combined)
    uploader=sum(bool(r["is_uploader"]) for r in combined)
    reply_count=sum(r["is_reply"] for r in combined)
    details=[f"遍历期间共取得 {visible_total:,} 条可见记录，其中 {post_cutoff:,} 条发表于截止时刻及以后。"
             if cutoff else "", f"入选的 {len(combined)} 条中有 {reply_count} 条楼中楼回复。另按发言人统计，有 {uploader} 条由视频 UP 主发布。{ties} 个视频在第十位有同赞未入选的评论。",""]
    if short:
        details+=["不足十条的视频有 "+"、".join(f"[{name}（{n} 条）](<{bv}.md>)" for name,bv,n in short)+"。",""]
    captions=[f"# {source['start'][:7]} B 站视频高赞评论","",
              f"视频按北京时间首发筛选，范围从 {stamp(source['start'])} 到 {stamp(source['end_exclusive'])} 前。"+(f"评论按发表时间收录至 {stamp(cutoff)} 前。" if cutoff else "")+f"点赞观测时间为 {period}。","",
              f"{len(videos)} 条视频共取得 {roots:,} 条主评论、{len(lookup)-roots:,} 条楼中楼回复。{full} 个评论区已遍历可见页，{matched} 个评论区的去重数量与平台显示相同。两项可重叠。逐视频各取最多 10 条，共 {len(combined)} 条。","",
              *details,
              details_count+"实取差等于本次去重条数减去平台页面显示数。分时采集、折叠、删除和计数更新都可能造成差异，无法逐条确定原因。榜单限于实际取得的评论，各条赞数的观测时刻不同。","",
              "点击视频标题可看含回复和仅主评论两份榜单。两榜可能重叠。另有[跨视频前十](<总榜.md>)。","",
              "[逐视频前十 JSONL](<top10.jsonl>) · [仅主评论 JSONL](<root_top10.jsonl>) · [跨视频前十 JSONL](<global_top10.jsonl>) · [覆盖与原始证据](<manifest.json>)","",
              "按每条评论最后一次观测的赞数降序排列。同赞时先取较早发布的评论，再按评论 ID 升序。置顶和平台热度不加分。少于十条时保留实际条数。已删除、不可见或未返回的评论无法参与比较。","",
              "做情绪评估时请区分发言人、被回复者和视频作者。高赞样本偏向曝光较多的观点。原文按 published_at 归日，赞数在 observed_at 才可观测。本次排名在 ranked_at 生成，回测时不能提前使用。","",
              "| 首发 | UP 主 | 视频和评论 | 主评论 | 回复 | 入选 | 核对范围 |","|---|---|---|---:|---:|---:|---|",*table,""]
    write(OUT/"README.md","\n".join(captions))
    write(OUT/"总榜.md","\n".join(["# 跨视频高赞前十","",f"[逐视频目录](README.md) · 主评论和楼中楼合排 · 北京时间 {period} 观测","",
          f"仅按已取得的 {len(lookup):,} 条评论排名。共 {len(videos)} 个评论区，其中 {full} 个已遍历可见页。图片中的文字可能来自第三方。","",*render(all_top,True)]))
    jsonl("top10.jsonl",combined);jsonl("root_top10.jsonl",primary);jsonl("global_top10.jsonl",all_top)
    counts=dict(videos=len(videos),observed=len(lookup),roots=roots,replies=len(lookup)-roots,selected=len(combined),
                selected_roots=len(primary),exhausted=full,matched=matched,under_ten=sum(a["selected"]<10 for a in audits.values()),
                missing_context=sum(a["missing_context"] for a in audits.values()),cutoff_ties=ties,
                selected_uploader=uploader,selected_replies=reply_count,all_visible=visible_total,
                published_at_or_after_cutoff=post_cutoff)
    image_ref=checked(image_index) if image_index.exists() else None
    inventory_ref=checked(inventory)
    if freeze:
        image_ref=retain(image_ref)
        inventory_ref=retain(inventory_ref)
        for meta in audits.values():
            for key in ("observations","audit"):
                meta[key]=retain(meta[key])
    proofs={p.name:(retain(checked(p)) if freeze else checked(p)) for p in
            (SOURCE/"evidence_verification.json",SOURCE/"evidence_hashes.jsonl",IMAGE_DIR/"verification.json") if p.is_file()}
    dump(OUT/"manifest.json",dict(created_at=datetime.now(TZ).isoformat(timespec="seconds"),timezone="Asia/Shanghai",
         evidence_files=proofs,comment_end_exclusive=cutoff,
         ranked_at=ranked_at,rank_inputs=rank_inputs,
         start=source["start"],end_exclusive=source["end_exclusive"],observations=times,counts=counts,
         frozen=freeze,inventory=inventory_ref,image_index=image_ref,
         files=[checked(OUT/s) for s in ("README.md","总榜.md","top10.jsonl","root_top10.jsonl","global_top10.jsonl")],videos=audits))
    return counts


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--freeze",action="store_true",help="Retain dated copies of ranking inputs")
    print(build(parser.parse_args().freeze))
