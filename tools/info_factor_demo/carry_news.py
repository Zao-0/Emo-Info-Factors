"""Reconcile the November news refresh, historical stock identities and replay changes."""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re

import pandas as pd

from tools.cls_detail_scanner import _strip_html
from tools.info_factor_demo import monthly_news as news
from workspace_paths import PROJECT_ROOT as ROOT


ORIGINAL = ROOT / "data/info_factors/demo_20261026_20261125_boards_indices_v3"
STRICT = ROOT / "data/info_factors/demo_20261026_20261125_noon_v4"
DAYS = ("2026-11-24", "2026-11-25")


def noon(day):
    return news.stamp(day + "T12:00:00+08:00")


def dates(row):
    pub = news.stamp(row["published_at_utc"])
    first = news.stamp(row["first_received_at"])
    current = max(first, pub)
    if row.get("supersedes_record_id") and row.get("recorded_at"):
        current = max(current, news.stamp(row["recorded_at"]))
    return pub, first, current


def clock_audit(stage):
    """Count by publication date separately from receipts in two consecutive noon windows."""
    stage.mkdir(exist_ok=True, parents=True)
    rows = []
    windows = defaultdict(set)
    day_zero = noon("2026-11-23")
    digests = {}
    calendar = json.loads((ROOT/"config/calendars/xshg-2019-2026.json").read_bytes())["sessions"]
    nearby_noons = [(s,noon(s)) for s in calendar if "2026-11-23"<=s<="2026-12-31"]
    for path in sorted((ROOT / "data/raw_news").glob("*/*_20*.json")):
        m = news.SOURCE_FILE.fullmatch(path.name)
        if not m or m[2] > "20261125":
            continue
        rel = path.relative_to(ROOT).as_posix()
        data = path.read_bytes()
        if m[2] in ("20261124","20261125"):
            digests[rel] = sha256(data).hexdigest()
        for i, r in enumerate(json.loads(data)):
            if not r.get("published_at_utc") or not r.get("first_received_at"):
                continue
            pub, first, visible = dates(r)
            day = pub.date().isoformat()
            if day_zero <= visible < noon(DAYS[-1]):
                window = DAYS[0] if visible < noon(DAYS[0]) else DAYS[1]
                windows[window,path.parent.name].add(r["document_id"])
            if day not in DAYS:
                continue
            rows.append(dict(source=path.parent.name,publication_day=day,stream=m[1],
                        document_id=r["document_id"],published_at=pub.isoformat(),first_received_at=first.isoformat(),
                        content_available_at=visible.isoformat(),has_body=bool(r.get("body")),
                        first_eligible_noon=next((s for s,cutoff in nearby_noons if visible<cutoff),None),
                        source_file=rel,source_row=i,headline=r["headline"]))
    df = pd.DataFrame(rows).sort_values(["source","publication_day","published_at"])
    df.to_parquet(stage/"news_refresh_documents.parquet",index=False,compression="zstd")
    daily = []
    for (source,day), g in df.groupby(["source","publication_day"]):
        with_body = g[g.has_body]
        daily.append(dict(发布日期=day,来源=source,
            当日发布且现已归档=g.document_id.nunique(),
            含正文的独立原文=with_body.document_id.nunique(),仅标题=g.document_id.nunique()-with_body.document_id.nunique(),
            其中当日午前已发布=g[g.published_at.map(news.stamp)<noon(day)].document_id.nunique(),
            当天发布且当日午前已收=g[g.content_available_at.map(news.stamp)<noon(day)].document_id.nunique(),
            本决策窗口首次收到的独立文档_不限发布日期=len(windows[day,source]),
            当日稿最早首收时刻=g.first_received_at.min(),当日稿最晚首收时刻=g.first_received_at.max(),
            十一月二十五日收到=g[g.first_received_at.str.startswith("2026-11-25")].document_id.nunique(),
            十一月二十六日收到=g[g.first_received_at.str.startswith("2026-11-26")].document_id.nunique()))
    pd.DataFrame(daily).sort_values(["发布日期","来源"]).to_csv(stage/"新闻发布与午前实收.csv",index=False,encoding="utf-8-sig")
    for name in ("_incremental_20261125_result.json","_incremental_20261126_result.json"):
        path = ROOT / "data/raw_news/jin10/source_data" / name
        digests[path.relative_to(ROOT).as_posix()] = sha256(path.read_bytes()).hexdigest()
    p = ROOT / "data/cls_detail_scanner_2026_articles/result.json"
    digests[p.relative_to(ROOT).as_posix()] = sha256(p.read_bytes()).hexdigest()
    (stage/"news_refresh_sources.json").write_text(json.dumps(digests,ensure_ascii=False,indent=2),encoding="utf8")
    return daily


