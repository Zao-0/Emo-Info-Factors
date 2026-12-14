"""Apply v8 source-clock news rules to the next two research windows, preserving native evidence."""
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
import json

import pandas as pd

from tools.info_factor_demo import carry_news, monthly_news as rules, news_publication as pub
from tools.info_factor_demo import policy_candidates, review_news_relations, review_news_scopes
from tools.info_factor_demo.monthly_replay import BASE
from tools.info_factor_demo.monthly_single import FINAL as V8
from workspace_paths import PROJECT_ROOT


DAYS = ["2026-11-26", "2026-11-27"]
OUT = PROJECT_ROOT / "data/info_scope_audit/structured_20261126_20261127/news"
UNIVERSE = PROJECT_ROOT / "data/market_history/research_20261026_20261127/universe/expected_stock_days.parquet"


class NativeTargets(pub.PublicationTargets):
    """Use the last verified dictionary for a named scope, keep period recipient sets unexpanded."""
    def __init__(self, stocks, bindings, master):
        super().__init__(V8, BASE, stocks, bindings, master)
        last = self.daily.xs("2026-11-25",level="trade_date").reset_index()
        self.daily = pd.concat([last.assign(trade_date=d) for d in DAYS]).set_index(["trade_date","scope_id"])

    def membership_for(self, observations):
        requests = list(observations)
        old = super().membership_for([dict(o,trade_date="2026-11-25") for o in requests])
        return {(d,sid): members for (_,sid),members in old.items() for d in DAYS}

    def binding(self, doc, sid, label=None):
        today=self.stocks[doc["trade_date"]]
        if sid not in today.index or (label and rules.key(label)!=rules.key(today.at[sid,"stock_name"])):
            return None,None
        return super().binding(doc,sid,label)


def frame(rows, dest):
    pd.DataFrame(rows).to_parquet(dest,index=False,compression="zstd")


def build(out=OUT):
    out.mkdir(parents=True,exist_ok=True)
    docs,bindings,counts,files=pub.inventory(out,DAYS)
    stocks=pd.read_parquet(UNIVERSE).rename(columns={"trade_date":"day"})
    stocks=stocks[stocks.day.isin(DAYS)]
    master=pd.read_parquet(BASE/"stock_master.parquet")
    new=stocks[["stock_id","symbol","stock_name"]].drop_duplicates()
    new=new.merge(master[["stock_id","symbol","stock_name"]].drop_duplicates(),how="left",indicator=True)
    # Recent labels are search candidates only. Require independently dated identity evidence or the code in the article.
    new=new.loc[new._merge.eq("left_only"), ["stock_id","symbol","stock_name"]]
    if not new.empty:
        master=pd.concat([master,new.assign(name_valid_from="",name_valid_to=None,available_at=None)],ignore_index=True)
    targets=NativeTargets(stocks,bindings,master)
    replay=rules.Replay(targets,docs,clock_field="published_at")
    with TemporaryDirectory() as scratch:
        temp=Path(scratch)
        rules.write_bindings(temp,master,bindings)
        units,shared=pub.dated_legacy(temp,BASE,docs)
        replay.legacy(BASE,units=units,shared=shared)
        replay.review_gaps()
        replay.scan()
        carry_news.review_issuers(replay,temp)
        review_news_scopes.apply(replay,temp,single_scope=True)
        review_news_relations.apply(replay,temp)
        (out/"economic_rule_scan.json").write_bytes((temp/"publication_economic_scan.json").read_bytes())
    units.to_parquet(out/"economic_units.parquet",index=False)
    for o in replay.items.values():
        if o["scope_type"]!="stock" and o["status"] is None:
            o["status"]="excluded_or_missing_scope" if o["scope_id"] in targets.missing else "identified_native_scope_recipient_replay_pending"
    links=replay.edges()
    observations=list(replay.items.values())
    documents=replay.document_audit()
    pub.annotate_clocks(docs,observations,documents)
    for ob in observations:
        ob["structured_status"]=("identified" if ob["scope_id"] and ob["status"] in
                ("mapped","identified_native_scope_recipient_replay_pending") else "review_or_exclusion")
        for s in json.loads(ob["evidence_json"]):
            raw=pub.source_rows(s["file"])[s["row"]]
            if (raw["document_id"]!=s["document_id"] or rules.token(raw.get("body") or "")!=s["body_sha256"]
                    or raw[s["field"]][s["start"]:s["end"]]!=s["quote"]):
                raise ValueError("Invalid evidence span: "+ob["observation_id"])
    for d in documents:
        src=pub.source_rows(d["file"])[d["source_row"]]
        d["source_record_id"]=src["record_id"]
        d["source_url"]=src.get("source_url")
        if not d["observation_ids"]:
            d["structuring_status"]="no_v8_scope_fact"
        elif any(replay.items[oid]["structured_status"]=="identified" for oid in d["observation_ids"]):
            d["structuring_status"]="has_identified_scope_fact"
        else:
            d["structuring_status"]="only_review_or_excluded_scope"
    assert len({d["document_id"] for d in documents})==len(documents)
    assert all(r["scope_type"]=="stock" and r["stock_id"]==r["scope_id"] for r in links)
    for rows,name in ((observations,"observations"),(documents,"documents"),(links,"direct_stock_links")):
        frame(rows,out/(name+".parquet"))
    candidates=[]
    for d in documents:
        src=pub.source_rows(d["file"])[d["source_row"]]
        matches=policy_candidates.matched_passages(d["headline"],src.get("body") or "")
        if matches:
            candidates.append(dict(document_id=d["document_id"],trade_date=d["trade_date"],source=d["source"],
                matched_passages=matches,attribution=policy_candidates.attribution(d["headline"],matches,d["source_url"]),
                grade=None,direction=None,status="pending_policy_review"))
    frame(candidates,out/"policy_candidates.parquet")
    seen=lambda records,k: dict(Counter(r[k] for r in records))
    meta=dict(window_days=DAYS,rule_version="info_factors_single_scope_v8",source_clock="publisher; exclusive trade noon Asia/Shanghai",
        admitted_docs=len(documents),source_version_counts=dict(counts),documents_by_status=seen(documents,"structuring_status"),
        documents_by_v8_disposition=seen(documents,"status"),observations=len(observations),
        observations_by_status=seen(observations,"status"),observations_by_rule=seen(observations,"rule"),
        facts_with_verified_subject=sum(r["structured_status"]=="identified" for r in observations),
        stock_links=len(links),distinct_direct_stock_documents=len({d for o in observations if o['status']=='mapped' for d in o['document_ids']}),
        policy_candidate_documents=len(candidates),economic_rule_units=len(units),source_files=files,
        coverage=[dict(day=day,sources=seen([r for r in documents if r["trade_date"]==day],"source"),
                       document_structuring=seen([r for r in documents if r["trade_date"]==day],"structuring_status"))
                  for day in DAYS],reference_last_verified="2026-11-25",
        note="Uses v8 native deterministic rules and prior-window economics dedup, with explicit subject and lexical evidence. Prior roster is used for scope naming only; no constituent broadcast. Direct underlying stock code requires dated evidence. This is an extraction ledger, not an RC1 event or factor panel.")
    (out/"summary.json").write_text(json.dumps(meta,indent=2,ensure_ascii=False),encoding="utf8")
    print(json.dumps({k:v for k,v in meta.items() if k not in ('source_files','note')},ensure_ascii=False),flush=True)


if __name__=="__main__":
    build()
