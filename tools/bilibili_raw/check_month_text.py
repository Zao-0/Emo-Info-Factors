"""Cross-check monthly text release clocks, account archive revisions and earlier captures."""
import argparse
from collections import Counter, defaultdict
from pathlib import Path
from hashlib import sha256
from datetime import datetime,timedelta
import json
import os

from . import november_sources as source


def run(month, require_reviews=False):
    os.chdir(source.ROOT)
    base=Path(f"data/info_scope_audit/bilibili_{month}/sources")
    src=source.read(base/"text_manifest.json")
    qa=source.read(base/"qa_manifest.json")
    inv=source.read(base/"inventory.json")
    start,end=src["start"],src["end_exclusive"]
    until=(datetime.fromisoformat(end)-timedelta(microseconds=1)).strftime("%Y%m%d")
    out=Path(f"data/raw_kol/bilibili/batches/text_{month}01_{until}")
    m=source.read(out/"manifest.json")
    events=[json.loads(r) for r in (out/"texts.jsonl").read_bytes().splitlines()]
    assert all(sha256((out/path).read_bytes()).hexdigest()==h for path,h in m["files"].items())
    assert len(events)==len({r["content_id"] for r in events})==m["total_records"]
    assert set(m["accounts"])==set(source.ACCOUNTS)
    assert m["start"]==inv["start"]==start and m["end_exclusive"]==inv["end_exclusive"]==end
    assert sum(m["daily"].values())==len(events)
    assert all(start<=v["published_at"]<end for v in events)
    assert all(t>=end for group in m["coverage_checked_at"].values() for t in group.values())
    text_path,qa_path=map(Path,m["source_manifests"])
    inv_path=text_path.parent/"inventory.json"
    assert source.read(text_path)==src and source.read(qa_path)==qa and source.read(inv_path)==inv
    official={}
    for r in src["items"]:
        uid,cid=r["uid"],r["dynamic_id"]
        api=source.ApiClient(source.COOKIE,text_path.parent/"detail_recheck"/uid,uid)
        key="detail_"+cid
        env=api.get(key,"/x/polymer/web-dynamic/v1/detail",{"id":cid,"features":"itemOpusStyle"})
        item=env["response"]["data"]["item"]
        owner=item["modules"]["module_author"]
        assert item["id_str"]==cid and str(owner["mid"])==uid
        assert source.timestamp(owner["pub_ts"])==r["published_at"]
        official[cid]=source.ref(text_path.parent/"detail_recheck"/uid/"responses"/(key+".json"))
    by_uid=defaultdict(set)
    for r in inv["items"]:by_uid[r["uid"]].add(r["dynamic_id"])
    archive_revisions=[]
    for uid in source.ACCOUNTS:
        master=Path("data/raw_kol/bilibili")/uid
        for p in master.glob("dynamics/*/content/*/record.json"):
            v=source.read(p)
            pub=v["metadata"].get("published_at") or ""
            if not start<=pub<end:continue
            cid=p.parents[2].name
            assert cid in by_uid[uid],("known account content absent from current feed",cid,uid)
            if cid in official:
                body=p.parent/"original.txt"
                assert body.is_file()
                archive_revisions.append(dict(dynamic_id=cid,published_at=pub,record=source.ref(p),body=source.ref(body)))
    q_by_id={v["qa_id"]:v for v in qa["items"]}
    prior_answers=[]
    for earlier in Path("data/info_scope_audit").glob("bilibili_*/sources/qa_manifest.json"):
        if earlier==base/"qa_manifest.json":continue
        v=source.read(earlier)
        for old in v["items"]+v.get("corrections_oct31",[]):
            if not start<=old["published_at"]<end:continue
            cur=q_by_id[old["qa_id"]]
            assert cur["published_at"]==old["published_at"]
            if old["actual_body"]:assert cur["actual_body"]["sha256"]==old["actual_body"]["sha256"]
            prior_answers.append(dict(qa_id=old["qa_id"],previous_manifest=source.ref(earlier),body=old["actual_body"]))
    for earlier in Path("data/raw_kol/bilibili/batches").glob("daily_*/manifest.json"):
        for old in source.read(earlier).get("items",[]):
            if old.get("kind")!="charged_qa" or not start<=old["published_at"]<end:continue
            cur=q_by_id[str(old["qa_id"])]
            assert cur["published_at"]==old["published_at"]
            if old.get("answer"):assert cur["actual_body"]["sha256"]==old["answer"]["sha256"]
            prior_answers.append(dict(qa_id=old["qa_id"],previous_manifest=source.ref(earlier),body=old.get("answer")))
    for v in src["accounts"]:
        assert v["lower_bound"]<start or v["exhausted"]
    for v in qa["accounts"]:
        assert v["boundary"] in ("empty_visible_list_no_cursor","exhausted") or v["earliest_answer_examined"]<start
    assert all(i.get("ocr_path") for r in events for i in r["images"])
    readable=[v for v in events if v["author_text_available"]]
    assert readable==[json.loads(r) for r in (out/"author_texts.jsonl").read_bytes().splitlines()]
    assert len(readable)==m["with_author_text"]
    assert set(q_by_id)=={v["qa_id"] for v in events if v["kind"]=="charged_qa"}
    assert set(official)==({v["dynamic_id"] for v in events if v["dynamic_id"]} |
                           {a["dynamic_id"] for v in events for a in v.get("notices",[])})
    reviewed=[v for v in readable if v.get("review")]
    assert len(reviewed)==m["reviewed_records"]
    if require_reviews:
        assert len(reviewed)==len(readable),"Readable items still need review"
    for row in reviewed:
        note=row.get("review_evidence")
        if note:
            assert source.ref(Path(note["path"]))==note
        assert row["review"]["claims"] and row["review"]["summary"].strip()
        assert all(c["body_quote"] and c["body_quote"] in row["author_text"] for c in row["review"]["claims"])
    images={i["source"]["sha256"]:i for r in events for i in r["images"]}
    assert len(images)==m["unique_images_with_ocr"]
    assert all(source.read(Path(i["ocr_path"]))["image_sha256"]==digest for digest,i in images.items())
    receipt=dict(verified=True,start=start,end_exclusive=end,checked_at=source.now(),coverage="visible_space_and_account_entitled_QA",
                 source_manifests=[source.ref(f) for f in (inv_path,text_path,qa_path)],
                 output_manifest=source.ref(out/"manifest.json"),records=len(events),readable=m["with_author_text"],
                 missing_reasons=dict(Counter(v["completeness"] for v in events if not v["author_text_available"])),
                 independently_checked_space_detail_clocks=official,stored_account_revisions=archive_revisions,
                 previous_month_or_day_answers=prior_answers)
    receipt["month_end_verified"]=m["month_end_verified"]
    receipt.update(reviewed_records=len(reviewed),review_claims=m["review_claims"],
                   all_readable_reviewed=len(reviewed)==len(readable),checked_answer_clocks=len(q_by_id),
                   unique_images=len(images),images_without_detected_text=sum(not i.get("ocr_lines") for i in images.values()))
    source.put(out/("month_close_status.json" if m["month_end_verified"] else "snapshot_status.json"),receipt)
    print(m["total_records"],m["with_author_text"],len(official),len(archive_revisions),len(prior_answers),flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("month")
    parser.add_argument("--require-reviews",action="store_true")
    args=parser.parse_args()
    run(args.month,args.require_reviews)
