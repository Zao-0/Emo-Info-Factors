"""Inventory the frozen November 25 THS client independently of the October catalogue."""
from __future__ import annotations

from collections import Counter, defaultdict
import csv
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re
from types import SimpleNamespace
from zipfile import ZipFile, ZIP_DEFLATED

import pyarrow as pa
import pyarrow.parquet as pq

from tools.info_factor_demo.client_concepts import DIR, name_evidence, config
from tools.info_factor_demo.client_rosters import _ini, PublicArchive
from workspace_paths import PROJECT_ROOT


OUTPUT = PROJECT_ROOT / "data/info_scope_audit/20261125"
OLD = PROJECT_ROOT / "data/info_factors/demo_20261026_20261125_client_v2"
SECTIONS = (("BLOCK_NAME_MAP_TABLE", "BLOCK_STOCK_CONTEXT"),
            ("SUBDIVISION_BLOCK_NAME_MAP_TABLE", "SUBDIVISION_BLOCK_STOCK_CONTEXT"))
DOMESTIC = {"block_2b.ini", "block_dff8.ini", "block_47.ini", "block_c0c5.ini",
            "block_c6.ini", "block_d18f.ini", "block_bf4d.ini"}


def read_archive(side):
    receipt = json.loads((DIR / f"{side}.json").read_bytes())
    files, infos = {}, {}
    with ZipFile(DIR / f"{side}.zip") as z:
        for r in receipt["files"]:
            if not r["file"].endswith(".ini"):
                continue
            raw = z.read(r["file"])
            if sha256(raw).hexdigest() != r["sha256"]:
                raise ValueError(f"Hash mismatch {side} {r['file']}")
            k = r["file"].lower()
            files[k], infos[k] = _ini(raw), r
            if files[k]["ConfigInfo"]["ConfigVer"] != r["version"]:
                raise ValueError(f"Version mismatch {side} {k}")
    return files, infos, receipt["observed_at"]


def industry_rosters(files):
    industry = files["block_dff8.ini"]["BLOCK_STOCK_CONTEXT"]
    tree = PublicArchive._industry_tree(SimpleNamespace(files=files))

    @lru_cache(None)
    def roster(node):
        if node in industry:
            return frozenset(x for x in industry[node].split(",") if x)
        if node not in tree or not tree[node]:
            return None
        kids = [roster(child) for child in tree[node]]
        return frozenset().union(*kids) if all(x is not None for x in kids) else None

    return {k: sorted(tokens) for k in tree if k != "DFF8" and k not in industry
            and (tokens := roster(k)) is not None}


@lru_cache(100000)
def token_info(token):
    market, sep, code = token.partition(":")
    if not sep:
        return market, "", "unparsed", None, None
    if not re.fullmatch(r"-?\d+", market):
        return market, code, "selector" if market.startswith("1(") or "*" in code else "other_market", None, None
    segment = int(market) % 256
    if not re.fullmatch(r"\d{6}", code):
        return market, code, "selector" if "*" in code else "other_instrument", None, None
    venue = {17:"SH", 33:"SZ", 151:"BJ"}.get(segment)
    if segment == 22 and code.startswith("6"):
        venue = "SH"
    if venue:
        return market, code, "domestic_a_share", f"{code}.{venue}", f"{code}.{venue}"
    # The comparison hint preserves the legacy venue designation for matching
    # historical sets only. Debt, B shares and quotes do not get an A-share symbol.
    hint = {18:"SH", 19:"SH", 22:"SH", 34:"SZ", 35:"SZ", 37:"SZ", 145:"NEEQ"}.get(segment)
    kind = "index_quote" if segment in {16, 32, 48, 49, 120, 144, 176, 88, 89, 90, 91, 64} else "other_instrument"
    return market, code, kind, None, f"{code}.{hint}" if hint else None


