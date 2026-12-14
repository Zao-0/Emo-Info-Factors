"""Audit immutable social response records and Bilibili archives without network access."""
from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from tools.info_factor_demo.emotions import ID, STAMP, AUTHOR, clean_text
from workspace_paths import PROJECT_ROOT


ROOT=PROJECT_ROOT
BASE=ROOT/"data/raw_retail/cnopendata"
OUT=ROOT/"data/info_scope_audit/raw_inventory_20261130"
LOCAL=timezone(timedelta(hours=8))
WINDOWS={"2026-11-26":("2026-11-25T12:00:00+08:00","2026-11-26T12:00:00+08:00"),
         "2026-11-27":("2026-11-26T12:00:00+08:00","2026-11-27T12:00:00+08:00")}


def epoch(value):
    if not value: return None
    if isinstance(value,(float,int)): return int(value)
    return int(datetime.fromisoformat(value.replace("Z","+00:00")).timestamp()*1000)


def local(value):
    return datetime.fromtimestamp(value/1000,LOCAL).isoformat(timespec="milliseconds") if value is not None else None


def get_pages():
    paths=set()
    runs={}
    for directory in sorted(BASE.iterdir()):
        if not directory.is_dir() or directory.name=="normalized": continue
        manifest=directory/"result.json"
        if not manifest.exists(): manifest=directory/"checkpoint.json"
        if manifest.exists():
            data=json.loads(manifest.read_bytes())
            for key,query in data.get("queries",{}).items():
                if not query.get("response") or query.get("endpoint") not in ID: continue
                paths.add(directory/"queries"/key/"responses"/Path(query["response"]).name)
            runs[directory.name]=dict(manifest=manifest.name,status=data.get("status"),updated_at=data.get("updated_at_utc"))
        paths.update(directory.glob("responses/*.json"))
        if directory.name=="probes": paths.update(directory.rglob("responses/*.json"))
    return sorted(paths),runs


def has_text(value):
    if not value or not isinstance(value,str): return False
    return bool(clean_text(value)) if "<" in value or "&" in value else bool(value.strip())


def parse_chunk(args):
    index,paths,out=args
    fields={k:[] for k in ("ep","id","pub","arr","text","main")}
    meta=[]
    for path in paths:
        env=json.loads(path.read_bytes())
        ep=env.get("endpoint")
        rows=(env.get("payload") or {}).get("data") if isinstance(env.get("payload"),dict) else None
        if ep not in ID or env.get("application_status")!="api_success" or not isinstance(rows,list):
            meta.append((ep or "unknown",0,0,0)); continue
        receipt=epoch(env["available_at"])
        with_id=0
        for row in rows:
            id_value=row.get(ID[ep])
            if not id_value: continue
            with_id+=1
            text=has_text(row.get("content")) or has_text(row.get("title"))
            pub=epoch(row.get(STAMP[ep]))
            fields["ep"].append(ep)
            fields["id"].append(int(id_value));fields["pub"].append(pub);fields["arr"].append(receipt)
            fields["text"].append(text)
            fields["main"].append(bool(text and pub is not None and row.get(AUTHOR[ep]) and not row.get("retweet_from")))
        if env.get("record_count") not in (None,len(rows)): raise ValueError(path)
        meta.append((ep,1,len(rows),len(rows)-with_id))
    schema=pa.schema([("ep",pa.string()),("id",pa.uint64()),("pub",pa.int64()),("arr",pa.int64()),("text",pa.bool_()),("main",pa.bool_())])
    pq.write_table(pa.Table.from_pydict(fields,schema=schema),Path(out)/f"{index:04d}.parquet",compression="snappy")
    return meta


