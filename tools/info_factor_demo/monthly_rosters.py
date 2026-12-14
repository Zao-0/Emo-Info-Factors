"""Select historically received complete rosters for the monthly Shanghai-noon replay."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zipfile import ZipFile

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from workspace_paths import PROJECT_ROOT as ROOT
from tools.info_factor_demo.monthly_client_receipt import backup_links, historical_nodes, node_evidence, receipt_report


BASE = ROOT / "data/info_factors/demo_20261026_20261125_boards_indices_v3"
INDEX = ROOT / "data/info_scope_audit/20261125_gap_review/releases/6c7eb41686fba91d/index_catalog.parquet"
BOARD = ROOT / "data/info_scope_audit/20261125/board_index_inventory.parquet"
ARCHIVE = ROOT / "reports/新闻作用范围与板块复核_20261123.zip"
TYPES = {"地域": "region", "概念": "board", "行业": "ths_industry", "风格": "style"}
QUOTE = re.compile(r"/zs/detail/code/([0-9A-Za-z]+)/", re.I)
COMPLETE = {"源快照完整", "客户端版本内成员已取齐", "客户端快照逐项核对"}
SHANGHAI = timezone(timedelta(hours=8))


def normalized(name):
    return "".join(unicodedata.normalize("NFKC", name).upper().split())


def local_stamp(value):
    if not value:
        return ""
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("missing timezone for roster receipt " + value)
    return stamp.astimezone(SHANGHAI).isoformat()


def archived_official_aliases():
    """Two venue quotes for the same issuer file require an archived alias declaration."""
    with ZipFile(ARCHIVE) as archive:
        reports = json.loads(archive.read("11月23日取证/index_1123_boards.json"))["boards"]
    pairs = defaultdict(list)
    for r in reports:
        if r.get("source_sha256"):
            pairs[r["source_sha256"]].append(r)
    aliases = {}
    for group in pairs.values():
        if len(group) < 2 or not any(r.get("alias_evidence") for r in group):
            continue
        m = re.search(r"/([0-9A-Z]+)cons\.xls$", group[0]["member_url"], re.I)
        if m and len({r["member_url"] for r in group}) == 1:
            names = sorted({r["name"] for r in group} | {r["provider_name"] for r in group})
            src = next(r["alias_evidence"] for r in group if r.get("alias_evidence"))
            for r in group:
                aliases[r["webcode"]] = ("CSI:" + m[1], names, src)
    return aliases


def load_catalog():
    boards = pd.read_parquet(BOARD)
    indices = pd.read_parquet(INDEX)
    alias = archived_official_aliases()
    links, _, link_at, _ = backup_links()
    families = defaultdict(list)
    for row in indices.itertuples():
        if row.quote_code in alias:
            families[alias[row.quote_code][0]].append(row)
    early = set()
    for family, quotes in families.items():
        targets = [links.get(f"stock_{q.quote_market}_I_K", {}).get(q.quote_code) for q in quotes]
        if len(quotes)>1 and all(targets) and len(set(targets))==1 and len({normalized(q.name) for q in quotes})==1:
            early.add(family)
    rows = []
    for r in boards[boards.registry.eq("THS_client_current") & boards.category.isin(TYPES)].itertuples():
        rows.append(dict(scope_id=r.canonical_scope, scope_name=r.name, scope_type=TYPES[r.category],
                         category=r.category, aliases=[r.name], display_code=None, external_code=None,
                         quote_code=r.quote_code, latest_status=r.roster_status,
                         globally_excluded=False, missing_index=False, economic_index_key=None, economic_identity_source=None,
                         economic_index_key_known_at=None))
    for r in indices.itertuples():
        economic, attested, src = alias.get(r.quote_code, (None, [], None))
        rows.append(dict(scope_id=r.quote_id, scope_name=r.name, scope_type="index", category="指数",
                         aliases=sorted({r.name, *attested}), display_code=r.display_code, external_code=r.external_code,
                         quote_code=r.quote_code, latest_status=r.status, globally_excluded=not r.eligible_strict,
                         missing_index=(not r.eligible_strict and r.status != "outside_scope"),
                         economic_index_key=economic, economic_identity_source=src,
                         economic_index_key_known_at=(link_at if economic in early else "2026-11-23T10:51:37+08:00" if economic else None)))
    df = pd.DataFrame(rows).sort_values("scope_id", ignore_index=True)
    if df.scope_id.duplicated().any():
        raise ValueError("duplicate scope identity in frozen catalogue")
    return df


def save_catalog(out):
    catalog = load_catalog()
    Path(out).mkdir(exist_ok=True, parents=True)
    catalog.to_parquet(Path(out) / "noon_roster_catalog.parquet", index=False)
    return catalog


@dataclass
class Version:
    key: str
    name: str
    symbols: frozenset
    effective: str
    available: str
    family: str
    source: str
    digest: str
    version_id: str
    raw_count: int
    end: str
    end_known: str
    node: str
    declared_code: str


@dataclass
class Identity:
    source: str
    available: str
    version_id: str


def archived_evidence():
    """Check archived source bytes, their receipts, and known effective board changes."""
    with ZipFile(ARCHIVE) as archive:
        def get(name):
            return archive.read("11月23日取证/" + name)
        official = {}
        reports = json.loads(get("index_1123_boards.json"))["boards"]
        with ZipFile(io.BytesIO(get("index_provider_raw_files.zip"))) as raw:
            for row in reports:
                if not row.get("source_sha256"):
                    continue
                digest = hashlib.sha256(raw.read(row["evidence_file"])).hexdigest()
                if digest != row["source_sha256"]:
                    raise ValueError("official roster digest mismatch: " + row["code"])
                if len(row["rows"]) + len(row.get("excluded_sample", [])) != row["expected"]:
                    raise ValueError("incomplete archived official file: " + row["code"])
                official[row["webcode"]] = row
        changes = defaultdict(list)
        known = json.loads(get("concepts_1123_diff.json"))["retrieved_at"]
        for change in json.loads(get("concepts_1123_effective_events.json"))["events"]:
            changes["概念/" + change["board_code"]].append((change["valid_from"], known,
                        change["stock_code"], change["primary"]))
        digests = {Path(n).name.lower(): hashlib.sha256(archive.read(n)).hexdigest()
                   for n in archive.namelist() if n.startswith("依据/同花顺客户端/BlockUpdate/") and n.endswith(".ini")}
        quote_names = defaultdict(list)
        for venue in ("16", "32", "144"):
            path = f"依据/同花顺客户端/stockname/stockname_{venue}_0.txt"
            raw = archive.read(path)
            known = datetime(*archive.getinfo(path).date_time).isoformat() + "+08:00"
            lines = raw.splitlines()
            if lines[0] != f"[name_{venue}_{venue}]".encode("ascii"):
                raise ValueError("unexpected archived index quote-name header: " + path)
            for line in lines[2:]:
                if line.startswith(b"["):
                    break
                if b"=" not in line:
                    continue
                code, value = line.split(b"=", 1)
                code = code.decode("ascii")
                name = value.split(b"|", 1)[0].decode("gb18030")
                quote_id = venue + ":" + code
                src = ARCHIVE.name + "#" + path + "#" + quote_id + "=" + name
                ident = Identity(src, known, hashlib.sha256((src + known).encode()).hexdigest()[:24])
                quote_names[normalized(name)].append((quote_id, ident))
    return official, digests, changes, quote_names


def historical_versions(catalog):
    official, client_digests, changes, quote_names = archived_evidence()
    snapshots = pd.read_parquet(BASE / "membership_snapshots.parquet").fillna("")
    facts = pd.read_parquet(BASE / "member_facts.parquet", columns=[
        "scope_type", "scope_id", "snapshot_date", "source_family", "basis", "coverage", "symbol"])
    official_coverage = {"编制方文件核全", "编制方完整样本，含跨境，仅列境内股票", "编制方样本中仅列境内股票"}
    facts = facts[facts.coverage.isin(COMPLETE | official_coverage)]
    keys = ["scope_type", "scope_id", "snapshot_date", "source_family", "basis", "coverage"]
    baskets = facts.groupby(keys, sort=False).symbol.agg(frozenset).to_dict()
    board_keys = set(catalog.loc[catalog.scope_type.ne("index"), "scope_id"])
    quote_ids = {r.quote_code: r for r in catalog[catalog.scope_type.eq("index")].itertuples()}
    if len(quote_ids) != catalog.scope_type.eq("index").sum():
        raise ValueError("ambiguous quote code among the three frozen mainland venues")
    by_scope, client_nodes = defaultdict(list), defaultdict(list)
    for r in snapshots.itertuples():
        native = r.basis == "client_complete_until_replaced" and r.coverage in COMPLETE
        if not native and r.coverage not in official_coverage:
            continue
        syms = baskets.get(tuple(getattr(r, k) for k in keys), frozenset())
        if len(syms) != r.listed_codes or not r.available_at or not r.source_effective_day:
            raise ValueError("inconsistent snapshot metadata: " + r.scope_id)
        key = r.scope_id
        source = r.source
        raw_count = len(syms)
        node = ""
        available = local_stamp(r.available_at)
        if native:
            digest = r.source_version.split("#")[-1]
            if client_digests.get(r.source_file) != digest:
                raise ValueError("native snapshot does not match archived client file " + r.scope_id)
            if r.scope_type == "index":
                if r.source_file not in {"block_c6.ini", "block_d18f.ini"}:
                    continue
                node = r.scope_id.rsplit(":", 1)[-1]
            elif key not in board_keys:
                continue
            family = "ths_client"
            evidence = node_evidence(r, syms)
            if evidence:
                early_key, available, source = evidence
                if node and early_key != node:
                    raise ValueError("native index node differs from the archived key")
        else:
            m = QUOTE.search(r.source)
            q = quote_ids.get(m.group(1)) if m else None
            if not q or q.globally_excluded or q.external_code != r.scope_id.split("/")[-1]:
                continue
            key = q.scope_id
            if r.snapshot_date == "2026-11-23":
                a = official.get(q.quote_code)
                if (not a or a["code"] != q.external_code or a["source_as_of"] != r.source_effective_day
                        or a["coverage"] != r.coverage or a["member_url"] not in r.source
                        or {v["code"] for v in a["rows"]} != {s.split(".")[0] for s in syms}):
                    raise ValueError("official/archive association failed: " + key)
                raw_count = a["expected"]
                digest = a["source_sha256"]
                source += " | " + ARCHIVE.name + "#11月23日取证/index_provider_raw_files.zip#" + a["evidence_file"]
            else:
                # The later archive supplies raw overseas counts for Nov 23 only.
                if r.coverage != "编制方文件核全":
                    continue
                digest = hashlib.sha256("\n".join(sorted(syms)).encode()).hexdigest()
            family = "index_publisher"
        identifier = "|".join([key, r.source_effective_day, available, r.source_file, digest])
        vid = hashlib.sha256(identifier.encode()).hexdigest()[:24]
        version = Version(key, r.scope_name, syms, r.source_effective_day, available,
                          family, source, digest, vid, raw_count, r.valid_to, local_stamp(r.valid_to_known_at), node, r.catalogue_key)
        if node:
            client_nodes[normalized(r.scope_name)].append(version)
        else:
            by_scope[key].append(version)
    return by_scope, client_nodes, changes, quote_names


def choose(row, day, previous, noon, versions, nodes, changes, quote_names):
    if row.globally_excluded:
        return None, None, "index_marked_missing" if row.missing_index else "outside_A_scope", None
    known = [v for v in versions if v.available < noon and v.effective <= day]
    direct = []
    if row.scope_type == "index":
        _, paths, link_at, link_source = backup_links()
        accepted = {a[0]: a[-1] for a in paths.get(row.scope_id, ())}
        if accepted and link_at < noon:
            for group in nodes.values():
                for n in group:
                    if (n.node in accepted and n.effective <= day and n.available < noon and
                            not (n.end_known and n.end_known < noon and n.end <= day)):
                        src = link_source + "#" + accepted[n.node]
                        ident = Identity(src, link_at, hashlib.sha256(src.encode()).hexdigest()[:24])
                        direct.append((n, ident))
    if not known:
        if row.scope_type == "index":
            if direct and len({n.symbols for n,_ in direct}) == 1:
                n, ident = direct[0]
                return n, ident, "client_with_original_stocklink", None
            # Both the historical workbook venue code and an independent, unique
            # market-qualified client quote name must identify this native index.
            k = normalized(row.scope_name)
            name_matches = quote_names.get(k, ())
            natives = [v for v in nodes.get(k, ()) if v.available < noon and v.effective <= day and
                       v.declared_code == "指数/" + row.external_code and
                       not (v.end_known and v.end_known < noon and v.end <= day)]
            if (len(name_matches) == 1 and name_matches[0][0] == row.scope_id
                    and name_matches[0][1].available < noon and len({v.node for v in natives}) == 1):
                return natives[0], name_matches[0][1], "client_with_archived_quote_identity", None
        return None, None, "before_first_complete_receipt" if versions else "no_verified_historical_roster", None
    if row.scope_type != "index":
        v = max(known, key=lambda v: (v.effective, v.available))
        if v.end_known and v.end_known < noon and v.end <= day:
            return None, None, "client_version_replaced", v.source
        for eff, received, code, src in changes:
            if v.effective < eff <= day and received < noon and not any(s.startswith(code + ".") for s in v.symbols):
                return None, None, "known_effective_addition_missing_from_baseline", src
        return v, None, "client_complete_until_replaced", None
    # A one-day official file is usable through the next session's noon. Its
    # valid_to represents the end of the dated file, not a known constituent change.
    last_effective = max(v.effective for v in known)
    recent = [v for v in known if v.effective == last_effective]
    if len({v.symbols for v in recent}) != 1:
        return None, None, "conflicting_complete_official_files", None
    reference = max(recent, key=lambda v: v.available)
    if last_effective in {previous, day}:
        return reference, None, "same_day" if last_effective == day else "previous_close", None
    if direct:
        if len({n.symbols for n, _ in direct}) == 1 and direct[0][0].symbols == reference.symbols:
            n, ident = direct[0]
            return n, ident, "client_with_original_stocklink", None
        return None, None, "dated_roster_unconfirmed_for_session", None
    # The native C6/D18F node has no venue-qualified ID in these old sources.
    # Pin it to an independently named official file and identical full basket.
    # A distinct node with the same name/basket is ambiguous. A later conflicting
    # official file invalidates the earlier corroboration.
    names = {normalized(reference.name)}
    if row.economic_identity_source and pd.notna(row.economic_identity_source) and reference.available >= "2026-11-23T10:51:37+08:00":
        names.update(normalized(n) for n in row.aliases)
    matching = [v for name in sorted(names) for v in nodes.get(name, ())
                if v.available < noon and v.effective <= last_effective
                and not (v.end_known and v.end_known < noon and v.end <= day)
                and v.raw_count == reference.raw_count and v.symbols == reference.symbols]
    if matching and len({v.node for v in matching}) == 1:
        return max(matching, key=lambda v: (v.effective, v.available, v.key)), reference, "client_with_official_identity", None
    return None, None, "dated_roster_unconfirmed_for_session", None


MEMBER_SCHEMA = pa.schema([(c, pa.string()) for c in
    ["trade_date", "scope_id", "version_id", "stock_id", "symbol", "stock_available_at",
     "stock_master_available_at", "stock_identity_basis", "raw_market_token", "stock_identity_source"]])
STOCK_SCHEMA = pa.schema([(c, pa.string()) for c in
    ["trade_date", "stock_id", "symbol", "stock_available_at", "stock_master_available_at",
     "stock_identity_basis", "raw_market_token", "stock_identity_source"]])


def build(out):
    out = Path(out)
    catalog = save_catalog(out)
    (out / "noon_roster_receipts.json").write_text(json.dumps(receipt_report(), ensure_ascii=False, indent=2), encoding="utf-8")
    by_scope, client_nodes, changes, quote_names = historical_versions(catalog)
    stocks = pd.read_parquet(BASE / "stock_days.parquet", columns=["day", "stock_id", "symbol", "stock_available_at"])
    stocks["eligible_at"] = pd.to_datetime(stocks.stock_available_at, utc=True, format="mixed")
    sessions = json.loads((ROOT / "config/calendars/xshg-2019-2026.json").read_bytes())["sessions"]
    previous = dict(zip(sessions[1:], sessions))
    daily = []
    receipt, _, candidates = historical_nodes()
    # A subscription/prelisting code can exist in a client before the first
    # trading session. The October token cannot certify a subsequent listing.
    listed_at_receipt = set(stocks.loc[stocks.day.eq(receipt[:10]), "symbol"])
    typed = {s: evidence for s, evidence in candidates.items() if s in listed_at_receipt}
    with (pq.ParquetWriter(out / "noon_roster_members.parquet", MEMBER_SCHEMA, compression="zstd") as writer,
          pq.ParquetWriter(out / "noon_stock_identity.parquet", STOCK_SCHEMA, compression="zstd") as stock_writer):
        for day, universe in stocks.groupby("day", sort=True):
            noon = day + "T12:00:00+08:00"
            if universe.symbol.duplicated().any() or universe.stock_id.duplicated().any():
                raise ValueError("ambiguous stock identity for " + day)
            equity = {}
            for r in universe.itertuples():
                ref = typed.get(r.symbol)
                if r.eligible_at < pd.Timestamp(noon):
                    fields = (r.stock_available_at, r.stock_available_at, "stock_master", None, "stock_days.parquet#stock_available_at")
                elif ref and ref[0] < noon:
                    fields = (ref[0], r.stock_available_at, "client_ordinary_A_market_token", ref[1], ref[2])
                else:
                    continue
                equity[r.symbol] = (r.stock_id, r.symbol, *fields)
            if equity:
                cols = zip(*[(day, *info) for info in equity.values()])
                stock_writer.write_table(pa.Table.from_arrays([pa.array(c, type=pa.string()) for c in cols], schema=STOCK_SCHEMA))
            rows = []
            for r in catalog.itertuples():
                versions = by_scope.get(r.scope_id, ())
                v, identity, basis, issue = choose(r, day, previous[day], noon, versions, client_nodes,
                                                    changes.get(r.scope_id, ()), quote_names)
                prior = max((p for p in versions if p.available < noon and p.effective <= day),
                            key=lambda p: (p.effective, p.available), default=None)
                record = dict(trade_date=day, scope_id=r.scope_id, scope_type=r.scope_type, status="available" if v else basis,
                              eligible=bool(v), basis=basis if v else None, version_id=None, source_effective_day=None,
                              available_at=None, source=None, identity_source=None, raw_count=None, symbol_count=None,
                              member_count=0, identity_available_at=None, member_source_available_at=None, evidence_issue=issue,
                              scope_name_at_source=v.name if v else None, last_known_version_id=prior.version_id if prior else None,
                              last_known_source_effective_day=prior.effective if prior else None,
                              last_known_available_at=prior.available if prior else None)
                if v:
                    vid = v.version_id if not identity else v.version_id + "/" + identity.version_id
                    record.update(version_id=vid, source_effective_day=v.effective, available_at=max(v.available, identity.available if identity else ""),
                                  source=v.source, raw_count=v.raw_count, symbol_count=len(v.symbols),
                                  identity_source=identity.source if identity else None, member_source_available_at=v.available,
                                  identity_available_at=identity.available if identity else None)
                    symbols = sorted(v.symbols.intersection(equity))
                    record["member_count"] = len(symbols)
                    for symbol in symbols:
                        rows.append((day, r.scope_id, vid, *equity[symbol]))
                daily.append(record)
            if rows:
                cols = list(zip(*rows))
                writer.write_table(pa.Table.from_arrays([pa.array(c, type=pa.string()) for c in cols], schema=MEMBER_SCHEMA))
    d = pd.DataFrame(daily)
    d.to_parquet(out / "noon_roster_daily.parquet", index=False, compression="zstd")
    return d


def lookup(out, trade_date, scope_id):
    """Return a selection record and its ordinary A-share edges, including empty/ineligible scopes."""
    filters = [("trade_date", "=", trade_date), ("scope_id", "=", scope_id)]
    folder = Path(out)
    selection = pq.read_table(folder / "noon_roster_daily.parquet", filters=filters).to_pylist()
    if len(selection) != 1:
        raise KeyError((trade_date, scope_id))
    edges = pq.read_table(folder / "noon_roster_members.parquet", filters=filters)
    if edges.num_rows != selection[0]["member_count"]:
        raise ValueError("scope selection and published member count disagree")
    return selection[0], edges


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    build(parser.parse_args().out)
