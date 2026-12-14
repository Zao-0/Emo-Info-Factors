"""Reconcile the three frozen contribution-table exports against independent membership evidence."""
from collections import Counter, defaultdict
from hashlib import sha256
import json
import re
from zipfile import ZipFile

import pyarrow as pa
import pyarrow.parquet as pq

from tools.info_factor_demo.client_rosters import _ini
from tools.info_scope_audit.client_catalog import DIR, OUTPUT
from tools.info_scope_audit.client_index_links import current_reference
from tools.info_scope_audit.exchange_client import OUT, rows
from tools.info_scope_audit.exchange_release import CDR, MASTER


NAME_SECTIONS = {
    "16": ("SH", ("17", "18", "22")),
    "32": ("SZ", ("33", "34")),
    "144": ("BJ", ("151",)),
}


def names_by_symbol():
    by_name = defaultdict(lambda: defaultdict(list))
    with ZipFile(DIR / "client_name_evidence.zip") as archive:
        receipt = json.loads(archive.read("manifest.json"))
        for market, (suffix, segments) in NAME_SECTIONS.items():
            file = f"stockname/stockname_{market}_0.txt"
            raw = archive.read(file)
            if sha256(raw).hexdigest() != receipt["files"][file]:
                raise ValueError("Stock-name dictionary checksum mismatch: " + file)
            ini = _ini(raw)
            for segment in segments:
                section = f"name_{market}_{segment}"
                for code, value in ini[section].items():
                    if not re.fullmatch(r"[0-9]{6}", code) or (segment == "22" and not code.startswith("6")):
                        continue
                    for alias in set(value.split("@")[0].split("|")):
                        if alias.strip():
                            by_name[alias.strip()][code + "." + suffix].append(f"{file}#{section}:{code}")
    return by_name, receipt


def gui_rows(out, export, names):
    raw = (out / export["path"]).read_bytes()
    if sha256(raw).hexdigest() != export["sha256"]:
        raise ValueError(f"GUI export checksum mismatch for {export['code']}")
    lines = raw.decode("gb18030").splitlines()
    if lines.pop(0).split("\t") != ["名称", "贡献度", "3分贡献度", ""]:
        raise ValueError("Unexpected GUI export header")
    result = {}
    for position, line in enumerate(lines, 1):
        if not line:
            continue
        name, contribution, contribution_3m, trailing = line.split("\t")
        if trailing or len(names[name]) != 1:
            raise ValueError(f"Ambiguous or unknown GUI row {position}: {name}")
        symbol, sources = next(iter(names[name].items()))
        if symbol in result:
            raise ValueError("Duplicate GUI symbol: " + symbol)
        result[symbol] = dict(client_name=name, source_row=position, contribution_raw=contribution,
                              contribution_3m_raw=contribution_3m, name_source=" | ".join(sorted(sources)))
    return result


