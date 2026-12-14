"""Cross-check the text and video releases for one shared publication window."""
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
import re

from .monthly_video_release import NAMES, OUT, RANGE, ROOT, START, TZ, checked, dump, filehash, read
from .monthly_note_review import BASE


def lines(path):
    import json
    with path.open(encoding="utf8") as stream:
        return [json.loads(s) for s in stream if s.strip()]


def require(ok, what):
    if not ok:
        raise ValueError(str(what))


def verify_links(path):
    for target in re.findall(r"\]\(<([^>]+)>\)", path.read_text("utf8")):
        local=target.split("#")[0]
        if local and "://" not in local:
            require((path.parent/local).is_file(), (path,local))


def key(item):
    return str(item["uid"]),item["kind"],str(item["content_id"])


def audit():
    text=OUT.parent/("text_"+RANGE)
    tm=read(text/"manifest.json")
    vm=read(OUT/"manifest.json")
    require(vm["archive_finalized"] and not vm["issues"],"Video verification still pending")
    require(tm["start"]==vm["start"]==START.isoformat(),"Start mismatch")
    require(tm["end_exclusive"]==vm["end_exclusive"],"Text and video cutoffs differ")
    end=datetime.fromisoformat(vm["end_exclusive"])
    for name,digest in tm["files"].items():
        require(filehash(text/name)==digest,name)
    for ref in (vm["inventory_source"],vm["claims_file"],*vm["audit_files"].values()):
        require(checked(ROOT/ref["path"])==ref,ref)
    for path in [OUT/"README.md",*text.glob("*.md")]:
        verify_links(path)
    rows=lines(text/"texts.jsonl")
    usable=lines(text/"author_texts.jsonl")
    by_text={key(r):r for r in rows}
    require(len(rows)==len(by_text)==tm["total_records"],"Duplicate or missing texts")
    require({key(r) for r in usable}=={key(r) for r in rows if r["author_text_available"]}
            and len(usable)==tm["with_author_text"],"Author corpus mismatch")
    require(all(r["author_text"].strip() and r.get("review") for r in usable),"Unreviewed author text")
    require(all(r["author_text_available"] or not r.get("author_text") for r in rows),"Restricted answer included")
    videos={v["bvid"]:v for v in vm["items"]}
    require(len(videos)==len(vm["items"])==vm["total_videos"],"Duplicate or missing videos")
    for r in rows+vm["items"]:
        clock=datetime.fromisoformat(r["published_at"])
        require(clock.utcoffset()==timedelta(hours=8) and START<=clock<end and not clock.microsecond,r["published_at"])
        require(NAMES[str(r["uid"])]==r["author"],r["uid"])
        if r.get("kind")=="video_caption" and r["bvid"] in videos:
            v=videos[r["bvid"]]
            require(str(r["dynamic_id"])==str(v["dynamic_id"]) and r["published_at"]==v["dynamic_published_at"],r["bvid"])
    claims=lines(OUT/"claims.jsonl")
    require(len({c["claim_id"] for c in claims})==len(claims)==vm["verified_claims"],"Claim count")
    for c in claims:
        v=videos[c["bvid"]]
        require(c["published_at"]==v["published_at"] and str(c["uid"])==str(v["uid"]),c["claim_id"])
    counts=Counter(c["bvid"] for c in claims)
    for bv,v in videos.items():
        require(v["claims"]==counts[bv],bv)
        if v["status"]!="verified":
            continue
        for name in ("note","evidence","validation","media_validation"):
            require(checked(ROOT/v[name]["path"])==v[name],bv)
        a=v["account_archive"]
        for path in [a["note"],a["record"],a["evidence"],*a["transcripts"],*v["source_records"].values()]:
            require((ROOT/path).is_file(),path)
        require(read(ROOT/a["evidence"])["source_note"]==v["note"],bv)
        source=read(ROOT/v["source_refs"]["video_detail"]["path"])["response"]["data"]
        require(source["bvid"]==bv and str(source["owner"]["mid"])==str(v["uid"]) and
                datetime.fromtimestamp(int(source["pubdate"]),TZ).isoformat()==v["published_at"],bv)
    prev=START-timedelta(days=1)
    suffix=prev.strftime("%Y%m01_%Y%m%d")
    old_text=OUT.parent/("text_"+suffix)/"texts.jsonl"
    old_video=OUT.parent/("video_"+suffix)/"manifest.json"
    if old_text.exists():
        require(not set(by_text).intersection(key(r) for r in lines(old_text)),"Prior-month text overlap")
    if old_video.exists():
        require(not set(videos).intersection(v["bvid"] for v in read(old_video)["items"]),"Prior-month video overlap")
    result=dict(checked_at=datetime.now(TZ).isoformat(timespec="seconds"),start=vm["start"],end_exclusive=vm["end_exclusive"],
                text_manifest=checked(text/"manifest.json"),video_manifest=checked(OUT/"manifest.json"),
                previous_text_checked=old_text.exists(),previous_video_checked=old_video.exists(),
                texts=len(rows),usable_texts=len(usable),restricted=len(rows)-len(usable),
                videos=len(videos),verified_notes=vm["verified_notes"],claims=len(claims))
    dump(BASE/("release_check_"+RANGE+".json"),result)
    return result


if __name__=="__main__":
    print(audit())
