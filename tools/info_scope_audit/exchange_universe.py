"""Expand the native D2 quotation menu and retain the client's other index menus separately."""
from __future__ import annotations

import argparse
from collections import Counter
import csv
from datetime import datetime, timedelta, timezone
from fnmatch import fnmatchcase
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

import pyarrow as pa
import pyarrow.parquet as pq

from tools.info_factor_demo.client_rosters import _ini
from workspace_paths import PROJECT_ROOT

DAY = "2026-11-25"
TZ = timezone(timedelta(hours=8))
OUT = PROJECT_ROOT / "data/info_scope_audit/20261125_exchange"
PREVIOUS = PROJECT_ROOT / "data/info_scope_audit/20261125"
FREEZE = PROJECT_ROOT / "data/reference_sources/ths_client/20261125_launch"
PLAN = "system/同花顺方案/"
BLOCK = "BlockUpdate/block_C2D5.ini"
MENUS = ("D2", "D8C8", "CA7A", "D808", "CFF2", "CE3F", "CE3E", "CE3D", "C2B0", "D8C7", "D8C2")
ROUTES = {"D2":"410_9D99", "D8C8":"FB9_F", "CFF2":"FB9_10", "D8C7":"FB9_11",
          "CE3F":"20D5_9D99", "CE3E":"20D6_9D99", "CE3D":"20D3_9D99", "C2B0":"2E07_40"}
NAME_FILES = ["stockname/stockname_"+str(s)+"_0.txt" for s in (16,32,144,48,120,128,216,88,96)]
ALIASES = ["stockname/stockname_"+str(s)+"_1.txt" for s in (16,32,144)]
DISPLAY = "同花顺沪深京指数_客户端全量导出.tsv"
FILES = [BLOCK,PLAN+"StockBlock.ini",PLAN+"blockex.ini",PLAN+"TabGroup/pagetabconfig.xml","realtime/market.txt",
         *NAME_FILES,*ALIASES]


def capture(client, out):
    out.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=out) as work:
        dest=Path(work)/"universe_source.zip"
        files={}
        with ZipFile(dest,"w",ZIP_DEFLATED) as z:
            for name in FILES:
                raw=(client/name).read_bytes()
                files[name]=sha256(raw).hexdigest()
                z.writestr(name,raw)
            z.writestr("receipt.json",json.dumps(dict(root=str(client),observed_at=datetime.now(TZ).isoformat(),
                                                      files=files),ensure_ascii=False,indent=2))
        os.replace(dest,out/dest.name)


def name_dictionary(raw, file):
    section=None
    rows={}
    versions={}
    for line in raw.splitlines():
        if line.startswith(b"["):
            match=re.fullmatch(rb"\[name_\d+_(\d+)\]",line.strip())
            section=match[1].decode() if match else None
        elif section and b"=" in line:
            key, val = line.split(b"=",1)
            if key==b"ConfigVer":
                versions[section]=val.decode("ascii")
                continue
            if section not in {"16","32","144","48","120","129","217","88","97"}:
                continue
            k=key.decode("ascii")
            text=val.decode("gb18030")
            quote_id=section+":"+k
            if quote_id in rows:
                raise ValueError("Duplicate current quote in "+file+": "+quote_id)
            rows[quote_id] = dict(quote_id=quote_id,quote_market=section,quote_code=k,
                     name=text.split("|")[0].split("@")[0],raw_name=text,name_source=file,
                     name_section=line_section(file,section),name_version=versions.get(section))
    return rows


def line_section(file,segment):
    parent=Path(file).stem.split("_")[1]
    return f"name_{parent}_{segment}"


def expand(catalogue, expression):
    result=[]
    for token in filter(None,expression.split(",")):
        rule=re.fullmatch(r"1\((\d+)\):(.*)",token)
        if rule:
            market,pattern=rule.groups()
            found=[s for s,r in catalogue.items() if r["quote_market"]==market and fnmatchcase(r["quote_code"],pattern)]
            if not found:
                raise ValueError("Unexpanded client selector "+token)
        else:
            found=[token]
        for q in found:
            if q in result:
                raise ValueError("Overlapping menu identity "+q)
            result.append(q)
    return result


