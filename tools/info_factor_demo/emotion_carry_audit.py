"""Check original first-week receipts and reconcile unresolved opinion metrics after roster replay."""
from __future__ import annotations

import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
import json
from pathlib import Path

import pandas as pd

from tools.info_factor_demo.emotions import ID, PLATFORM, STAMP, stamp
from tools.info_factor_demo.monthly_emotion import ROOT, STOP


PREVIOUS = ROOT / "data/info_factors/demo_20261026_20261125_noon_v4"
FIRST_FIVE = ("2026-10-26", "2026-10-27", "2026-10-28", "2026-10-29", "2026-10-30")
LEFT = stamp("2026-10-23T12:00:00+08:00")
NOONS = [stamp(d+"T12:00:00+08:00") for d in FIRST_FIVE]
LAST_MIDNIGHT=stamp("2026-10-31T00:00:00+08:00")
PLATFORMS = {"eastmoney_guba":"股吧","xueqiu":"雪球","bilibili":"B站名单作者"}
REASONS = {
    "theme_without_explicit_security_or_scope":"裸主题词可同时指产业、同名证券或不同篮子",
    "ambiguous_target":"同一原文对象对应多个明确候选",
    "unknown_scope":"原词不能唯一对应本期目录内的对象",
    "before_first_complete_receipt":"当时尚未取得该指数第一份可核的完整名单",
    "no_verified_historical_roster":"该交易日未找到账册可证明身份和完整性的历史名单",
    "dated_roster_unconfirmed_for_session":"已有上次完整官方名单，旧版规则要求另有该日延续证据",
    "mapped":"已下发到有证成分股",
}


def window(clock):
    if LEFT <= clock < NOONS[-1]:
        return FIRST_FIVE[bisect_right(NOONS,clock)]
    return None


def early_social_pages():
    """Collector manifests store the min/max actual publication times across each response."""
    found = {}
    directory = ROOT / "data/raw_retail/cnopendata"
    for f in sorted(directory.glob("sentiment-*/result.json")):
        for key,q in json.loads(f.read_bytes()).get("queries",{}).items():
            ep = q["endpoint"]
            if ep not in PLATFORM or not q.get("response") or not q.get("rows"):
                continue
            first,last = q.get("first_published_at"),q.get("last_published_at")
            if first and last and (stamp(first)>=LAST_MIDNIGHT or stamp(last)<LEFT):
                continue
            p = f.parent / "queries" / key / "responses" / Path(q["response"]).name
            found[p] = ep
    for p in sorted(directory.glob("*/responses/*.json")):
        env = json.loads(p.read_bytes())
        if env.get("endpoint") in PLATFORM and env.get("application_status")=="api_success":
            found[p] = env["endpoint"]
    return found


