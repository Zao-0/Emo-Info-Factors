"""Publish the five-account Bilibili text archive, validating provenance and author clocks."""
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from hashlib import sha256
from pathlib import Path
import argparse
import json
import os
import re
import subprocess


ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/"data/info_scope_audit/bilibili_202611"
OUT=ROOT/"data/raw_kol/bilibili/batches/text_20261101_20261130"
NAMES={"1039025435":"战国时代_姜汁汽水","731771":"点金小侯","1372241958":"趋势天哥",
       "2137589551":"李大霄","476737284":"只做核心的道士"}
LABEL={"opus":"文字／图文动态","text_dynamic":"文字动态","qa_notice":"问答通知","video_caption":"投稿动态文字附言","charged_qa":"充电答复","restricted_dynamic":"受限动态"}


def load(p):
    return json.loads(Path(p).read_bytes())


def verified(ref):
    f=ROOT/ref["path"]
    assert f.is_file() and sha256(f.read_bytes()).hexdigest()==ref["sha256"],str(f)
    return f


def get_body(ref):
    return verified(ref).read_text(encoding="utf-8") if ref else None


def write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(path.suffix+".tmp")
    tmp.write_text(value,encoding="utf-8",newline="\n")
    os.replace(tmp,path)


def short_link(label,path):
    return f"[{label}](<{Path(os.path.relpath(path,OUT)).as_posix()}>)"


def block(text):
    return "\n".join("> "+line for line in text.splitlines()) or "> "


def day_anchor(day):
    return "day-"+day


def clean_title(text):
    return re.sub(r"\s+", " ",str(text or "").replace("\u200b","")).strip()


def display_ocr(text):
    # Windows OCR separates Chinese characters with spaces. Keep numbers and Latin words intact.
    return re.sub(r"(?<=[\u3400-\u9fff]) (?=[\u3400-\u9fff])", "", text)


def image_text(img, speaker):
    img_file=verified(img)
    ocr=BASE/"text_image_ocr"/(img["sha256"]+".json")
    record=dict(speaker=speaker,source=img)
    if ocr.is_file():
        native=load(ocr)
        assert native["image_sha256"]==img["sha256"] and native["source_path"]
        record.update(ocr_path=ocr.relative_to(ROOT).as_posix(),ocr_lines=[line["text"] for line in native["lines"]],
                      method="Windows.Media.Ocr/zh-Hans-CN")
    return record


def refresh_ocr(rows):
    images={i["sha256"]:i for row in rows for i in row.get("images",[])}
    folder=BASE/"text_image_ocr";jobs=[]
    for key,im in images.items():
        out=folder/(key+".json")
        if not out.exists():
            jobs.append(dict(input=str(verified(im)),source_path=im["path"],sha256=key,output=str(out)))
    if jobs:
        queue=folder/"additional_queue.json"
        write(queue,json.dumps(jobs,ensure_ascii=False))
        subprocess.run(["powershell.exe","-NoProfile","-File",str(Path(__file__).with_name("opus_text_ocr.ps1")),
                        "-QueuePath",str(queue)],check=True)


def verify_note(note,body,uid,published):
    assert str(note["uid"])==uid and note["published_at"]==published
    for c in note.get("claims",[]):
        assert c["body_quote"] and c["body_quote"] in body, (note,c)
    return {k:note[k] for k in ("category","summary","claims") if k in note}


def review_input_digest(row):
    context={key:row.get(key) for key in ("content_id","kind","published_at","author","title","author_text",
                                         "question_text","publisher_role","polls")}
    context["images"]=[(i["speaker"],i["source"]["sha256"]) for i in row["images"]]
    return sha256(json.dumps(context,ensure_ascii=False,sort_keys=True).encode()).hexdigest()