def classify(q,raw_name,web):
    group=None
    tag=None
    ccy=None
    basis=None
    if q in {"97:USDIND"}:
        group,tag,basis="fx_index","FX","97:USDIND=美元指数"
    elif q in {"97:USDCNY","97:USDJPY","97:EURUSD"}:
        group,tag,basis="fx_pair","FX","Stockname currency pair"
    elif q=="97:XAUUSD":
        group,basis="precious_metal","97:XAUUSD=伦敦金"
    elif q.startswith(("217:","129:")):
        group,basis="futures","Client quote segment and contract name"
    elif q in {"16:1A0003","32:399003","32:399108","32:399318"}:
        group,basis="b_share_index","Explicit B-share index name"
    elif q in {"16:1C0002","32:3C0002","32:3C0003"}:
        group,basis="market_indicator","Native leading indicator or turnover series"
    elif q=="16:1C0003":
        group,basis="legacy_series","Native name designates old Shanghai series"
    elif web and web["provider_status"]=="non_equity":
        group="fund_index" if any(x in raw_name for x in ("基金","ETF")) else "bond_index"
        basis="Verified provider non-equity classification and native title"
    elif re.search("创业板[指R].*(港币|美元)",raw_name):
        group="equity_index_currency_variant"
        ccy="HKD" if "港币" in raw_name else "USD"
        tag,basis="denomination","Native full name specifies a ChiNext index return/price series denominated in currency"
    elif q=="144:899050" or q=="144:899601":
        group,basis="equity_index","Explicit Beijing Exchange index in native Beijing index series menu"
    elif q=="16:1A0002":
        group,basis="equity_index","Explicit A-share index name"
    elif web and web["provider_status"]=="complete" and web["domestic_count"]>0:
        group,basis="index_with_domestic_securities","Dated provider named-security list; stock eligibility assessed separately"
    else:
        group,basis="underlying_not_classified","Catalogue or quote alone does not establish underlying asset class."
    return dict(asset_status=group,fx_role=tag,denomination_currency=ccy,classification_basis=basis,
                exclude_from_a_share_fanout=group in {"fx_index","fx_pair","precious_metal","futures","b_share_index",
                                                      "market_indicator","legacy_series","fund_index","bond_index"})


def navigations(xml):
    doc=ET.fromstring(xml.decode("gb18030").split("?>",1)[1])
    return {tab.findtext("show_text"):[(p.findtext("page_id"),p.findtext("page_name"))
                                      for p in tab.findall("./pages/page")]
            for tab in doc.findall(".//tab") if tab.findtext("show_text") in {"沪深京指数","重要指数"}}


def compare_display(out,rows):
    path=out/DISPLAY
    raw=path.read_bytes()
    records=csv.reader(StringIO(raw.decode("gb18030"),newline=None),delimiter="\t")
    header=next(records)
    if [x.strip() for x in header[:2]]!=["代码","名称"]:
        raise ValueError("Unexpected native quote export header")
    display={}
    for rank,values in enumerate(records,1):
        if not values or not values[0].strip():
            continue
        key,name=values[0].strip(),values[1].strip()
        if key in display:
            raise ValueError("Duplicate native display ID "+key)
        display[key]=(name,rank)
    stamp=datetime.fromtimestamp(path.stat().st_mtime,TZ).isoformat()
    matched=set()
    digest=sha256(raw).hexdigest()
    for r in rows:
        r.update(display_code=None,display_name=None,display_position=None,display_recorded_at=None,
                 display_join_basis=None,display_source=None)
        if not r["is_d2"]:
            continue
        prefix={"16":"SH","32":"SZ","144":""}[r["quote_market"]]
        key=prefix+(r["external_code"] or r["quote_code"])
        if key not in display or key in matched or display[key][0]!=r["name"]:
            raise ValueError(f"Client GUI/native dictionary mismatch at {key} {r['name']}")
        r.update(external_code=key.removeprefix(prefix),display_code=key,display_name=display[key][0],
                 display_position=display[key][1],display_recorded_at=stamp,
                 display_join_basis="market, native numeric alias or original code, exact displayed name",
                 display_source=DISPLAY+"#sha256="+digest)
        matched.add(key)
    if matched!=set(display):
        raise ValueError("Unmatched exported rows: "+str(sorted(set(display)-matched)))
    return dict(file=DISPLAY,sha256=digest,recorded_at=stamp,timestamp_basis="native export file modification time",
                all_ids_and_names_matched=len(matched),source_encoding="gb18030")


