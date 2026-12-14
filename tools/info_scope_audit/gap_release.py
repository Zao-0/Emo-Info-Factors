"""Publish a point-in-time revision of the THS index release from the 210 rechecks."""
from collections import Counter
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

import pandas as pd

from tools.info_scope_audit.exchange_release import CDR, CUTOFF, DAY, MASTER, OUT, TZ
from workspace_paths import PROJECT_ROOT


REVIEW = OUT.parent / "20261125_gap_review"
GROUPS = {
    "sse": {"current_undated"},
    "prior": {"older_only", "corroborated_older_roster"},
    "misc": {"no_roster", "interval_check_failed", "parent_check_failed"},
}
RESULT = {"verified": "已补齐可下发", "outside": "已核实不适用普通A股", "unresolved": "待核"}


def reason_text(reason):
    if reason == "official_named_constituents_dated_2026-11-25":
        return "重新取得编制方完整文件，逐行核对代码、成员和11月25日业务日期。"
    if reason == "official_2026-11-25_roster_received_next_trading_morning":
        return "次日午前取得编制方11月25日完整名单，逐券核验通过。"
    if reason.startswith("publisher_file_dated_"):
        return "编制方返回的最新具名文件仍标注 " + reason.removeprefix("publisher_file_dated_")
    return reason


def clean_records(frame):
    return frame.astype(object).where(frame.notna(), None).to_dict("records")


def totals(rows):
    return dict(total=len(rows), strict=sum(r["eligible_strict"] for r in rows),
                current_including_undated=sum(r["eligible_including_undated_current"] for r in rows),
                outside_stock_scope=sum(r["exclude_from_a_share_fanout"] for r in rows),
                candidate_stock_scopes=sum(not r["exclude_from_a_share_fanout"] for r in rows),
                confirmed_a_equity_scopes=sum(r["confirmed_a_equity_universe"] for r in rows),
                unclassified_stock_applicability=sum(not (r["exclude_from_a_share_fanout"] or r["confirmed_a_equity_universe"]) for r in rows),
                strict_old_baseline=sum(r["old_strict_55"] for r in rows),
                new_strict=sum(r["new_vs_old_55"] for r in rows),
                old_baseline_missing_now=sum(r["old_strict_55"] and not r["eligible_strict"] for r in rows),
                excluded_by_asset=dict(Counter(r["asset_status"] for r in rows if r["exclude_from_a_share_fanout"])),
                remaining_gap=sum(not (r["eligible_strict"] or r["exclude_from_a_share_fanout"]) for r in rows),
                by_status=dict(Counter(r["status"] for r in rows)))