def build():
    src=load(BASE/"sources/text_manifest.json")
    qa=load(BASE/"sources/qa_manifest.json")
    source_dir=BASE/"sources"
    if src.get("snapshot_label") and qa.get("end_exclusive"):
        assert src["snapshot_label"]==qa["snapshot_label"] and src["end_exclusive"]==qa["end_exclusive"]
        source_dir=source_dir/"observations"/src["snapshot_label"]
        assert load(source_dir/"text_manifest.json")==src and load(source_dir/"charged_qa/manifest.json")==qa
    refresh_ocr(src["items"]+qa["items"])
    captions_path=BASE/"text_captions.json"
    captions={c["id"]:c for c in load(captions_path)["captions"]} if captions_path.exists() else {}
    events=[]; all_ocr={}; seen=set()
    known_qa={r["qa_id"] for r in qa["items"]}; notices=defaultdict(list)
    for item in src["items"]+qa["items"]:
        k=item["kind"];uid=item["uid"];pub=item["published_at"];cid=item["content_id"]
        if k=="qa_notice" and str(item.get("linked_qa_id")) in known_qa:
            notices[str(item["linked_qa_id"])].append(item)
            continue
        assert uid in NAMES and src["start"]<=pub<src["end_exclusive"] and cid not in seen
        instant=datetime.fromisoformat(pub);assert instant.utcoffset()==timedelta(hours=8)
        seen.add(cid)
        body=get_body(item["actual_body"])
        row=dict(content_id=cid,dynamic_id=item.get("dynamic_id"),qa_id=item.get("qa_id"),bvid=item.get("bvid"),
                 uid=uid,author=NAMES[uid],kind=k,published_at=pub,dynamic_published_at=item.get("dynamic_published_at"),
                 title=clean_title(item.get("title")),author_text=body,
                 author_text_available=body is not None,completeness=item["completeness"],source_issues=item["source_issues"],
                 author_text_ref=item["actual_body"],images=[])
        if k=="charged_qa":
            row["source_url"]=item["source_url"]
            row.update(question_published_at=item["question_published_at"],question_author=item["question_author"],
                       question_text=get_body(item["question_body"]),required_tier=(item.get("required_tier") or {}).get("level_name"),
                       evidence=item["detail_source"],membership_content=True)
            native=load(verified(item["detail_source"]))
            answer_native=native["qa"]["answer"]; question_native=native["qa"]["question"]
            assert str(answer_native["user"]["mid"])==uid and str(native["qa"]["qa_id"])==row["qa_id"]
            assert int(instant.timestamp())==int(answer_native["answer_time"])
            assert int(datetime.fromisoformat(row["question_published_at"]).timestamp())==int(question_native["question_time"])
            assert item["authored_messages"] and any(m["published_at"]==pub for m in item["authored_messages"])
            if not body and item["completeness"]=="higher_tier_answer_unavailable":
                assert item["qa_identity_state"]==-1
            row["messages"]=[]
            for m in item["messages"]:
                row["messages"].append(dict(role=m["role"],published_at=m["published_at"],native_id=m["native_id"],text=get_body(m["body"])))
                for im in m["images"]:
                    row["images"].append(image_text(im,m["role"]))
            if body is not None:
                assert any(m["role"]=="author" and m["text"]==body for m in row["messages"])
            row["title"]=clean_title(row["question_text"]) or "充电问答"
            related=notices[row["qa_id"]]
            if related:
                row["notices"]=[dict(dynamic_id=s["dynamic_id"],published_at=s["dynamic_published_at"],source=s["dynamic_source"]) for s in related]
                first=min(related,key=lambda s:s["dynamic_published_at"])
                row.update(dynamic_id=first["dynamic_id"],dynamic_published_at=first["dynamic_published_at"])
        else:
            native=load(verified(item["dynamic_source"]))
            assert native["id_str"]==row["dynamic_id"]
            owner=native["modules"]["module_author"]
            assert int(owner["pub_ts"])==int(instant.timestamp()) and str(owner["mid"])==uid
            if k=="restricted_dynamic":
                notice=load(verified(item["detail_source"]))["response"]["data"]["item"]
                assert notice["id_str"]==row["dynamic_id"] and body is None
                row["access_hint"]=notice["modules"]["module_dynamic"]["major"]["blocked"]["hint_message"]
                assert row["access_hint"]==item["access_hint"]
            else:
                assert body is not None and not item["source_issues"],cid
            row.update(source_url=item.get("opus_url") or "https://t.bilibili.com/"+row["dynamic_id"],
                       membership_content=item.get("subscribers_only",False),evidence=item.get("detail_source") or item["dynamic_source"])
            row["publisher_role"]=item.get("publisher_role","original")
            if native.get("orig"):
                original=native["orig"]
                by=(original.get("modules") or {}).get("module_author") or {}
                row["reposted_source"]=dict(dynamic_id=original.get("id_str"),uid=by.get("mid"),author=by.get("name"))
            if k=="opus":
                detail=load(verified(item["detail_source"]))
                if detail.get("text") is not None: assert detail["text"]==body
                page_author=next(m["module_author"] for m in detail["detail"]["modules"] if m.get("module_author"))
                assert int(page_author["pub_ts"])==int(instant.timestamp())
                label=page_author["pub_time"]
                row.update(native_page_time_label=label,body_observed_at=detail["observed_at"])
                if "编辑于" in label:
                    match=re.search(r"(\d{4})年(\d{1,2})月(\d{1,2})日\s+(\d{2}:\d{2})",label)
                    assert match,label
                    year,month,day,hour=match.groups()
                    row["edited_at_minute"]=f"{year}-{int(month):02}-{int(day):02}T{hour}+08:00"
                assert len(item["images"])==item["expected_images"]
                row["images"]=[image_text(i,"post_attachment") for i in item["images"]]
                if item.get("platform_attachment"):
                    row["platform_attachment"]=item["platform_attachment"]
                    cards=load(verified(item["platform_attachment"]))
                    polls=[c["card"] for c in cards if c["type"]=="LINK_CARD_TYPE_EVA3_VOTE"]
                    if polls:row["polls"]=polls
            elif k=="video_caption":
                assert body==(native["modules"]["module_dynamic"]["desc"] or {})["text"]
                cap=captions.get(row["dynamic_id"])
                if cap and cap.get("summary"):
                    assert cap["body"]==body
                    row["review"]=verify_note(cap,body,uid,pub)
        review_key="qa_"+row["qa_id"] if k=="charged_qa" else row["dynamic_id"]
        original_note=BASE/"text_reviews"/(review_key+".json")
        if body is not None and original_note.is_file():
            native_review=load(original_note)
            current=native_review.get("input_sha256",review_input_digest(row))==review_input_digest(row)
            if "body_sha256" in native_review:
                current=current and native_review["body_sha256"]==row["author_text_ref"]["sha256"]
                current=current and [i["sha256"] for i in native_review.get("images",[])]==[i["source"]["sha256"] for i in row["images"]]
            if current:
                row["review"]=verify_note(native_review,body,uid,pub)
                if source_dir!=BASE/"sources":
                    frozen=source_dir/"text_reviews"/original_note.name
                    write(frozen,original_note.read_text(encoding="utf-8"))
                    original_note=frozen
                row["review_evidence"]=dict(path=original_note.relative_to(ROOT).as_posix(),
                        sha256=sha256(original_note.read_bytes()).hexdigest())
        for img in row["images"]:
            if img.get("ocr_path"):
                all_ocr[img["source"]["sha256"]]={k:v for k,v in img.items() if k!="speaker"}
        events.append(row)
    events.sort(key=lambda e:(e["published_at"],e["content_id"]))
    by_author=defaultdict(Counter);by_date=defaultdict(list)
    for e in events:
        c=by_author[e["uid"]];c[e["kind"]]+=1;c["available"]+=e["author_text_available"]
        if e["kind"]=="charged_qa" and e["author_text_available"]:c["qa_text"]+=1
        by_date[e["published_at"][:10]].append(e)
    start=date.fromisoformat(src["start"][:10])
    cutoff=datetime.fromisoformat(src["end_exclusive"])
    end=(cutoff-timedelta(microseconds=1)).date()+timedelta(days=1)
    days=[(start+timedelta(days=n)).isoformat() for n in range((end-start).days)]
    checks=dict(space={a["uid"]:a["feed_page1_observed_at"] for a in src["accounts"]},
                qa={a["uid"]:a["latest_list_checked_at"] for a in qa["accounts"]})
    checked=all(t>=src["end_exclusive"] for group in checks.values() for t in group.values())
    following=start.replace(year=start.year+int(start.month==12),month=start.month%12+1,day=1)
    closed=checked and cutoff.date()==following and cutoff.time()==datetime.min.time()
    count=Counter(e["kind"] for e in events);available=sum(e["author_text_available"] for e in events)
    image_uses=sum(len(e["images"]) for e in events)
    edited=[e for e in events if e.get("edited_at_minute")]
    crossed_day=sum(e["edited_at_minute"][:10]!=e["published_at"][:10] for e in edited)
    # Original evidence and OCR remain distinct, including reader-provided material.
    delim=lambda o:json.dumps(o,ensure_ascii=False,separators=(",",":"))
    write(OUT/"texts.jsonl","".join(delim(e)+"\n" for e in events))
    write(OUT/"image_text.jsonl","".join(delim(dict(sha256=h,**im))+"\n" for h,im in all_ocr.items()))
    lines=[f"# {start.year} 年 {start.month} 月 B 站文字归档","",
           f"五位 UP 主共定位 {len(events)} 条文字相关记录，其中 {available} 条有作者原文。当前订阅无法读取 {len(events)-available-count['restricted_dynamic']} 条充电答复和 {count['restricted_dynamic']} 条动态的正文。时间均为北京时间。",
           "", f"已在月末后核对五个空间、两位已充电 UP 主的问答目录及其余账号可见的问答入口，覆盖 {days[0]} 至 {days[-1]} 全天。" if closed else
                 f"当月快照收录 {start} 起、{cutoff:%Y-%m-%d %H:%M:%S} 前发布的内容。空间首页核对于 "+min(checks["space"].values())[11:19]+"–"+max(checks["space"].values())[11:19]+
                 "，问答目录核对于 "+min(checks["qa"].values())[11:19]+"–"+max(checks["qa"].values())[11:19]+"。各账号时间见清单。",
           "",short_link("按日阅读全部原文",OUT/"全文.md")+" · "+short_link("研究用逐条 JSONL",OUT/"texts.jsonl")+
           " · "+short_link("仅含已取得作者原文的 JSONL",OUT/"author_texts.jsonl")+" · "+short_link("付费缺口逐项表",OUT/"缺口.md"),
           "","| UP 主 | 可读独立文字／图文 | 受限动态 | 投稿动态文字附言 | 充电答复 | 其中可读答复 | 可用作者原文合计 |",
           "|---|---:|---:|---:|---:|---:|---:|"]
    for uid,name in NAMES.items():
        c=by_author[uid]
        lines.append(f"| {name} | {c['opus']+c['text_dynamic']+c['qa_notice']} | {c['restricted_dynamic']} | {c['video_caption']} | {c['charged_qa']} | {c['qa_text']} | {c['available']} |")
    lines+=["","空间动态和附言按动态发布时刻归日，充电答复按答主作答时刻归日。提问者、提问内容与时间另存。图文配图的机器识字另附逐行结果；图中引用的新闻、其他人的发言和读者上传的图片保留各自来源。","",
            f"{len(edited)} 篇图文的详情页标有编辑时间，其中 {crossed_day} 篇跨自然日。库内同时保留首发秒级时间和页面显示的编辑时间（精确到分钟）。保存的正文是采集时可见版本，回测应留意这一版本的时间。","",
            "| 日期 | 可读图文 | 受限动态 | 附言 | 有正文的答复 | 缺正文的答复 |","|---|---:|---:|---:|---:|---:|"]
    full=[f"# 五位 UP 主的 {start.month} 月文字原文","","顺序为北京时间。每条标题旁保留平台原页，引用块为原文。付费问答分别注明读者和答主。",""]
    pictures=["# 文字动态与问答的配图文字","","按每条帖文的配图顺序列出。以下为本地自动识字，可从图号打开原件核对。数字、专名和图表标签可能识别有误。",""]
    gaps=["# 当前订阅无法读取正文的记录","","| 发布时间（北京时间） | UP 主 | 动态或问答 | 要求的等级 |","|---|---|---|---|"]
    write(OUT/"author_texts.jsonl","".join(delim(e)+"\n" for e in events if e["author_text_available"]))
    for day in days:
        entries=by_date[day];amounts=Counter(e["kind"] for e in entries)
        missing=sum(e["kind"]=="charged_qa" and not e["author_text_available"] for e in entries)
        lines.append(f"| [{day}](<全文.md#{day_anchor(day)}>) | {amounts['opus']+amounts['text_dynamic']+amounts['qa_notice']} | {amounts['restricted_dynamic']} | {amounts['video_caption']} | {amounts['charged_qa']-missing} | {missing} |")
        full += [f'<a id="{day_anchor(day)}"></a>',"","## "+day,""]
        if not entries:full+=["账号空间及已核对的问答目录均未见当日文字发布。",""]
        for e in entries:
            title=clean_title(e["title"]);title=(title[:57]+"…") if len(title)>58 else title
            full += [f"### {e['published_at'][11:19]} · {e['author']} · {LABEL[e['kind']]}","",
                     (title+" · " if title else "")+f"[平台原页]({e['source_url']})",""]
            if e.get("edited_at_minute"):
                full += [e["native_page_time_label"]+"（平台详情页显示）",""]
            if e.get("reposted_source"):
                original=e["reposted_source"]
                full += [f"此条为转发附言。[原动态](https://t.bilibili.com/{original['dynamic_id']})",""]
            if e["kind"]=="charged_qa":
                full += [f"读者 {e['question_author']} 于 {e['question_published_at'][:19].replace('T',' ')} 提问。","",block(e["question_text"] or "（提问无正文）"),""]
                if not e["author_text_available"]:
                    full += [f"平台记录了作答时间，回答正文需要「{e['required_tier']}」等级。",""]
                    gaps.append(f"| {e['published_at'][:19].replace('T',' ')} | {e['author']} | [{e['qa_id']}]({e['source_url']}) | {e['required_tier']} |")
                else:
                    full += ["答主原文","",block(e["author_text"]),""]
            elif e["kind"]=="restricted_dynamic":
                hint=clean_title(e["access_hint"])
                full += ["平台访问提示　"+hint,""]
                gaps.append(f"| {e['published_at'][:19].replace('T',' ')} | {e['author']} | [动态 {e['dynamic_id']}]({e['source_url']}) | {hint} |")
            else:full += [block(e["author_text"]),""]
            for poll in e.get("polls",[]):
                full += ["投票选项（票数为采集时所见，选项不代表作者立场）",""]
                full += [f"- {o['opt_desc']}（{o['cnt']} 票）" for o in poll["options"]]+[""]
            if e.get("review",{}).get("summary"):
                full+=["校读摘要："+e["review"]["summary"],""]
                if e.get("review_evidence"):
                    full+=[short_link("逐项观点与原文引句",ROOT/e["review_evidence"]["path"]),""]
            if e["images"]:
                links=[short_link(f"图{i}"+("（提问者）" if im["speaker"]=="reader" else ""),ROOT/im["source"]["path"]) for i,im in enumerate(e["images"],1)]
                anchor="img-"+re.sub(r"[^A-Za-z0-9-]","-",e["content_id"])
                full+=[" · ".join(links)+f" · [配图文字](<配图文字.md#{anchor}>)",""]
                pictures += [f'<a id="{anchor}"></a>',"",f"## {e['published_at'][:19].replace('T',' ')} · {e['author']} · {title}",""]
                for label,im in zip(links,e["images"]):
                    pictures += [label,""]
                    if im.get("ocr_lines"):
                        pictures+= [block("\n".join(display_ocr(s) for s in im["ocr_lines"])),""]
                    else:pictures+=["此图未取得可检索的机器识字结果。",""]
    october=qa.get("corrections_oct31",[])
    if october:
        correction=OUT/"10月31日补录.md";extra=["# 10 月 31 日充电问答补录","","以下来自答主的独立问答目录。保留旧版空间动态清单，本月统计从 11 月 1 日开始。",""]
        for e in october:
            extra += [f"## {e['author']} · {e['published_at'][11:19]} · 问答 {e['qa_id']}","",
                      f"读者于 {e['question_published_at'][:19].replace('T',' ')} 提问。","",block(get_body(e["question_body"]) or ""),"",
                      "答复原文","",block(get_body(e["actual_body"]) or "未取得正文"),"",f"[平台原页]({e['source_url']})",""]
        write(correction,"\n".join(extra))
        lines+=["","10 月 31 日另核到此前空间清单未覆盖的充电答复，已单列。"+short_link("查看上月补录",correction)]
    lines+=["",short_link("原始来源、检查时间及文件校验清单",OUT/"manifest.json")+" · "+short_link("阅读配图文字",OUT/"配图文字.md")+" · "+short_link("图中机器识字结果",OUT/"image_text.jsonl"),""]
    write(OUT/"配图文字.md","\n".join(pictures))
    write(OUT/"全文.md","\n".join(full));write(OUT/"缺口.md","\n".join(gaps)+"\n")
    manifest=dict(start=src["start"],end_exclusive=src["end_exclusive"],timezone=src["timezone"],
            month_end_verified=closed,window_checked=checked,coverage_checked_at=checks,accounts={u:dict(by_author[u]) for u in NAMES},
            counts=dict(count),total_records=len(events),with_author_text=available,missing_author_text=len(events)-available,
            reviewed_records=sum(bool(e.get("review")) for e in events),review_claims=sum(len(e.get("review",{}).get("claims",[])) for e in events),
            edited_posts=len(edited),edits_crossing_date=crossed_day,image_references=image_uses,unique_images_with_ocr=len(all_ocr),daily={day:len(by_date[day]) for day in days},
            source_manifests=[(source_dir/f).relative_to(ROOT).as_posix() for f in
                              ("text_manifest.json","qa_manifest.json" if source_dir==BASE/"sources" else "charged_qa/manifest.json")],
            files={s:sha256((OUT/s).read_bytes()).hexdigest() for s in ("texts.jsonl","author_texts.jsonl","image_text.jsonl","全文.md","配图文字.md","缺口.md")})
    write(OUT/"manifest.json",json.dumps(manifest,ensure_ascii=False,indent=2)+"\n");write(OUT/"README.md","\n".join(lines))
    print(len(events),available,len(events)-available,count,"closed",closed)


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--month",help="Calendar month to publish, e.g. 202610")
    args=cli.parse_args()
    if args.month:
        first=datetime.strptime(args.month,"%Y%m").date()
        BASE=ROOT/"data/info_scope_audit"/f"bilibili_{first:%Y%m}"
        src=load(BASE/"sources/text_manifest.json")
        last=datetime.fromisoformat(src["end_exclusive"])-timedelta(microseconds=1)
        OUT=ROOT/"data/raw_kol/bilibili/batches"/f"text_{first:%Y%m%d}_{last:%Y%m%d}"
    build()
