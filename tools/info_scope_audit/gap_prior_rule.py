"""Reconstruct the BSE leg of CNI All A; preserve partial evidence for Zhongguancun."""
import hashlib
import html
import json
from pathlib import Path
import re
from zipfile import ZipFile

import pandas as pd

from tools.info_factor_demo.client_rosters import _ini
from tools.info_scope_audit.client_catalog import DIR
from tools.info_scope_audit.exchange_release import MASTER
from tools.info_scope_audit.exchange_universe import DAY, OUT as BASE
from tools.info_scope_audit.provider_index import stock_symbol
from workspace_paths import PROJECT_ROOT


def reconstruct(out, results, edges):
    raw = out / "prior_raw"
    files = {}
    clock = []
    def add(path, observed, expected=None):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if expected and digest != expected:
            raise ValueError(f"Digest mismatch in {path}")
        files[path.relative_to(PROJECT_ROOT).as_posix()] = digest
        clock.append(observed)

    def receipt(path, sidecar):
        record = json.loads(sidecar.read_bytes())
        add(path, record["observed_at"], record["sha256"])

    ipo_path = raw / "cninfo_ipo.json"
    receipt(ipo_path, raw / "cninfo_ipo.receipt.json")
    initial = json.loads(ipo_path.read_bytes())
    prelisted = {r["seccode"] for r in initial["subscribe"] if r["subscribeTime"] == DAY and not r["listedTime"]}
    dictionary = DIR / "client_name_evidence.zip"
    with ZipFile(dictionary) as z:
        note = json.loads(z.read("manifest.json"))
        name_path = "stockname/stockname_144_0.txt"
        body = z.read(name_path)
        if hashlib.sha256(body).hexdigest() != note["files"][name_path]:
            raise ValueError("BSE segment identity digest mismatch")
        names = _ini(body)["name_144_151"]
        if names.pop("ConfigVer").split("_")[0] != DAY.replace("-", ""):
            raise ValueError("Out-of-date Beijing quote names")
        add(dictionary, note["observed_at"])
    with ZipFile(BASE / "universe_source.zip") as z:
        manifest = json.loads(z.read("receipt.json"))
        body = z.read("BlockUpdate/block_C2D5.ini")
        if hashlib.sha256(body).hexdigest() != manifest["files"]["BlockUpdate/block_C2D5.ini"]:
            raise ValueError("Client board definition digest mismatch")
        expected = [s for s in body.decode("gb18030").splitlines() if s.startswith("C0BD=")]
        if not {"C0BD=北证A股", "C0BD=1(151):9*,1(151):8*,1(151):4*,"} <= set(expected):
            raise ValueError("Unverified Beijing share segment")
        add(BASE / "universe_source.zip", manifest["observed_at"])

    master = pd.read_parquet(MASTER / "stock_master.parquet")
    bse = master[master.symbol.str.endswith(".BJ")].copy()
    bse["code"] = bse.symbol.str[:6]
    daystocks = pd.read_parquet(MASTER / "stock_days.parquet", filters=[("day", "=", DAY)])
    current = {code:name.split("@")[0].split("|")[0] for code,name in names.items() if re.fullmatch("[489]\\d{5}", code)}
    active_bj = set(daystocks.loc[daystocks.symbol.str.endswith(".BJ"),"symbol"].str[:6])
    if bse.code.duplicated().any() or bse.list_date.isna().any() or set(current)-active_bj != prelisted:
        raise ValueError("Unknown Beijing listing dates or prelisting statuses")
    if set(bse.code) != active_bj or not active_bj <= current.keys():
        raise ValueError("Current BSE directory differs from listing master")
    for file, timestamp in (("stock_master.parquet", bse.available_at.max()), ("stock_days.parquet",daystocks.stock_available_at.max())):
        add(MASTER / file, timestamp)
    bse["client_name"] = bse.code.map(current)
    bse["in_risk_or_exit_period"] = bse.client_name.str.contains(r"ST|^退|退$", regex=True)
    anniversary = (pd.Timestamp(DAY) - pd.DateOffset(years=1)).date().isoformat()
    eligible = bse[bse.list_date.le(anniversary) & ~bse.in_risk_or_exit_period & bse.delist_date.isna()]
    eligible_names = dict(zip(eligible.symbol, eligible.client_name))
    facts = dict(day=DAY, beijing_quote_codes=len(current), nonlisted_ipo=sorted(prelisted),
                 ordinary_listed_beijing=len(bse), eligible_beijing=len(eligible), anniversary=anniversary,
                 excluded_risk_names=bse.loc[bse.in_risk_or_exit_period,"client_name"].tolist(), checks={})
    partial = []
    matched = {}
    for code in ("399352","399422","399317"):
        idx = next(r for r in results if r["display_code"] == "SZ"+code)
        xls = raw / f"SZSE_{code}.xlsx"
        receipt(xls, raw / f"SZSE_{code}.receipt.json")
        daily = BASE / "official_raw" / f"SZSE_{code}.json"
        receipt(daily, daily.with_name(daily.name+".receipt.json"))
        paged = json.loads(daily.read_bytes())[0]
        meta = paged["metadata"]
        table = pd.read_excel(xls, dtype=str)
        normalize = lambda s: "".join(html.unescape(s).split())
        if normalize(meta["subname"]) != code+DAY or len(table) != meta["recordcount"]:
            raise ValueError("Exchange identity/date/count differs from full export")
        if table["证券代码"].duplicated().any() or table["证券简称"].isna().any() or not table["计算标志"].eq("1").all():
            raise ValueError("Incomplete exchange file or non-calculation member")
        if [(r["zqdm"], normalize(r["zqjc"]),r["nrzsjs"]) for r in paged["data"]] != [
                (s, normalize(n), f) for s,n,f in table[["证券代码","证券简称","计算标志"]].head(len(paged["data"])).itertuples(index=False,name=None)]:
            raise ValueError("Exchange first page and workbook disagree")
        shsz = {stock_symbol(row["证券代码"],""):row["证券简称"] for _,row in table.iterrows()}
        if any(not symbol or symbol[-2:] not in {"SH","SZ"} for symbol in shsz) or len(shsz)!=len(table):
            raise ValueError("Unexpected SZSE market scope")
        publisher_path = out / idx["evidence"]
        add(publisher_path,idx["observed_at"],idx["sha256"])
        compiler = pd.read_excel(publisher_path,dtype=str)
        if set(compiler["日期"]) != {idx["as_of"]} or compiler["样本代码"].duplicated().any():
            raise ValueError("Invalid compiler control")
        symbols = {stock_symbol(k,"") for k in compiler["样本代码"]}
        if any(not s for s in symbols) or set(shsz)!={s for s in symbols if not s.endswith(".BJ")}:
            raise ValueError("Exchange SH/SZ evidence and independent compiler control differ")
        remainder = symbols - shsz.keys()
        if not remainder <= eligible_names.keys():
            raise ValueError("Beijing control outside independently reconstructed eligible universe")
        facts["checks"][code] = dict(exchange_named_rows=len(shsz), compiler_review_date=idx["as_of"],
                                    compiler_rows=len(symbols), bse_in_control=len(remainder))
        if code == "399422":
            partial = [dict(quote_id=idx["quote_id"], symbol=s, security_name=n, as_of=DAY,
                            complete_index=False, included_venue="SH/SZ") for s,n in sorted(shsz.items())]
            idx["reason"] = "dated_SH_SZ_slice_340_Beijing_domicile_changes_unverified"
        if code == "399317":
            if set(eligible_names) != remainder:
                raise ValueError("Reconstructed 25 November Beijing leg differs from prior full official control")
            matched = shsz | eligible_names
    for code in ("399317","399422"):
        receipt(raw / f"cni_rule_{code}.pdf",raw / f"cni_rule_{code}.receipt.json")
    facts["hashes"] = files
    facts["observed_at"] = max(pd.Timestamp(t) for t in clock).isoformat()
    evidence = out / "prior_CNI_market_evidence.json"
    evidence.write_text(json.dumps(facts,ensure_ascii=False,indent=2),encoding="utf8")
    digest = hashlib.sha256(evidence.read_bytes()).hexdigest()
    target = next(r for r in results if r["display_code"] == "SZ399317")
    if target["decision"] != "verified":
        target.update(decision="verified", basis="rule_reconstructed", as_of=DAY,
                      observed_at=facts["observed_at"], sha256=digest, evidence=evidence.name,
                      source="https://www.cnindex.com.cn/docs/gz_399317.pdf",
                      reason="dated_SZSE_SH_SZ_and_methodology_reconstructed_current_BSE_leg",
                      native_count=len(matched))
        edges.extend(dict(quote_id=target["quote_id"], symbol=s, security_name=n) for s,n in sorted(matched.items()))
    pd.DataFrame(partial).to_parquet(out/"prior_partial_members.parquet",index=False)