def first_week(stage):
    pages = pd.read_parquet(PREVIOUS/"monthly_emotion_pages.parquet")
    inventory = {}
    afternoon_docs=defaultdict(set)
    page_counts = defaultdict(Counter)
    received_docs = defaultdict(set)
    first_receipt = {}
    for r in pages.itertuples():
        platform=PLATFORM[r.endpoint]
        rec=stamp(r.raw_available_at)
        first_receipt[platform]=min(first_receipt.get(platform,rec),rec)
        day=window(rec)
        if day:
            c=page_counts[platform,day]
            c["receipts"]+=1
            c["rows"]+=r.rows
            c["candidates"]+=r.expression_candidates
    def keep(platform,doc,pub,rec):
        pub_day=pub.date().isoformat()
        if pub_day in FIRST_FIVE and pub.hour>=12:
            afternoon_docs[platform,pub_day].add(doc)
        if window(rec):
            received_docs[platform,window(rec)].add(doc)
        day=window(pub)
        if day:
            key=(platform,day,doc)
            inventory[key]=min(inventory.get(key,rec),rec)
    for path,ep in early_social_pages().items():
        env=json.loads(path.read_bytes())
        rec=stamp(env["available_at"])
        assert env["application_status"]=="api_success" and env["endpoint"]==ep
        for r in env["payload"]["data"]:
            if r.get(STAMP[ep]) is None or r.get(ID[ep]) is None:
                continue
            platform=PLATFORM[ep]
            doc=f"{platform}:{ep}:{r[ID[ep]]}"
            keep(platform,doc,stamp(r[STAMP[ep]]),rec)
    registry={str(a["uid"]) for a in json.loads((ROOT/"config/bilibili_kol_registry.json").read_bytes())["accounts"]}
    kol=defaultdict(dict)
    for path in sorted((ROOT/"data/raw_kol/bilibili").glob("[0-9]*/*/*/content/*/record.json")):
        env=json.loads(path.read_bytes())
        meta=env["metadata"]
        if str(meta["author_uid"]) not in registry or meta.get("publication_relation")=="repost" or not meta.get("published_at") or not (path.parent/"original.txt").is_file():
            continue
        rec,pub=stamp(env["available_at"]),stamp(meta["published_at"])
        first_receipt["bilibili"]=min(first_receipt.get("bilibili",rec),rec)
        day=window(rec)
        if day:
            c=page_counts["bilibili",day]
            c["receipts"]+=1
            c["rows"]+=1
        doc="bilibili:"+env["content_id"]
        keep("bilibili",doc,pub,rec)
        if rec<STOP:
            k=kol[str(meta["author_uid"])]
            if doc not in k or rec<k[doc][0]:
                k[doc]=(rec,pub)
    early_evidence=pd.read_parquet(PREVIOUS/"monthly_emotion_evidence.parquet")
    obs=pd.read_parquet(PREVIOUS/"monthly_emotion_scope_daily.parquet")
    mapped=set(early_evidence.loc[early_evidence.evidence_id.isin({x for ids in obs.evidence_ids for x in ids}),"document_id"])
    rows=[]
    for day,cutoff in zip(FIRST_FIVE,NOONS):
        for platform,label in PLATFORMS.items():
            c=page_counts[platform,day]
            pub={doc:rec for (p,d,doc),rec in inventory.items() if p==platform and d==day}
            late={doc for doc,rec in pub.items() if rec>=cutoff}
            rows.append(dict(交易日=day,窗口开始=(LEFT if day==FIRST_FIVE[0] else NOONS[FIRST_FIVE.index(day)-1]).isoformat(),
                截止不含=cutoff.isoformat(),平台=label,归档首份有效回单或作者原文时刻=first_receipt[platform].isoformat(),
                窗内实收回单页或作者原文版本=c["receipts"],实收行含重复=c["rows"],
                实收原文ID去重数=len(received_docs[platform,day]),当窗词表候选行=c["candidates"],
                现有归档中在该窗发表的不同原文=len(pub),其中截止前已收=sum(rec<cutoff for rec in pub.values()),
                其中截止后才收=len(late),其中迟到文在旧月库后来形成有效映射=len(late & mapped),
                另列同一自然日午后发表且现已归档的原文数=len(afternoon_docs[platform,day])))
    pd.DataFrame(rows).to_csv(stage/"首五个午前各平台发表与收件.csv",index=False,encoding="utf-8-sig")
    krows=[]
    for author in sorted(registry):
        docs=kol[author]
        ev=early_evidence[(early_evidence.platform=="bilibili") & (early_evidence.author_id.astype(str)==author)]
        krows.append(dict(名单作者UID=author,截至末日午前已收有正文原创内容=len(docs),
            期间发表且截至末日午前已收的原创数=sum(LEFT<=pub<STOP for _,pub in docs.values()),
            最早收件=min((rec for rec,_ in docs.values()),default=None),
            最后收件=max((rec for rec,_ in docs.values()),default=None),可判读观点原文数=ev.document_id.nunique(),
            可投射原文数=ev.loc[ev.document_id.isin(mapped),"document_id"].nunique()))
    pd.DataFrame(krows).to_csv(stage/"B站名单作者归档覆盖.csv",index=False,encoding="utf-8-sig")


def compare(stage):
    old=pd.read_parquet(PREVIOUS/"monthly_emotion_observations.parquet")
    now=pd.read_parquet(stage/"monthly_emotion_observations.parquet")
    evidence=pd.read_parquet(PREVIOUS/"monthly_emotion_evidence.parquet").set_index("evidence_id")
    keys=["trade_date","scope_type","scope_id","metric"]
    assert not old.duplicated(keys).any() and not now.duplicated(keys).any()
    current=now.set_index(keys)
    rows=[]
    for r in old[old.status.ne("mapped")].itertuples():
        later=current.loc[tuple(getattr(r,key) for key in keys)]
        ev=evidence.loc[list(r.evidence_ids)]
        assert set(later.evidence_ids)==set(r.evidence_ids)
        rows.append(dict(交易日=r.trade_date,目标类型=r.scope_type,作用域名称=r.scope_name,scope_id=r.scope_id,
            指标=r.metric,作者数=r.author_count,原文数=r.document_count,平台="、".join(sorted(PLATFORMS[p] for p in r.platforms)),
            旧版原因=REASONS[r.status],旧版状态=r.status,重跑状态=later.status,重跑接收股票数=int(later.recipient_count),
            原文摘句=" ｜ ".join(ev.excerpt.drop_duplicates()),原文ID=" | ".join(ev.document_id.drop_duplicates()),
            入库时刻=" | ".join(ev.raw_available_at.drop_duplicates()),旧指标ID=r.observation_id,新指标ID=later.observation_id))
    outcome=pd.DataFrame(rows)
    outcome.to_csv(stage/"上版222项情绪未下发逐项复核.csv",index=False,encoding="utf-8-sig")
    return outcome


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage",type=Path)
    parser.add_argument("--first-week",action="store_true")
    parser.add_argument("--compare",action="store_true")
    args=parser.parse_args()
    args.stage.mkdir(parents=True,exist_ok=True)
    if args.first_week or not args.compare:
        first_week(args.stage)
    if args.compare or not args.first_week:
        compare(args.stage)
