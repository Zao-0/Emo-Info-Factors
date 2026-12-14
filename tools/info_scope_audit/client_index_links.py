"""Verify current client rosters using StockLink identities and an independent full index file."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
from zipfile import ZipFile, ZIP_DEFLATED

import pyarrow as pa
import pyarrow.parquet as pq
import xlrd

from tools.info_factor_demo.client_rosters import _ini
from tools.info_scope_audit.client_catalog import OUTPUT, token_info, enumerate_nodes
from tools.info_scope_audit.provider_index import CSI, CNI, parse_file
from workspace_paths import PROJECT_ROOT


ARCHIVE = PROJECT_ROOT / "reports/新闻作用范围与板块复核_20261123.zip"
ROSTER_FILES = {"block_c6.ini","block_d18f.ini","block_da61.ini","block_bf4d.ini","block_c0c5.ini"}
CROSS_FILE = "system/同花顺方案/StockLink.ini"


def capture(client, out):
    raw = (client / CROSS_FILE).read_bytes()
    receipt = dict(source=CROSS_FILE,sha256=sha256(raw).hexdigest(),
                   observed_at=datetime.now(timezone(timedelta(hours=8))).isoformat())
    with ZipFile(out/"client_index_link_evidence.zip","x",ZIP_DEFLATED) as z:
        z.writestr("StockLink.ini",raw)
        z.writestr("receipt.json",json.dumps(receipt,ensure_ascii=False))


def load_links(out):
    with ZipFile(out/"client_index_link_evidence.zip") as z:
        raw=z.read("StockLink.ini")
        receipt=json.loads(z.read("receipt.json"))
    if sha256(raw).hexdigest()!=receipt["sha256"]:
        raise ValueError("StockLink hash mismatch")
    links=_ini(raw)
    if links["LinkType"].get("K")!="板块" or links["LinkType"].get("X")!="指数":
        raise ValueError("Unexpected client link types")
    return links,receipt


def quote_identity(web):
    # THS detail pages use their native market identifiers, including 1A/1B.
    if re.fullmatch(r"1[A-C]\d{4}",web):
        return "16:"+web
    if re.fullmatch(r"399\d{3}",web):
        return "32:"+web
    if re.fullmatch(r"0\d{5}",web):
        return "120:"+web
    return None


def explicit_paths(links):
    """A TV quote stays a distinct instrument even when two venues point to one member block."""
    result=defaultdict(list)
    pointers=defaultdict(list)
    reverse={}
    for market in ("16","32","120"):
        section=f"stock_{market}_I_K"
        for web,target in links.get(section,{}).items():
            if re.fullmatch("248:[0-9A-F]+",target):
                q=market+":"+web
                pointers[target].append(q)
                reverse[q]=target
    for internal,quote in links["stock_255_K_X"].items():
        if links["stock_255_K_I"].get(internal)!=quote:
            continue
        result[quote].append((internal,quote,None,"stock_255_K_X",f"{internal}={quote}"))
        pointer=reverse.get(quote)
        for other in pointers.get(pointer,[]):
            if other==quote:
                continue
            src,tar=quote.split(":")[0],other.split(":")[0]
            result[other].append((internal,quote,pointer,
                f"stock_255_K_X;stock_{src}_I_K;stock_{tar}_I_K",
                f"{internal}={quote};{quote}->{pointer}<-{other}"))
    return result


def older_reference(record, packed):
    if (not record or record.get("coverage")!="编制方文件核全" or not record.get("evidence_file")
            or record.get("excluded_sample")):
        return None
    raw=packed.read(record["evidence_file"])
    if sha256(raw).hexdigest()!=record["source_sha256"]:
        raise ValueError("Historical provider evidence mismatch")
    ws=xlrd.open_workbook(file_contents=raw).sheet_by_index(0)
    header=[str(c) for c in ws.row_values(0)]
    if not any("Index Code" in h for h in header):
        return None
    ident=next(i for i,h in enumerate(header) if "Index Code" in h)
    venue=next(i for i,h in enumerate(header) if "交易所" in h)
    code=next(i for i,h in enumerate(header) if "Constituent Code" in h)
    date=next(i for i,h in enumerate(header) if "日期" in h)
    suffix={"上海证券交易所":"SH","深圳证券交易所":"SZ","北京证券交易所":"BJ"}
    symbols=set()
    ids,dates=set(),set()
    for i in range(1,ws.nrows):
        row=ws.row_values(i)
        if not any(str(v).strip() for v in row):
            continue
        if row[venue] not in suffix or not re.fullmatch(r"\d{6}",str(row[code])):
            return None
        s=f"{row[code]}.{suffix[row[venue]]}"
        if s in symbols:
            raise ValueError("Duplicate member in historical primary file")
        symbols.add(s)
        ids.add(str(row[ident]))
        dates.add(str(row[date]))
    if len(ids)!=1 or len(dates)!=1 or len(symbols)!=record["expected"] or len(symbols)!=len(record["rows"]):
        return None
    if dates.pop().replace("-","")!=record["source_as_of"].replace("-",""):
        return None
    code=ids.pop()
    if not record["member_url"].endswith("/"+code+"cons.xls"):
        return None
    return dict(symbols=symbols,idx=code,day=record["source_as_of"],url=record["member_url"],
                sha=record["source_sha256"],raw_source="11月23日取证/index_provider_raw_files.zip#"+record["evidence_file"])


def current_reference(out, p, expected):
    url=p["provider_url"]
    receipt=json.loads((out/"provider_raw"/(sha256(url.encode()).hexdigest()[:24]+".json")).read_bytes())
    path=out/"provider_raw"/receipt["path"]
    if receipt["provider_url"]!=url or receipt["sha256"]!=p["sha256"] or sha256(path.read_bytes()).hexdigest()!=p["sha256"]:
        raise ValueError(f"Frozen current provider file mismatch {url}")
    day,_,count,rows=parse_file(path,url)
    if day!=p["source_as_of"] or count!=p["raw_count"] or {s for s,_ in rows}!=expected:
        raise ValueError(f"Current primary file does not reproduce provider panel: {url}")
    if url.startswith(CSI):
        # parse_file verifies this value against the issuer ID in every worksheet row.
        idx=url.removeprefix(CSI).removesuffix("cons.xls")
    elif url.startswith(CNI):
        idx=url.removeprefix(CNI)
    else:
        raise ValueError(f"Unknown issuer URL: {url}")
    return dict(idx=idx,day=day,url=url,sha=receipt["sha256"],symbols=expected,
                raw_source=path.relative_to(out).as_posix())


def build(out=OUTPUT):
    out=Path(out)
    links,receipt=load_links(out)
    path_by_quote=explicit_paths(links)
    nodes,_=enumerate_nodes("after")
    by_key=defaultdict(list)
    for node in nodes.values():
        if node["source_file"] in ROSTER_FILES and node["raw_token_count"]:
            by_key[node["client_internal_key"]].append(node)
    provider=pq.read_table(out/"provider_index_catalog.parquet").to_pylist()
    native_to_directory={quote_identity(r["webcode"]):r["code"] for r in provider if quote_identity(r["webcode"])}
    known=defaultdict(set)
    for r in pq.read_table(out/"provider_index_members.parquet",columns=["webcode","symbol"]).to_pylist():
        known[r["webcode"]].add(r["symbol"])
    with ZipFile(ARCHIVE) as z:
        old={r["webcode"]:r for r in json.loads(z.read("11月23日取证/index_1123_boards.json"))["boards"]}
        packed=ZipFile(BytesIO(z.read("11月23日取证/index_provider_raw_files.zip")))
    catalog,members,audit=[],[],[]
    for project in provider:
        code,web,name=project["code"],project["webcode"],project["name"]
        quote=quote_identity(web)
        paths=path_by_quote.get(quote,[])
        base=dict(code=code,webcode=web,name=name,quote_identity=quote,
                  provider_snapshot_status=project["provider_status"],provider_snapshot_date=project["source_as_of"],
                  provider_snapshot_sha256=project["sha256"])
        reason="non_equity_index_from_provider" if project["provider_status"]=="non_equity" else "no_direct_or_shared_constituent_pointer"
        checks=[]
        verified=[]
        if paths and project["provider_status"]!="non_equity":
            prior=older_reference(old.get(web),packed)
            for internal,direct,pointer,section,raw_target in paths:
                for n in by_key[internal]:
                    reason="not_a_complete_domestic_equity_roster"
                    if n["node_role"]!="a_share_roster":
                        checks.append(f"{n['node_id']}:{n['raw_token_count']} tokens; {n['a_share_count']} A shares")
                        continue
                    syms={token_info(t)[3] for t in n["tokens"]}
                    reason="provider_roster_identity_or_whole_set_not_verified"
                    reference=prior
                    if project["provider_status"]=="complete":
                        if project["raw_count"] != project["domestic_count"] or len(known[web])!=project["raw_count"]:
                            continue
                        if known[web]!=syms:
                            reason="different_dated_provider_and_client_sets"
                            continue
                        reference=current_reference(out,project,known[web])
                    if not reference or reference["symbols"]!=syms:
                        continue
                    # A CSI source file for the other venue is evidence only when the
                    # exact two quote identities share the provider's 248 constituent pointer.
                    possible={code,native_to_directory.get(direct)}
                    if direct==quote:
                        possible.update(native_to_directory.get(other) for other,items in path_by_quote.items()
                                        if any(i==internal and dq==direct and pt for i,dq,pt,_,_ in items))
                    if reference["idx"] not in possible:
                        continue
                    verified.append((n,syms,section,raw_target,direct,pointer,reference))
        if verified and len({frozenset(v[1]) for v in verified})==1:
            n,syms,section,raw_target,direct,pointer,reference=min(verified,key=lambda v:(v[5] is not None,v[0]["node_id"]))
            anchors=" | ".join(sorted({v[0]["evidence"] for v in verified}))
            row=dict(base,source_as_of=n["version"].split("|")[1],observed_at=max(n["observed_at"],receipt["observed_at"]),
                raw_count=len(syms),domestic_count=len(syms),provider_status="complete",source_kind="ths_client_explicit_constituents",
                asset_type="domestic_a_share_roster",node_id=n["node_id"],client_node_id=n["node_id"],
                stocklink_section=section,stocklink_raw_target=raw_target,composition_pointer=pointer,
                primary_quote_identity=direct,client_version=n["version"],sha256=n["sha256"],
                link_file_sha256=receipt["sha256"],link_file_version=links["ConfigInfo"]["ConfigVer"],
                validation_as_of=reference["day"],validation_sha256=reference["sha"],
                validation_issuer_code=reference["idx"],validation_url=reference["url"],validation_raw_source=reference["raw_source"],
                evidence=f"client_index_link_evidence.zip#StockLink.ini:{section}:{raw_target} | {anchors}")
            row["source_as_of"]=datetime.strptime(row["source_as_of"],"%Y%m%d").date().isoformat()
            catalog.append(row)
            for symbol in sorted(syms):
                members.append(dict(code=code,webcode=web,symbol=symbol,source_as_of=row["source_as_of"],
                                    node_id=n["node_id"],source_kind=row["source_kind"]))
            reason="verified_current_client_complete"
        elif verified:
            reason="conflicting_unresolved_client_rosters"
        audit.append(dict(base,status=reason,explicit_path_count=len(paths),excluded_roster_checks=checks))
    packed.close()
    for name,rows in (("verified_client_index_catalog",catalog),("verified_client_index_members",members),
                      ("client_index_directory_audit",audit)):
        pq.write_table(pa.Table.from_pylist(rows),out/(name+".parquet"),compression="zstd")
    summary=dict(scanned=len(audit),verified=len(catalog),members=len(members),
                 previous_status=dict(Counter(r["provider_snapshot_status"] for r in catalog)),
                 crosswalk=dict(Counter("shared_pointer" if r["composition_pointer"] else "direct" for r in catalog)),
                 statuses=dict(Counter(r["status"] for r in audit)),previously_missing=[
                     (r["code"],r["webcode"],r["name"],r["raw_count"]) for r in catalog if r["provider_snapshot_status"]=="unverified"])
    (out/"client_index_directory_summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
    return summary


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture-links",type=Path)
    args=parser.parse_args()
    if args.capture_links:
        capture(args.capture_links,OUTPUT)
    print(json.dumps(build(),ensure_ascii=False))
