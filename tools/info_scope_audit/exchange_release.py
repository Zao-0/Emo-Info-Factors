"""Release and query the 580 market-qualified instruments in the THS D2 export."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
from datetime import datetime
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

import pyarrow as pa
import pyarrow.parquet as pq

from tools.info_scope_audit.exchange_universe import DAY, OUT, PREVIOUS, TZ
from workspace_paths import PROJECT_ROOT

MASTER=PROJECT_ROOT/"data/info_factors/demo_20261026_20261125_client_v2"
CUTOFF="2026-11-26T12:00:00+08:00"
POLICIES={"strict":"eligible_strict","current":"eligible_including_undated_current"}
CDR={"689009.SH":"https://www.sse.com.cn/disclosure/announcement/listing/c/c_20201027_5242851.shtml"}
LABELS={"dated_official":"官方名单明确标注11月25日","dated_client":"11月25日客户端全名单",
        "dated_official_interval":"编制方具名样本有效区间覆盖11月25日",
        "current_undated":"交易所当日查到完整名单，未标名单业务日","older_only":"仅有较早业务日的完整名单",
        "source_conflict":"同业务日完整名单的在市A股成分冲突","outside_scope":"非本期股票成分下发对象",
        "identity_gap":"名单中疑似A股的证券身份待核","no_active_a":"没有可映射的在市A股",
        "no_roster":"缺可核的完整名单","parent_check_failed":"计价变体的样本与核定母指数不一致"}
LABELS["interval_check_failed"]="有效期名单与期内独立官方样本不符"
LABELS["corroborated_older_roster"]="较早正式名单获11月25日贡献表逐券佐证"


def read(path,**kwargs):
    return pq.read_table(path,**kwargs).to_pylist()


def text(value):
    return str(value) if value is not None else None


def before_cutoff(value):
    return value and datetime.fromisoformat(str(value).replace("Z","+00:00"))<datetime.fromisoformat(CUTOFF)


def grouped_members(path,key,*,index_level=False):
    result=defaultdict(dict)
    for batch in pq.ParquetFile(path).iter_batches():
        for r in batch.to_pylist():
            if index_level and r.get("index_level_member") is False:
                continue
            symbol=r.get("symbol")
            security=symbol or ("raw:"+str(r.get("security_market") or "")+":"+str(r["security_code"])
                                if r.get("security_code") else None)
            if security:
                result[key(r)][security]=r.get("member_name") or r.get("security_name")
    return result


@dataclass
class Evidence:
    quote_id: str
    family: str
    as_of: str | None
    observed: str
    native_count: int | None
    source: str
    digest: str | None
    members: dict

    def projected(self, stocks):
        return {s for s in self.members if s in stocks}

    def metadata(self,stocks):
        return dict(quote_id=self.quote_id,family=self.family,source_as_of=self.as_of,observed_at=self.observed,
                    native_count=self.native_count,source=self.source,sha256=self.digest,
                    distinct_named_symbols=len(self.members),active_a_count=len(self.projected(stocks)))


def from_prior(evidence,universe,baseline):
    key=lambda r:(r["code"],r["webcode"])
    qmap={(r["external_code"],r["webcode"]):r["quote_id"] for r in universe if r["in_web_573"]}
    for prefix,cat,mem in (("ths_client","verified_client_index_catalog","verified_client_index_members"),
                           ("publisher","provider_index_catalog","provider_index_members")):
        members=grouped_members(PREVIOUS/(mem+".parquet"),key)
        for row in read(PREVIOUS/(cat+".parquet")):
            q=qmap.get(key(row))
            if not q or row["provider_status"]!="complete":
                continue
            if prefix=="ths_client":
                baseline.add(q)
            evidence[q].append(Evidence(q,prefix,row["source_as_of"],row["observed_at"],int(row["raw_count"]),
                    row.get("evidence") or row["provider_url"],row["sha256"],members[key(row)]))
    # The legacy review retains full named issuer files earlier than the last attempted download.
    ids={r["registry_key"]:r for r in read(PREVIOUS/"board_index_inventory.parquet",filters=[
         ("registry","=","THS_web_review"),("category","=","指数"),("source_family","=","index_publisher"),("full_roster","=",True)])}
    candidates={}
    for r in universe:
        old=ids.get("指数/"+r["external_code"])
        if old and r["in_web_573"] and not any(x.family=="publisher" and x.as_of>=old["source_as_of"] for x in evidence[r["quote_id"]]):
            candidates[old["inventory_id"]]=(r["quote_id"],old)
    if candidates:
        named=defaultdict(dict)
        for r in read(PREVIOUS/"board_index_members.parquet",filters=[("inventory_id","in",list(candidates))]):
            sym=r["symbol"] or r["source_symbol"]
            if sym:
                named[r["inventory_id"]][sym]=None
        for key,(q,r) in candidates.items():
            evidence[q].append(Evidence(q,"publisher",r["source_as_of"],r["available_at"],
                        int(r["full_raw_count"]) if r["full_raw_count"] is not None else None,
                        r["roster_source"],r["scope_version"],named[key]))


def add_sources(out,evidence,universe,stocks):
    reasons=defaultdict(list)
    known={r["quote_id"]:r for r in universe}
    webids={r["webcode"]:r["quote_id"] for r in universe if r["in_web_573"]}
    for r in read(PREVIOUS/"provider_index_catalog.parquet"):
        if r["webcode"] in webids and r["provider_status"] not in {"complete","non_equity"}:
            reasons[webids[r["webcode"]]].append("编制方下载："+str(r["issue"] or r["provider_status"]))
    def include(q, family, asof, observed, raw, source, digest, members):
        if q in known:
            if not before_cutoff(observed):
                reasons[q].append(family+" unavailable by 11/26 noon")
                return
            evidence[q].append(Evidence(q,family,text(asof),text(observed),int(raw) if raw is not None else None,
                                        text(source),text(digest),members))
    if (out/"client_extra_catalog.parquet").exists():
        key=lambda r:(str(r["quote_market"]),str(r["webcode"]))
        mem=grouped_members(out/"client_extra_members.parquet",key)
        for r in read(out/"client_extra_catalog.parquet"):
            q=":".join(key(r))
            if r.get("provider_status") not in {None,"complete"}:
                reasons[q].append(str(r.get("issue") or r["provider_status"]))
                continue
            if len(mem[key(r)])!=r["raw_count"]:
                raise ValueError("Incomplete confirmed client member file "+q)
            include(q,"ths_client",r["source_as_of"],r["observed_at"],r["raw_count"],
                    r.get("evidence") or r.get("source_kind"),r["sha256"],mem[key(r)])
        decisions=out/"client_extra_audit.parquet"
        if decisions.exists():
            for r in read(decisions):
                q=r["quote_id"]
                if not any(p.family=="ths_client" and p.as_of==DAY for p in evidence[q]):
                    reasons[q].append("客户端校验："+r["status"])
    if (out/"official_catalog.parquet").exists():
        key=lambda r:str(r["code"])
        mem=grouped_members(out/"official_members.parquet",key,index_level=True)
        for r in read(out/"official_catalog.parquet"):
            code=key(r)
            segment=str(r.get("quote_market") or ("144" if code=="899050" else "32"))
            q=segment+":"+code
            if r.get("status") not in {None,"complete","current_complete","dated_complete"}:
                reasons[q].append(str(r.get("issue") or r["status"]))
                continue
            if r.get("effective_date"):
                a_count=r.get("active_A_point_count")
                if a_count is not None and len(mem[code].keys() & stocks.keys())!=a_count:
                    raise ValueError("Exchange A-share projection disagrees with the normalized member file "+q)
                include(q,"exchange",r["effective_date"],r["available_at"],r.get("index_level_count",r["record_count"]),
                        (r.get("source_url") or r["source"])+" | "+str(r.get("raw_path") or ""),r.get("sha256"),mem[code])
        manifest=out/"official_summary.json"
        if manifest.exists():
            for item in json.loads(manifest.read_text(encoding="utf8")).get("issues",[]):
                code=str(item["code"])
                market="144" if code=="899050" else "32"
                reasons[market+":"+code].append("交易所日报："+str(item.get("issue") or item.get("status")))
    if (out/"sse_catalog.parquet").exists():
        key=lambda r:r["quote_id"]
        mem=grouped_members(out/"sse_members.parquet",key)
        for r in read(out/"sse_catalog.parquet"):
            q=key(r)
            if r["status"]=="current_complete":
                if r["native_count"]!=len(mem[q]):
                    raise ValueError("Incomplete SSE current member file "+q)
                include(q,"exchange" if r.get("as_of") else "exchange_undated",r.get("as_of"),r["observed_at"],
                        r["native_count"],r["source"],r["sha256"],mem[q])
            else:
                reasons[q].append("SSE "+str(r["status"])+": "+str(r.get("issue") or r.get("reason") or ""))
    intervals={}
    interval_failures={}
    if (out/"official_interval_catalog.parquet").exists():
        key=lambda r:str(r["quote_market"])+":"+str(r["code"])
        mem=grouped_members(out/"official_interval_members.parquet",key,index_level=True)
        for r in read(out/"official_interval_catalog.parquet"):
            q=key(r)
            if q not in known:
                continue
            if not (r["effective_from"]<=DAY<=r["effective_through"] and r["effective_date"]==DAY and
                    r["index_level_count"]==len(mem[q]) and r["active_A_point_count"]==len(mem[q].keys()&stocks.keys())):
                raise ValueError("Issuer interval memberships disagree with control report "+q)
            intervals[q]=r
            include(q,"official_interval",r["effective_date"],r["available_at"],r["index_level_count"],
                    r["source_url"]+" | "+r["raw_path"],r["sha256"],mem[q])
        manifest=out/"official_interval_summary.json"
        if manifest.exists():
            for issue in json.loads(manifest.read_text(encoding="utf8")).get("issues",[]):
                q="32:"+str(issue["code"])
                interval_failures[q]=issue["issue"]
                reasons[q].append("编制方区间复核："+issue["issue"])
    forwarded={}
    if (out/"forwarded_catalog.parquet").exists():
        mem=grouped_members(out/"forwarded_members.parquet",lambda r:r["quote_id"])
        for r in read(out/"forwarded_catalog.parquet"):
            q=r["quote_id"];forwarded[q]=r
            if r["status"]=="verified_effective_interval":
                if not (r["period_start"]<=DAY<=r["period_end"] and r["effective_date"]==DAY and
                        r["same_as_interval"] and r["interval_member_count"]==r["native_count"]==len(mem[q])):
                    raise ValueError("Incomplete or out-of-period issuer interval for "+q)
                include(q,"official_interval",r["effective_date"],r["observed_at"],r["native_count"],
                        r["adjustment_source"]+" | "+r["adjustment_evidence"]+" | "+r["source"]+" | "+r["evidence"],
                        r["sha256"],mem[q])
            elif r["status"] in {"dated_prior_full","verified_same_day"} and r["native_count"]==len(mem[q]) and mem[q]:
                include(q,"publisher",r["source_as_of"],r["observed_at"],r["native_count"],
                        r["source"]+" | "+r["evidence"],r["sha256"],mem[q])
            elif r["status"]=="verify_roster":
                reasons[q].append("发行人原名单与母指数样本核对不一致，缺 "+str(r["missing_vs_parent"])+
                                  "；原件 "+str(r["evidence"]))
            else:
                reasons[q].append("已验证发行人代码和原件，证券市场归属与普通A股投影待核："+r["evidence"])
    return reasons,forwarded,intervals,interval_failures


def choose(row,proofs,stocks,all_ids):
    proofs=[x for x in proofs if before_cutoff(x.observed) and (not x.as_of or x.as_of<=DAY)]
    eligible=[x for x in proofs if x.as_of==DAY and x.family in {"ths_client","exchange","publisher","official_interval"}]
    undated=[x for x in proofs if x.family=="exchange_undated" and x.observed[:10]==DAY]
    past=[x for x in proofs if x.as_of and x.as_of<DAY]
    rank={"exchange":4,"publisher":3,"official_interval":2,"ths_client":1,"exchange_undated":0}
    best=lambda options:max(options,key=lambda x:(x.as_of or "",rank[x.family],x.observed))
    complete_native=[x for x in eligible if x.native_count is not None and x.native_count==len(x.members)]
    collision=(len({frozenset(x.projected(stocks)) for x in eligible})>1 or
               len({frozenset(x.members) for x in complete_native})>1)
    if row["exclude_from_a_share_fanout"]:
        available=eligible or undated or past
        return "outside_scope",best(available) if available else None,eligible
    if collision:
        return "source_conflict",None,eligible
    if eligible:
        selected=best(eligible)
        status={"ths_client":"dated_client","official_interval":"dated_official_interval"}.get(selected.family,"dated_official")
    elif undated:
        selected=best(undated);status="current_undated"
    elif past:
        selected=best(past);status="older_only"
    else:
        return "no_roster",None,eligible
    if not selected.projected(stocks):
        return "no_active_a",selected,eligible
    # Securities positively identified as domestic ordinary shares but missing from the master require resolution.
    if any(s not in all_ids and s not in CDR and re.fullmatch(r"(?:(?:60|68)\d{4}\.SH|(?:00|30)\d{4}\.SZ|(?:4|8|92)\d{4,5}\.BJ)",s)
           for s in selected.members):
        return "identity_gap",selected,eligible
    return status,selected,eligible


def write_csv(path,rows,columns):
    with path.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(columns.values()));w.writeheader()
        w.writerows({label:r.get(key) for key,label in columns.items()} for r in rows)


def build(out=OUT):
    out=Path(out)
    universe=read(out/"universe_catalog.parquet",filters=[("is_d2","=",True)])
    method_file=out/"methodology_identity.parquet"
    methods={r["quote_id"]:r for r in read(method_file)} if method_file.exists() else {}
    for u in universe:
        method=methods.get(u["quote_id"],{})
        if method.get("identity_confirmed"):
            u["asset_status"]=method["asset_status"]
            u["exclude_from_a_share_fanout"]=method["asset_status"] in {"bond_index","hong_kong_equity_only"}
    stocks={r["symbol"]:r for r in read(MASTER/"stock_days.parquet",columns=["symbol","stock_id","stock_name"],
                                        filters=[("day","=",DAY)])}
    all_ids={r["symbol"]:r["stock_id"] for r in read(MASTER/"stock_master.parquet",columns=["symbol","stock_id"])}
    evidence=defaultdict(list);baseline=set()
    from_prior(evidence,universe,baseline)
    reasons,forwarded,intervals,interval_failures=add_sources(out,evidence,universe,stocks)
    gui_file=out/"client_gui_comparison.json"
    gui={r["quote_id"]:r for r in json.loads(gui_file.read_text(encoding="utf8"))["comparisons"]} if gui_file.exists() else {}
    rows=[];edges=[];audit=[]
    for u in universe:
        q=u["quote_id"];proofs=evidence[q]
        status,primary,dated=choose(u,proofs,stocks,all_ids)
        forward=forwarded.get(q,{});interval=intervals.get(q,{});method=methods.get(q,{})
        if forward.get("status")=="verify_roster":
            status,primary="parent_check_failed",None
        if status in {"older_only","no_roster","current_undated"} and "differs" in interval_failures.get(q,""):
            status="interval_check_failed"
        comparison=gui.get(q,{})
        corroborated=comparison.get("status")=="corroborated_current"
        if corroborated:
            if not (primary and comparison["only_gui"]==comparison["only_reference"]==0 and
                comparison["raw_count"]==comparison["reference_count"]==primary.native_count and
                comparison["validation_as_of"]==primary.as_of and comparison["reference_sha256"]==primary.digest and
                not comparison["direct_constituent_indicator"]):
                raise ValueError("Contribution comparison disagrees with selected formal roster for "+q)
            if status=="older_only":
                status="corroborated_older_roster"
        strict=status in {"dated_official","dated_client","dated_official_interval"}
        current=strict or status=="current_undated"
        active=primary.projected(stocks) if primary else set()
        classification=u["asset_status"]
        excluded=u["exclude_from_a_share_fanout"]
        if status=="no_active_a" and primary and primary.as_of==DAY and primary.native_count==len(primary.members) and primary.members:
            confirmed_classes={"32:399103":"fund_index","32:399298":"bond_index","32:399299":"bond_index"}
            classification=confirmed_classes.get(q,"verified_no_in_scope_A_constituents")
            status,excluded="outside_scope",True
        record={k:u[k] for k in ("quote_id","quote_code","display_code","external_code","name","quote_market","is_a_important",
                        "in_web_573","asset_status","fx_role","denomination_currency","exclude_from_a_share_fanout")}
        record.update(asset_status=classification,exclude_from_a_share_fanout=excluded,
                      status=status,status_cn=LABELS[status],eligible_strict=strict,eligible_including_undated_current=current,
                      old_strict_55=q in baseline,new_vs_old_55=strict and q not in baseline,
                      selected_source_family=primary.family if primary else None,source_as_of=primary.as_of if primary else None,
                      source_observed_at=primary.observed if primary else None,native_count=primary.native_count if primary else None,
                      active_a_count=len(active) if primary else None,source=primary.source if primary else None,
                      sha256=primary.digest if primary else None,evidence_count=len(proofs),
                      forwarded_issuer_code=forward.get("issuer_code"),forwarded_issuer_name=forward.get("issuer_name"),
                      forwarded_check=forward.get("status"),forwarded_source_as_of=forward.get("source_as_of"),
                      forwarded_raw_count=forward.get("native_count"),forwarded_source=forward.get("evidence"),
                      forwarded_identity_source=forward.get("identity_source"),
                      issuer_period_start=forward.get("period_start") or interval.get("effective_from"),
                      issuer_period_end=forward.get("period_end") or interval.get("effective_through"),
                      issuer_interval_source=forward.get("adjustment_evidence") or interval.get("raw_path"),
                      issuer_spot_check_date=forward.get("source_as_of") or interval.get("control_observation_date"),
                      issuer_file_hashes=forward.get("raw_hashes") or interval.get("raw_hashes"),
                      methodology_issuer_code=method.get("issuer_candidate_code") if method.get("identity_confirmed") else None,
                      methodology_identity_basis=method.get("identity_basis"),
                      methodology_source=method.get("source"),methodology_evidence=method.get("evidence"),
                      contribution_comparison=comparison.get("status"),contribution_corroborated=corroborated,
                      contribution_count=comparison.get("raw_count"),contribution_reference_count=comparison.get("reference_count"),
                      contribution_only_count=comparison.get("only_gui"),reference_only_count=comparison.get("only_reference"),
                      contribution_reference_date=comparison.get("validation_as_of"),contribution_observed_at=comparison.get("observed_at"),
                      contribution_source=comparison.get("source_path"),contribution_sha256=comparison.get("sha256"),
                      dated_current_source_count=len(dated),source_issues=" | ".join(reasons[q]) or None,
                      confirmed_a_equity_universe=bool(not excluded and
                              (active or any(x.projected(stocks) for x in proofs) or
                              u["asset_status"] in {"equity_index_currency_variant","equity_index"})))
        record["a_scope_class"]=("该目录项不下发普通A股" if excluded else
                                 "已有普通A股适用证据" if record["confirmed_a_equity_universe"] else "股票适用性仍待核")
        rows.append(record)
        for p in proofs:
            a=p.metadata(stocks);a["selected"]=p is primary
            if status=="source_conflict" and p in dated:
                a["active_a_difference_from_other_evidence"]=json.dumps({
                    other.family+":"+other.source:sorted(p.projected(stocks)-other.projected(stocks))
                    for other in dated if p is not other},ensure_ascii=False)
                a["named_difference_from_other_complete_evidence"]=json.dumps({
                    other.family+":"+other.source:sorted(p.members.keys()-other.members.keys())
                    for other in dated if p is not other and p.native_count==len(p.members) and
                    other.native_count==len(other.members)},ensure_ascii=False)
            else:
                a["active_a_difference_from_other_evidence"]=None
                a["named_difference_from_other_complete_evidence"]=None
            audit.append(a)
        if primary:
            for s,source_name in sorted(primary.members.items()):
                master=stocks.get(s,{})
                edges.append(dict(quote_id=q,symbol=s if not s.startswith("raw:") else None,source_security_key=s,
                                  stock_id=master.get("stock_id") or all_ids.get(s),
                                  stock_name=master.get("stock_name"),source_member_name=source_name,
                                  security_evidence=CDR.get(s),is_depositary_receipt=s in CDR,
                                  is_active_a=s in active,policy_strict=bool(strict and s in active),
                                  policy_current=bool(current and s in active)))
    rows.sort(key=lambda r:r["display_code"])
    important=[r for r in rows if r["is_a_important"]]
    def totals(items):
        return dict(total=len(items),candidate_stock_scopes=sum(not r["exclude_from_a_share_fanout"] for r in items),
           confirmed_a_equity_scopes=sum(r["confirmed_a_equity_universe"] for r in items),strict=sum(r["eligible_strict"] for r in items),
           unclassified_stock_applicability=sum(not r["exclude_from_a_share_fanout"] and not r["confirmed_a_equity_universe"] for r in items),
           outside_stock_scope=sum(r["exclude_from_a_share_fanout"] for r in items),
           current_contribution_matches_older_formal_roster=sum(r["status"]=="corroborated_older_roster" for r in items),
           excluded_by_asset=dict(Counter(r["asset_status"] for r in items if r["exclude_from_a_share_fanout"])),
           current_including_undated=sum(r["eligible_including_undated_current"] for r in items),
           strict_old_baseline=sum(r["old_strict_55"] for r in items),new_strict=sum(r["new_vs_old_55"] for r in items),
           old_baseline_missing_now=sum(r["old_strict_55"] and not r["eligible_strict"] for r in items),
           by_status=dict(Counter(r["status"] for r in items)))
    observed=[datetime.fromisoformat(str(t).replace("Z","+00:00")) for t in (
        [r["verified_at"] for r in universe]+[r["observed_at"] for r in methods.values()]+[r["observed_at"] for r in gui.values()]+
        [x.observed for proofs in evidence.values() for x in proofs]) if t]
    summary=dict(as_of=DAY,cutoff=CUTOFF,release_published_at=datetime.now(TZ).isoformat(),
                 latest_accepted_evidence_at=max(observed).astimezone(TZ).isoformat(),
                 cutoff_meaning="截至11月25日收集的证据，供11月26日午间决策使用；11月26日新增版本需再次核验。",
                 universe=totals(rows),a_important_d2=totals(important),
                 old_web_573_comparable=totals([r for r in rows if r["in_web_573"]]),
                 index_member_records=len(edges),source_evidence_records=len(audit),
                 input_tables={p:(out/p).is_file() for p in ["client_extra_catalog.parquet","official_catalog.parquet",
                                                             "sse_catalog.parquet","forwarded_catalog.parquet","official_interval_catalog.parquet",
                                                             "client_gui_comparison.json"]})
    if len(rows)!=580 or len({r["quote_id"] for r in rows})!=580 or len(important)!=13 or len(baseline)!=55:
        raise ValueError("Release is inconsistent with frozen GUI or baseline")
    if sum(1 for r in edges if r["policy_strict"])!=sum(r["active_a_count"] for r in rows if r["eligible_strict"]):
        raise ValueError("Constituent counts do not reconcile")
    labels={"display_code":"客户端显示代码","quote_id":"客户端市场段及内部代码","name":"指数名称","is_a_important":"属于A股重要指数",
            "status_cn":"成分核验状态","a_scope_class":"普通A股适用证据","source_as_of":"名单业务日","source_observed_at":"实际取得时间","native_count":"源名单证券数",
            "active_a_count":"匹配在市A股数","eligible_strict":"可按11月25日明确名单下发","eligible_including_undated_current":"含交易所未标日的现行名单可用",
            "old_strict_55":"原55项已具证据","new_vs_old_55":"本轮新增明确名单","forwarded_issuer_code":"转发行情对应的发行人原码",
            "forwarded_issuer_name":"转发行情对应的原名","forwarded_source_as_of":"转发原件标注业务日",
            "forwarded_raw_count":"转发原件样本数","contribution_corroborated":"当日贡献表是否与较早正式名单完全相符",
            "contribution_observed_at":"贡献表导出时间","contribution_count":"贡献表证券数",
            "contribution_reference_count":"对照正式名单证券数","contribution_reference_date":"对照正式名单业务日",
            "contribution_only_count":"仅贡献表的证券数","reference_only_count":"仅正式名单的证券数",
            "contribution_source":"贡献表文件","source_issues":"其他来源核查情况","source":"所用名单出处"}
    with TemporaryDirectory(dir=out) as tmp:
        stage=Path(tmp)
        for filename,table in (("index_catalog",rows),("index_members",edges),("index_evidence",audit)):
            pq.write_table(pa.Table.from_pylist(table),stage/(filename+".parquet"),compression="zstd")
        write_csv(stage/"沪深京指数成分核验.csv",rows,labels)
        write_csv(stage/"沪深京指数缺口.csv",[r for r in rows if not r["exclude_from_a_share_fanout"] and not r["eligible_strict"]],labels)
        write_csv(stage/"A股重要指数成分核验.csv",important,labels)
        (stage/"index_summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf8")
        for f in stage.iterdir():
            os.replace(f,out/f.name)
    return summary


def release_at(available_by, out=None):
    """Choose the newest completed release the caller could have seen at the cutoff."""
    cutoff = datetime.fromisoformat(available_by.replace("Z", "+00:00"))
    if cutoff.tzinfo is None:
        raise ValueError("The availability cutoff must specify a timezone")
    if out is not None:
        return Path(out)
    releases = OUT.parent / "20261125_gap_review" / "releases"
    manifests = [OUT / "index_summary.json", *releases.glob("*/index_summary.json")]
    eligible = []
    for manifest in manifests:
        if manifest.parent.name.startswith(".") or not manifest.is_file():
            continue
        published = json.loads(manifest.read_bytes())["release_published_at"]
        instant = datetime.fromisoformat(published)
        if instant <= cutoff:
            eligible.append((instant, manifest.parent))
    if not eligible:
        raise ValueError("No published index release was available at " + available_by)
    return max(eligible)[1]


def query(*,index=None,symbol=None,policy="strict",out=None,available_by=CUTOFF):
    if (index is None)==(symbol is None) or policy not in POLICIES:
        raise ValueError("Choose one market-qualified index ID or one exchange-qualified stock symbol")
    out=release_at(available_by,out)
    cat=Path(out)/"index_catalog.parquet"; mem=Path(out)/"index_members.parquet"
    meta=json.loads((Path(out)/"index_summary.json").read_text(encoding="utf8"))
    cutoff=datetime.fromisoformat(available_by.replace("Z","+00:00"))
    if cutoff.tzinfo is None:
        raise ValueError("Specify a timezone for --available-by, e.g. 2026-11-26T12:00:00+08:00")
    if cutoff<datetime.fromisoformat(meta["release_published_at"]):
        raise ValueError("This release was published at "+meta["release_published_at"]+
                         " and cannot be queried as if it existed at "+available_by)
    timing=dict(as_of=DAY,cutoff=CUTOFF,available_by=available_by,release_published_at=meta["release_published_at"],
                latest_accepted_evidence_at=meta["latest_accepted_evidence_at"],snapshot_scope=meta["cutoff_meaning"],policy=policy)
    field=POLICIES[policy]; edge="policy_"+policy
    if index:
        input_key=index.upper()
        if re.fullmatch(r"\d{6}",input_key):
            raise ValueError("Six-digit codes require a market prefix or a native market ID such as 144:899050")
        if re.fullmatch(r"BJ\d{6}",input_key):
            input_key="144:"+input_key[2:]
        column=("quote_id" if ":" in input_key else "quote_code" if re.fullmatch(r"\d[A-Z]\d{4}",input_key)
                else "display_code")
        rows=read(cat,filters=[(column,"=",input_key)])
        if len(rows)!=1:
            raise KeyError(index)
        r=rows[0]
        members=read(mem,filters=[("quote_id","=",r["quote_id"]),(edge,"=",True)]) if r[field] else None
        return dict(timing,index=r,members=members)
    symbol=symbol.upper()
    keys=[r["quote_id"] for r in read(mem,columns=["quote_id"],filters=[("symbol","=",symbol),(edge,"=",True)])]
    indexes=read(cat,filters=[("quote_id","in",keys)]) if keys else []
    return dict(timing,symbol=symbol,indexes=indexes)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--build",action="store_true")
    group.add_argument("--index",help="Native quote identity or full displayed code, e.g. 16:1A0001 or SH000001")
    group.add_argument("--symbol",help="Exchange-qualified stock symbol, e.g. 000001.SZ")
    parser.add_argument("--policy",choices=POLICIES,default="strict")
    parser.add_argument("--available-by",default=CUTOFF,help="Timezone-qualified knowledge cutoff; older than this release is rejected")
    parser.add_argument("--out",type=Path,help="Pin a release directory; the default selects by availability")
    args=parser.parse_args()
    result=build(args.out or OUT) if args.build else query(index=args.index,symbol=args.symbol,policy=args.policy,
                                                    out=args.out,available_by=args.available_by)
    print(json.dumps(result,ensure_ascii=False,indent=2))
