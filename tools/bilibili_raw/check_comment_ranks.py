"""Verify the delivered lists, links, attribution, ordering and parent context."""
from collections import defaultdict
from datetime import datetime

from .release_comments import OUT, ROOT, TZ, load_lines
from .monthly_video_release import checked, dump, read, filehash
from .check_kol_snapshot import require, verify_links


def check():
    m=read(OUT/"manifest.json")
    for ref in m["files"]+[m["image_index"],m["inventory"]]:
        if ref:require(checked(ROOT/ref["path"])==ref,ref["path"])
    data={}
    for bv,v in m["videos"].items():
        for field in ("observations","audit"):
            ref=v[field]
            require(ref and checked(ROOT/ref["path"])==ref,(bv,field))
        for r in load_lines(ROOT/v["observations"]["path"]):
            if r.get("invisible"):continue
            if m.get("comment_end_exclusive") and datetime.fromisoformat(r["published_at"])>=datetime.fromisoformat(m["comment_end_exclusive"]):continue
            k=bv,r["rpid"]
            require(k not in data and r["bvid"]==bv,k)
            data[k]=r
    require(len(data)==m["counts"]["observed"],"Observed count")
    for path in OUT.glob("*.md"):verify_links(path)
    linked=set();digests=set();missing=set();comments=set();missing_context=set()
    for filename in ("top10.jsonl","root_top10.jsonl","global_top10.jsonl"):
        expected=defaultdict(list);actual=defaultdict(list)
        def group(r):
            return "*" if filename=="global_top10.jsonl" else r["bvid"]
        for r in data.values():
            if filename=="root_top10.jsonl" and str(r["root_id"] or 0)!="0":continue
            if type(r["likes"]) is int and r["likes"]>=0:expected[group(r)].append(r)
        for r in load_lines(OUT/filename):
            actual[group(r)].append(r)
            key=r["bvid"],r["rpid"]
            comments.add(key)
            orig=data[key]
            for field in ("likes","published_at","observed_at","text","author_id","is_uploader","source_pointer","source"):
                require(r[field]==orig[field],(key,field))
            for label in ("parent","root"):
                ref=r.get(label+"_id")
                if not ref or str(ref)=="0":continue
                ancestor=data.get((r["bvid"],str(ref)))
                if ancestor:
                    require(r[label] and all(r[label][k]==ancestor[k] for k in ("rpid","text","author_id")),key)
                else:
                    require(label in r["missing_context"],key)
                    missing_context.add(key)
            for entry in (r,r.get("parent"),r.get("root")):
                for pic in (entry or {}).get("pictures",[]):
                    archive=pic.get("archive") or {}
                    url=pic["img_src"]
                    if not archive.get("path"):
                        missing.add(url)
                    elif url not in linked:
                        require(filehash(ROOT/archive["path"])==archive["sha256"],"Picture hash mismatch")
                        linked.add(url)
                        digests.add(archive["sha256"])
        require(set(expected)==set(actual),filename)
        for g,pool in expected.items():
            pool.sort(key=lambda r:(-r["likes"],r["published_at_raw"],int(r["rpid"])))
            require([r["rpid"] for r in pool[:10]]==[r["rpid"] for r in actual[g]],(filename,g))
            require(all(r["position"]==i for i,r in enumerate(actual[g],1)),g)
    if m.get("frozen"):
        for ref in m["evidence_files"].values():
            require(checked(ROOT/ref["path"])==ref,ref["path"])
        index=read(ROOT/m["image_index"]["path"])
        for name,ref in index["input_rankings"].items():
            require(filehash(OUT/name)==ref["sha256"],("Image inputs changed",name))
        require(len(digests)==index["unique_originals"],"Image count")
    result=dict(checked_at=datetime.now(TZ).isoformat(timespec="seconds"),manifest=checked(OUT/"manifest.json"),
                lists_match_observed_counts=True,distinct_selected_across_lists=len(comments),
                selected_missing_context=len(missing_context),image_urls_saved=len(linked),
                unique_images_saved=len(digests),image_urls_missing=len(missing))
    dump(OUT/"verification.json",result)
    return result


if __name__=="__main__":
    print(check())