def build(out=OUT):
    receipt = json.loads((out / "client_gui_receipts.json").read_bytes())
    names, dictionary_receipt = names_by_symbol()
    day = receipt["business_day"]
    active = {r["symbol"]: r["stock_id"] for r in pq.read_table(
        MASTER / "stock_days.parquet", columns=["stock_id", "symbol"], filters=[("day", "=", day)]).to_pylist()}
    menu = {r["quote_id"]: r for r in rows(out, "universe_catalog") if r["is_d2"]}
    provider = {r["webcode"]: r for r in rows(OUTPUT, "provider_index_catalog")}
    official_names = defaultdict(dict)
    for r in rows(OUTPUT, "provider_index_members"):
        official_names[r["webcode"]][r["symbol"]] = r["member_name"]
    interval = {r["code"]: r for r in rows(out, "official_interval_catalog")}
    interval_members = defaultdict(set)
    for r in rows(out, "official_interval_members"):
        if r["index_level_member"]:
            interval_members[r["code"]].add(r["symbol"])

    comparisons, catalog = [], []
    for export in receipt["exports"]:
        code, quote_id = export["code"], export["quote_id"]
        product = menu[quote_id]
        web = product["quote_code"]
        if (product["external_code"], product["name"]) != (code, export["name"]):
            raise ValueError("Quote identity mismatch " + quote_id)
        issuer = provider[web]
        refnames = official_names[web]
        ref = current_reference(OUTPUT, issuer, set(refnames))
        if ref["idx"] != code:
            raise ValueError("Independent file issuer code mismatch")
        current = gui_rows(out, export, names)
        reference_kind, reference_day = "publisher_dated_roster", ref["day"]
        available = max(export["observed_at"], product["verified_at"], issuer["observed_at"],
                        dictionary_receipt["observed_at"])
        effective_from, effective_through = None, None
        reference_url, reference_sha = ref["url"], ref["sha"]
        if code == "399303":
            ent = interval[code]
            for source, digest in json.loads(ent["raw_hashes"]).items():
                if sha256((out / source).read_bytes()).hexdigest() != digest:
                    raise ValueError("Effective interval source mismatch")
            if (interval_members[code] != ref["symbols"] or len(interval_members[code]) != ent["record_count"]
                    or not ent["effective_from"] <= day <= ent["effective_through"]):
                raise ValueError("Official interval and independent constituent file disagree")
            effective_from, effective_through = ent["effective_from"], ent["effective_through"]
            reference_kind, reference_day = ent["basis"], day
            reference_url, reference_sha = ent["source_url"], ent["sha256"]
            available = max(available, ent["available_at"])
        extra = set(current) - ref["symbols"]
        missing = ref["symbols"] - set(current)
        status = "contribution_table_differs" if extra or missing else "corroborated_current"
        common = dict(quote_id=quote_id, quote_market=product["quote_market"], code=code, webcode=web,
                      source_as_of=day, observed_at=available, validation_as_of=reference_day)
        catalog.append(dict(common, name=product["name"], status=status, source_kind="ths_gui_contribution_all",
                            source_path=export["path"], sha256=export["sha256"], raw_count=len(current),
                            reference_count=len(ref["symbols"]), only_gui=len(extra), only_reference=len(missing),
                            observed_gui_at=export["observed_at"], name_dictionary_at=dictionary_receipt["observed_at"],
                            active_A_in_gui_count=len((current.keys() & active.keys()) - CDR.keys()),
                            effective_from=effective_from, effective_through=effective_through,
                            reference_kind=reference_kind, reference_url=reference_url, reference_sha256=reference_sha,
                            prior_day=ref["day"], prior_sha256=ref["sha"], prior_source="../20261125/" + ref["raw_source"],
                            source_label="贡献表/导出所有", direct_constituent_indicator=False))
        for symbol in sorted(current.keys() | ref["symbols"]):
            value = current.get(symbol, {})
            if symbol in CDR:
                kind = "CDR"
            elif ((symbol.startswith("900") and symbol.endswith(".SH"))
                  or (symbol.startswith("200") and symbol.endswith(".SZ"))):
                kind = "B_share"
            elif symbol in active:
                kind = "active_A"
            else:
                kind = "not_on_active_A_master"
            comparisons.append(dict(common, symbol=symbol, security_type=kind,
                                    active_A_stock_id=active.get(symbol) if kind=="active_A" else None,
                                    issuer_name=refnames.get(symbol), client_name=value.get("client_name"),
                                    source_row=value.get("source_row"), contribution_raw=value.get("contribution_raw"),
                                    contribution_3m_raw=value.get("contribution_3m_raw"), name_source=value.get("name_source"),
                                    side="only_gui" if symbol in extra else "only_reference" if symbol in missing else "both",
                                    in_gui=symbol in current, in_reference=symbol in ref["symbols"]))
    corroborated = {c["quote_id"] for c in catalog if c["status"]=="corroborated_current"}
    for filename, records in (
            ("client_gui_comparison", comparisons),
            ("client_gui_verified_catalog", [c for c in catalog if c["quote_id"] in corroborated]),
            ("client_gui_verified_members", [m for m in comparisons if m["quote_id"] in corroborated])):
        pq.write_table(pa.Table.from_pylist(records), out / (filename + ".parquet"), compression="zstd")
    dictionary = (DIR / "client_name_evidence.zip").relative_to(OUT.parents[2]).as_posix()
    summary = dict(menu=receipt["menu"], fields=receipt["format"], time_basis=receipt["time_basis"],
                   dictionary=dictionary, dictionary_sha256=dictionary_receipt["files"],
                   comparisons=catalog, direct_roster=False,
                   difference_counts=dict(Counter(r["side"] for r in comparisons)))
    (out / "client_gui_comparison.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return catalog


if __name__ == "__main__":
    print(json.dumps(build(), ensure_ascii=False, indent=2))
