"""Query the 25 November directory audit, preserving each vendor's scope identity."""
import argparse
import csv
import json
from pathlib import Path

import pyarrow.parquet as pq

OUT = Path(__file__).resolve().parents[2] / "data/info_scope_audit/20261125"
DAY = "2026-11-25"
FIELDS = ("inventory_id", "name", "registry", "category", "quote_code", "canonical_scope",
          "roster_status", "source_as_of", "available_at", "full_raw_count", "active_A_ids",
          "roster_source", "scope_version", "provider_attempt_status", "provider_attempt_issue",
          "client_checked_carried_1125", "identity_basis", "issuer_source_as_of", "issuer_roster_source",
          "client_source_as_of", "client_roster_source", "stocklink_quote_identity", "evidence_comparison")


def allowed(row, policy):
    if policy == "confirmed":
        return row["eligible_1125_at_1126_noon"]
    if policy != "latest-file":
        raise ValueError("Unknown roster policy")
    if not row["broadcast_eligible"] or not row["source_known_by_1126_noon"]:
        return False
    if row["source_family"] == "ths_client":
        return bool(row["available_at"] and row["available_at"][:10] == DAY)
    return (row["provider_attempt_status"] == "complete" and row["available_at"]
            and row["available_at"][:10] == DAY)


def summary(row, policy):
    eligible = bool(allowed(row, policy))
    if eligible:
        status = "confirmed_membership" if policy == "confirmed" else "latest_checked_file"
    elif not row["full_roster"]:
        status = row["roster_status"]
    elif not row["active_A_ids"]:
        status = "no_link_to_active_A_stock"
    elif not row["broadcast_eligible"]:
        status = "scope_or_asset_identity_unconfirmed"
    else:
        status = "effective_date_or_observation_time_unconfirmed"
    return {**{k: row[k] for k in FIELDS}, "eligible_for_query": eligible, "query_status": status}


def query(*, scope=None, symbol=None, name=None, gaps=None, policy="confirmed", directory=OUT):
    if sum(v is not None for v in (scope, symbol, name, gaps)) != 1:
        raise ValueError("Select one scope, symbol, exact name, or registry to audit")
    catalog = directory / "board_index_inventory.parquet"
    edges = directory / "board_index_members.parquet"
    result = dict(audited_on=DAY, decision_cutoff="2026-11-26T12:00:00+08:00",
                  stock_master_date=DAY, policy=policy)
    if gaps is not None:
        rows = pq.read_table(catalog, filters=[("registry", "=", gaps)]).to_pylist()
        if not rows:
            raise KeyError(gaps)
        target = [r for r in rows if r["roster_status"] != "non_equity"
                  and r["category"] not in {"股票筛选名单", "其他指数报价"}
                  and (gaps != "CSI_series_registry" or r["native_asset_class"] == "股票")]
        issues = [summary(r, policy) for r in target if not allowed(r, policy)]
        return dict(result, registry=gaps, catalogued=len(rows), outside_scope=len(rows)-len(target),
                    unavailable=len(issues), details=issues)
    if name is not None:
        rows = pq.read_table(catalog, filters=[("name", "=", name)]).to_pylist()
        return dict(result, candidates=[summary(r, policy) for r in rows])
    if symbol is not None:
        links = pq.read_table(edges, columns=["inventory_id"], filters=[
            ("symbol", "=", symbol.upper()), ("edge_status", "=", "active_A")])
        keys = set(links["inventory_id"].to_pylist())
        rows = pq.read_table(catalog, filters=[("inventory_id", "in", list(keys))]).to_pylist() if keys else []
        return dict(result, symbol=symbol.upper(), memberships=[summary(r, policy) for r in rows if allowed(r, policy)])
    rows = pq.read_table(catalog, filters=[("inventory_id", "=", scope)]).to_pylist()
    if len(rows) != 1:
        raise KeyError(scope)
    row = rows[0]
    state = summary(row, policy)
    if not state["eligible_for_query"]:
        return dict(result, scope=state, member_count=None, members=None)
    stocks = pq.read_table(edges, columns=["stock_id", "symbol"], filters=[
        ("inventory_id", "=", scope), ("edge_status", "=", "active_A")]).to_pylist()
    if len({s["stock_id"] for s in stocks}) != row["active_A_ids"]:
        raise ValueError(f"Published roster and active member count disagree for {scope}")
    return dict(result, scope=state, member_count=len(stocks), members=stocks)


def export_review(path, directory=OUT):
    inventory = pq.read_table(directory / "board_index_inventory.parquet").to_pylist()
    checks = pq.read_table(directory / "provider_index_catalog.parquet").to_pylist()
    providers = {r["code"]: r for r in checks}
    if len(providers) != len(checks):
        raise ValueError("The review export needs a THS market-qualified key to disambiguate these codes")
    rows = []
    registry_labels = {"THS_client_current": "同花顺客户端", "THS_web_review": "同花顺网页指数目录"}
    for r in inventory:
        if r["registry"] not in registry_labels or r["category"] == "股票筛选名单":
            continue
        web = r["registry"] == "THS_web_review"
        if web and r["category"] != "指数":
            continue
        official = providers.get(r["quote_code"]) if web else None
        if r["roster_status"] == "non_equity":
            state = "基金、债券等非股票项目"
        elif allowed(r, "confirmed"):
            state = "11月25日有效，已连接在市A股"
        elif r["roster_status"] == "partial":
            state = "仅有部分成分"
        elif not r["full_roster"]:
            state = "缺可核全名单"
        elif not r["active_A_ids"]:
            state = "完整名单未连接到在市A股"
        elif r["broadcast_eligible"]:
            state = "有其他业务日的完整名单"
        else:
            state = "有名单，资产或作用域身份待核"
        rows.append({"目录":registry_labels[r["registry"]], "类别":r["category"], "项目":r["name"],
                     "唯一标识":r["inventory_id"], "11月25日核验结果":state, "采用名单的业务日":r["source_as_of"],
                     "名单取得时间":r["available_at"], "全名单原始成员数":r["full_raw_count"],
                     "可连接在市A股数":r["active_A_ids"] if r["full_roster"] else None,
                     "最近可核编制方名单业务日":r["issuer_source_as_of"], "客户端指数行情标识":r["stocklink_quote_identity"],
                     "本轮编制方完整文件业务日":official["source_as_of"] if official and official["provider_status"]=="complete" else None,
                     "本轮编制方取数状态":official["provider_status"] if official else None,
                     "编制方取数问题":official["issue"] if official else None,
                     "成员来源":r["roster_source"], "作用域核验依据":r["identity_basis"]})
    with Path(path).open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    selector = parser.add_mutually_exclusive_group(required=True)
    selector.add_argument("--scope", help="Fully qualified inventory_id.")
    selector.add_argument("--symbol", help="Exchange-qualified A-share symbol.")
    selector.add_argument("--name", help="Look up exact names without merging similarly named products.")
    selector.add_argument("--gaps", metavar="REGISTRY", help="List unavailable scopes and reasons for a registry.")
    selector.add_argument("--export-review", type=Path, help="Write the board and public index coverage table in Chinese.")
    parser.add_argument("--policy", choices=["confirmed", "latest-file"], default="confirmed",
                        help="confirmed requires membership valid on 25 November. latest-file also admits "
                             "a full provider file actually retrieved on 25 November, using its own business date.")
    args = vars(parser.parse_args())
    review = args.pop("export_review")
    if review:
        print(export_review(review))
    else:
        print(json.dumps(query(**args), ensure_ascii=False, indent=2))
