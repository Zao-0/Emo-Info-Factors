"""Replay frozen v7 text with source-specific name resolution and single-hop delivery."""
import argparse
import json
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq

from tools.info_factor_demo import carry_news, monthly_news, review_emotion, review_news_relations, review_news_scopes
from tools.info_factor_demo.monthly_replay import BASE
from tools.info_factor_demo.monthly_reviewed import FINAL as PRIOR


def compare_source(stage, prior, filename, keys, ignored=()):
    columns = [c for c in pq.read_schema(prior/filename).names if c not in ignored]
    def table(root):
        return pd.read_parquet(root/filename, columns=columns).sort_values(keys, ignore_index=True)
    pd.testing.assert_frame_equal(table(stage), table(prior), check_exact=True)


def news(stage, prior):
    def rules(replay, destination):
        review_news_scopes.apply(replay, destination, single_scope=True)
        review_news_relations.apply(replay, destination)
    archived = json.loads((prior/"monthly_news_coverage.json").read_bytes())["raw_files"]
    result = monthly_news.build(stage, BASE, issuer_review=carry_news.review_issuers,
                                publication_clock=True, scope_review=rules, frozen_files=archived)
    compare_source(stage, prior, "monthly_news_documents.parquet", "document_id", {"status","observation_ids"})
    return result["unique_documents"]


def emotion(stage, prior):
    result = review_emotion.build(stage, prior, single_scope=True)
    compare_source(stage, prior, "monthly_emotion_pages.parquet", ["source_path","run","endpoint"])
    return result["mapped_observations"]


def union_audit(stage):
    """Count a shared text once per actual receiver, with both independent paths traceable."""
    records = []
    for family in ("news","emotion"):
        obs=pd.read_parquet(stage/f"monthly_{family}_observations.parquet")
        links=pd.read_parquet(stage/f"monthly_{family}_links.parquet",columns=["observation_id","symbol"])
        if family=="news":
            rows=obs[obs.rule.eq("single_bare_union")].explode("document_ids").rename(
                columns={"document_ids":"document_id","claim":"excerpt"})
        else:
            ev=pd.read_parquet(stage/"monthly_emotion_evidence.parquet")
            ev=ev[ev.method.str.startswith("人工规则裸名双域")][["evidence_id","document_id","excerpt"]]
            rows=obs[obs.metric.str.endswith(("_STANCE","_FEAR_SHARE","_OUTLOOK"))].explode("evidence_ids").merge(
                ev,left_on="evidence_ids",right_on="evidence_id",validate="m:1")
        selected=links[links.observation_id.isin(rows.observation_id.unique())]
        members_by_obs=selected.groupby("observation_id").symbol.agg(set).to_dict()
        for (day,doc,excerpt),claims in rows.groupby(["trade_date","document_id","excerpt"]):
            sectors,concepts = set(),set()
            for r in claims.itertuples():
                members=members_by_obs.get(r.observation_id,())
                (sectors if r.scope_id.startswith("行业/") else concepts).update(members)
            records.append(dict(来源=family,交易日=day,原文ID=doc,原句=excerpt,对象="|".join(sorted(set(claims.scope_id))),
                                观测ID="|".join(sorted(set(claims.observation_id))),行业接收=len(sectors),
                                概念接收=len(concepts),双路径接收=len(sectors & concepts),去重接收=len(sectors | concepts)))
    pd.DataFrame(records).to_csv(stage/"裸名双域逐句复核.csv",index=False,encoding="utf-8-sig")
    return len(records)


def build(stage, prior=PRIOR):
    stage,prior=Path(stage),Path(prior)
    return dict(news_originals=news(stage,prior),mapped_emotion_indicators=emotion(stage,prior),
                union_statements=union_audit(stage))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage",required=True,type=Path)
    parser.add_argument("--prior",default=PRIOR,type=Path)
    parser.add_argument("--channel",choices=["news","emotion","union"])
    args=parser.parse_args()
    if args.channel=="union":
        print(union_audit(args.stage))
    else:
        print({"news":news,"emotion":emotion,None:build}[args.channel](args.stage,args.prior))
