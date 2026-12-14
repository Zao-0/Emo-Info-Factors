"""Check the current text snapshot against an earlier observation of the same month."""
from pathlib import Path
from hashlib import sha256
import argparse
import json
from datetime import datetime,timedelta

from .november_sources import read, ref, put, now, ROOT


def evidence(value):
    if not value: return None
    return value["sha256"]


def signature(item):
    fields=("uid","author","dynamic_id","kind","bvid","published_at","dynamic_published_at",
            "question_author","question_published_at","title","subscribers_only","completeness","access_hint")
    return dict(fields={k:item.get(k) for k in fields},body=evidence(item.get("actual_body")),
                question=evidence(item.get("question_body")),attachment=evidence(item.get("platform_attachment")),
                images=[(i.get("role"),i["sha256"]) for i in item["images"]],
                messages=[(m["role"],m["native_id"],m["published_at"],evidence(m["body"]),
                           [i["sha256"] for i in m["images"]]) for m in item.get("messages",[])])


def compare(month, before, after):
    obs=Path(f"data/info_scope_audit/bilibili_{month}/sources/observations")
    previous,latest=obs/before,obs/after
    a,b=read(previous/"window.json"),read(latest/"window.json")
    assert a["start"]==b["start"] and a["end_exclusive"]<=b["end_exclusive"]
    day=datetime.fromisoformat(b["end_exclusive"])-timedelta(microseconds=1)
    batch=Path(f"data/raw_kol/bilibili/batches/text_{month}01_{day:%Y%m%d}")
    status=read(batch/"snapshot_status.json")
    assert status["all_readable_reviewed"] and status["verified"] and status["end_exclusive"]==b["end_exclusive"]
    assert status["output_manifest"]==ref(batch/"manifest.json")
    def load(folder):
        text=read(folder/"text_manifest.json")
        qa=read(folder/"charged_qa/manifest.json")
        return {i["content_id"]:signature(i) for i in text["items"]+qa["items"]}
    old,new=load(previous),load(latest)
    changed={k:[f for f in new[k] if new[k][f]!=old[k][f]] for k in sorted(old.keys() & new.keys()) if new[k]!=old[k]}
    sources=[ref(folder/name) for folder in (previous,latest) for name in ("text_manifest.json","charged_qa/manifest.json")]
    out=dict(checked_at=now(),before_end_exclusive=a["end_exclusive"],after_end_exclusive=b["end_exclusive"],
             added=sorted(new.keys()-old),removed=sorted(old.keys()-new),changed=changed,
             source_manifests=sources,records=status["records"],readable=status["readable"],
             review_claims=status["review_claims"],unique_images=status["unique_images"],
             current_verified_manifest_sha256=status["output_manifest"]["sha256"])
    put(latest/"text_delta.json",out)
    print(json.dumps({k:v for k,v in out.items() if k!="source_manifests"},ensure_ascii=False))


if __name__=="__main__":
    import os
    os.chdir(ROOT)
    p=argparse.ArgumentParser()
    p.add_argument("month");p.add_argument("previous");p.add_argument("current")
    args=p.parse_args()
    compare(args.month,args.previous,args.current)
