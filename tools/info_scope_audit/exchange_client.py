"""Cross-check 11/25 THS index rosters against independent full constituent files."""
from collections import Counter, defaultdict
from hashlib import sha256
from io import BytesIO
import json
from zipfile import ZipFile

import pyarrow as pa
import pyarrow.parquet as pq

from tools.info_scope_audit.client_catalog import OUTPUT, enumerate_nodes, token_info
from tools.info_scope_audit.client_index_links import ARCHIVE, current_reference, load_links, older_reference


OUT = OUTPUT.parent / "20261125_exchange"


def rows(base, stem):
    return pq.read_table(base / (stem + ".parquet")).to_pylist()


def exchange_reference(out, project, official, official_symbols):
    """The exchange reference keeps the entire flagged membership and its raw hashes."""
    row = official.get((project["quote_market"], project["external_code"]))
    if not row:
        return None
    symbols = official_symbols[row["quote_market"], row["code"]]
    if row["name"] != project["name"] or len(symbols) != row["index_level_count"]:
        return None
    for path, digest in json.loads(row["raw_hashes"]).items():
        if sha256((out / path).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Exchange response checksum mismatch: {path}")
    return dict(idx=row["code"], day=row["effective_date"], symbols=symbols,
                sha=row["sha256"], url=row["source_url"], raw_source=row["raw_path"],
                observed_at=row["available_at"])


def historical_anchor(anchor):
    with ZipFile(ARCHIVE) as z:
        boards = json.loads(z.read("11月23日取证/index_1123_boards.json"))["boards"]
        record = next(r for r in boards if r["webcode"]==anchor["webcode"])
        with ZipFile(BytesIO(z.read("11月23日取证/index_provider_raw_files.zip"))) as raw:
            ref = older_reference(record,raw)
    if not ref or ref["sha"]!=anchor["validation_sha256"] or ref["idx"]!=anchor["validation_issuer_code"]:
        raise ValueError("Historical reference does not reproduce the primary quote's provenance")
    return dict(ref,observed_at=anchor["observed_at"])


def build(out=OUT):
    menu = {r["quote_id"]:r for r in rows(out, "universe_catalog") if r["is_d2"]}
    previous = {r["quote_identity"]:r for r in rows(OUTPUT, "verified_client_index_catalog")}
    provider = {r["webcode"]:r for r in rows(OUTPUT, "provider_index_catalog")}
    provider_symbols = defaultdict(set)
    for r in rows(OUTPUT, "provider_index_members"):
        provider_symbols[r["webcode"]].add(r["symbol"])
    official = {(r["quote_market"],r["code"]):r for r in rows(out, "official_catalog")}
    official_symbols = defaultdict(set)
    for r in rows(out, "official_members"):
        if r["index_level_member"]:
            official_symbols[r["quote_market"],r["code"]].add(r["symbol"])
    links, receipt = load_links(OUTPUT)
    nodes, _ = enumerate_nodes("after")

    # Only the published 指标股 roster families belong to this exact-name rule.
    # A 同花顺概念、沪港通 stock-selection list or industry with the same stocks
    # cannot identify a named exchange index on its own.
    named = defaultdict(list)
    for n in nodes.values():
        if (n["source_file"] in {"block_c6.ini","block_d18f.ini"}
                and n["node_role"]=="a_share_roster" and n["origin"]=="BLOCK_STOCK_CONTEXT"):
            named[n["scope_name"]].append(n)
    grouped_futures = defaultdict(dict)
    for contract, value in links.get("Stock_128_QH_X",{}).items():
        group = frozenset(value.split(","))
        if len(group)==2 and group <= menu.keys() and len({menu[q]["name"] for q in group})==1:
            for q in group:
                grouped_futures[q][next(iter(group-{q}))] = (contract,value)

    catalog, members, audit = [], [], []
    for quote, project in menu.items():
        if quote in previous:
            continue
        code, web, name = project["external_code"], project["quote_code"], project["name"]
        base = dict(quote_id=quote, quote_market=project["quote_market"], code=code, webcode=web, name=name)
        choices = []
        for n in named.get(name,[]):
            direct = links["stock_255_K_X"].get(n["client_internal_key"])
            if direct and direct!=quote:
                continue
            # Names reused on different venues require their own identity evidence.
            if sum(m["name"]==name for m in menu.values())!=1 and not direct:
                continue
            choices.append((n,web,"named_index_constituent_node",n["evidence"]))
        for partner,(contract,value) in grouped_futures[quote].items():
            anchor = previous.get(partner)
            if anchor and anchor["name"]==name:
                n = nodes[anchor["node_id"]]
                choices.append((n,anchor["webcode"],"same_futures_underlying_and_verified_index_node",
                    f"client_index_link_evidence.zip#StockLink.ini:Stock_128_QH_X:{contract}={value} | "+n["evidence"]))
        verified = []
        for n,pweb,basis,evidence in choices:
            typed = {token_info(t)[3]:t for t in n["tokens"]}
            if None in typed or len(typed)!=len(n["tokens"]):
                continue
            ref = exchange_reference(out,project,official,official_symbols)
            if not ref:
                p = provider.get(pweb)
                if p and p["provider_status"]=="complete":
                    if p["raw_count"]!=len(typed) or provider_symbols[pweb]!=typed.keys():
                        continue
                    ref = current_reference(OUTPUT,p,provider_symbols[pweb])
                    ref["observed_at"] = p["observed_at"]
                elif basis=="same_futures_underlying_and_verified_index_node":
                    anchor = next(a for a in previous.values() if a["webcode"]==pweb)
                    ref = historical_anchor(anchor)
                else:
                    continue
            if ref["symbols"]!=typed.keys():
                continue
            verified.append((n,typed,basis,evidence,ref))
        reason = "no_qualified_named_or_shared_underlying_node"
        if choices:
            reason = "independent_full_set_unavailable_or_mismatch"
        if verified and len({frozenset(v[1]) for v in verified})==1:
            n,typed,basis,evidence,ref = sorted(verified,key=lambda v:v[0]["node_id"])[0]
            observed = max(n["observed_at"], project["verified_at"], ref["observed_at"])
            if basis=="same_futures_underlying_and_verified_index_node":
                observed = max(observed,receipt["observed_at"])
            if project["name"]=="科创50":
                node = nodes["block_c2d5.ini:C91E"]
                if node["scope_name"]!=name+"指数代码" or node["tokens"]!=(quote,):
                    raise ValueError("科创50 client quote identity changed")
                evidence += " | "+node["evidence"]
            row = dict(base, raw_count=len(typed), domestic_count=len(typed), client_node_id=n["node_id"],
                source_as_of="2026-11-25", source_kind="ths_client_confirmed_index_node",
                observed_at=observed, roster_observed_at=n["observed_at"], identity_basis=basis,
                evidence=evidence, sha256=n["sha256"], client_version=n["version"],
                validation_as_of=ref["day"],validation_issuer_code=ref["idx"],validation_sha256=ref["sha"],
                validation_url=ref["url"], validation_raw_source=ref["raw_source"])
            if n["version"].split("|")[-1]!="20261125":
                raise ValueError(f"Non-11/25 client version: {n['version']}")
            catalog.append(row)
            members.extend(dict(quote_id=quote, quote_market=project["quote_market"], code=code, webcode=web,
                                symbol=s, raw_token=t, source_as_of=row["source_as_of"])
                           for s,t in sorted(typed.items()))
            reason = "complete_same_day_crosscheck" if ref["day"]==row["source_as_of"] else "complete_prior_day_set_equal"
        audit.append(dict(base,status=reason,candidate_node_ids=sorted({v[0]["node_id"] for v in choices})))
    for stem, result in (("client_extra_catalog",catalog),("client_extra_members",members),("client_extra_audit",audit)):
        pq.write_table(pa.Table.from_pylist(result),out/(stem+".parquet"),compression="zstd")
    summary = dict(d2_count=len(menu), previously_verified=sum(q in menu for q in previous),
                   new_count=len(catalog),new_member_rows=len(members),statuses=dict(Counter(r["status"] for r in audit)),
                   new_index_quote_ids=[r["quote_id"] for r in catalog])
    (out/"client_extra_summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
    return summary


if __name__=="__main__":
    print(json.dumps(build(),ensure_ascii=False))
