"""Replay newly received social utterances after v8 as evidence-backed opinion candidates."""
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re

import pandas as pd

from tools.info_factor_demo import monthly_emotion as emo
from tools.info_factor_demo.monthly_single import FINAL as V8
from tools.info_factor_demo.review_emotion import Review, SURVIVAL
from workspace_paths import PROJECT_ROOT


ROOT=PROJECT_ROOT
OUT=ROOT/"data/info_scope_audit/structured_20261126_20261127/emotion"
DAYS=["2026-11-26","2026-11-27"]
START=emo.stamp("2026-11-25T12:00:00+08:00")
END=emo.stamp("2026-11-27T12:00:00+08:00")
CUT=emo.stamp("2026-11-26T12:00:00+08:00")
STAMP_FIELD=re.compile(rb'(?m)^  "available_at":\s*"([^"]+)"')


def receipt(item):
    path,ep=item
    with path.open("rb") as f:
        head=f.read(8192)
        m=STAMP_FIELD.search(head)
        received=emo.stamp(m[1].decode()) if m else emo.stamp(json.loads(head+f.read())["available_at"])
    return received,path,ep


def pages():
    base=ROOT/"data/raw_retail/cnopendata"
    paths={}
    old=pd.read_parquet(V8/"monthly_emotion_pages.parquet",columns=["source_path","raw_available_at","endpoint"])
    old_clocks={r.source_path:emo.stamp(r.raw_available_at) for r in old.itertuples()}
    for folder in sorted(base.glob("sentiment-*")):
        path=folder/"result.json"
        if not path.is_file():
            path=folder/"checkpoint.json"
        if not path.is_file():
            continue
        m=json.loads(path.read_bytes())
        if emo.stamp(m["updated_at_utc"])<START:
            continue
        for key,q in m.get("queries",{}).items():
            if q.get("endpoint") not in emo.PLATFORM or not q.get("response"):
                continue
            source=folder/"queries"/key/"responses"/Path(q["response"]).name
            rel=source.relative_to(ROOT).as_posix()
            if rel in old_clocks and not START<=old_clocks[rel]<END:
                continue
            paths[source]=q["endpoint"]
    for source in base.glob("*/responses/*.json"):
        env=json.loads(source.read_bytes())
        if env.get("endpoint") in emo.PLATFORM and env.get("application_status")=="api_success":
            paths[source]=env["endpoint"]
    with ThreadPoolExecutor(4) as pool:
        return sorted((t,p,e) for t,p,e in pool.map(receipt,paths.items()) if START<=t<END)