def archive_identities(subjects,cutoffs):
    """Find original vendor name and exchange-qualified ticker pairs for unsettled issuers.

    The scanner persists its raw response and the canonical row in the same fetch. Match
    the payload ID, published time, body digest, and archived receipt time before use.
    Vendor tags certify the name only. They never admit an extra subject into a story.
    """
    if not subjects:
        return {}
    parse_name = re.compile("|".join(re.escape(x) for x in sorted(subjects,key=len,reverse=True)))
    source = ROOT / "data/cls_detail_scanner_2026_articles/source"
    bindings = {}
    for path in sorted((ROOT/"data/raw_news/cls").glob("*_20*.json")):
        if not news.SOURCE_FILE.fullmatch(path.name) or path.stem[-8:]> "20261125":
            continue
        for row in json.loads(path.read_bytes()):
            title = news.key(row.get("headline") or "")
            matches = {m[0] for m in parse_name.finditer(title)}
            if not matches or not row.get("first_received_at") or not row.get("published_at_utc"):
                continue
            pub,_,clock = dates(row)
            if not any(clock < cutoffs[name] and (name not in bindings or clock<bindings[name][0]) for name in matches):
                continue
            doc_id = row["document_id"]
            if not re.fullmatch(r"doc_cls_detail_\d+",doc_id):
                continue
            idx = doc_id.rsplit("_",1)[1]
            file = source/(idx+".json")
            if not file.is_file():
                continue
            # A replaced/copied response could have changed its tag array. Only a file
            # written in this canonical scan second is allowed to corroborate the pair.
            captured = datetime.fromtimestamp(file.stat().st_mtime,news.TZ)
            if abs((captured-news.stamp(row["recorded_at"])).total_seconds())>2:
                continue
            raw = file.read_bytes()
            body = json.loads(raw).get("articleDetail") or {}
            if (str(body.get("id")) !=idx or datetime.fromtimestamp(int(body["ctime"]),news.TZ)!=pub
                or news.token(_strip_html(body.get("content")))!=news.token(row.get("body") or "")):
                continue
            clock=max(clock,captured)
            for j,tag in enumerate(body.get("stocks") or []):
                if not isinstance(tag,dict):
                    continue
                label=news.key(tag.get("name") or "")
                if label not in matches:
                    continue
                wire_code=(tag.get("stockId") or "").upper()
                prefix=re.fullmatch(r"(SH|SZ|BJ)(\d{6})",wire_code)
                symbol=(prefix[2]+"."+prefix[1]) if prefix else wire_code
                if symbol not in subjects[label] or clock>=cutoffs[label]:
                    continue
                if label in bindings and clock>=bindings[label][0]:
                    continue
                bindings[label]=(clock,dict(symbol=symbol,stock_name=tag["name"],document_id=doc_id,
                    published_at=pub.isoformat(),available_at=clock.isoformat(),source_file=file.relative_to(ROOT).as_posix(),
                    source_sha256=sha256(raw).hexdigest(),field=f"articleDetail.stocks[{j}]",quote=f"{tag['name']} / {tag['stockId']}",
                    original_symbol=tag["stockId"],
                    canonical_file=path.relative_to(ROOT).as_posix(),body_sha256=news.token(row["body"])))
    return bindings