def build(out=OUT):
    out=Path(out)
    with ZipFile(out/"universe_source.zip") as z:
        receipt=json.loads(z.read("receipt.json"))
        files={name:z.read(name) for name in receipt["files"]}
    if any(sha256(raw).hexdigest()!=receipt["files"][name] for name,raw in files.items()):
        raise ValueError("Client menu capture checksum mismatch")
    observed=receipt["observed_at"]
    client=_ini(files[BLOCK])
    plan=_ini(files[PLAN+"StockBlock.ini"])
    bindings=_ini(files[PLAN+"blockex.ini"])["SYNCODE_STOCKCLASS_TABLE"]
    nav=navigations(files[PLAN+"TabGroup/pagetabconfig.xml"])
    old_obs=json.loads((FREEZE/"after.json").read_bytes())["observed_at"]
    with ZipFile(FREEZE/"after.zip") as z:
        previous=_ini(z.read("block_C2D5.ini"))
    with ZipFile(FREEZE/"client_name_evidence.zip") as z:
        receipt_old=json.loads(z.read("manifest.json"))
        prior_names={}
        for f in NAME_FILES:
            if f in receipt_old["files"]:
                a=z.read(f)
                if sha256(a).hexdigest()!=receipt_old["files"][f]:
                    raise ValueError("Earlier stock name evidence mismatch")
                prior_names.update(name_dictionary(a,f))
    catalogue={}
    for f in NAME_FILES:
        catalogue.update(name_dictionary(files[f],f))
    hrows=[x for f in ALIASES for x in name_dictionary(files[f],f).values()]
    alias_rows=[dict(**x,current_quote_identity=x["quote_id"] in catalogue) for x in hrows]
    web=pq.read_table(PREVIOUS/"provider_index_catalog.parquet").to_pylist()
    provider={r["webcode"]:r for r in web}
    if len(provider)!=len(web):
        raise ValueError("THS official navigation contains an ambiguous quote code")
    menus,links={},[]
    for k in MENUS:
        name=client["BLOCK_NAME_MAP_TABLE"][k]
        expression=client["BLOCK_STOCK_CONTEXT"][k]
        if name!=plan["BLOCK_NAME_MAP_TABLE"].get(k) or expression!=plan["BLOCK_STOCK_CONTEXT"].get(k):
            raise ValueError("Mismatch between merged and daily system plan for "+k)
        route=ROUTES.get(k)
        if route and int(bindings[route].split(";")[3])!=int(k,16):
            raise ValueError("Unexpected page binding for "+k)
        old_expr=previous["BLOCK_STOCK_CONTEXT"].get(k)
        expansion=expand(catalogue,expression)
        menus[k]=dict(menu_id=k,menu_name=name,raw_expression=expression,quote_count=len(expansion),
                      block_key_decimal=int(k,16),binding_key=route,raw_page_binding=bindings.get(route),
                      earlier_observed_at=old_obs if old_expr==expression else None,observed_at=observed,
                      block_version=client["ConfigInfo"]["ConfigVer"],menu_evidence=BLOCK+"#BLOCK_STOCK_CONTEXT:"+k,
                      identical_to_afternoon_capture=old_expr==expression)
        for rank,q in enumerate(expansion,1):
            links.append(dict(menu_id=k,menu_name=name,quote_id=q,menu_position=rank))
    members={k:{r["quote_id"] for r in links if r["menu_id"]==k} for k in menus}
    rows=[]
    for q in sorted(set.union(*members.values())):
        seg,code=q.split(":",1)
        rec=catalogue.get(q) or dict(quote_id=q,quote_market=seg,quote_code=code,name=None,raw_name=None,
                                     name_source=None,name_section=None,name_version=None)
        in_d2=q in members["D2"]
        w=provider.get(code) if in_d2 else None
        external=None
        if seg=="16":
            match=re.search(r"\|(\d{6})@s(?:\||$)",rec["raw_name"] or "")
            if match:
                external=match[1]
        elif seg in {"32","144"} and re.fullmatch(r"\d{6}",code):
            external=code
        previous_name=prior_names.get(q)
        first_name=(receipt_old["observed_at"] if previous_name and previous_name["raw_name"]==rec["raw_name"] else observed)
        availability=max(menus["D2"]["earlier_observed_at"] or observed,first_name) if in_d2 else None
        rows.append(dict(**rec,external_code=external,is_d2=in_d2,is_a_important=q in members["D8C8"],
                   in_web_573=bool(w),webcode=w["webcode"] if w else None,
                   web_external_code=w["code"] if w else None,verified_name_at=first_name,
                   d2_available_at=availability,verified_at=observed,
                   source_business_day=datetime.strptime(client["ConfigInfo"]["ConfigVer"].split("|")[-1],"%Y%m%d").date().isoformat(),
                   **classify(q,rec["raw_name"] or "",w)))
    display_proof=compare_display(out,rows)
    if any(r["web_external_code"] and r["web_external_code"]!=r["external_code"] for r in rows):
        raise ValueError("Web registry numeric identity conflicts with the native display export")
    index={r["quote_id"]:r for r in rows}
    for row in links:
        q=row["quote_id"]; row.update(is_d2=q in members["D2"],is_a_important=q in members["D8C8"],name=index[q]["name"])
    d2=[r for r in rows if r["is_d2"]]
    if not all(r["name"] for r in d2) or not all(r["name"] for r in rows if r["is_a_important"]):
        raise ValueError("Unresolved current D2 or important-index identity")
    report=dict(business_date=DAY,observed_at=observed,nav_tabs=nav,menus=list(menus.values()),display=display_proof,
                d2_count=len(d2),d2_by_market=dict(Counter(r["quote_market"] for r in d2)),
                d2_by_asset=dict(Counter(r["asset_status"] for r in d2)),d2_web_overlap=sum(r["in_web_573"] for r in d2),
                d2_only_vs_web=[r["quote_id"] for r in d2 if not r["in_web_573"]],
                web_not_in_d2=sorted(set(provider)-{r["quote_code"] for r in d2}),
                menu_overlap_with_d2={k:len(s & members["D2"]) for k,s in members.items()},
                a_important_outside_d2=sorted(members["D8C8"]-members["D2"]),
                documented_fx_menu_overlaps_d2=sorted(members["D8C7"] & members["D2"]),
                denomination_variants=[r["quote_id"] for r in d2 if r["fx_role"]=="denomination"],
                historical_alias_rows=len(alias_rows),source_files=receipt["files"])
    with TemporaryDirectory(dir=out) as temp:
        stage=Path(temp)
        for filename,table in (("universe_catalog",rows),("universe_menus",list(menus.values())),
                               ("universe_menu_members",links),("universe_name_aliases",alias_rows)):
            pq.write_table(pa.Table.from_pylist(table),stage/(filename+".parquet"),compression="zstd")
        (stage/"universe_summary.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
        for f in stage.iterdir():
            os.replace(f,out/f.name)
    return report


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture",type=Path,help="Capture the named public installation files to the audit directory.")
    parser.add_argument("--out",type=Path,default=OUT)
    args=parser.parse_args()
    if args.capture:
        capture(args.capture,args.out)
    r=build(args.out)
    print(r["d2_count"],r["d2_by_market"],r["menu_overlap_with_d2"])