def summaries(tmp,meta):
    with duckdb.connect(str(tmp/"unique.duckdb")) as conn:
        conn.execute("SET threads=4")
        conn.execute("SET memory_limit='2GB'")
        conn.execute("CREATE VIEW raw AS SELECT * FROM read_parquet('"+(tmp/"*.parquet").as_posix()+"')")
        cols=["min(greatest(pub,arr)) filter(where main) AS first_eligible_time"]
        for day,(start,stop) in WINDOWS.items():
            first,last=epoch(start),epoch(stop); tag=day[-2:]
            cols.extend([f"bool_or(pub>={first} and pub<{last} and text) AS pub{tag}",
                         f"bool_or(pub>={first} and pub<{last} and text and arr<{last}) AS ontime{tag}"])
        conn.execute("""create table ids as select ep,id,min(pub) pmin,max(pub) pmax,min(arr) rmin,max(arr) rmax,
                     bool_or(text) hastext,bool_or(main) hasmain,count(*) n,"""+",".join(cols)+" from raw group by ep,id")
        results={}
        for ep in ID:
            pp=[m for m in meta if m[0]==ep]
            n,nt,nm,lo,hi,rl,rh=conn.execute("select count(*),count(*) filter(where hastext),count(*) filter(where hasmain),min(pmin),max(pmax),min(rmin),max(rmax) from ids where ep=?",[ep]).fetchone()
            win={}
            for day,(start,stop) in WINDOWS.items():
                tag=day[-2:]
                pub,ontime,meas=conn.execute(f"""select count(*) filter(where pub{tag}),count(*) filter(where ontime{tag}),
                  count(*) filter(where first_eligible_time>=? and first_eligible_time<?) from ids where ep=?""",[epoch(start),epoch(stop),ep]).fetchone()
                win[day]=dict(text_ids_published_in_window=pub,those_received_by_cutoff=ontime,main_ids_first_available_in_window=meas)
            results[ep]=dict(success_pages=sum(x[1] for x in pp),raw_rows=sum(x[2] for x in pp),rows_without_id=sum(x[3] for x in pp),
                            unique_ids=n,unique_nonempty_text_ids=nt,unique_eligible_metadata_original_ids=nm,first_published=local(lo),last_published=local(hi),
                            first_received=local(rl),last_received=local(rh),windows=win)
        return results


def archive_context():
    bili=ROOT/"data/raw_kol/bilibili"
    kind={}
    refs=set()
    videos=set()
    authors=set()
    for name in ("dynamics","videos"):
        ids,texts,clocks,received=set(),set(),[],[]
        versions=0
        for path in bili.glob(f"[0-9]*/{name}/*/content/*/record.json"):
            rec=json.loads(path.read_bytes()); ident=rec["content_id"]
            ids.add(ident);versions+=1;meta=rec["metadata"]
            authors.add(str(meta["author_uid"]))
            if name=="dynamics" and meta.get("referenced_video_id"):refs.add(meta["referenced_video_id"])
            if name=="videos":videos.add(ident)
            if path.with_name("original.txt").read_text(encoding="utf8").strip():texts.add(ident)
            clocks.append(meta["published_at"]);received.append(rec["available_at"])
        kind[name]=dict(unique_ids=len(ids),revisions=versions,nonempty_original_text_ids=len(texts),
                        first_published=min(clocks),last_published=max(clocks),first_received=min(received),last_received=max(received))
    comments={}
    for path in bili.glob("[0-9]*/*/*/comments/*/*.json"):
        rec=json.loads(path.read_bytes())
        ident=rec["comment_id"];comments[ident]=comments.get(ident,False) or bool((rec.get("text") or "").strip())
    trans=defaultdict(set)
    for path in bili.glob("[0-9]*/videos/*/notes/*/transcript.json"):
        value=json.loads(path.read_bytes())
        if (value.get("full_text") or "").strip():trans[path.parents[2].name].add(sha256(value["full_text"].encode()).hexdigest())
    kind.update(authors=len(authors),dynamics_linked_unique_videos=len(refs&videos),
                unique_video_or_dynamic_items=kind["dynamics"]["unique_ids"]+len(videos)-len(refs&videos),
                text_nonempty_sampled_comments=sum(comments.values()),sampled_comment_ids=len(comments),
                video_ids_with_nonempty_note_transcript=len(trans),transcribed_video_ids=sorted(trans),
                caveat="Videos frequently have a corresponding publication dynamic. Original video text is the description; transcripts are counted by video ID and model runs are not additional videos. Sampled comments are a separate speaker layer.")
    v8=next((ROOT/"data/info_factors").glob("*single_scope_v8"))
    with duckdb.connect() as con:
        for name in ("evidence","observations","pages"):
            con.read_parquet(str(v8/f"monthly_emotion_{name}.parquet")).create_view(name)
        per_platform=con.execute("SELECT platform,count(*),count(DISTINCT document_id) FROM evidence GROUP BY platform").fetchall()
        counts=con.execute("""SELECT (SELECT count(*) FROM evidence),(SELECT count(distinct document_id) FROM evidence),
                          (SELECT count(*) FROM observations),(SELECT count(*) FROM observations WHERE status='mapped'),
                          (SELECT count(distinct document_id) FROM evidence WHERE evidence_id IN
                          (SELECT unnest(evidence_ids) FROM observations WHERE status='mapped')),
                          (SELECT count(*) FROM pages),(SELECT sum(rows) FROM pages WHERE NOT excluded_late)""").fetchone()
        review_source=con.execute("select distinct platform from evidence where starts_with(metric,'PROFESSIONAL_')").fetchall()
    stats=dict(zip(("expression_evidence","unique_evidence_docs","scope_indicators","mapped_scope_indicators","unique_stock_mapped_docs",
                    "archived_page_refs","rows_of_nonlate_page_refs"),counts))
    stats["sources"]={k:{"evidence":int(n),"unique_docs":int(d)} for k,n,d in per_platform}
    stats["professional_evidence_platforms"]=[s for s, in review_source]
    return dict(bilibili=kind,v8=stats)