def review_issuers(replay,stage):
    targets = replay.targets
    pending=[]
    wanted=defaultdict(set)
    cutoffs={}
    for obs in replay.items.values():
        if obs["scope_type"]!="stock" or obs["identity_basis"] or obs["status"] not in (None,"ambiguous_security"):
            continue
        day=obs["trade_date"]
        pool=targets.stocks[day]
        ids=obs["candidate_scope_ids"] if not obs["scope_id"] else [obs["scope_id"]]
        ids=[i for i in ids if i in pool.index]
        if not ids:
            obs["status"]="outside_stock_day_universe"
            continue
        if len(ids)!=1:
            continue
        sid=ids[0]; stock=pool.loc[sid]
        label=news.key(stock.stock_name)
        if news.key(obs["claim"]).partition(":" )[0]!=label:
            continue
        pending.append((obs,sid,stock.symbol,stock.stock_name))
        wanted[label].add(stock.symbol)
        cutoffs[label]=max(noon(day),cutoffs.get(label,noon(day)))
    bindings = archive_identities(wanted,cutoffs)
    for obs,sid,symbol,spelling in pending:
        day=obs["trade_date"]
        # Use the master spelling to compare exchange-normalized forms, such as 京东方Ａ and 京东方A.
        source_kind,ref=targets.binding({"trade_date":day},sid,spelling)
        label = news.key(spelling)
        if not source_kind and label in bindings:
            clock,candidate=bindings[label]
            if clock<noon(day) and candidate["symbol"]==symbol:
                source_kind,ref="archived_vendor_issuer_name_and_ticker",candidate
        if source_kind:
            obs.update(scope_id=sid,status=None,identity_basis=source_kind,identity_evidence_json=news.encoded(ref))
    schema=["stock_name","symbol","document_id","published_at","available_at","source_file","source_sha256",
            "field","quote","original_symbol","canonical_file","body_sha256"]
    pd.DataFrame([v[1] for v in bindings.values()],columns=schema).sort_values(["stock_name","symbol"]).to_parquet(
        stage/"news_issuer_identity_supplement.parquet",index=False,compression="zstd")


def write_backlog(stage):
    old=pd.read_parquet(STRICT/"monthly_news_observations.parquet")
    new=pd.read_parquet(stage/"monthly_news_observations.parquet")
    keys=["observation_id","status","mapped_stock_count","scope_id"]
    joined=old.merge(new[keys+["identity_basis"]],on="observation_id",suffixes=("_v4","_v5"),how="outer",validate="1:1")
    result=joined[~joined.status_v4.eq("mapped") | ~joined.status_v5.eq("mapped") |
                  ~joined.mapped_stock_count_v4.eq(joined.mapped_stock_count_v5)].copy()
    result["document_ids"]=result.document_ids.map(lambda v:" | ".join(v) if v is not None else "")
    result[["trade_date","scope_type","claim","document_ids","observation_id","scope_id_v4","scope_id_v5",
            "status_v4","status_v5","identity_basis_v5","mapped_stock_count_v4","mapped_stock_count_v5"]].to_csv(
                stage/"新闻未下发与变化逐项.csv",index=False,encoding="utf-8-sig")
    summary = {}
    for version, scope, directory in (("原严格版",old,STRICT),("此次重跑",new,stage)):
        docs=pd.read_parquet(directory/"monthly_news_documents.parquet")
        withheld=scope[scope.status.ne("mapped")]
        ids=set(withheld.document_ids.explode())
        successes=set(scope.loc[scope.status.eq("mapped"),"document_ids"].explode())
        summary[version] = dict(
            归档独立新闻=docs.document_id.nunique(),归档内容版本=len(docs),
            已识别作用域观测=len(scope),有股票接收的观测=int(scope.status.eq("mapped").sum()),
            有股票接收的独立原文=len(successes),未下发观测=len(withheld),
            含未下发观测的不同原文=len(ids),其中另有已下发观测的原文=len(ids & successes),
            其中没有任何股票接收的原文=len(ids-successes),
            未下发观测按原因=withheld.status.value_counts().to_dict(),
            全部归档独立原文按文本决策=docs.groupby("status").document_id.nunique().to_dict())
    (stage/"新闻原文与未下发口径.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf8")


def build(stage,base=ORIGINAL):
    stage=Path(stage)
    clock_audit(stage)
    counts=news.build(stage,base,issuer_review=review_issuers)
    write_backlog(stage)
    return counts


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage",type=Path,required=True)
    parser.add_argument("--audit-clocks-only",action="store_true")
    args=parser.parse_args()
    if args.audit_clocks_only:
        print(clock_audit(args.stage))
    else:
        out=build(args.stage)
        print({k:out[k] for k in ("unique_documents","observations","obs_status","edges","mapped_by_type")})