def build():
    base = json.loads((OUT / "index_summary.json").read_bytes())
    catalog = clean_records(pd.read_parquet(OUT / "index_catalog.parquet"))
    by_id = {r["quote_id"]: r for r in catalog}
    remaining = {q for q, r in by_id.items() if not (r["eligible_strict"] or r["exclude_from_a_share_fanout"])}
    if len(by_id) != 580 or len(remaining) != 210:
        raise ValueError("Unexpected starting release")
    active = pd.read_parquet(MASTER / "stock_days.parquet", columns=["symbol", "stock_id", "stock_name"],
                             filters=[("day", "=", DAY)]).set_index("symbol", verify_integrity=True)
    stock_ids = pd.read_parquet(MASTER / "stock_master.parquet", columns=["stock_id", "symbol"]).set_index("symbol").stock_id
    if not stock_ids.index.is_unique:
        raise ValueError("Ambiguous permanent symbol ID")
    previous_edges = pd.read_parquet(OUT / "index_members.parquet")
    previous_evidence = pd.read_parquet(OUT / "index_evidence.parquet")
    decisions, new_edges, new_evidence = [], [], []
    revised = set()
    observed = [datetime.fromisoformat(base["latest_accepted_evidence_at"])]
    digest = sha256(Path(__file__).read_bytes())
    for path in (OUT / "index_catalog.parquet", OUT / "index_members.parquet", OUT / "index_evidence.parquet",
                 OUT / "index_summary.json", MASTER / "stock_days.parquet", MASTER / "stock_master.parquet"):
        digest.update(path.read_bytes())
    checked_hashes = {}
    for prefix, statuses in GROUPS.items():
        files = [REVIEW / f"{prefix}_{name}.parquet" for name in ("decisions", "members")]
        for path in files:
            digest.update(path.read_bytes())
        checks = pd.read_parquet(files[0])
        members = pd.read_parquet(files[1])
        expected = {q for q in remaining if by_id[q]["status"] in statuses}
        if checks.quote_id.duplicated().any() or set(checks.quote_id) != expected:
            raise ValueError(f"{prefix} review does not account for its original gaps")
        if set(members.quote_id) != set(checks.loc[checks.decision == "verified", "quote_id"]):
            raise ValueError(f"{prefix} decision and constituent files disagree")
        if members.duplicated(["quote_id", "symbol"]).any():
            raise ValueError(f"{prefix} contains duplicate securities")
        grouped = {q: part for q, part in members.groupby("quote_id")}
        for check in clean_records(checks):
            q = check["quote_id"]
            row = by_id[q]
            verdict = check["decision"]
            before = row["status_cn"]
            reason = reason_text(check["reason"])
            review_details = json.loads(check["verification"]) if check.get("verification") else {}
            review_time = datetime.fromisoformat(check["observed_at"])
            if review_time.tzinfo is None or review_time > datetime.now(TZ):
                raise ValueError(f"Invalid evidence receipt time for {q}")
            for key in ("identity_observed_at", "available_at"):
                if check.get(key):
                    review_time = max(review_time, datetime.fromisoformat(check[key]))
            if review_time >= datetime.fromisoformat(CUTOFF):
                raise ValueError("Receipt was unavailable by the release cutoff")
            observed.append(review_time)
            native_count, active_count = None, None
            if verdict in {"verified", "outside"} and not all(check.get(k) for k in ("source", "sha256", "evidence")):
                raise ValueError(f"Missing provenance for {q}")
            payload = check.get("evidence") or ""
            if payload.startswith("{"):
                if sha256(payload.encode()).hexdigest() != check["sha256"]:
                    raise ValueError(f"Changed evidence manifest for {q}")
                artifacts = {PROJECT_ROOT / path: fingerprint for path, fingerprint in json.loads(payload).items()}
            else:
                artifacts = {REVIEW / payload: check["sha256"]} if payload else {}
            if check.get("identity_evidence"):
                artifacts[REVIEW / check["identity_evidence"]] = check["identity_sha256"]
            for path, expected_hash in artifacts.items():
                if path not in checked_hashes:
                    checked_hashes[path] = sha256(path.read_bytes()).hexdigest()
                if checked_hashes[path] != expected_hash:
                    raise ValueError(f"Changed evidence for {q}: {path}")
            if verdict == "verified":
                group = grouped[q]
                if (check["as_of"] != DAY or len(group) != check["native_count"] or
                        group[["symbol", "security_name"]].isna().any().any()):
                    raise ValueError(f"Incomplete or incorrectly dated source for {q}")
                symbols = set(group.symbol)
                unknown_a = {s for s in symbols if s not in stock_ids and s not in CDR and
                             re.fullmatch(r"(?:(?:60|68)\d{4}\.SH|(?:00|30)\d{4}\.SZ|(?:4|8|92)\d{4,5}\.BJ)", s)}
                if unknown_a:
                    verdict, reason = "unresolved", f"在市身份仍需核对的证券 {', '.join(sorted(unknown_a))}"
                else:
                    native_count = len(group)
                    active_count = len(symbols.intersection(active.index))
                    if not active_count:
                        raise ValueError(f"No active A-share projection for {q}; classify its scope before release")
                    revised.add(q)
                    for item in group.itertuples():
                        s = item.symbol
                        in_pool = s in active.index
                        new_edges.append(dict(quote_id=q, symbol=s, source_security_key=s,
                                              stock_id=stock_ids.get(s), stock_name=active.at[s, "stock_name"] if in_pool else None,
                                              source_member_name=item.security_name, security_evidence=CDR.get(s),
                                              is_depositary_receipt=s in CDR, is_active_a=in_pool,
                                              policy_strict=in_pool, policy_current=in_pool))
                    family, label = "publisher", "正式逐券名单已核实覆盖11月25日"
                    if check.get("basis") == "rule_reconstructed":
                        family, label = "exchange_and_methodology", "交易所当日名单及编制规则逐券核实"
                    elif review_details.get("effective_from") and review_details.get("effective_through"):
                        family, label = "official_interval", "编制方当期调样和完整具名明细逐券相符"
                        row["issuer_period_start"] = review_details["effective_from"]
                        row["issuer_period_end"] = review_details["effective_through"]
                    row.update(status="verified_gap_review", status_cn=label,
                               eligible_strict=True, eligible_including_undated_current=True,
                               native_count=native_count, active_a_count=active_count, source_as_of=check["as_of"],
                               source_observed_at=review_time.isoformat(), source=check["source"], sha256=check["sha256"],
                               selected_source_family=family, evidence_count=row["evidence_count"]+1,
                               dated_current_source_count=row["dated_current_source_count"]+1,
                               new_vs_old_55=not row["old_strict_55"], confirmed_a_equity_universe=True,
                               a_scope_class="已有普通A股适用证据")
                    new_evidence.append(dict(quote_id=q, family=family, source_as_of=check["as_of"],
                                             observed_at=review_time.isoformat(), native_count=native_count,
                                             source=check["source"], sha256=check["sha256"], distinct_named_symbols=native_count,
                                             active_a_count=active_count, selected=True, evidence=check["evidence"]))
            if verdict == "outside":
                row.update(status="outside_scope", status_cn="已核实不适用普通A股",
                           asset_status=check.get("asset_status") or "outside_A_scope", exclude_from_a_share_fanout=True,
                           confirmed_a_equity_universe=False, a_scope_class="该目录项不下发普通A股",
                           eligible_strict=False, eligible_including_undated_current=False)
            issuer_code = check.get("issuer_code") or review_details.get("issuer_code")
            file_codes = set(re.findall(r"https://oss-ch\.csindex\.com\.cn/[^\s|]*/cons/(\w+)cons\.xls\b",
                                        check["source"] or ""))
            if verdict == "verified" and len(file_codes) == 1 and (not issuer_code or issuer_code in file_codes):
                issuer_code = file_codes.pop()
                row["review_issuer_key"] = "CSI:" + issuer_code
            if issuer_code:
                row["review_issuer_code"] = issuer_code
            row["prior_source_issues"] = row["source_issues"]
            row["source_issues"] = reason
            if check.get("asset_status") == "equity_index":
                row.update(asset_status="equity_index", confirmed_a_equity_universe=True,
                           a_scope_class="已有普通A股适用证据")
            if verdict == "verified" and row.get("forwarded_check") == "verify_roster":
                row["prior_forwarded_check"] = row["forwarded_check"]
                row["forwarded_check"] = "verified_own_issuer_interval"
            row.update(review_decision=verdict, review_reason=reason, review_evidence=check.get("evidence"),
                       review_observed_at=review_time.isoformat())
            decisions.append(dict(行情标识=row["display_code"], 行情市场及内部码=q, 指数名称=row["name"],
                                  原因分组=before, 本轮结果=RESULT[verdict], 核查说明=reason,
                                  文件业务日或核定适用日=check.get("as_of"), 名单证券数=native_count, 在库普通A股数=active_count,
                                  核查时间=review_time.isoformat(), 证据来源=check.get("source"), 证据文件=check.get("evidence")))
    if len(decisions) != len(remaining):
        raise ValueError("Incomplete gap review")
    edges = pd.concat([previous_edges[~previous_edges.quote_id.isin(revised)], pd.DataFrame(new_edges)], ignore_index=True)
    strict_edges = edges[edges.policy_strict]
    if (edges.duplicated(["quote_id", "source_security_key"]).any() or strict_edges.stock_id.isna().any()
            or strict_edges.duplicated(["quote_id", "stock_id"]).any()
            or strict_edges.groupby("quote_id").size().to_dict() !=
            {r["quote_id"]: r["active_a_count"] for r in catalog if r["eligible_strict"]}):
        raise ValueError("Published strict edges do not reconcile with the directory")
    previous_evidence.loc[previous_evidence.quote_id.isin(revised), "selected"] = False
    evidence = pd.concat([previous_evidence, pd.DataFrame(new_evidence)], ignore_index=True)
    destination = REVIEW / "releases" / digest.hexdigest()[:16]
    if destination.exists():
        return destination
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=REVIEW) as tmp:
        stage = Path(tmp) / "release"
        stage.mkdir()
        frame = pd.DataFrame(catalog)
        frame.to_parquet(stage / "index_catalog.parquet", index=False)
        edges.to_parquet(stage / "index_members.parquet", index=False)
        evidence.to_parquet(stage / "index_evidence.parquet", index=False)
        review = pd.DataFrame(decisions).sort_values("行情标识")
        review.to_csv(stage / "210项缺口复核.csv", index=False, encoding="utf-8-sig")
        review[review["本轮结果"] == "待核"].to_csv(stage / "剩余缺口.csv", index=False, encoding="utf-8-sig")
        public = frame[["display_code", "quote_id", "name", "status_cn", "source_as_of", "source_observed_at",
                        "native_count", "active_a_count", "eligible_strict", "source"]].copy()
        public.columns = ["行情标识", "行情市场及内部码", "指数名称", "核验状态", "名单业务日或适用日", "名单取得时间",
                          "源名单证券数", "在库普通A股数", "允许自动下发", "来源"]
        public.to_csv(stage / "沪深京指数核验.csv", index=False, encoding="utf-8-sig")
        public[frame.is_a_important].to_csv(stage / "A股重要指数核验.csv", index=False, encoding="utf-8-sig")
        summary = dict(as_of=DAY, cutoff=CUTOFF, release_published_at=datetime.now(TZ).isoformat(),
                       latest_accepted_evidence_at=max(observed).isoformat(),
                       cutoff_meaning="11月25日收盘后复核的指数名单，按本版实际发布时间控制使用。",
                       baseline=base["release_published_at"], universe=totals(catalog),
                       a_important_d2=totals([r for r in catalog if r["is_a_important"]]),
                       old_web_573_comparable=totals([r for r in catalog if r["in_web_573"]]),
                       index_member_records=len(edges), source_evidence_records=len(evidence),
                       original_gaps=len(decisions), outcomes=review["本轮结果"].value_counts().to_dict(),
                       strict_edges=len(strict_edges), current_edges=int(edges.policy_current.sum()))
        (stage / "index_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf8")
        if not destination.exists():
            stage.rename(destination)
    return destination


if __name__ == "__main__":
    print(build())