def totals(res):
    keys=("success_pages","raw_rows","unique_ids","unique_nonempty_text_ids","unique_eligible_metadata_original_ids")
    return {**{k:sum(x[k] for x in res.values()) for k in keys},
            "windows":{day:{k:sum(x["windows"][day][k] for x in res.values())
                            for k in next(iter(res.values()))["windows"][day]} for day in WINDOWS}}


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    frozen=OUT/"emotion_page_snapshot.json"
    if frozen.exists():
        inventory=json.loads(frozen.read_bytes()); paths=[BASE/p for p in inventory["pages"]]
    else:
        paths,runs=get_pages()
        inventory=dict(captured_at=datetime.now(LOCAL).isoformat(),runs=runs,pages=[p.relative_to(BASE).as_posix() for p in paths])
        frozen.write_text(json.dumps(inventory,ensure_ascii=False),encoding="utf8")
    print(f"Frozen {len(paths)} response paths",flush=True)
    with TemporaryDirectory(dir=ROOT/"TEMP") as work:
        groups=[(i//64,paths[i:i+64],work) for i in range(0,len(paths),64)]
        meta=[]
        with ProcessPoolExecutor(max_workers=5) as pool:
            for i,sub in enumerate(pool.map(parse_chunk,groups),1):
                meta.extend(sub)
                if i%35==0:print(f"{i}/{len(groups)} page batches",flush=True)
        res=summaries(Path(work),meta)
    data=dict(captured_at=inventory["captured_at"],raw_retail=res,retail_totals=totals(res),
              definitions={"raw_rows":"Provider rows across successful archived query receipts and standalone pilot receipts; repeat observations included.",
                           "unique_ids":"Distinct native ID per endpoint, across runs and pages.",
                           "unique_nonempty_text_ids":"At least one title or body remains after stripping markup. Duplicate messages with different IDs remain separate.",
                           "unique_eligible_metadata_original_ids":"Text, author and publication time present, not platform-marked retweet. Sentiment and subject still require semantic extraction.",
                           "windows":"Shanghai previous noon inclusive to trading noon exclusive. On-time counts use publication plus actual receipt; later November 30 backfills count only for publication totals.",
                           "run_scope":"One result.json or immutable response paths from a live checkpoint per collection plus standalone archived probes; normalized outputs are mirrors, not new observations."},
              frozen_pages=len(paths),snapshot_sha256=sha256(frozen.read_bytes()).hexdigest(),
              unfinished_runs={k:v for k,v in inventory["runs"].items() if v["manifest"]=="checkpoint.json"})
    target=OUT/"emotion_inventory.json"
    data.update(archive_context())
    target.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf8")
    print(json.dumps(res,ensure_ascii=False),flush=True)


if __name__=="__main__":
    main()