def enumerate_nodes(side):
    files, meta, obs = read_archive(side)
    derived = industry_rosters(files)
    nodes = {}
    file_rows = []
    for file, cfg in files.items():
        root_id = file.removeprefix("block_").removesuffix(".ini").upper()
        labels, contexts = {}, {}
        for names_section, member_section in SECTIONS:
            for k, label in cfg.get(names_section, {}).items():
                if k in labels and labels[k] != label:
                    raise ValueError(f"Conflicting labels {file}:{k}")
                labels[k] = label
            for k, val in cfg.get(member_section, {}).items():
                if k in contexts:
                    raise ValueError(f"Two member sections {file}:{k}")
                contexts[k] = (member_section, [t for t in val.split(",") if t])
        if not contexts.keys() <= labels.keys():
            raise ValueError(f"Unlabelled constituent section: {file}")
        family = labels.get(root_id)
        file_rows.append(dict(source_file=file, source_family_name=family, named_nodes=len(labels),
                              direct_lists=len(contexts), version=meta[file]["version"], sha256=meta[file]["sha256"]))
        for key, raw_name in labels.items():
            node_id = file + ":" + key
            origin, tokens = contexts.get(key, ("no_member_section", ()))
            if not tokens and file == "block_dff8.ini" and key in derived:
                origin, tokens = "full_descendant_union", derived[key]
            tokens = tuple(dict.fromkeys(tokens))
            kinds = Counter(token_info(t)[2] for t in tokens)
            a_count = kinds["domestic_a_share"]
            if not tokens:
                role = "directory_or_named_without_roster"
            elif a_count == len(tokens):
                role = "a_share_roster"
            elif a_count:
                role = "mixed_roster"
            elif kinds["index_quote"] == len(tokens):
                role = "index_quote_navigation"
            elif kinds["selector"] or kinds["other_instrument_or_selector"]:
                role = "selector_or_other_list"
            else:
                role = "non_a_instrument_list"
            nodes[node_id] = dict(node_id=node_id, source_file=file, client_internal_key=key,
                raw_name=raw_name, scope_name=raw_name.strip(), source_family_name=family,
                node_role=role, origin=origin, raw_token_count=len(tokens), a_share_count=a_count,
                other_token_count=len(tokens)-a_count, tokens=tokens, version=meta[file]["version"],
                observed_at=obs, evidence=f"after.zip#{meta[file]['file']}:{origin}:{key}" if side=="after"
                else f"before.zip#{meta[file]['file']}:{origin}:{key}", sha256=meta[file]["sha256"])
    return nodes, file_rows


def alias_rosters(nodes):
    groups = defaultdict(list)
    for n in nodes.values():
        # Names alone cannot merge same-named sub-concepts and main concepts.
        k = (n["client_internal_key"], n["scope_name"], tuple(sorted(n["tokens"])))
        groups[k if n["tokens"] else n["node_id"]].append(n)
    for group in groups.values():
        primary = min(group, key=lambda n:(n["source_file"] not in DOMESTIC,n["node_id"]))
        for n in group:
            n["canonical_node_id"] = primary["node_id"]
            n["unique_roster"] = n is primary and bool(n["tokens"])