def run():
    OUT.mkdir(parents=True,exist_ok=True)
    names=pd.read_parquet(ROOT/"data/market_history/research_20261026_20261127/universe/expected_stock_days.parquet")
    catalog=pd.read_parquet(V8/"noon_roster_catalog.parquet")
    targets={d:emo.Targets(catalog,emo.BASE,names[names.trade_date.eq(d)]) for d in DAYS}
    review=Review(V8,single_scope=True)
    for day in DAYS:
        review.shared_names[day]=review.shared_names["2026-11-25"]
    excluded=set(json.loads((ROOT/"config/info_factor_demo_emo.json").read_bytes())["review_exclusions"])
    frozen=pd.read_parquet(V8/"monthly_emotion_evidence.parquet",columns=["document_id","scope_type","target_key","metric","excerpt"])
    old={tuple(r) for r in frozen.itertuples(index=False,name=None)}
    stats=defaultdict(Counter)
    files,decisions,opinions=[],[],[]
    seen=set()
    for received,path,ep in pages():
        rel=path.relative_to(ROOT).as_posix()
        blob=path.read_bytes()
        env=json.loads(blob)
        if env["application_status"]!="api_success" or env["endpoint"]!=ep or received!=emo.stamp(env["available_at"]):
            raise ValueError(rel)
        data=env["payload"]["data"]
        files.append(dict(source_path=rel,endpoint=ep,available_at=received.isoformat(),rows=len(data),sha256=sha256(blob).hexdigest()))
        reportday=DAYS[int(received>=CUT)]
        sums=stats[reportday,ep]
        sums["pages"]+=1
        sums["rows"]+=len(data)
        for i,r in enumerate(data):
            if not r.get(emo.ID[ep]) or not r.get(emo.STAMP[ep]):
                sums["missing_id_or_time"]+=1
                continue
            pub=emo.stamp(r[emo.STAMP[ep]])
            effective=max(pub,received)
            if effective>=END:
                sums["after_window"]+=1
                continue
            day=DAYS[int(effective>=CUT)]
            author=r.get(emo.AUTHOR[ep])
            doc=f"{emo.PLATFORM[ep]}:{ep}:{r[emo.ID[ep]]}"
            title,body=(str(r.get(k) or "") for k in ("title","content"))
            # Engagement-only observations do not create new speech revisions.
            revision=emo.uid(doc,author,title,body,r.get("retweet_from"),r.get("bar_code"),r.get("stock_code"),r[emo.STAMP[ep]])
            if revision in seen:
                sums["repeated_content_revision"]+=1
                continue
            seen.add(revision)
            picked=[]
            if not (title.strip() or body.strip()):
                status="no_text"
            elif not author or r.get("retweet_from") or doc in excluded or "模拟组合" in title+body:
                status="attribution_or_review_exclusion"
            elif not (emo.TOKEN.search(title) or emo.TOKEN.search(body) or SURVIVAL.search(title+body)):
                status="no_supported_expression_pattern"
            else:
                a,b=emo.clean_text(title),emo.clean_text(body)
                text=b if not a or a in b else (a+"。"+b).strip("。")
                picked=review.resolve(emo.statements(text,targets[day]),text,targets[day],doc,rel,i,day)
                status="no_supported_targeted_statement"
            n=0
            for metric,score,quote,(kind,key,basis,label) in picked:
                prefix="COMMUNITY" if ep=="xueqiu_posts" else "RETAIL"
                native_metric=prefix+"_"+metric
                if (doc,kind,key,native_metric,quote) in old:
                    if n==0:
                        status="already_in_v8"
                    continue
                offset=text.find(quote)
                if offset<0:
                    raise ValueError("Quoted span missing in "+doc)
                polarity=("positive" if score>0 else "negative" if score<0 else "neutral") if metric=="STANCE" else None
                target_status="unresolved" if kind in {"unqualified_theme","ambiguous","unknown"} else "identified"
                opinions.append(dict(record_id=emo.uid(revision,kind,key,metric,quote),type="retail_opinion_candidate",
                    trade_date=day,document_id=doc,content_revision=revision,author_id=str(author),speaker="author",
                    platform=emo.PLATFORM[ep],scope_type=kind,target_key=key,printed_target=label,target_status=target_status,
                    identity_basis=basis,investment_stance=polarity,source_metric=native_metric,source_score=score,
                    published_at=pub.isoformat(),first_receipt_used=received.isoformat(),input_available_at=effective.isoformat(),
                    source_path=rel,row_index=i,evidence=quote,cleaned_span_start=offset,cleaned_span_end=offset+len(quote),
                    method=review.method(doc,kind,key,quote),stock_id=(targets[day].all_stock.get(key) if kind=="self" else None)))
                n+=1
            if n:
                status="has_extracted_statement"
            decisions.append((day,ep,doc,revision,rel,i,pub.isoformat(),received.isoformat(),status,n))
    docs=pd.DataFrame(decisions,columns=["trade_date","endpoint","document_id","content_revision","source_path","row_index",
                                        "published_at","received_at","result","candidate_records"])
    result=pd.DataFrame(opinions).drop_duplicates("record_id")
    assert result.record_id.is_unique and docs.content_revision.is_unique
    result.to_parquet(OUT/"opinion_candidates.parquet",index=False,compression="zstd")
    docs.to_parquet(OUT/"document_dispositions.parquet",index=False,compression="zstd")
    pd.DataFrame(files).to_parquet(OUT/"source_pages.parquet",index=False,compression="zstd")
    daily=[]
    for d in DAYS:
        for ep,platform in emo.PLATFORM.items():
            pool=docs[(docs.trade_date==d)&(docs.endpoint==ep)]
            facts=result[(result.trade_date==d)&(result.document_id.str.startswith(f"{platform}:{ep}:"))]
            resolved=facts[facts.target_status.eq("identified")]
            daily.append(dict(day=d,endpoint=ep,**dict(stats[d,ep]),unique_ids=pool.document_id.nunique(),
                unique_revisions=len(pool),statement_documents=facts.document_id.nunique(),statements=len(facts),
                resolved_documents=resolved.document_id.nunique(),resolved_statements=len(resolved),
                dispositions=pool.result.value_counts().to_dict()))
    manifest=dict(frozen_at=datetime.now(timezone.utc).isoformat(),windows=["2026-11-25 12:00","2026-11-26 12:00","2026-11-27 12:00"],
            source_clock="max(published_at, receipt); upper bound exclusive; retrospective extraction",
            scope="new community/forum receipts; KOL and any rolling factor carry handled separately",
            evidence_offsets="characters in cleaned title/body per v8; original response path and zero-based row retained",
            type="evidence-backed candidate; no formal retail_opinion semantic contract or score for unassessed axes",
            group_membership="v8 scope identifiers used only for naming; no extrapolation to stock constituents",
            daily=daily,distinct_documents=docs.document_id.nunique(),unique_content_revisions=len(docs),statements=len(result),
            statement_documents=result.document_id.nunique(),resolved_statement_documents=result[result.target_status.eq("identified")].document_id.nunique())
    (OUT/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf8")
    print(manifest["distinct_documents"],manifest["statements"],manifest["statement_documents"])


if __name__=="__main__":
    run()
