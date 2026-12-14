"""Replay the last locally verified publisher basket until a replacement or known index action.

Keep retrospective publisher comparisons in a separate table. A subsequent
file must never supply constituents or security identity for an earlier noon.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
from shutil import copyfile
from zipfile import ZipFile

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import xlrd

from tools.info_factor_demo.monthly_rosters import ARCHIVE, INDEX, MEMBER_SCHEMA
from workspace_paths import PROJECT_ROOT as ROOT

BASE = ROOT / "data/info_factors/demo_20261026_20261125_noon_v4"
PROVIDER = ROOT / "data/info_scope_audit/20261125"
EXCHANGE = ROOT / "data/info_scope_audit/20261125_exchange"
LAUNCH = ROOT / "data/reference_sources/ths_client/20261125_launch"
FIRST = "2026-11-23"
DAYS = ("2026-11-24", "2026-11-25")
BASIS = "last_verified_publisher_roster_client_unchanged"


def frozen_baseline():
    with ZipFile(ARCHIVE) as z:
        blob = json.loads(z.read("11月23日取证/index_1123_boards.json"))
    return {r["webcode"]:r for r in blob["boards"] if r.get("source_sha256")}


def check_client_receipt():
    comparisons = json.loads((LAUNCH/"launch_comparison.json").read_bytes())
    if datetime.fromisoformat(comparisons["before"]) <= datetime.fromisoformat(DAYS[-1]+"T12:00:00+08:00"):
        raise ValueError("Client was already inspected/updated before final noon")
    inner = "依据/同花顺客户端/BlockUpdate/__base_/_entries"
    with ZipFile(ARCHIVE) as old, ZipFile(LAUNCH/"before.zip") as pre, ZipFile(LAUNCH/"after.zip") as post:
        before = pre.read(next(n for n in pre.namelist() if n.endswith("__base_/_entries")))
        after = post.read(next(n for n in post.namelist() if n.endswith("__base_/_entries")))
        if old.read(inner) != before or before == after:
            raise ValueError("The expected unchanged download registry or subsequent update is missing")
    return dict(pre_launch=comparisons["before"],post_launch=comparisons["after"],
                registry_old_sha256=sha256(before).hexdigest(), registry_new_sha256=sha256(after).hexdigest(),
                source="data/reference_sources/ths_client/20261125_launch/launch_comparison.json",
                interpretation="客户端午前沿用旧版本，不能据此断定编制方样本未变")


def old_native(row):
    ids = {str(x["code"]) for x in row["rows"]} | {str(x[0]) for x in row.get("excluded_sample", [])}
    if len(ids) != row["expected"]:
        raise ValueError("Incomplete prior full native basket "+row["webcode"])
    return ids


def make_rosters(stage, base):
    """Build noon inputs exclusively from dated sources that v4 already held."""
    checks = check_client_receipt()
    catalog = pd.read_parquet(base/"noon_roster_catalog.parquet").set_index("scope_id")
    old = frozen_baseline()
    daily = pd.read_parquet(base/"noon_roster_daily.parquet")
    at23 = daily[daily.trade_date.eq(FIRST) & daily.eligible & daily.scope_type.eq("index")].set_index("scope_id")
    cases = daily[daily.trade_date.isin(DAYS) & daily.status.eq("dated_roster_unconfirmed_for_session")]
    qset = set(cases.scope_id)
    if len(qset) != 466 or len(cases) != 2*len(qset) or not qset <= set(at23.index):
        raise ValueError("Previous noon and its missing successors disagree")
    if catalog.loc[list(qset),["globally_excluded","missing_index"]].any().any():
        raise ValueError("An excluded index entered the carry candidates")
    pool = pd.read_parquet(base/"noon_stock_identity.parquet",filters=[("trade_date","in",list(DAYS))])
    full = pd.read_parquet(
        ROOT/"data/info_factors/demo_20261026_20261125_boards_indices_v3/member_facts.parquet",
        columns=["scope_type","scope_id","snapshot_date","source_family","symbol"],
        filters=[("scope_type","=","index"),("snapshot_date","=",FIRST),("coverage","in",
                 ["编制方文件核全","编制方完整样本，含跨境，仅列境内股票","编制方样本中仅列境内股票"])])
    baskets = full.groupby("scope_id").symbol.agg(set).to_dict()
    daily["carried_without_new_verification"] = False
    for src in ("noon_stock_identity.parquet","noon_roster_catalog.parquet","noon_roster_receipts.json"):
        copyfile(base/src, stage/src)
    member_file = stage/"noon_roster_members.parquet"
    with pq.ParquetWriter(member_file, MEMBER_SCHEMA, compression="zstd") as writer:
        for batch in pq.ParquetFile(base/member_file.name).iter_batches(batch_size=100000):
            writer.write_batch(batch)
        for day, items in cases.groupby("trade_date"):
            identities = pool[pool.trade_date.eq(day)].set_index("symbol",drop=False)
            rows = []
            for i, current in items.iterrows():
                q = current.scope_id
                r = at23.loc[q]
                archive = old[catalog.at[q,"quote_code"]]
                symbols = baskets["指数/"+catalog.at[q,"external_code"]]
                if (r.basis != "previous_close" or r.version_id != current.last_known_version_id
                    or r.source_effective_day != archive["source_as_of"] or r.raw_count != len(old_native(archive))
                    or r.symbol_count != len(symbols) or {s.split(".")[0] for s in symbols}!={x["code"] for x in archive["rows"]}):
                    raise ValueError("Prior complete publisher snapshot or IDs do not match for "+q)
                fields = ("version_id","source_effective_day","available_at","source","identity_source","raw_count",
                          "symbol_count","identity_available_at","member_source_available_at","scope_name_at_source")
                daily.loc[i,list(fields)] = r[list(fields)].tolist()
                received = pd.Timestamp(r.available_at)
                if received >= pd.Timestamp(day+"T12:00:00+08:00"):
                    raise ValueError("Future roster "+q)
                chosen = identities.loc[sorted(symbols & set(identities.index))].copy()
                chosen["scope_id"], chosen["version_id"] = q,r.version_id
                rows.append(chosen)
                daily.loc[i,["status","eligible","basis","member_count","carried_without_new_verification"]] = [
                    "available",True,BASIS,len(chosen),True]
            new = pd.concat(rows,ignore_index=True)
            writer.write_table(pa.Table.from_pandas(new[MEMBER_SCHEMA.names],schema=MEMBER_SCHEMA,preserve_index=False))
    daily.to_parquet(stage/"noon_roster_daily.parquet",index=False,compression="zstd")
    return sorted(qset),checks


def build(stage,base=BASE):
    stage,base=Path(stage),Path(base)
    if stage.resolve()==base.resolve():
        raise ValueError("Choose a new directory")
    stage.mkdir(parents=True,exist_ok=True)
    cases,checks=make_rosters(stage,base)
    return audit(stage,base,cases,checks)


SUPPLEMENT = ROOT/"data/reference_sources/index_carry_20261126"
EVENTS = {"002122":("2026-11-23","doc_cls_detail_2539214"),"002872":("2026-11-24","doc_cls_detail_2540458"),
          "000892":("2026-11-24","doc_cls_detail_2540452"),"300500":("2026-11-24","doc_cls_detail_2540927")}


def source24(row):
    key = sha256(row.provider_url.encode()).hexdigest()[:24]
    path = PROVIDER/"provider_raw"/(key+".xls")
    body = path.read_bytes()
    if sha256(body).hexdigest()!=row.sha256:
        raise ValueError("Changed 24 November workbook "+row.webcode)
    sheet = xlrd.open_workbook(file_contents=body).sheet_by_index(0)
    header = ["".join(str(c).split()) for c in sheet.row_values(0)]
    csi = "成份券代码ConstituentCode" in header
    col = header.index("成份券代码ConstituentCode" if csi else "样本代码")
    clock = header.index("日期Date" if csi else "日期")
    idcol = header.index("指数代码IndexCode") if csi else None
    native,dates,names = set(),set(),set()
    for i in range(1,sheet.nrows):
        values=sheet.row_values(i)
        if not any(str(v).strip() for v in values):
            continue
        code=str(values[col]).strip()
        if not code.isdigit() or len(code) not in (5,6) or code in native:
            raise ValueError("Ambiguous native security "+row.webcode)
        native.add(code)
        dates.add(str(values[clock]).strip())
        if csi: names.add(str(values[idcol]).strip())
    proper=(names=={row.provider_url.split("/")[-1].replace("cons.xls","")} if csi
            else sheet.name.startswith(row.provider_url.split("=")[-1]+"_cons_"))
    if len(native)!=row.raw_count or {pd.Timestamp(d).date().isoformat() for d in dates}!={DAYS[0]} or not proper:
        raise ValueError("Incorrect workbook scope, count or business date "+row.webcode)
    return native


def rule_evidence():
    from pypdf import PdfReader
    files={}
    for code in ("399100","399231","399233","399317"):
        f=SUPPLEMENT/f"CNI_method_{code}.pdf"
        r=json.loads(f.with_suffix(".receipt.json").read_bytes())
        if code=="399317":
            earlier=INDEX.parents[2]/"prior_raw"/"cni_rule_399317.pdf"
            stamp=json.loads(earlier.with_suffix(".receipt.json").read_bytes())
            if stamp["url"]==r["url"] and stamp["sha256"]==r["sha256"] and stamp["observed_at"]<r["observed_at"]:
                f,r=earlier,stamp
        if sha256(f.read_bytes()).hexdigest()!=r["sha256"]:
            raise ValueError("Methodology hash differs "+code)
        body="".join("".join(p.extract_text().split()) for p in PdfReader(f).pages)
        if not ("特别处理" in body or "风险警示" in body) or "指数" not in body:
            raise ValueError("No ST selection rule "+code)
        files[code]=(f.relative_to(ROOT).as_posix(),r["observed_at"])
    return files


def stock_connect():
    path=SUPPLEMENT/"HKEX_202611_SSE_changes.xls"
    meta=json.loads(path.with_suffix(".receipt.json").read_bytes())
    if sha256(path.read_bytes()).hexdigest()!=meta["sha256"]:
        raise ValueError("Stock Connect change workbook hash differs")
    w=xlrd.open_workbook(str(path));sheet=w.sheet_by_index(0)
    if sheet.row_values(3)[1:4]!=["SSE Stock Code","Name","Change"]:
        raise ValueError("Unexpected Stock Connect schema")
    hits={}
    for i in range(4,sheet.nrows):
        r=sheet.row_values(i)
        action=str(r[3]).strip().casefold()
        if not isinstance(r[5],float) or not (action=="addition" or
            (action.startswith("addition (from list of special sse securities") and "sell only" in action)):
            continue
        code=str(int(r[1])) if isinstance(r[1],float) else str(r[1]).strip()
        day=xlrd.xldate_as_datetime(r[5],w.datemode).date().isoformat()
        if day<=DAYS[-1]:
            hits[code]=max(hits.get(code,""),day)
    return hits,meta,path.relative_to(ROOT).as_posix()


def audit(stage,base,cases,checks):
    """Compare the same economic member, including overseas members and CDRs, by code."""
    stage=Path(stage)
    cat=pd.read_parquet(INDEX).set_index("quote_id").loc[cases]
    members=pd.read_parquet(INDEX.parent/"index_members.parquet")
    recent=members[members.quote_id.isin(cases)]
    eod25={q:set(g.source_security_key.str.split(".").str[0].str.split(":").str[-1])
           for q,g in recent.groupby("quote_id")}
    ctrl=pd.read_parquet(PROVIDER/"provider_index_catalog.parquet").set_index("webcode",drop=False)
    backup=frozen_baseline()
    company=pd.read_parquet(base/"monthly_news_documents.parquet").set_index("document_id")
    rules=rule_evidence()
    connect, hkmeta, hkpath=stock_connect()
    scope_rows=[];day_rows=[];deltas=[]
    asof=pd.read_parquet(stage/"noon_roster_daily.parquet",filters=[("trade_date","in",list(DAYS))])
    asof=asof.set_index(["trade_date","scope_id"])
    for q,r in cat.iterrows():
        raw=backup[r.quote_code]
        prior=old_native(raw)
        now=eod25[q]
        if len(now)!=r.native_count or not all(s.isdigit() and len(s) in (5,6) for s in now):
            raise ValueError("25 November native member identity or count differs: "+q)
        delta=(now-prior,prior-now)
        mid=ctrl.loc[r.quote_code]
        direct24=mid.provider_status=="complete" and mid.source_as_of==DAYS[0]
        period=(pd.notna(r.issuer_period_start) and str(r.issuer_period_start)<=DAYS[0]<=str(r.issuer_period_end))
        earlier=source24(mid) if direct24 else (now if period else None)
        incr24=sorted(earlier-prior) if earlier is not None else None
        rem24=sorted(prior-earlier) if earlier is not None else None
        row=dict(scope_id=q,index_name=r["name"],display_code=r.display_code,baseline_date=raw["source_as_of"],
                 baseline_observed_at=asof.at[(DAYS[0],q),"available_at"],baseline_member_count=len(prior),
                 baseline_source=raw["member_url"],baseline_sha256=raw["source_sha256"],
                 verified_24_kind="publisher_dated_full" if direct24 else "publisher_effective_period" if period else "unknown",
                 verified_24_observed_at=mid.observed_at if direct24 else r.source_observed_at if period else None,
                 verified_24_source=mid.provider_url if direct24 else r.source if period else None,
                 verified_24_sha256=mid.sha256 if direct24 else r.sha256 if period else None,
                 verified_24_member_count=len(earlier) if earlier is not None else None,
                 added_24_vs_baseline=incr24,removed_24_vs_baseline=rem24,
                 verified_25_kind=r.selected_source_family,verified_25_member_count=len(now),
                 verified_25_observed_at=r.source_observed_at,verified_25_source=r.source,verified_25_sha256=r.sha256,
                 added_25_vs_baseline=sorted(delta[0]),removed_25_vs_baseline=sorted(delta[1]),
                 added_25_vs_24=sorted(now-earlier) if earlier is not None else None,
                 removed_25_vs_24=sorted(earlier-now) if earlier is not None else None,
                 explicit_interval_from=r.issuer_period_start,explicit_interval_to=r.issuer_period_end,
                 outcome="changed_by_24" if any(delta) and earlier==now else "changed_by_25" if any(delta)
                     else "same_effective_period" if period and str(r.issuer_period_start)<=FIRST else
                     "same_on_24_and_25" if earlier==prior else "same_25_only")
        scope_rows.append(row)
        for day, holdings in zip(DAYS,(earlier,now)):
            at=asof.loc[(day,q)]
            day_rows.append(dict(trade_date=day,scope_id=q,index_name=r["name"],scope_name_at_source=at.scope_name_at_source,
                pit_basis=at.basis,pit_version_id=at.version_id,pit_available_at=at.available_at,
                pit_input_effective_date=at.source_effective_day,pit_member_count=int(at.member_count),
                audit_status="unknown" if holdings is None else "membership_changed" if holdings!=prior else "same_set",
                added=sorted(holdings-prior) if holdings is not None else None,
                removed=sorted(prior-holdings) if holdings is not None else None,
                audit_evidence_available_at=row["verified_"+day[-2:]+"_observed_at"],
                audit_source=row["verified_"+day[-2:]+"_source"],audit_source_sha256=row["verified_"+day[-2:]+"_sha256"]))
        names={s["code"]:s["name"] for s in raw["rows"]}
        names.update({str(a).split(".")[0]:n for a,n in recent.loc[recent.quote_id.eq(q),
                     ["source_security_key","source_member_name"]].itertuples(index=False,name=None)})
        for kind,changed in zip(("调入","调出"),delta):
            for s in sorted(changed):
                status_day=None;source=None;basis=None;obs=None;doc=None;company_first=None
                if q=="16:1B0159":
                    status_day=connect.get(s)
                    source=hkpath;obs=hkmeta["observed_at"]
                    basis="沪股通交易资格生效日期；指数新增仅定位到两版名单之间"
                elif s in EVENTS:
                    status_day,doc=EVENTS[s]
                    event=company.loc[doc]
                    if isinstance(event,pd.DataFrame):event=event.iloc[0]
                    company_first=event.raw_available_at
                    rule="399231" if q.split(":")[1] in ("399233","399243","399248") else q.split(":")[1]
                    source,obs=rules[rule]
                    basis="编制规则按实施或撤销ST当日调出或调入；企业公告与前后完整名单互证"
                elif s=="920091" and q=="32:399317":
                    source,obs=rules["399317"]
                    stock=pd.read_parquet(ROOT/"data/info_factors/demo_20261026_20261125_boards_indices_v3/stock_master.parquet",
                                          filters=[("symbol","=","920091.BJ")]).iloc[0]
                    sessions=json.loads((ROOT/"config/calendars/xshg-2019-2026.json").read_bytes())["sessions"]
                    anniversary=(pd.Timestamp(stock.list_date)+pd.DateOffset(years=1)).date().isoformat()
                    status_day=next(d for d in sessions if d>=anniversary)
                    basis="北交所证券上市满一年后纳入；上市日2025-11-21、一周年后首个交易日与前后完整名单互证"
                else:
                    raise ValueError("Unreviewed native change "+q+" "+s)
                deltas.append(dict(scope_id=q,index_name=r["name"],direction=kind,security_code=s,
                    security_name=names.get(s),first_later_complete_file=DAYS[0] if earlier==now else DAYS[1],
                    date_or_eligibility_event=status_day,date_attribution=basis,event_source=source,
                    event_source_locally_received_at=obs,issuer_news_document=doc,company_event_known_locally_at=company_first))
    hka=[r for r in deltas if r["scope_id"]=="16:1B0159"]
    if Counter(r["date_or_eligibility_event"] for r in hka)!={"2026-11-23":6,"2026-10-26":4}:
        raise ValueError("HKEX underlying admission dates do not reconcile to issuer-list discrepancies")
    audit_rows=pd.DataFrame(scope_rows)
    aud=audit_rows.rename(columns=dict(scope_id="指数行情标识",index_name="指数名称",display_code="展示代码",
        baseline_date="午前沿用名单业务日",baseline_observed_at="名单实际收件时刻",baseline_member_count="完整原样本数",
        verified_24_kind="24日事后证据",verified_24_observed_at="24日证据本地收件时刻",verified_24_member_count="24日核得原样本数",
        added_24_vs_baseline="24日较基线调入",removed_24_vs_baseline="24日较基线调出",
        verified_25_kind="25日事后证据",verified_25_observed_at="25日证据本地收件时刻",verified_25_member_count="25日核得原样本数",
        added_25_vs_baseline="25日较基线调入",removed_25_vs_baseline="25日较基线调出",
        added_25_vs_24="25日较24日调入",removed_25_vs_24="25日较24日调出",outcome="结论"))
    aud["结论"]=aud["结论"].map({"same_effective_period":"正式有效区间覆盖三日，名单一致",
        "same_on_24_and_25":"24、25业务日名单均与基线相同","same_25_only":"25日与基线相同，24日缺独立名单",
        "changed_by_24":"24日已与基线不同，25日与24日相同","changed_by_25":"25日已与基线不同"})
    aud.to_csv(stage/"466个指数逐项复核.csv",index=False,encoding="utf-8-sig")
    pd.DataFrame(day_rows).to_parquet(stage/"index_carry_daily_audit.parquet",index=False,compression="zstd")
    audit_rows.to_parquet(stage/"index_carry_audit.parquet",index=False,compression="zstd")
    pd.DataFrame(deltas).rename(columns=dict(scope_id="指数行情标识",index_name="指数名称",direction="变更方向",
        security_code="成分代码",security_name="成分名称",first_later_complete_file="首份证实差异的业务日",
        date_or_eligibility_event="规则推定变动日或交易资格生效日",date_attribution="日期解释",event_source="佐证来源",
        event_source_locally_received_at="佐证本地取得时间",issuer_news_document="本地公司公告新闻",
        company_event_known_locally_at="公司事件当时收件时间")).to_csv(stage/"六个指数调样成分明细.csv",index=False,encoding="utf-8-sig")
    info=dict(client=checks,indices=len(cases),outcomes=dict(Counter(audit_rows.outcome)),changes=len(deltas),
        as_of="当时仅沿用已收全表；后验核实只用于审计。此前取得的公司ST公告不能单独证明指数调样，本地规则归档晚于午前。",
        full_members="逐券比较完整原样本，包含存托凭证及三组跨境篮子中所有香港证券；股日因子另仅投射有证在市A股。",
        endpoint_note="基线为11月20日业务日；11月23日上午取得。两端名单相同并不证明未观测日期无临时往返。",
        source24_missing="缺直接11月24日表的96项在11月25日下午抓取编制方时返回HTTP 403，当天11月25日完整名单另有证据。",
        cni_history_check="编制方download-history接口的五份11/23请求返回10/30的月末历史样本；未作为11/23日表。",
        sample_clock="日期归因的国证A指规则11月25日20:06取得；其余规则与沪股通资格原件本次取得，均不进入历史午前选择。")
    (stage/"index_carry_audit.json").write_text(json.dumps(info,ensure_ascii=False,indent=2),encoding="utf8")
    return info


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage",type=Path,required=True)
    args=parser.parse_args()
    print(json.dumps(build(args.stage),ensure_ascii=False,indent=2))