def old_bindings(before, after):
    baseline = [r for r in pq.read_table(OLD / "membership_snapshots.parquet").to_pylist()
                if r["basis"] == "client_complete_until_replaced" and r["snapshot_date"] == "2026-10-28"]
    old = defaultdict(set)
    for r in pq.read_table(OLD / "member_facts.parquet", columns=["scope_id","basis","snapshot_date","symbol"],
                           filters=[("snapshot_date","=","2026-10-28"),("basis","=","client_complete_until_replaced")]).to_pylist():
        old[r["scope_id"]].add(r["symbol"])
    by_name = defaultdict(list)
    for n in before.values():
        by_name[n["source_file"], n["scope_name"]].append(n)
    out, unresolved = [], []
    for r in baseline:
        if r["scope_type"] == "board":
            continue
        filename = r["source_file"]
        file_root = filename.removeprefix("block_").removesuffix(".ini").upper()
        source = before[filename+":"+file_root]
        if source["version"]+"#"+source["sha256"] != r["source_version"]:
            raise ValueError(f"Legacy source version mismatch {r['scope_id']}")
        candidates = []
        for file in r["client_member_files"]:
            for n in by_name[file, r["scope_name"].strip()]:
                if r["client_internal_key"] and n["client_internal_key"] != r["client_internal_key"]:
                    continue
                symbols = {token_info(t)[4] for t in n["tokens"]}
                if symbols == old[r["scope_id"]] and symbols and None not in symbols:
                    candidates.append(n)
        code = r["catalogue_key"].split("/",1)[-1]
        if r["source_file"] == "block_bc0f.ini":
            group = "BC12" if r["scope_type"] == "style" else "BC11"
            nav = r["source_file"] + ":" + group
            if any("48:"+code not in a[nav]["tokens"] for a in (before,after)):
                candidates = []
        if len(candidates) == 1 and candidates[0]["node_id"] in after:
            prior = candidates[0]
            now = after[prior["node_id"]]
            if now["scope_name"] == prior["scope_name"] and now["tokens"]:
                out.append(binding(now,r["scope_type"],r["scope_id"],r["catalogue_key"],
                                   code if code.isdigit() else None, "old_full_roster_name_and_internal_id"))
                continue
        unresolved.append(dict(scope_type=r["scope_type"], scope_id=r["scope_id"], scope_name=r["scope_name"],
                               reason="missing_or_ambiguous_name_identity_roster_or_navigation"))
    return out, unresolved


def binding(n, scope_type, sid, key, code, basis):
    return dict(node_id=n["node_id"], canonical_node_id=n["canonical_node_id"], scope_type=scope_type,
                scope_id=sid, catalogue_key=key, quote_code=code, scope_name=n["scope_name"],
                basis=basis, evidence=n["evidence"], observed_at=n["observed_at"])


def quotes_and_bindings(after, names):
    by_name = defaultdict(list)
    for n in after.values():
        if n["source_file"] in DOMESTIC and n["tokens"] and n["a_share_count"]:
            by_name[n["scope_name"]].append(n)
    quotes, links = [], []
    for source in after.values():
        for token in source["tokens"]:
            market, code, kind, _, _ = token_info(token)
            if kind != "index_quote":
                continue
            label = names.get((int(market)%256, code))
            nav = source["source_file"] == "block_bc0f.ini"
            candidates = []
            if nav and label:
                # The provider's nav lists quote instruments; an equity roster
                # needs independent identity evidence from an actual named list.
                candidates = [n for n in by_name[label.strip()] if n["source_file"] == "block_c0c5.ini"]
                if not candidates:
                    candidates = [n for n in by_name[label.strip()] if n["source_file"] == "block_2b.ini"
                                  and n["origin"] == "BLOCK_STOCK_CONTEXT"]
            resolved = candidates[0] if len(candidates)==1 else None
            if resolved:
                category = source["client_internal_key"]
                typ = "style" if category == "BC12" else "index"
                scope = f"风格/{code}" if typ=="style" else f"指数/THS_CLIENT:block_bc0f.ini:{code}"
                key = ("风格/" if typ=="style" else "指数/")+code
                links.append(binding(resolved,typ,scope,key,code,"current_nav_quote_exact_named_constituent_list"))
            quotes.append(dict(source_node_id=source["node_id"], quote_market=market, quote_code=code, quote_name=label,
                matched_roster_node_id=resolved["node_id"] if resolved else None,
                basis="exact_quote_and_unique_named_roster" if resolved else "navigation_instrument_only"))
    return quotes, links


def write_table(path, rows):
    if not rows:
        raise ValueError(f"Unexpected empty table {path}")
    pq.write_table(pa.Table.from_pylist(rows), path, compression="zstd")


def capture_index_names(out, client):
    out.mkdir(parents=True, exist_ok=True)
    clock = datetime.now(timezone(timedelta(hours=8))).isoformat()
    with ZipFile(out/"client_index_name_supplement.zip","x",ZIP_DEFLATED) as z:
        meta = {"observed_at":clock, "files":{}}
        for name in ("stockname_120_0.base","stockname_88_0.txt","stockname_64_0.txt","stockname_176_0.txt"):
            raw = (client/"stockname"/name).read_bytes()
            z.writestr(name,raw)
            meta["files"][name] = sha256(raw).hexdigest()
        z.writestr("manifest.json",json.dumps(meta,indent=2))


