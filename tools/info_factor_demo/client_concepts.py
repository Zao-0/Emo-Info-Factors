"""Decode two frozen copies of the Tonghuashun concept INI; compare provider identities."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from configparser import ConfigParser
import csv
from datetime import datetime, timezone, timedelta
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import re
from zipfile import ZipFile, ZIP_DEFLATED

import pyarrow as pa
import pyarrow.parquet as pq

from workspace_paths import PROJECT_ROOT


DIR = PROJECT_ROOT / "data/reference_sources/ths_client/20261125_launch"
BASELINE = PROJECT_ROOT / "reports/scope_board_review_20261123"
INI = "block_2B.ini"
MARKETS = {17: "SH", 33: "SZ", 151: "BJ"}
SIDE_INPUTS = ("realtime/market.txt", *(f"stockname/stockname_{n}_0.txt" for n in (16, 32, 144, 48)))


def config(raw, strict=True):
    c = ConfigParser(interpolation=None, strict=strict, delimiters=("=",))
    c.optionxform = str
    c.read_string(raw.decode("gb18030"))
    return c


def capture_names(client, folder):
    # This separate supplement is observed after the block archive; it never
    # supplies earlier constituent lists or an earlier observation timestamp.
    evidence_clock = datetime.now(timezone(timedelta(hours=8))).isoformat()
    with ZipFile(folder / "client_name_evidence.zip", "x", ZIP_DEFLATED) as z:
        meta = {"observed_at": evidence_clock, "files": {}}
        for name in SIDE_INPUTS:
            raw = (client / name).read_bytes()
            meta["files"][name] = sha256(raw).hexdigest()
            z.writestr(name, raw)
        z.writestr("manifest.json", json.dumps(meta, indent=2))


def name_evidence(folder):
    with ZipFile(folder / "client_name_evidence.zip") as z:
        meta = json.loads(z.read("manifest.json"))
        files = {name: z.read(name) for name in SIDE_INPUTS}
    for name, data in files.items():
        if sha256(data).hexdigest() != meta["files"][name]:
            raise ValueError(f"Corrupt name evidence: {name}")
    securities = {}
    quote_codes = defaultdict(list)
    for market in (16, 32, 144, 48):
        c = config(files[f"stockname/stockname_{market}_0.txt"], strict=False)
        for s in c.sections():
            prefix = int(s.rsplit("_", 1)[-1])
            for code, raw in c[s].items():
                if not re.fullmatch(r"[0-9]{6}", code):
                    continue
                name = raw.split("|", 1)[0].split("@", 1)[0]
                securities[(prefix, code)] = name
                if s == "name_48_48" and re.fullmatch(r"88[56][0-9]{3}", code):
                    quote_codes[name].append(code)
    markets = config(files["realtime/market.txt"], strict=False)
    market_types = {int(s.rsplit("_", 1)[1]): markets[s]["TypeName"] for s in markets.sections()
                    if re.fullmatch(r"Market_\d+_\d+", s) and "TypeName" in markets[s]}
    return securities, quote_codes, market_types, meta


def prior_catalog():
    spec = importlib.util.spec_from_file_location("ths_board_book", BASELINE / "查板块个股.py")
    reader = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reader)
    book_file = BASELINE / "同花顺板块参考表.xlsx"
    book = reader.Book(book_file)
    try:
        catalog = [r for r in book.records("项目目录", "项目键")
                   if r["采集批次"] == "2026-10-28" and r["类别"] == "概念"
                   and INI in r["目录或成员来源"]]
    finally:
        book.file.close()
    verified = json.loads((BASELINE / "核验清单.json").read_bytes())["previous_client_sources"]
    prior_hash = verified["依据/同花顺客户端/BlockUpdate/" + INI]
    primary, local = {}, {}
    for r in catalog:
        if r["项目键"].startswith("概念/ths-local:"):
            local[r["项目键"].split(":")[-1]] = r
        elif r["板块代码"]:
            if r["板块项目"] in primary:
                raise ValueError("Ambiguous historic concept quotation name")
            primary[r["板块项目"]] = r
    return primary, local, prior_hash, sha256(book_file.read_bytes()).hexdigest()


def get_source(folder, side):
    manifest = json.loads((folder / f"{side}.json").read_bytes())
    expected = next(f for f in manifest["files"] if f["file"] == INI)
    with ZipFile(folder / f"{side}.zip") as z:
        raw = z.read(INI)
    if len(raw) != expected["bytes"] or sha256(raw).hexdigest() != expected["sha256"]:
        raise ValueError(f"{side} archive differs from its manifest")
    c = config(raw)
    version = c["ConfigInfo"]["ConfigVer"]
    if version != expected["version"]:
        raise ValueError("ConfigVer differs from manifest")
    effective = datetime.strptime(version.split("|")[1], "%Y%m%d").date().isoformat()
    return c, dict(snapshot=side, version=version, effective_date=effective,
                   observed_at=manifest["observed_at"], block_sha256=expected["sha256"])


def concept_rows(folder, side, prior, lookup):
    primary, local, prior_hash, _ = prior
    security_names, quote_codes, market_types, _ = lookup
    c, base = get_source(folder, side)
    if side == "before" and base["block_sha256"] != prior_hash:
        raise ValueError("Historic catalogue is for a different block version")
    names = dict(c["BLOCK_NAME_MAP_TABLE"])
    for key, name in c["SUBDIVISION_BLOCK_NAME_MAP_TABLE"].items():
        if key in names and names[key] != name:
            raise ValueError(f"Conflicting concept name for {key}")
        names[key] = name
    sections = {key: section for section in ("BLOCK_STOCK_CONTEXT", "SUBDIVISION_BLOCK_STOCK_CONTEXT")
                for key in c[section]}
    if len(sections) != len(c["BLOCK_STOCK_CONTEXT"]) + len(c["SUBDIVISION_BLOCK_STOCK_CONTEXT"]):
        raise ValueError("Two constituent tables share an internal ID")
    if not sections.keys() <= names.keys():
        raise ValueError("Missing concept name")
    catalog, members = [], []
    for key, name in sorted(names.items()):
        section = sections.get(key)
        primary_board = section == "BLOCK_STOCK_CONTEXT"
        code, binding = None, "no_verified_quote_code"
        if side == "before" and section:
            old = local.get(key) or primary.get(name)
            if old is None or old["板块项目"] != name:
                raise ValueError(f"Historic lookup differs from block: {key} {name}")
            code = old["板块代码"] or None
            binding = "same_version_archived_catalog" if code else binding
        elif side == "after" and primary_board and len(quote_codes[name]) == 1:
            code, binding = quote_codes[name][0], "exact_name_quote_table_48_48"
        scope_id = "概念/" + (code if code else "ths-local:" + key)
        common = dict(base, client_block_id=key, concept_name=name, quote_code=code, scope_id=scope_id)
        tokens = [t for t in c[section][key].split(",") if t] if section else []
        if len(set(tokens)) != len(tokens):
            raise ValueError(f"Duplicate constituent for {key}")
        catalog.append(dict(common, section=section, quote_binding=binding, member_count=len(tokens),
                            role="main_concept" if primary_board else "subconcept" if section else "directory"))
        for token in tokens:
            m = re.fullmatch(r"(-?\d+):(\d{6})", token)
            if not m:
                raise ValueError(f"Unknown constituent token {token}")
            raw_market, raw_code = m.groups()
            segment = int(raw_market) % 256
            exchange = MARKETS.get(segment)
            if segment == 22 and raw_code.startswith("6"):
                exchange = "SH"
            symbol = f"{raw_code}.{exchange}" if exchange else None
            members.append(dict(common, raw_market=raw_market, raw_code=raw_code, segment=segment,
                                market_type=market_types.get(segment), symbol=symbol,
                                security_name=security_names.get((segment, raw_code)) if side == "after" else None))
    if len({r["scope_id"] for r in catalog}) != len(catalog):
        raise ValueError("Ambiguous scope identity")
    return catalog, members


def membership_changes(members):
    """Compare stable issuer symbols within each provider block; retain raw segment moves."""
    states = {"before": {}, "after": {}}
    for r in members:
        instrument = r["symbol"] or f"segment:{r['segment']}:{r['raw_code']}"
        key = (r["client_block_id"], instrument)
        bucket = states[r["snapshot"]]
        if key in bucket:
            raise ValueError(f"Duplicate instrument in a single concept: {key}")
        bucket[key] = r
    before, after = states["before"], states["after"]
    changes = []
    for key in sorted(before.keys() | after.keys()):
        old, new = before.get(key), after.get(key)
        if old and new and old["raw_market"] == new["raw_market"]:
            continue
        row = new or old
        changes.append(dict(client_block_id=key[0], instrument_key=key[1], raw_code=row["raw_code"],
                            symbol=row["symbol"], before_scope_id=old["scope_id"] if old else None,
                            after_scope_id=new["scope_id"] if new else None,
                            before_concept=old["concept_name"] if old else None,
                            after_concept=new["concept_name"] if new else None,
                            before_raw_market=old["raw_market"] if old else None,
                            after_raw_market=new["raw_market"] if new else None,
                            change="market_segment_changed" if old and new else "added" if new else "removed"))
    return changes


def build(folder):
    lookup, prior = name_evidence(folder), prior_catalog()
    cats, mems = [], []
    margin = {}
    totals = {}
    for side in ("before", "after"):
        rows, members = concept_rows(folder, side, prior, lookup)
        cats.extend(rows)
        mems.extend(members)
        board, = [b for b in rows if b["concept_name"] == "融资融券" and b["quote_code"] == "885338"]
        margin[side] = {(r["raw_market"], r["raw_code"]): r for r in members
                        if r["client_block_id"] == board["client_block_id"]}
        totals[side] = dict(version=board["version"], observed_at=board["observed_at"],
                            block_sha256=board["block_sha256"], member_rows=len(members),
                            represented_concepts=sum(b["member_count"] > 0 for b in rows),
                            directory_nodes=sum(b["role"] == "directory" for b in rows),
                            quoted_concepts=sum(b["quote_code"] is not None for b in rows),
                            market_segments=dict(Counter(r["raw_market"] for r in members)))
    pq.write_table(pa.Table.from_pylist(cats), folder / "client_concept_catalog.parquet", compression="zstd")
    pq.write_table(pa.Table.from_pylist(mems), folder / "client_concept_members.parquet", compression="zstd")
    changes = membership_changes(mems)
    pq.write_table(pa.Table.from_pylist(changes), folder / "client_concept_deltas.parquet", compression="zstd")
    compare = []
    aname = lookup[0]
    for raw_market, raw_code in sorted(margin["before"].keys() | margin["after"].keys()):
        key = raw_market, raw_code
        old, new = margin["before"].get(key), margin["after"].get(key)
        row = new or old
        compare.append(dict(client_block_id=row["client_block_id"], quote_code=row["quote_code"],
                            concept_name=row["concept_name"], raw_market=raw_market, raw_code=raw_code,
                            symbol=row["symbol"], security_name_at_new_snapshot=aname.get((row["segment"],raw_code)),
                            before_member=int(bool(old)), after_member=int(bool(new)),
                            change="retained" if old and new else "added" if new else "removed",
                            old_version=totals["before"]["version"], new_version=totals["after"]["version"]))
    with (folder / "margin_financing_changes.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(compare[0]))
        writer.writeheader()
        writer.writerows(compare)
    labels = Counter(r["change"] for r in compare)
    catalogs = [{b["client_block_id"]: b["concept_name"] for b in cats
                 if b["snapshot"] == side and b["member_count"] > 0} for side in ("before", "after")]
    old_boards, new_boards = catalogs
    summary = dict(snapshots=totals, board="融资融券", quote_code="885338", source=INI,
                   margin_member_counts={k: len(v) for k,v in margin.items()},
                   comparison={label: labels[label] for label in ("added", "removed", "retained")},
                   differences=[r for r in compare if r["change"] != "retained"],
                   all_concept_membership_deltas=dict(Counter(r["change"] for r in changes)),
                   new_concept_ids=sorted(new_boards.keys() - old_boards.keys()),
                   removed_concept_ids=sorted(old_boards.keys() - new_boards.keys()),
                   renamed_concepts=[dict(client_block_id=k, before=old_boards[k], after=new_boards[k])
                                     for k in sorted(old_boards.keys() & new_boards.keys())
                                     if old_boards[k] != new_boards[k]],
                   name_evidence=lookup[3], prior_workbook_sha256=prior[-1],
                   interpretation="Two full client lists. Difference is bounded by versions; individual change times are unknown. "
                                  "Names for after are from the separate observed name supplement. Earlier stock names left null. "
                                  "Raw market segments are preserved; 三板Ａ股 does not map to a listed Beijing A share.")
    (folder / "concept_diff_summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=DIR)
    parser.add_argument("--capture-names", type=Path, metavar="CLIENT_ROOT")
    args = parser.parse_args()
    if args.capture_names:
        capture_names(args.capture_names, args.folder)
    print(build(args.folder)["comparison"])
