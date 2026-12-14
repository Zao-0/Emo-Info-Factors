"""Index a full month or a dated snapshot and register evidence-checked video notes."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
import argparse
import json
import os
import re
import time

from .storage import RawKolStore, canonical_json
from .verify_monthly_media import inspect
from .capture_selected import source_metadata
from functools import lru_cache


from .review_month import ROOT, BASE, START, END, MONTH, RANGE
from .monthly_note_review import REVIEW_MODELS
OUT=ROOT/"data/raw_kol/bilibili/batches"/("video_"+RANGE)
TZ=timezone(timedelta(hours=8))
NAMES={"1039025435":"战国时代_姜汁汽水","731771":"点金小侯","1372241958":"趋势天哥",
       "2137589551":"李大霄","476737284":"只做核心的道士"}
LABELS={"verified":"终稿已核验","audio_review":"核对音轨与画面","first_pass":"首轮笔记已保存",
        "materials":"已保存字幕／截图","tracks":"已保存音视频","listed":"已登记","error":"待核查"}


def read(p):
    return json.loads(Path(p).read_bytes())


def filehash(p):
    h=sha256()
    with Path(p).open("rb") as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b""):
            h.update(chunk)
    return h.hexdigest()


def relative(p):
    return Path(p).resolve().relative_to(ROOT).as_posix()


def checked(p):
    return dict(path=relative(p),sha256=filehash(p))


def write(p,data):
    p.parent.mkdir(exist_ok=True,parents=True)
    temp=p.with_name(p.name+f".{os.getpid()}.part")
    temp.write_bytes(data.encode("utf-8"))
    os.replace(temp,p)


def dump(p,data):
    write(p,json.dumps(data,ensure_ascii=False,indent=2)+"\n")


def frozen_receipt(ref):
    """Keep a dated release verifiable when the month-level queues advance."""
    raw=(ROOT/ref["path"]).read_bytes()
    if sha256(raw).hexdigest()!=ref["sha256"]:
        raise ValueError("Source changed during publication")
    target=OUT/"receipts"/ref["sha256"]/Path(ref["path"]).name
    target.parent.mkdir(parents=True,exist_ok=True)
    if not target.exists():
        target.write_bytes(raw)
    if filehash(target)!=ref["sha256"]:
        raise ValueError("Receipt copy does not match source")
    return checked(target)


def link(title,p):
    return f"[{title}](<{Path(os.path.relpath(p,OUT)).as_posix()}>)"


def duration(seconds):
    h,r=divmod(int(seconds),3600);m,s=divmod(r,60)
    return f"{h:02}:{m:02}:{s:02}"


def transcript_reading(row, folder, media):
    """Render both original time series without reconciling away disagreements."""
    target=folder/"transcript_reading.md"
    marker=folder/"transcript_reading_sources.json"
    inputs=[]
    for part in media["parts"]:
        local=folder/"local_asr.json" if len(media["parts"])==1 else folder/"parts"/f"p{part['page']:03d}"/"local_asr.json"
        platform=Path(part["stage"])/"transcript.json"
        if not local.is_file():return None
        inputs.append(dict(page=part["page"],local=checked(local),platform=checked(platform) if platform.is_file() else None))
    if target.is_file() and marker.is_file() and read(marker)==inputs:return relative(target)
    lines=["# "+row["title"],"",f"{row['author']} · 北京时间 {row['published_at']} · [B 站原视频]({row['url']})","",
           "按每段字幕或语音转写的起始时间归入分钟。两份文本各按原顺序展示，数字、专名和引语可对照原片核实。",""]
    for part in inputs:
        by_minute=defaultdict(lambda:defaultdict(list))
        if len(inputs)>1:lines += [f"## P{part['page']}",""]
        for label,key in (("平台字幕","platform"),("本地音轨转写","local")):
            if not part[key]:
                lines += [f"{label}未取得。",""]
                continue
            for s in read(ROOT/part[key]["path"])["segments"]:
                by_minute[int(s["start"]//60)][label].append(s["text"])
        if not by_minute:lines += ["音轨未取得可靠口述。",""]
        for minute,items in sorted(by_minute.items()):
            lines += [f"### {duration(60*minute)}",""]
            for label,words in items.items():
                lines += [f"**{label}**  "+" ".join(words),""]
    write(target,"\n".join(lines)+"\n")
    dump(marker,inputs)
    return relative(target)


def inventory():
    p=BASE/"video_inventory_closed.json"
    if p.exists():
        source=read(p)
        assert source["closed"]
        end = datetime.fromisoformat(source["end_exclusive"])
        if (datetime.fromisoformat(source["start"]) != START or end.tzinfo is None
                or not END-timedelta(days=1) < end <= END):
            raise ValueError("Inventory dates do not match the selected release range")
        return source["items"], True, checked(p), end.astimezone(TZ)
    source_manifest=BASE/"sources/source_manifest.json"
    sources=read(source_manifest)["items"] if source_manifest.is_file() else []
    by_id={e["bvid"]:e for e in sources if e.get("bvid")}
    now=read(BASE/"media_queue.json")
    return [by_id.get(q["bvid"],{})|q for q in now],False,checked(BASE/"media_queue.json"),None


@lru_cache(maxsize=512)
def native_source(path, fingerprint):
    f=ROOT/path
    assert filehash(f)==fingerprint
    env=read(f)
    assert env["response"]["code"]==0
    return env["collected_at"],env["response"]["data"]


def native_register(row):
    refs=row["source_refs"]; owner=row["uid"]; bvid=row["bvid"]
    native=refs["video_detail"]
    observed,video=native_source(native["path"],native["sha256"])
    assert video["bvid"]==bvid and str(video["owner"]["mid"])==owner
    assert int(datetime.fromisoformat(row["published_at"]).timestamp())==int(video["pubdate"])
    store=RawKolStore(ROOT/"data/raw_kol/bilibili"/owner)
    def record(kind,item_id,meta,raw,body,seen_at):
        parent=Path("videos" if kind=="video" else "dynamics")/item_id/"content"
        for r in sorted((store.root/parent).glob("*/record.json")):
            prior=read(r)
            if (str(prior["metadata"]["author_uid"])==owner and prior["metadata"]["published_at"]==meta["published_at"]
                    and prior["metadata"]["title"]==meta["title"] and r.with_name("original.txt").read_text(encoding="utf-8")==body):
                return relative(r)
        result=store.save_content(kind,item_id,meta,raw,body,seen_at)
        return relative(store.root/result["record_path"])
    metadata=dict(author_uid=owner,author_nickname=video["owner"]["name"],url=row["url"],title=video["title"],
                  published_at=row["published_at"],published_at_raw=video["pubdate"],duration_seconds=video["duration"],
                  linked_dynamic_id=row.get("dynamic_id"),source_type="official_video_detail")
    results=dict(video_record=record("video",bvid,metadata,video,video.get("desc",""),observed))
    cid=row.get("dynamic_id")
    for ref in refs.get("space_pages",[]):
        seen,page=native_source(ref["path"],ref["sha256"])
        card=next((it for it in page["items"] if cid and it["id_str"]==cid),None)
        if card is None:continue
        meta,body,_,_=source_metadata(card)
        assert str(meta["author_uid"])==owner and meta["published_at"]==row["dynamic_published_at"]
        results["dynamic_record"]=record("dynamic",cid,meta,card,body,seen)
        break
    if cid:assert "dynamic_record" in results,(bvid,cid)
    return results


def note_register(row,folder,validation):
    root=ROOT/"data/raw_kol/bilibili"/row["uid"]
    store=RawKolStore(root)
    video=Path("videos")/row["bvid"]
    dest=video/"notes"/("month_"+MONTH)
    source_note=checked(folder/"reading_note.md")
    evidence=checked(folder/"evidence_refs.json")
    descriptor=dict(bvid=row["bvid"],published_at=row["published_at"],source_note=source_note,
                    validation=checked(folder/"validation_month.json"),evidence=evidence,parts=row["parts"])
    if row.get("dynamic_id"):descriptor["dynamic_id"]=row["dynamic_id"]
    receipt_name=sha256(canonical_json(descriptor)).hexdigest()+".json"
    # Each distinct evidence revision has its own immutable citation record.
    mapfile=dest/"evidence"/receipt_name
    store.write_json(mapfile,descriptor)
    transcript_paths=[]
    for part in row["parts"]:
        if part.get("platform_transcript"):
            raw=ROOT/part["platform_transcript"]["path"]
            partdest=dest if len(row["parts"])==1 else dest/f'p{part["page"]:03d}'
            f=partdest/"transcript.json"
            if (root/f).exists() and filehash(root/f)!=part["platform_transcript"]["sha256"]:
                f=partdest/part["platform_transcript"]["sha256"]/"transcript.json"
            store._put(f,raw.read_bytes());transcript_paths.append(relative(root/f))
    prior=sorted((root/video/"notes").glob("*/*/record.json"))
    for f in prior:
        r=read(f)
        if r.get("metadata",{}).get("evidence_record")==mapfile.as_posix():
            return dict(note=relative(root/r["markdown_path"]),record=relative(f),
                        evidence=relative(root/mapfile),transcripts=transcript_paths)
    stage="supplement" if any(f.parents[1].name=="initial" for f in prior) else "initial"
    depth=root/video/"notes"/stage/"digest"
    note=(folder/"reading_note.md").read_text(encoding="utf8")
    for filename in ("evidence_refs.json","secondary_transcript_check.json"):
        local_link=Path(os.path.relpath(folder/filename,depth)).as_posix()
        note=note.replace(f"]({filename})",f"](<{local_link}>)")
    result=store.save_video_note(row["bvid"],stage,note,"" if stage=="initial" else "完整音轨和画面交叉核对。",
               validation["validated_at"],metadata=dict(model=validation["model"],reasoning_effort=validation["reasoning_effort"],
                         producer="codex_subagent",evidence_record=mapfile.as_posix()))
    return dict(note=relative(root/result["markdown_path"]),record=relative(root/result["record_path"]),
                evidence=relative(root/mapfile),transcripts=transcript_paths)


def verify_note(row,folder,meta):
    validation=read(folder/"validation_month.json"); er=read(folder/"evidence_refs.json")
    assert validation["status"]=="verified" and row["bvid"]==validation["bvid"]==er["bvid"]
    assert validation["model"] in REVIEW_MODELS and validation["reasoning_effort"]=="high"
    assert all(s["model"]==validation["model"] and s["reasoning_effort"]=="high" for s in er["sections"])
    row.update(review_model=validation["model"],reasoning_effort=validation["reasoning_effort"])
    assert filehash(folder/"reading_note.md")==validation["note_sha256"] and filehash(folder/"evidence_refs.json")==validation["refs_sha256"]
    assert len(er["claims"])==validation["cited_claims"]>0 and len(er["sections"])==validation["sections"]
    receipt=folder/"media_validation.json"
    if receipt.exists() and read(receipt)["media_sha256"]==filehash(folder/"media.json"):
        assert read(receipt)["bvid"]==row["bvid"]
    else:
        receipt=folder/"release_media_validation.json"
        if not receipt.exists() or read(receipt)["media_sha256"]!=filehash(folder/"media.json"):
            proven=[inspect(part,row["bvid"]) for part in meta["parts"]]
            dump(receipt,dict(bvid=row["bvid"],media_sha256=filehash(folder/"media.json"),parts=proven))
    assert row["published_at"]==meta["published_at"] and str(meta["uid"])==row["uid"]
    outparts=[];sources={};grids={};out_seconds={};total_grids=0
    speech_review={}
    for part,rec in zip(meta["parts"],validation["source_parts"],strict=True):
        n=part["page"];assert n==rec["page"]; tag=folder if len(meta["parts"])==1 else folder/"parts"/f"p{n:03d}"
        platform=Path(part["stage"])/"transcript.json";local=tag/"local_asr.json";gi=Path(part["grid_manifest"])
        assert filehash(local)==rec["local_asr_sha256"] and rec["audio_sha256"]==part["audio_sha256"] and filehash(gi)==rec["grid_manifest_sha256"]
        subs=read(platform)["segments"] if platform.exists() else [];asr=read(local)
        assert (filehash(platform) if platform.exists() else None)==rec["platform_sha256"]
        assert asr["source"]["sha256"]==part["audio_sha256"] and asr["bvid"]==row["bvid"]
        if not asr["segments"]:
            assert not subs and len(er["claims"]) and any(c["page"]==n and c["grids"] for c in er["claims"])
            assert asr.get("reliable_utterance_status")=="no_reliable_words"
            speech_review[n]=checked(asr["secondary_detection_path"])
        secs=[s for s in er["sections"] if s["page"]==n]
        index=read(gi); images=[im for s in secs for im in s["images"]]
        assert [g["filename"] for g in index["grids"]]==[im["name"] for im in images]
        actual=read(gi.parents[1]/"evidence.json")["grids"]
        assert [im["sha256"] for im in images]==[im["sha256"] for im in actual]
        assert set(range(len(subs)))=={i for s in secs for i in s["platform_indices"]}
        assert set(range(len(asr["segments"])))=={i for s in secs for i in s["audio_indices"]}
        sources[n]=[{(r["start"],r["end"],r["text"]) for r in rows} for rows in (subs,asr["segments"])]
        grids[n]={g["filename"] for g in index["grids"]};total_grids+=len(grids[n])
        out_seconds[n]={g["filename"]:g["frame_timestamps"] for g in index["grids"]}
        outparts.append(dict(page=n,cid=part["cid"],duration=part["duration"],frames=part["samples"],grids=part["grids"],
                         playback=dict(path=relative(part["playback_path"]),sha256=part["playback_sha256"]),
                         audio=dict(path=relative(part["audio_path"]),sha256=part["audio_sha256"]),
                         grid_manifest=checked(gi),platform_transcript=checked(platform) if platform.exists() else None,
                         local_asr=checked(local),asr_engine=asr.get("engine"),asr_segments=len(asr["segments"]),platform_segments=len(subs)))
        if n in speech_review:
            outparts[-1]["speech_review"]=speech_review[n]
    assert total_grids==validation["grid_count"]
    claims=[]
    for i,c in enumerate(er["claims"],1):
        n=c["page"]; assert set(c["grids"])<=grids[n] and c["claim"].strip()
        stamps=[]
        for references,known in zip([c["segments"],c["audio_check"]],sources[n],strict=True):
            for r in references:
                assert (r["start"],r["end"],r["text"]) in known
                stamps.extend([r["start"],r["end"]])
        for name in c["grids"]:stamps.extend(out_seconds[n][name])
        assert stamps
        claims.append(dict(claim_id=f'{row["bvid"]}-p{n}-{i:04d}',bvid=row["bvid"],uid=row["uid"],author=row["author"],
                           published_at=row["published_at"],source_url=row["url"],evidence_start=min(stamps),
                           evidence_end=max(stamps),speech_status="no_reliable_words" if n in speech_review else "transcribed",**c))
    row.update(parts=outparts,note=checked(folder/"reading_note.md"),evidence=checked(folder/"evidence_refs.json"),
               validation=checked(folder/"validation_month.json"),media_validation=checked(receipt),claims=len(claims),status="verified")
    row["account_archive"]=note_register(row,folder,validation)
    return claims


def build():
    inputs,closed,inventory_ref,cutoff=inventory()
    prior_manifest=BASE/"prior_note_evidence.json"
    previous={v["bvid"]:v for v in read(prior_manifest)["items"]} if prior_manifest.is_file() else {}
    rows=[];claims=[];issues=[]
    for v in inputs:
        b=v["bvid"];folder=BASE/"videos"/b;raw=BASE/"media"/b
        media=read(folder/"media.json") if (folder/"media.json").exists() else {}
        tracks=media or (read(raw/"tracks.json") if (raw/"tracks.json").exists() else {})
        owner=str(v.get("uid") or tracks.get("uid") or next((u for u,n in NAMES.items() if n==v.get("author")),""))
        assert b and owner in NAMES
        posted=v.get("published_at") or tracks.get("published_at")
        if posted:
            published=datetime.fromisoformat(posted)
            assert published.utcoffset()==timedelta(hours=8) and START<=published<(cutoff or END),(b,posted)
        elif closed:
            raise ValueError(f"Missing video publication time for {b}")
        seconds=v.get("duration_seconds") or tracks.get("duration")
        if not seconds and v.get("duration_text"):
            seconds=sum(int(s)*60**i for i,s in enumerate(v["duration_text"].split(":")[::-1]))
        row=dict(bvid=b,uid=owner,author=NAMES[owner],title=v.get("title") or tracks["title"],
                 published_at=posted,dynamic_published_at=v.get("dynamic_published_at"),dynamic_id=v.get("dynamic_id"),
                 duration_seconds=seconds,url="https://www.bilibili.com/video/"+b,status="listed",claims=0)
        if b in previous:
            old=previous[b]
            assert old["status"]=="verified_prior_daily_review" and old["published_at"]==posted
            assert filehash(ROOT/old["note"]["path"])==old["note"]["sha256"]
            row["previous_verified_note"]=old["note"]
        if v.get("material_status")=="source_unavailable":
            refs=v["source_refs"]
            for key in ("historical_upload_page","failed_video_detail"):
                ref=refs[key]
                assert checked(ROOT/ref["path"])=={"path":relative(ROOT/ref["path"]),"sha256":ref["sha256"]}
            row.update(status="source_unavailable",source_refs=refs,absence=v)
            recovery=folder/"historical_source_materials.json"
            if recovery.is_file():
                history=read(recovery)
                assert history["bvid"]==b and history["published_at"]==posted
                row["historical_materials"]=checked(recovery)
                cover=history.get("original_cover")
                if cover:
                    row["archived_cover"]=checked(ROOT/cover["path"])
                    assert row["archived_cover"]["sha256"]==cover["sha256"]
            rows.append(row)
            continue
        if v.get("source_refs"):
            row["source_refs"]=v["source_refs"]
            row["member_only"]=v.get("member_only")
            row["source_records"]=native_register(row)
        if tracks:
            row["status"]="tracks"
            row["playback"]=[relative(p["playback_path"]) for p in tracks["parts"]]
        if media:
            row.update(status="materials",media_manifest=relative(folder/"media.json"))
            reading=transcript_reading(row,folder,media)
            if reading:row["transcript_reading"]=reading
            row["platform_transcripts"]=[relative(p) for a in media["parts"]
                                         if (p:=Path(a["stage"])/"transcript.json").is_file()]
            if any((folder/"review").glob("p*/chunk_*_platform.json")):row["status"]="first_pass"
            if (folder/"local_asr.json").exists() or any(folder.glob("parts/*/local_asr.json")):row["status"]="audio_review"
            if not (folder/"validation_month.json").exists():
                draft=first_pass(row,folder,media)
                if draft:row["first_pass_note"]=draft
        if (folder/"validation_month.json").exists():
            try:
                claims.extend(verify_note(row,folder,media))
            except Exception as exc:
                row["status"]="error";row["error"]=f"{type(exc).__name__}: {exc}"
                issues.append(dict(bvid=b,detail=row["error"]))
        if (folder/"local_asr.json").exists():row["asr_path"]=relative(folder/"local_asr.json")
        rows.append(row)
    assert len({r["bvid"] for r in rows})==len(rows) and len(set(c["claim_id"] for c in claims))==len(claims)
    rows.sort(key=lambda r:(r["published_at"] or r["dynamic_published_at"] or "",r["bvid"]))
    counts=Counter(r["status"] for r in rows);owners=defaultdict(list)
    for r in rows:owners[r["uid"]].append(r)
    verified=counts["verified"]
    audits={name:BASE/f"{name}_verification.json" for name in ("media","asr","review")}
    available=[r for r in rows if r["status"]!="source_unavailable"]
    retained_ids={r["bvid"] for r in available}
    materials_ready=False
    if closed and audits["media"].is_file() and audits["asr"].is_file():
        media_audit=read(audits["media"]);audio_audit=read(audits["asr"])
        materials_ready=(media_audit["verified"] and not media_audit["missing"] and audio_audit["complete"]
                         and not audio_audit["errors"] and not audio_audit["pending"]
                         and {q["bvid"] for q in media_audit["videos"]}==retained_ids
                         and {q["bvid"] for q in audio_audit["tracks"]}==retained_ids)
    finalized=closed and verified==len(available) and not issues and all(f.exists() for f in audits.values())
    if finalized:
        media,asr,review=[read(audits[name]) for name in ("media","asr","review")]
        ids={r["bvid"] for r in available}
        audio_hashes={(r["bvid"],p["page"]):p["local_asr"]["sha256"] for r in available for p in r["parts"]}
        finalized=(media["verified"] and media["read_back_media_and_grid_hashes"] and not media["missing"]
                  and ids=={v["bvid"] for v in media["videos"]}
                  and asr["complete"] and not asr["errors"] and not asr["pending"]
                  and audio_hashes=={(v["bvid"],v["page"]):v["local_asr_sha256"] for v in asr["tracks"]}
                  and not review["errors"] and ids==set(review["items"])
                  and all(review["items"][r["bvid"]]["note_sha256"]==r["note"]["sha256"]
                          and review["items"][r["bvid"]]["refs_sha256"]==r["evidence"]["sha256"] for r in available))
    complete=finalized and len(available)==len(rows)
    stamp=datetime.now(TZ).isoformat(timespec="seconds")
    period=(f"首发范围为北京时间 {START:%Y-%m-%d %H:%M:%S} 至 {cutoff:%Y-%m-%d %H:%M:%S} 前。"
            if cutoff else "正在核对投稿清单，采集截止时间待定。")
    note_lines=[f"# {START.year} 年 {START.month} 月 B 站视频","",period,"","北京时间 "+stamp[:10]+" "+stamp[11:19]+" 更新。"+
               f"共登记 {len(rows)} 个 BV，按 B 站片长合计 {duration(sum(r['duration_seconds'] or 0 for r in rows))}。"
               +f"已核验 {verified} 篇本月笔记，逐项证据 {len(claims)} 条。",""]
    if materials_ready and len(available)<len(rows):
        note_lines.extend([f"{len(available)} 条可取得视频已保存完整音画及分时转写。另有 {len(rows)-len(available)} 条已发布的视频目前仅有历史材料。",""])
    comments=OUT.parent/("comments_"+RANGE)
    comment_index=(" · "+link("逐视频高赞评论",comments/"README.md")) if (comments/"README.md").is_file() else ""
    note_lines += [
               link("视频及证据清单",OUT/"manifest.json")+" · "+link("逐条观点与画面证据 JSONL",OUT/"claims.jsonl")+
               (" · "+link("同期文字库",OUT.parent/("text_"+RANGE)/"README.md") if (OUT.parent/("text_"+RANGE)/"README.md").is_file() else "")+comment_index,"",
               "| UP 主 | 视频 | 终稿 | 时长 |","|---|---:|---:|---:|"]
    for u,name in NAMES.items():
        rr=owners[u];note_lines.append(f"| {name} | {len(rr)} | {sum(r['status']=='verified' for r in rr)} | {duration(sum(r['duration_seconds'] or 0 for r in rr))} |")
    note_lines+=["","按视频首发时间归日。空间通知另留原始时间。笔记按视频中的对象和时段整理观点，逐项证据保留平台字幕、本地音轨转写和截图索引。",""]
    group=None
    for r in rows:
        day=(r["published_at"] or "")[:10] or "首发时间待核"
        if day!=group:
            note_lines+=["","## "+day,"","| 首发 | UP 主 | 视频 | 材料与笔记 | 空间通知 |","|---|---|---|---|---|"];group=day
        title=re.sub(r"\s+"," ",r["title"]).replace("|","／").replace("[","［").replace("]","］")
        materials=([link("笔记",ROOT/r["note"]["path"]),link("证据",ROOT/r["evidence"]["path"])] if r["status"]=="verified" else
                   [link("首轮笔记（待音轨复核）",ROOT/r["first_pass_note"])] if r.get("first_pass_note") else
                   [link("历史投稿记录",ROOT/r["source_refs"]["historical_upload_page"]["path"]),link("原片当前不可取",ROOT/r["source_refs"]["failed_video_detail"]["path"])] if r["status"]=="source_unavailable" else [LABELS[r["status"]]])
        for part in r.get("parts",[]):
            if part.get("speech_review"):
                materials.append(link("未取得可靠口述", ROOT/part["speech_review"]["path"]))
        for i,p in enumerate(r.get("playback",[]),1):materials.append(link("有声视频" if len(r["playback"])==1 else f"有声 P{i}",ROOT/p))
        if r.get("transcript_reading"):materials.append(link("按分钟阅读原始转写",ROOT/r["transcript_reading"]))
        if r.get("previous_verified_note"):
            materials.append(link("前次已核笔记",ROOT/r["previous_verified_note"]["path"]))
        for i,p in enumerate(r.get("platform_transcripts",[]),1):
            materials.append(link("平台字幕" if len(r["platform_transcripts"])==1 else f"平台字幕 {i}",ROOT/p))
        if r.get("asr_path"):materials.append(link("本地转写",ROOT/r["asr_path"]))
        discussion=comments/(r["bvid"]+".md")
        if discussion.is_file():materials.append(link("高赞评论",discussion))
        if r.get("historical_materials"):
            materials.append(link("已找回的历史材料",ROOT/r["historical_materials"]["path"]))
        if r.get("archived_cover"):
            materials.append(link("投稿封面",ROOT/r["archived_cover"]["path"]))
        ts=(r.get("dynamic_published_at") or "")[11:19]
        if r.get("dynamic_id"):ts=f"[{ts}](https://t.bilibili.com/{r['dynamic_id']})"
        note_lines.append(f"| {(r['published_at'] or '')[11:19]} | {r['author']} | [{title}]({r['url']}) | {' · '.join(materials)} | {ts} |")
    write(OUT/"claims.jsonl","".join(json.dumps(c,ensure_ascii=False,separators=(",",":"))+"\n" for c in claims))
    write(OUT/"README.md","\n".join(note_lines)+"\n")
    full_month=bool(cutoff==END and END.month!=START.month)
    audit_refs={k:checked(f) for k,f in audits.items() if f.exists()}
    if finalized and not full_month:
        inventory_ref=frozen_receipt(inventory_ref)
        audit_refs={k:frozen_receipt(ref) for k,ref in audit_refs.items()}
    dump(OUT/"manifest.json",dict(start=START.isoformat(),end_exclusive=cutoff.isoformat() if cutoff else None,
         full_calendar_month=full_month,
         timezone="Asia/Shanghai",updated_at=stamp,inventory_closed=closed,archive_finalized=finalized,complete=complete,inventory_source=inventory_ref,
         counts=dict(counts),available_media_and_asr_verified=materials_ready,total_videos=len(rows),verified_notes=verified,verified_claims=len(claims),
         claims_file=checked(OUT/"claims.jsonl"),audit_files=audit_refs,
         issues=issues,items=rows))
    return dict(total=len(rows),verified=verified,claims=len(claims),complete=complete,archive_finalized=finalized,issues=issues)


def first_pass(row,folder,meta):
    sections=[]
    for part in meta["parts"]:
        stage=Path(part["stage"]);text=stage/"transcript.json"
        if not text.exists():return None
        grid=read(part["grid_manifest"])["grids"]
        packets=sorted((folder/"review"/f"p{part['page']:03d}").glob("chunk_*_platform.json"))
        if not packets:return None
        first=[read(f) for f in packets]
        grid_names=[im["name"] for q in first for im in q["receipt"]["images"]]
        if grid_names!=[g["filename"] for g in grid]:return None
        seen={n for q in first for n in q["receipt"]["platform_indices"]}
        if seen!=set(range(len(read(text)["segments"]))):return None
        for q in first:
            number=q["receipt"]["images"][0]["grid"]
            when=duration(grid[number-1]["frame_timestamps"][0])
            sections.append((part["page"],when,q["markdown"]))
    target=folder/"platform_reading_note.md"
    text=["# "+row["title"],"",f"{row['author']} · 北京时间 {row['published_at']} · [原视频]({row['url']})","",
          "首轮笔记基于全片平台字幕和采样画面。独立音轨复核完成后，月度索引会链接终稿。",""]
    for n,stamp,section in sections:
        if len(sections)>1:text += [f"## P{n} · 从 {stamp} 起",""]
        text += [section.strip(),""]
    raw="\n".join(text)
    if not target.exists() or target.read_text(encoding="utf8")!=raw:write(target,raw)
    return relative(target)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--watch",action="store_true")
    args=parser.parse_args()
    last=None
    while True:
        try:
            # The upstream writers atomically publish a receipt only after a stage finishes.
            signature=tuple((f.stat().st_mtime_ns,f.stat().st_size) for f in
                        sorted([*BASE.glob("media/*/tracks.json"),*BASE.glob("videos/*/media.json"),
                                *BASE.glob("videos/*/validation_month.json"),*BASE.glob("videos/*/local_asr.json"),
                                *BASE.glob("videos/*/review/p*/chunk_*_platform.json"),*BASE.glob("video_inventory_closed.json"),
                                *BASE.glob("*_verification.json")]))
            if signature!=last:
                progress=build()
                print(json.dumps(progress,ensure_ascii=False),flush=True)
                if progress["archive_finalized"]:break
                if not progress["issues"]:last=signature
        except (OSError,ValueError,KeyError,AssertionError) as exc:
            if not args.watch:raise
            print(f"Pending release validation: {type(exc).__name__}: {exc}",flush=True)
        if not args.watch:break
        time.sleep(60)