def index_dictionary(out):
    market_types = name_evidence(DIR)[2]
    entries = {}
    for bundle in (DIR/"client_name_evidence.zip",out/"client_index_name_supplement.zip"):
        with ZipFile(bundle) as z:
            receipt = json.loads(z.read("manifest.json"))
            for filename, digest in receipt["files"].items():
                if not Path(filename).name.startswith("stockname_"):
                    continue
                raw = z.read(filename)
                if sha256(raw).hexdigest()!=digest:
                    raise ValueError(f"Index name hash mismatch {filename}")
                cfg = config(raw,strict=False)
                for section in cfg.sections():
                    seg = int(section.rsplit("_",1)[1])
                    kind = market_types.get(seg) or ""
                    if "指数" not in kind:
                        continue
                    for code,val in cfg[section].items():
                        if code == "ConfigVer":
                            continue
                        key = str(seg),code
                        entries[key] = dict(quote_market=str(seg),quote_code=code,quote_name=val.split("|")[0],
                            market_type=kind,source_version=cfg[section].get("ConfigVer"),
                            observed_at=receipt["observed_at"],name_evidence=f"{bundle.name}#{filename}:{section}",
                            domestic_equity_index_market=seg in {16,32,144,48,49,120})
    return entries


def new_client_bindings(after, bindings):
    canonical_bound = {b["canonical_node_id"] for b in bindings}
    families = {"block_c0c5.ini":"index", "block_d9fe.ini":"commodity_equity_board",
                "block_da61.ini":"index", "block_c2d5.ini":"stock_screen", "block_d.ini":"stock_screen"}
    for n in after.values():
        if n["canonical_node_id"] in canonical_bound or not n["unique_roster"] or not n["a_share_count"]:
            continue
        typ = families.get(n["source_file"], "other_domestic_client_group")
        sid = f"THS_CLIENT/{n['source_file']}:{n['client_internal_key']}"
        bindings.append(binding(n,typ,sid,sid,None,"current_direct_roster_without_legacy_binding"))
        canonical_bound.add(n["canonical_node_id"])


