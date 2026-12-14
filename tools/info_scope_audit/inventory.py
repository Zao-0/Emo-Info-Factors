"""Offline point-in-time coverage of the named THS and CSI registries."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import csv
import hashlib
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from urllib.parse import urlparse
from zipfile import ZipFile

import pyarrow as pa
import pyarrow.parquet as pq

from tools.info_factor_demo.client_rosters import _ini
from tools.info_factor_demo.reference import build_reference
from workspace_paths import PROJECT_ROOT

DAY = "2026-11-25"
NEXT = "2026-11-26"
TZ = timezone(timedelta(hours=8))
TYPES = {"board":"概念", "region":"地域", "ths_industry":"行业", "style":"风格", "index":"指数",
         "commodity_equity_board":"期股联动", "stock_screen":"股票筛选名单"}
EDGES = pa.schema([(k,pa.string()) for k in ("inventory_id","source_symbol","symbol","stock_id","edge_status")])


def _str(value):
    return str(value) if value is not None else None


def _known(stamp, day):
    if not stamp or len(str(stamp))<=10:
        return False
    return datetime.fromisoformat(str(stamp).replace("Z","+00:00")) < datetime.fromisoformat(day+"T12:00:00+08:00")


def _official_id(url):
    parsed = urlparse(url or "")
    if parsed.hostname not in {"oss-ch.csindex.com.cn","www.csindex.com.cn"}:
        return None
    m = re.fullmatch(r"([a-zA-Z0-9]+)(?:cons|closeweight)\.xls[x]?",parsed.path.split("/")[-1],flags=re.I)
    return m.group(1).upper() if m else None


def _catalogue_row(registry, category, key, name, **attrs):
    default = dict(inventory_id=f"{registry}|{category}|{key}", registry=registry, category=category,
         registry_key=key, name=name, registry_snapshot=None, registry_observed_at=None, direct_catalogue=True, registry_evidence=None,
         registry_observed_named=None, registry_observed_coverage=None, canonical_scope=None, identity_basis=None,
         source_family=None, source_as_of=None, available_at=None, roster_source=None, scope_version=None,
         roster_status="missing", provider_attempt_status=None, provider_attempt_issue=None,
         carry_rule=None, native_asset_class=None, native_category=None, quote_code=None,
         full_raw_count=None, notes=None,client_node_id=None,aliases=None,
         issuer_source_as_of=None, issuer_available_at=None, issuer_roster_source=None,
         issuer_roster_status=None, issuer_scope_version=None, issuer_raw_count=None, issuer_domestic_count=None,
         client_source_as_of=None, client_available_at=None, client_roster_source=None, client_scope_version=None,
         client_raw_count=None, client_domestic_count=None, stocklink_section=None, stocklink_raw_target=None,stocklink_quote_identity=None,
         evidence_comparison=None, issuer_only_A_ids=None, client_only_A_ids=None)
    return dict(default, **attrs)


class Inventory:
    def __init__(self,ref,writer):
        self.ref, self.writer = ref,writer
        self.rows = []
        self.ids = set()
        self.codes = defaultdict(set)
        self.buffer = []
        self.active = {r["stock_id"] for r in ref.stock_days(DAY)}
        for sym in ref.by_symbol:
            self.codes[sym.split(".")[0]].add(sym)

    def add(self,row,members=()):
        key = row["inventory_id"]
        if key in self.ids:
            raise ValueError("Duplicate inventory identity: "+key)
        self.ids.add(key)
        symbols = set(members)
        mapped,active = set(),set()
        for raw in sorted(symbols):
            symbol = raw if raw in self.ref.by_symbol else None
            if not symbol and raw in self.codes and len(self.codes[raw])==1:
                symbol = next(iter(self.codes[raw]))
            sid = self.ref.by_symbol.get(symbol)
            if sid:
                mapped.add(sid)
                if sid in self.active:
                    active.add(sid)
            self.buffer.append(dict(inventory_id=key,source_symbol=raw,symbol=symbol,stock_id=sid,
                                    edge_status="active_A" if sid in self.active else "historical_A" if sid else "outside_or_unbound"))
        if len(self.buffer)>10000:
            self.flush()
        row.update(stored_member_keys=len(symbols), mapped_A_ids=len(mapped), active_A_ids=len(active),
                   bidirectional_A_lookup=bool(mapped),
                   full_roster=row["roster_status"] in {"complete","complete_domestic_subset"},
                   dated_roster=bool(row["source_as_of"]), exact_1125=(row["source_as_of"]==DAY),
                   source_known_by_1125_noon=_known(row["available_at"],DAY),
                   source_known_by_1126_noon=_known(row["available_at"],NEXT))
        scope_ok = row["category"] in {"地域","地域上级树节点","行业","风格","概念","期股联动","证监会行业"}
        index_ok = row["category"] in {"指数","境内指数报价"} and row["native_asset_class"]=="股票"
        row["broadcast_eligible"]=bool((scope_ok or index_ok) and row["full_roster"] and row["dated_roster"] and
                                      active and row["source_family"] in {"ths_client","index_publisher"})
        row["client_checked_carried_1125"] = bool(row["source_family"]=="ths_client" and row["source_as_of"] and
                                          row["source_as_of"]<DAY and (row["available_at"] or "")[:10]==DAY)
        row["eligible_1125_at_1126_noon"] = bool(row["broadcast_eligible"] and
              (row["exact_1125"] or row["client_checked_carried_1125"]) and row["source_known_by_1126_noon"])
        self.rows.append(row)

    def flush(self):
        if self.buffer:
            self.writer.write_table(pa.Table.from_pylist(self.buffer,schema=EDGES))
            self.buffer.clear()


def _client_values(r):
    return dict(canonical_scope=r["scope_id"],identity_basis="versioned_native_project",source_family="ths_client",
                source_as_of=r["source_effective_day"],available_at=r["available_at"],roster_source=r["source"],
                scope_version=r["source_version"],roster_status="complete",full_raw_count=len(r["symbols"]),
                carry_rule="complete client version through next verified replacement")


def _add_client(inv,root,out):
    read=lambda name:pq.read_table(out/(name+".parquet")).to_pylist()
    nodes={r["node_id"]:r for r in read("current_client_catalog")}
    by_node=defaultdict(set)
    for batch in pq.ParquetFile(out/"current_client_members.parquet").iter_batches(columns=["node_id","raw_token","symbol"]):
        for m in batch.to_pylist():
            by_node[m["node_id"]].add(m["symbol"] or m["raw_token"])
    bindings=defaultdict(list)
    for b in read("current_client_scope_bindings"):
        bindings[b["scope_type"],b["canonical_node_id"]].append(b)
    known_quotes=set()
    current={}
    represented=set()
    def client_row(kind,key,name,node_id):
        n=nodes[node_id]
        day=n["version"].rsplit("|",1)[-1]
        day=f"{day[:4]}-{day[4:6]}-{day[6:8]}" if len(day)==8 and day.isdigit() else None
        return _catalogue_row("THS_client_current",kind,key,name,registry_snapshot=DAY,registry_observed_at=n["observed_at"],registry_evidence=n["evidence"],
             registry_observed_named=n["raw_token_count"],registry_observed_coverage=n["node_role"],
             source_as_of=day,available_at=n["observed_at"],source_family="ths_client",
             scope_version=n["version"]+"#"+n["sha256"],roster_source=n["evidence"],
             carry_rule="last complete client version; first eligible noon 2026-11-26",
             canonical_scope=key,client_node_id=node_id)
    for (kind,canonical),rows in sorted(bindings.items()):
        # A single vector of constituents may be reachable through several native nav paths.
        b=min(rows,key=lambda r:(r["basis"]=="current_nav_quote_exact_named_constituent_list",r["scope_id"]))
        linked=nodes[b["node_id"]]
        n=nodes[canonical]
        members=by_node[b["node_id"]]
        row=client_row(TYPES.get(kind,kind),b["scope_id"],b["scope_name"],b["node_id"])
        if len(members)!=linked["raw_token_count"]:
            raise ValueError("Token count differs for "+linked["node_id"])
        for x in rows:
            represented.update((x["node_id"],x["canonical_node_id"]))
            if x["quote_code"]:
                known_quotes.add((kind,x["quote_code"]))
            current[x["catalogue_key"]]=dict(scope_id=x["scope_id"],scope_name=x["scope_name"],
                 scope_type=kind,source_effective_day=row["source_as_of"],available_at=row["available_at"],
                 source=b["evidence"],source_version=row["scope_version"],symbols=members)
        row.update(quote_code=b["quote_code"],identity_basis=b["basis"],roster_status="complete",
                   full_raw_count=linked["raw_token_count"],client_node_id=canonical,roster_source=b["evidence"],
                   native_asset_class="股票" if n["node_role"]=="a_share_roster" else "混合或待核",
                   aliases=json.dumps([x["scope_id"] for x in rows],ensure_ascii=False))
        inv.add(row,members)
    launch=root/"data/reference_sources/ths_client/20261125_launch"
    with ZipFile(launch/"after.zip") as z:
        tree=_ini(z.read("block_tree.ini"))
        style=_ini(z.read("block_BC0F.ini"))
        sentiment=_ini(z.read("block_CE32.ini"))
    # Administrative hierarchy parents are explicit set unions. This does not create an exchange-traded product.
    for key in ("4D","61"):
        node="block_47.ini:"+key
        sections={d[key] for d in tree.values() if key in d and d[key].startswith("@")}
        if len(sections)!=1:
            raise ValueError("Region hierarchy is ambiguous")
        children=list(tree[sections.pop()])
        sets=[by_node["block_47.ini:"+child] for child in children]
        if any(not x for x in sets):
            raise ValueError("Region parent has an incomplete child")
        members=set.union(*sets)
        row=client_row("地域上级树节点","地域/ths-local:"+key,nodes[node]["scope_name"],node)
        row.update(identity_basis="native hierarchy, full union of "+",".join(children),roster_status="complete",
                   full_raw_count=len(members),native_category="directory_parent_union")
        inv.add(row,members)
    # Two real named SW-independent THS industry scopes whose complete lists are missing.
    for key,scope in (("DF97","行业/881155"),("C6D5","行业/ths-local:C6D5")):
        node="block_dff8.ini:"+key
        if node in represented:
            continue
        row=client_row("行业",scope,nodes[node]["scope_name"],node)
        possible=set()
        for d in tree.values():
            if d.get(key,"").startswith("@"):
                for child in tree[d[key]]:
                    possible.update(by_node.get("block_dff8.ini:"+child,()))
        row.update(roster_status="partial" if possible else "missing",identity_basis="explicit_client_tree_key",
                   notes="Other Banks leaf has no stock list; unavailable child cannot be interpreted as empty.")
        inv.add(row,possible)
    nav=read("current_client_quote_navigation")
    nav_metadata={(n["source_node_id"],n["quote_market"],n["quote_code"]):n for n in nav}
    # Only the navigation branches explicitly classified as style or indices enter these denominators.
    for filename,ini in (("block_bc0f.ini",style),("block_ce32.ini",sentiment)):
        for parent,encoded in ini["BLOCK_STOCK_CONTEXT"].items():
            category="style" if parent=="BC12" else "index"
            for token in filter(None,encoded.split(",")):
                market,code=token.split(":",1)
                if (category,code) in known_quotes:
                    continue
                known_quotes.add((category,code))
                nav_id=filename+":"+parent
                context=nav_metadata.get((nav_id,market,code),{})
                name=context.get("quote_name") or f"{market}:{code}"
                row=client_row(TYPES[category],TYPES[category]+"/ths-nav:"+token,name,nav_id)
                row.update(identity_basis="native navigation token",quote_code=code,roster_status="missing",
                           notes="Quote/directory entry without a verified constituent binding.")
                if "可转债" in name:
                    row.update(roster_status="non_equity",notes="Convertible-bond quote series; equity holding list not established.")
                # The navigation node's count describes its children, not the quoted product.
                row["registry_observed_named"]=None
                inv.add(row)
    for n in nodes.values():
        kind=n["node_role"]
        if kind not in {"a_share_roster","mixed_roster"} or n["canonical_node_id"] in represented:
            continue
        if n["node_id"]!=n["canonical_node_id"]:
            continue
        row=client_row(n["source_family_name"],n["node_id"],n["scope_name"],n["node_id"])
        row.update(registry="THS_additional_native_rosters",inventory_id="THS_additional_native_rosters|"+n["node_id"],
                   identity_basis="native node only",roster_status="complete",full_raw_count=n["raw_token_count"])
        inv.add(row,by_node[n["node_id"]])
    for n in nodes.values():
        if n["source_file"] not in {"block_c6.ini","block_d18f.ini"} or n["node_role"]!="non_a_instrument_list":
            continue
        node=n["node_id"]
        row=client_row("指数","指数/THS_CLIENT:"+node,n["scope_name"],node)
        row.update(identity_basis="native indicator index with non-A tokens",roster_status="non_equity",
                   full_raw_count=n["raw_token_count"],native_asset_class="非A证券名单")
        inv.add(row,by_node[node])
    quotes=[]
    for q in read("current_client_index_instruments"):
        code=q["quote_market"]+":"+q["quote_code"]
        row=_catalogue_row("THS_client_quote_dictionary","境内指数报价" if q["domestic_equity_index_market"] else "其他指数报价",
                code,q["quote_name"],registry_snapshot=DAY,registry_observed_at=q["observed_at"],registry_evidence=q["name_evidence"],identity_basis=q["roster_status"],
                quote_code=q["quote_code"],native_category=q["market_type"],available_at=q["observed_at"])
        members=set()
        if q["roster_status"]=="one_named_roster":
            k=q["matched_named_rosters"][0]; n=nodes[k]; s=client_row("指数",code,q["quote_name"],k)
            members=by_node[k]
            row.update(canonical_scope=k,client_node_id=k,roster_status="complete",source_as_of=s["source_as_of"],
                      source_family="ths_client",roster_source=n["evidence"],scope_version=s["scope_version"],
                      full_raw_count=n["raw_token_count"],carry_rule=s["carry_rule"],
                      native_asset_class="股票" if n["node_role"]=="a_share_roster" else "混合或待核")
        quotes.append((row,members))
    return current,quotes


def _web_sources(root):
    path = root/"reports/新闻作用范围与板块复核_20261123.zip"
    with ZipFile(path) as z:
        def load(stem):
            return json.loads(z.read("11月23日取证/"+stem+".json"))
        return (load("daily_catalog")["boards"],load("index_1123_boards")["boards"],
                load("concepts_1123_members")["boards"])


def _provider_axis(row,members):
    if row["source_family"]=="index_publisher":
        row.update(issuer_source_as_of=row["source_as_of"],issuer_available_at=row["available_at"],
                   issuer_roster_source=row["roster_source"],issuer_roster_status=row["roster_status"],
                   issuer_scope_version=row["scope_version"],issuer_raw_count=row["full_raw_count"],
                   issuer_domestic_count=len(members))


def _stocklink_sources(out):
    file=out/"verified_client_index_catalog.parquet"
    if not file.exists():
        return {},{}
    proofs={}
    for r in pq.read_table(file).to_pylist():
        if r.get("provider_status")!="complete":
            continue
        key=(r["code"],r["webcode"])
        if key in proofs:
            raise ValueError(f"Duplicated StockLink proof {key}")
        proofs[key]=r
    members=defaultdict(set)
    for b in pq.ParquetFile(out/"verified_client_index_members.parquet").iter_batches(columns=["code","webcode","symbol"]):
        for r in b.to_pylist():
            if r["symbol"]:
                members[r["code"],r["webcode"]].add(r["symbol"])
    return proofs,members


def _apply_stocklink(inv,row,members,proof,client_stocks):
    node=proof.get("client_node_id") or proof.get("node_id")
    path=proof.get("evidence") or proof.get("provider_url") or f"verified_client_index_catalog.parquet#{node}"
    day=_str(proof["source_as_of"])
    at=_str(proof["observed_at"])
    raw=int(proof["raw_count"])
    domestic=int(proof["domestic_count"])
    if not (day and at and node and proof["stocklink_section"] and proof["stocklink_raw_target"] and raw and domestic==len(client_stocks)):
        raise ValueError("Incomplete StockLink evidence for "+row["inventory_id"])
    row.update(client_node_id=node,client_source_as_of=day,client_available_at=at,client_roster_source=path,
               client_scope_version=proof.get("sha256"),client_raw_count=raw,client_domestic_count=domestic,
               stocklink_section=proof["stocklink_section"],stocklink_raw_target=proof["stocklink_raw_target"],
               stocklink_quote_identity=proof["quote_identity"])
    # Archive dates and market-qualified identity separately even when only the client can supply today's data.
    asof=row["issuer_source_as_of"]
    if asof==day and row["issuer_roster_status"] in {"complete","complete_domestic_subset"}:
        def active_ids(stocks):
            ids=set()
            for sym in stocks:
                if sym not in inv.ref.by_symbol and len(inv.codes.get(sym,()))==1:
                    sym=next(iter(inv.codes[sym]))
                sid=inv.ref.by_symbol.get(sym)
                if sid in inv.active:
                    ids.add(sid)
            return ids
        issuer_ids,client_ids=active_ids(members),active_ids(client_stocks)
        row.update(issuer_only_A_ids=len(issuer_ids-client_ids),client_only_A_ids=len(client_ids-issuer_ids))
        if issuer_ids!=client_ids:
            row.update(evidence_comparison="same_effective_day_active_A_conflict",roster_status="conflict",
                       notes="Issuer and StockLink lists differ on the same effective date. Consult both source files.")
            return set()
        row["evidence_comparison"]="same_effective_day_active_A_agreement"
    else:
        row["evidence_comparison"]="different_effective_dates" if asof else "client_only"
    if asof and asof>day and asof==DAY:
        return members
    if row["native_asset_class"] in {"非股票","债券","固定收益","基金","多资产","期货","其他"}:
        return members
    if raw==domestic and domestic:
        row["native_asset_class"]="股票"
    row.update(source_family="ths_client",source_as_of=day,available_at=at,roster_source=path,
               scope_version=proof.get("sha256"),roster_status="complete" if raw==domestic else "complete_domestic_subset",
               full_raw_count=raw,carry_rule="observed complete StockLink client version through next verified replacement")
    return client_stocks


def _add_web(inv, root, out, current):
    web,index,concepts = _web_sources(root)
    idx = {r["code"]:r for r in index}
    concept = {r["code"]:r for r in concepts}
    latest, latest_members = {},defaultdict(set)
    current_file = out/"provider_index_catalog.parquet"
    if current_file.is_file():
        latest = {(r["code"],r["webcode"]):r for r in pq.read_table(current_file).to_pylist()}
        for batch in pq.ParquetFile(out/"provider_index_members.parquet").iter_batches(columns=["code","webcode","symbol"]):
            for r in batch.to_pylist():
                if r["symbol"]:
                    latest_members[r["code"],r["webcode"]].add(r["symbol"])
    stocklink,client_stocks=_stocklink_sources(out)
    official = defaultdict(list)
    official_stocklink=defaultdict(list)
    by_webcode = {}
    directories = json.loads((out/"provider_directories.json").read_text(encoding="utf-8")) if (out/"provider_directories.json").exists() else {}
    web_snaps = {r["catalogue_key"]:r for r in inv.ref.snapshots.values() if r.get("snapshot_date")=="2026-11-23"}
    for item in web:
        kind,code,name = item["namespace"],item["code"],item["name"]
        key = item["key"]
        snap = web_snaps[key]
        source_day = item.get("source_as_of")
        members = set(snap["symbols"])
        obs = item.get("observed_to") or snap["available_at"]
        raw_status = ("complete" if item.get("full") else "complete_domestic_subset"
                      if item.get("domestic_equity_scope_complete") else "partial" if members else "missing")
        row = _catalogue_row("THS_web_review",kind,key,name,registry_snapshot="2026-11-23",registry_observed_at=obs,
            registry_evidence=item["url"], registry_observed_named=item["member_count"],
            registry_observed_coverage=item["coverage"],quote_code=code,source_as_of=source_day,
            available_at=obs,roster_source=item.get("source_members_url") or item["sources"],
            source_family="web_observation",roster_status=raw_status,canonical_scope=key,
            identity_basis="provider_directory_project",full_raw_count=item.get("expected") if item.get("full") else None)
        if kind=="概念":
            row["direct_catalogue"]=concept[code]["identity_in_direct_navigation"]
        if kind=="风格":
            row["direct_catalogue"]=False
            row["notes"]="Style category derived from the October client navigation; November website observations."
        if kind!="指数":
            client = current.get(key)
            if client and client["scope_name"]==name and client["scope_type"]!="index":
                row.update(_client_values(client),identity_basis="same_vendor_category_code_and_exact_name")
                members=client["symbols"]
            inv.add(row,members)
            continue
        old = idx[code]
        webcode = old["webcode"]
        row["identity_basis"]="THS navigation webcode "+webcode
        url = old.get("member_url")
        if old.get("source_sha256") and source_day:
            row.update(source_family="index_publisher",scope_version=old["source_sha256"])
        new = latest.get((code,webcode))
        if new:
            row["registry_snapshot"]=DAY
            row["registry_observed_at"]=directories.get("ths_observed_at")
            row["registry_evidence"]=directories.get("ths_url",item["url"])
            row["provider_attempt_status"]=new["provider_status"]
            row["provider_attempt_issue"]=new.get("issue")
            if new["provider_status"]=="complete" and new.get("source_as_of") and (
                    not source_day or str(new["source_as_of"])>=source_day):
                members=latest_members[(code,webcode)]
                url=new["provider_url"]
                row.update(source_as_of=str(new["source_as_of"]),available_at=_str(new["observed_at"]),
                           roster_source=url,source_family="index_publisher",scope_version=new.get("sha256"),
                           roster_status="complete" if new["raw_count"]==new["domestic_count"] else "complete_domestic_subset",
                           full_raw_count=new["raw_count"])
            if new["provider_status"]=="non_equity":
                row["roster_status"]="non_equity";row["native_asset_class"]="非股票"
        if row["source_family"]=="index_publisher" and row["roster_status"] in {"complete","complete_domestic_subset"} and members:
            row["native_asset_class"]="股票"
        _provider_axis(row,members)
        source_id=None
        if row["source_family"]=="index_publisher" and row["roster_status"] in {"complete","complete_domestic_subset"}:
            source_id = _official_id(url)
            if source_id:
                official[source_id].append((dict(row),members))
        proof=stocklink.get((code,webcode))
        if proof:
            if proof["name"]!=name:
                raise ValueError("StockLink catalogue name differs for "+key)
            client_members=client_stocks.get((code,webcode),set())
            members=_apply_stocklink(inv,row,members,proof,client_members)
            row["identity_basis"]="THS website market-qualified quote ID in StockLink.ini mapped to native roster"
            validation_id=_official_id(proof.get("validation_url"))
            for issuer_id in {source_id,validation_id}-{None}:
                official_stocklink[issuer_id].append((proof,client_members))
        if (row["source_family"] in {"ths_client","index_publisher"} and
                (row["roster_status"] in {"complete","complete_domestic_subset"} or
                 row["roster_status"]=="conflict" and row["stocklink_quote_identity"])):
            by_webcode[webcode,name]=(row,members)
        inv.add(row,members)
    # Retain documented historical-only concept investigations separately from the registered website.
    seen={x["code"] for x in web if x["namespace"]=="概念"}
    for r in concepts:
        if r["code"] not in seen:
            inv.add(_catalogue_row("THS_historical_only","概念",r["code"],r["name"],registry_snapshot="2026-11-23",
                    direct_catalogue=False,registry_evidence=r["url"],registry_observed_coverage=r["coverage"],
                    notes="Historical baseline, not confirmed by the latest website catalogue."))
    return official,by_webcode,official_stocklink


def _add_quotes(inv,quotes,by_webcode):
    counts=Counter((q["quote_code"],q["name"]) for q,_ in quotes)
    identities={row["stocklink_quote_identity"]:(row,members) for row,members in by_webcode.values()
                if row["stocklink_quote_identity"]}
    for row,members in quotes:
        key=row["quote_code"],row["name"]
        source,stocks=identities.get(row["registry_key"],(None,()))
        if source is None and not members and row["category"]=="境内指数报价" and counts[key]==1 and key in by_webcode:
            source,stocks=by_webcode[key]
        if source:
            members=stocks
            for k in ("source_family","source_as_of","available_at","roster_source","scope_version","roster_status",
                      "native_asset_class","full_raw_count","carry_rule","client_node_id","stocklink_section",
                      "stocklink_raw_target","stocklink_quote_identity","evidence_comparison","issuer_only_A_ids","client_only_A_ids",
                      *(n for n in source if n.startswith(("issuer_","client_")) and not n.endswith("_1125"))):
                row[k]=source[k]
            row.update(identity_basis="native StockLink market-qualified quote ID" if source["stocklink_quote_identity"] else
                       "unique domestic quote code and exact name match the THS website index",
                       canonical_scope=source["canonical_scope"])
        inv.add(row,members)


def _add_official(inv, root, out, official, official_stocklink):
    from openpyxl import load_workbook
    live_file=out/"provider_csi_directory.xlsx"
    directories=json.loads((out/"provider_directories.json").read_text(encoding="utf-8"))
    if hashlib.sha256(live_file.read_bytes()).hexdigest()!=directories["csi_sha256"]:
        raise ValueError("CSI directory fingerprint mismatch")
    book=load_workbook(live_file,read_only=True,data_only=True)
    try:
        book.active.reset_dimensions()
        it=iter(book.active.values);header=next(it)
        entries=[dict(zip(header,values)) for values in it]
        indexes={str(r["指数代码"]):r for r in entries}
        if len(indexes)!=len(entries):
            raise ValueError("Duplicate issuer code")
    finally:
        book.close()
    provider_file=out/"provider_csi_catalog.parquet"
    current, current_stocks={},defaultdict(set)
    if provider_file.exists():
        current={r["code"]:r for r in pq.read_table(provider_file).to_pylist()}
        for batch in pq.ParquetFile(out/"provider_csi_members.parquet").iter_batches(columns=["code","symbol"]):
            for s in batch.to_pylist():
                if s["symbol"]:
                    current_stocks[s["code"]].add(s["symbol"])
    local=defaultdict(list)
    for r in pq.read_table(inv.ref.tables/"index_constituents.parquet").to_pylist():
        if r["complete"]:
            local[r["tracking_index_id"]].append(r)
    for code,r in indexes.items():
        row=_catalogue_row("CSI_series_registry","指数",code,r["指数简称"],registry_snapshot=DAY,
             registry_evidence=directories["csi_url"]+"#"+directories["csi_sha256"],registry_observed_at=directories["csi_observed_at"],native_asset_class=r["资产类别"],
             native_category=r["指数类别"],quote_code=code,canonical_scope="CSI:"+code,identity_basis="CSI_registry_code",
             notes="Issuer directory filtered to 中证系列指数; sample-count field is not a named roster.")
        members=set()
        candidates=official.get(code,[])
        if candidates:
            best,members=max(candidates,key=lambda x:(x[0]["source_as_of"],x[0]["available_at"]))
            row.update({k:best[k] for k in ("source_family","source_as_of","available_at","roster_source","scope_version",
                                            "roster_status","full_raw_count")})
            row["identity_basis"]="CSI issuer ID in constituent-file URL"
        elif code in local:
            records=local[code]
            first=records[0]
            members={x["symbol"] for x in records}
            row.update(source_family="index_publisher",source_as_of=first["as_of_date"],available_at=first["first_seen_at"],
                       roster_source=first["evidence"],roster_status="complete",full_raw_count=len(members))
        a=current.get(code)
        if a:
            row.update(provider_attempt_status=a["provider_status"],provider_attempt_issue=a["issue"])
            if a["provider_status"]=="complete" and a.get("source_as_of") and (
                    not row["source_as_of"] or str(a["source_as_of"])>=row["source_as_of"]):
                row.update(source_family="index_publisher",source_as_of=str(a["source_as_of"]),available_at=_str(a["observed_at"]),
                     roster_source=a["provider_url"],scope_version=a["sha256"],full_raw_count=a["raw_count"],
                     roster_status="complete" if a["raw_count"]==a["domestic_count"] else "complete_domestic_subset")
                members=current_stocks[code]
        _provider_axis(row,members)
        candidates=official_stocklink.get(code,())
        if candidates and r["资产类别"]=="股票":
            if len({frozenset(stocks) for _,stocks in candidates})>1:
                row.update(evidence_comparison="conflicting_StockLink_aliases",roster_status="conflict",
                           notes="More than one distinct, verified current client stock list maps to this issuer file.")
                members=set()
            else:
                proof,stocks=candidates[0]
                members=_apply_stocklink(inv,row,members,proof,stocks)
                row["identity_basis"]="CSI issuer constituent-file ID plus THS StockLink market-qualified quote ID"
        if r["资产类别"] not in {"股票","多资产"} and not members:
            row["roster_status"]="non_equity"
        inv.add(row,members)


def build_inventory(root=PROJECT_ROOT, out=None):
    root=Path(root);out=Path(out) if out else root/"data/info_scope_audit/20261125"
    out.mkdir(parents=True,exist_ok=True)
    ref=build_reference("2026-10-26",DAY,root)
    with TemporaryDirectory(dir=out) as tmp:
        stage=Path(tmp)
        with pq.ParquetWriter(stage/"board_index_members.parquet",EDGES,compression="zstd") as w:
            inv=Inventory(ref,w)
            current,quotes=_add_client(inv,root,out)
            official,web_proofs,official_stocklink=_add_web(inv,root,out,current)
            _add_quotes(inv,quotes,web_proofs)
            _add_official(inv,root,out,official,official_stocklink)
            inv.flush()
        rows=sorted(inv.rows,key=lambda r:r["inventory_id"])
        edge_count=pq.ParquetFile(stage/"board_index_members.parquet").metadata.num_rows
        if edge_count!=sum(r["stored_member_keys"] for r in rows):
            raise ValueError("Inventory edge totals do not match named membership table")
        if any(r["eligible_1125_at_1126_noon"] and (
            r["source_family"] not in {"ths_client","index_publisher"} or r["roster_status"] not in {"complete","complete_domestic_subset"}
            or not (r["exact_1125"] or r["client_checked_carried_1125"]) or not r["active_A_ids"]) for r in rows):
            raise ValueError("A scope with an unsupported broadcasting basis was admitted")
        pq.write_table(pa.Table.from_pylist(rows),stage/"board_index_inventory.parquet",compression="zstd")
        with (stage/"board_index_inventory.csv").open("w",newline="",encoding="utf-8-sig") as f:
            writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
        summaries={}
        asset_summary=defaultdict(Counter)
        for r in rows:
            k=r["registry"]+"/"+r["category"]
            c=summaries.setdefault(k,Counter())
            c["catalogued"]+=1
            for n in ("full_roster","bidirectional_A_lookup","broadcast_eligible","eligible_1125_at_1126_noon"):
                c[n]+=int(r[n])
            if r["issuer_source_as_of"]:
                c["issuer_dated_roster"]+=1
            if r["stocklink_section"]:
                c["stocklink_proofs"]+=1
                c[str(r["evidence_comparison"])]+=1
            c[r["roster_status"]]+=1
            if r["registry"]=="CSI_series_registry":
                a=asset_summary[r["native_asset_class"]]
                a["catalogued"]+=1;a["full_roster"]+=int(r["full_roster"]);a["eligible_1125_at_1126_noon"]+=int(r["eligible_1125_at_1126_noon"])
        report=dict(categories=summaries,official_assets=asset_summary,registry_rows=len(rows),member_edges=edge_count,
            validation=dict(unique_inventory_ids=True,member_edge_counts_reconciled=True,publication_requires_full_dated_equity_scope=True),
            sources=dict(THS_web_review="Latest bounded THS website review of named projects, including explicit legacy/client navigation. See direct_catalogue.",
                         CSI_series_registry="All index classes in the issuer's 中证系列指数 export, not the universe of global index providers.",
                         THS_client_current="Verified category assignments plus unresolved named navigation and industry projects. Mirrored constituent nodes for the same category are counted once.",
                         THS_client_quote_dictionary="All instruments in the archived index-quote market segments, independently of their membership or geographic scope."),
            current_provider_tables={n:(out/n).exists() for n in ("provider_index_catalog.parquet","provider_csi_catalog.parquet","verified_client_index_catalog.parquet")})
        (stage/"board_index_summary.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
        for f in stage.iterdir():
            os.replace(f,out/f.name)
    return report


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--root",type=Path,default=PROJECT_ROOT)
    p.add_argument("--output",type=Path);args=p.parse_args()
    result=build_inventory(args.root,args.output)
    print(result["registry_rows"],result["member_edges"],result["current_provider_tables"])