def build(out=OUTPUT):
    out.mkdir(parents=True,exist_ok=True)
    before, _ = enumerate_nodes("before")
    after, files = enumerate_nodes("after")
    alias_rosters(after)
    names, _, market_types, _ = name_evidence(DIR)
    index_names = index_dictionary(out)
    names.update({(int(k[0]),k[1]):rec["quote_name"] for k,rec in index_names.items()})
    bindings, unresolved = old_bindings(before, after)
    quotes, nav_bindings = quotes_and_bindings(after, names)
    concepts = pq.read_table(DIR/"client_concept_catalog.parquet",filters=[("snapshot","=","after")]).to_pylist()
    for c in concepts:
        if c["member_count"]:
            node = after["block_2b.ini:"+c["client_block_id"]]
            bindings.append(binding(node,"board",c["scope_id"],c["scope_id"],c["quote_code"],"current_concept_publication"))
    known = {(r["node_id"],r["scope_id"]) for r in bindings}
    for link in nav_bindings:
        pair = link["node_id"],link["scope_id"]
        if pair not in known:
            bindings.append(link)
            known.add(pair)
    new_client_bindings(after,bindings)
    bound_nodes = {r["node_id"] for r in bindings}
    canonical_bound = {after[k]["canonical_node_id"] for k in bound_nodes}
    members, catalog = [], []
    for n in after.values():
        prior = before.get(n["node_id"])
        catalog.append({k:v for k,v in n.items() if k!="tokens"} | {
            "previous_snapshot_status": ("new_node" if prior is None else "renamed" if prior["raw_name"]!=n["raw_name"]
                                         else "existing"),
            "coverage":"direct_economic_binding" if n["node_id"] in bound_nodes else
                       "exact_duplicate_of_bound_roster" if n["canonical_node_id"] in canonical_bound else
                       "client_node_only"})
        for token in n["tokens"]:
            market, code, kind, symbol, _ = token_info(token)
            segment = int(market)%256 if re.fullmatch(r"-?\d+",market) else None
            members.append(dict(node_id=n["node_id"],raw_token=token,raw_market=market,raw_code=code,token_kind=kind,
                symbol=symbol,market_type=market_types.get(segment),security_name=names.get((segment,code)),
                origin=n["origin"]))
    write_table(out/"current_client_files.parquet", files)
    write_table(out/"current_client_catalog.parquet", catalog)
    write_table(out/"current_client_members.parquet", members)
    write_table(out/"current_client_scope_bindings.parquet", bindings)
    write_table(out/"current_client_quote_navigation.parquet", quotes)
    # Quote markets can share numeric codes. Bind only when the provider's
    # own name, market identity and the economic identity agree.
    edges = Counter((q["quote_market"],q["quote_code"]) for q in quotes)
    by_quote = defaultdict(set)
    for b in bindings:
        if not b["quote_code"]:
            continue
        for seg in ("16","32","48","49","120","144"):
            rec = index_names.get((seg,b["quote_code"]))
            if rec and rec["quote_name"].strip()==b["scope_name"]:
                by_quote[(seg,b["quote_code"])].add(b["canonical_node_id"])
    for k,rec in index_names.items():
        rec["nav_references"] = edges[k]
        rec["matched_named_rosters"] = sorted(by_quote[k])
        rec["roster_status"] = ("one_named_roster" if len(by_quote[k])==1 else
                                "multiple_source_rosters" if by_quote[k] else "quote_only")
    write_table(out/"current_client_index_instruments.parquet",list(index_names.values()))
    key = "block_c0c5.ini:C05B"
    a,b = set(before[key]["tokens"]),set(after[key]["tokens"])
    with (out/"low_pb_883415_diff.csv").open("w",newline="",encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(("quote_code","node_id","raw_token","symbol","before","after","change"))
        for token in sorted(a|b):
            writer.writerow(("883415",key,token,token_info(token)[3],int(token in a),int(token in b),
                             "retained" if token in a&b else "added" if token in b else "removed"))
    summary = dict(frozen_archive=str(DIR.relative_to(PROJECT_ROOT))+"/after.zip", raw_named_catalog_rows=len(catalog),
        nodes_with_member_tokens=sum(bool(n["tokens"]) for n in after.values()),
        unique_rosters=sum(r["unique_roster"] for r in catalog), roster_rows=len(members),
        covered_by_role=dict(Counter(r["node_role"] for r in catalog)), named_economic_bindings=len(bindings),
        previous_unresolved=unresolved, current_derived_industry_count=sum(n["origin"]=="full_descendant_union" for n in catalog),
        independent_after_sources=dict(Counter(b["scope_type"] for b in bindings
                      if b["basis"]=="current_direct_roster_without_legacy_binding")),
        binding_bases=dict(Counter(b["basis"] for b in bindings)),
        enumerated_quote_directory=len(index_names), index_instrument_types=dict(Counter(r["market_type"] for r in index_names.values())),
        low_pb=dict(scope_id="指数/THS_CLIENT:block_c0c5.ini:883415",raw_name=after[key]["raw_name"],internal_key="C05B",
                    before=len(a),after=len(b),added=len(b-a),removed=len(a-b)),
        nonconcept_new_file_member_nodes=[k for k,v in after.items() if v["tokens"] and k not in before and v["source_file"]!="block_2b.ini"],
        quote_navigation_edges=len(quotes), unique_quoted_instruments=len({(r["quote_market"],r["quote_code"]) for r in quotes}),
        missing_scope_boundary="A quote-list or selector is not a named list of individual A shares. Catalogue is exhaustive only for archived named sections.")
    (out/"current_client_summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
    return summary


if __name__ == "__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture-index-names",type=Path,metavar="CLIENT_ROOT")
    args=parser.parse_args()
    if args.capture_index_names:
        capture_index_names(OUTPUT,args.capture_index_names)
    print(json.dumps(build(),ensure_ascii=False))
