"""Versioned reference tables, with no upstream/private implementation dependency.

Canonical tables are JSON-compatible rows. Dates are ISO business dates; instants
always have offsets. Valid intervals are [from, to), except source delist_date,
which is the inclusive last listed day. A snapshot date is not a publication time.
"""
from __future__ import annotations

import copy
import hashlib
import json
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone

SCHEMA_VERSION = "reference-0.1.0"
SHANGHAI = timezone(timedelta(hours=8))
TABLE_NAMES = (
    "stocks", "stock_order", "security_identifiers", "entities", "entity_aliases",
    "stock_entity_links", "industry_nodes", "stock_industry_history",
    "entity_industry_assertions", "identity_crosswalk", "issues", "metadata",
)
MODES = {"strict", "reconstructed", "latest_verified"}


class _Tables(dict):
    """Per-build append indexes, excluded from canonical serialization."""
    def __init__(self, values):
        super().__init__(values)
        self.seen = {k: {r.get("record_id") for r in v} for k, v in values.items()}


def _hash(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":")).encode("utf-8")).hexdigest()


def _day(value):
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    return date.fromisoformat(str(value)[:10]).isoformat()


def _instant(value):
    if isinstance(value, datetime):
        result = value
    else:
        result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError("Timestamp must have an explicit timezone: " + str(value))
    return result


def _stamp(value):
    return _instant(value).astimezone(timezone.utc).isoformat()


def _clean(value):
    return None if value is None or str(value).strip() in {"", "None", "nan", "NaT"} else str(value).strip()


def _symbol(value):
    text = str(value).strip().upper()
    parts = text.split(".")
    if len(parts) != 2 or len(parts[0]) != 6 or not parts[0].isdigit() or parts[1] not in {"SH", "SZ", "BJ"}:
        raise ValueError("Expected six digit symbol with SH/SZ/BJ suffix: " + text)
    return text


def _provenance(row, built_at):
    observed = _stamp(row.get("observed_at") or row.get("fetched_at") or built_at)
    available = _stamp(max(_instant(observed), _instant(built_at),
                          _instant(row.get("available_at") or observed)))
    return {
        "source": row.get("source") or "unknown",
        "source_ref": row.get("source_ref") or row.get("evidence") or None,
        "observed_at": observed,
        "available_at": available,
        "source_published_at": _stamp(row["source_published_at"]) if row.get("source_published_at") else None,
        "is_demo": bool(row.get("is_demo", False)),
    }


def _append(tables, name, row):
    row = {"schema_version": SCHEMA_VERSION, **row}
    row.setdefault("record_id", name + "_" + _hash(row)[:24])
    seen = tables.seen[name] if isinstance(tables, _Tables) else {r.get("record_id") for r in tables[name]}
    if row["record_id"] not in seen:
        tables[name].append(row)
        seen.add(row["record_id"])
    return row


def stock_order_metadata(tables):
    rows = sorted(tables.get("stock_order", []), key=lambda r: r["row_id"])
    ids = [r["stock_id"] for r in rows]
    if (any(type(r["row_id"]) is not int or r["row_id"] < 0 or r["row_id"] >= 2 ** 63 for r in rows)
            or len(ids) != len(set(ids)) or [r["row_id"] for r in rows] != list(range(len(rows)))):
        raise ValueError("stock_order must have unique IDs and contiguous, unreused row indices")
    digest = _hash([[r["row_id"], r["stock_id"]] for r in rows])
    return {"stock_order_hash": digest, "stock_order_version": "so-" + digest[:16],
            "ordered_stock_ids": ids, "row_count": len(ids)}


def build_reference_tables(instruments, industry_members, *, observed_at,
                           existing_tables=None, industry_nodes=None, identifier_links=None):
    """Build append-only canonical rows; the caller owns persistence and source IO.

    Repeated identical inputs (including source/run timestamps) produce identical
    tables. An explicit verified identifier link requires old_symbol, new_symbol,
    effective_date, source and evidence. prev_symbol by itself is only a candidate.
    """
    built = _stamp(observed_at)
    tables = _Tables({k: copy.deepcopy((existing_tables or {}).get(k, [])) for k in TABLE_NAMES})
    if existing_tables:
        errors = validate_tables(tables)
        if errors:
            raise ValueError("Invalid existing reference tables: " + "; ".join(errors[:5]))
    instruments = [dict(r) for r in instruments]
    symbols = [_symbol(r["symbol"]) for r in instruments]
    if len(symbols) != len(set(symbols)):
        raise ValueError("Duplicate instrument symbol in one source snapshot")
    for r, sym in zip(instruments, symbols):
        r["symbol"] = sym
    by_symbol = {}
    for r in tables["security_identifiers"]:
        previous = by_symbol.setdefault(r["symbol"], r["stock_id"])
        if previous != r["stock_id"]:
            raise ValueError("Ambiguous symbol identity requires explicit review: " + r["symbol"])
    links = []
    for link in identifier_links or []:
        link = dict(link)
        old, new = _symbol(link["old_symbol"]), _symbol(link["new_symbol"])
        if link.get("verification_status") != "verified" or not link.get("evidence") or not link.get("source") or not link.get("effective_date"):
            _append(tables, "issues", {"kind": "unverified_identifier_link", "old_symbol": old,
                                      "new_symbol": new, "status": "needs_review"})
            continue
        link.update(old_symbol=old, new_symbol=new, effective_date=_day(link["effective_date"]))
        links.append(link)
    # Evidence defines continuity, independently of which current code arrived first.
    graph = defaultdict(set)
    for link in links:
        graph[link["old_symbol"]].add(link["new_symbol"])
        graph[link["new_symbol"]].add(link["old_symbol"])
    visited = set()
    for start in sorted(graph):
        if start in visited:
            continue
        stack, component = [start], set()
        while stack:
            sym = stack.pop()
            if sym not in component:
                component.add(sym)
                stack.extend(graph[sym] - component)
        visited.update(component)
        ids = {by_symbol[s] for s in component if s in by_symbol}
        if len(ids) > 1:
            raise ValueError("Cannot silently merge two existing stock IDs: " + ", ".join(sorted(component)))
        successors = {l["new_symbol"] for l in links if l["new_symbol"] in component}
        origins = sorted(component - successors)
        if not origins:
            raise ValueError("Cyclic identifier continuity needs review")
        sid = next(iter(ids), "stk_" + _hash(["cn-a-security", origins[0]])[:24])
        for sym in component:
            by_symbol[sym] = sid
    existing_ids = {r["stock_id"] for r in tables["stock_order"]}
    batch_rows = defaultdict(list)
    for row in sorted(instruments, key=lambda r: r["symbol"]):
        sym = row["symbol"]
        if row.get("asset_type", "stock") != "stock":
            _append(tables, "issues", {"kind": "outside_equity_master", "symbol": sym,
                                      "asset_type": row.get("asset_type"), "status": "excluded"})
            continue
        sid = row.get("stock_id") or by_symbol.get(sym) or "stk_" + _hash(["cn-a-security", sym])[:24]
        if sym in by_symbol and by_symbol[sym] != sid:
            raise ValueError("Explicit stock_id contradicts existing identity for " + sym)
        if batch_rows[sid]:
            same_identity_rows = batch_rows[sid] + [row]
            if not all(r["symbol"] in graph for r in same_identity_rows):
                raise ValueError("Two current instrument rows have the same stock_id without verified continuity: " + sid)
            terminal_count = 0
            for item in same_identity_rows:
                successors = [l for l in links if l["old_symbol"] == item["symbol"]]
                if not successors:
                    terminal_count += 1
                elif not item.get("delist_date") or _day(item["delist_date"]) >= min(l["effective_date"] for l in successors):
                    raise ValueError("Verified continuity contradicts an active predecessor source row: " + item["symbol"])
            if terminal_count > 1:
                raise ValueError("Multiple active successor codes require review: " + sid)
        batch_rows[sid].append(row)
        by_symbol[sym] = sid
        p = _provenance(row, built)
        if sid not in existing_ids:
            tables["stock_order"].append({"schema_version": SCHEMA_VERSION, "row_id": len(existing_ids),
                "stock_id": sid, "first_seen": p["observed_at"], "list_date": _day(row.get("list_date")),
                "created_at": built})
            existing_ids.add(sid)
        listing = _day(row.get("list_date"))
        delisting = _day(row.get("delist_date"))
        if listing and delisting and listing > delisting:
            raise ValueError("Listing date follows delisting date: " + sym)
        name = _clean(row.get("name") or row.get("stock_name"))
        legal_name = _clean(row.get("company_legal_name"))
        issuer_id = row.get("entity_id") or "issuer_" + _hash(sid)[:24]
        snapshot = _day(row.get("snapshot_date") or _instant(p["observed_at"]).astimezone(SHANGHAI))
        entering = [l["effective_date"] for l in links if l["new_symbol"] == sym]
        leaving = [l for l in links if l["old_symbol"] == sym]
        symbol_start = _day(row.get("symbol_valid_from")) or (max(entering) if entering else snapshot)
        symbol_end = _day(row.get("symbol_valid_to")) or (min(l["effective_date"] for l in leaving) if leaving else None)
        if symbol_end and symbol_start >= symbol_end:
            announced = [_day(l["source_published_at"]) for l in leaving if l.get("source_published_at")]
            symbol_start = min(announced) if announced else None
        stock = _append(tables, "stocks", {"stock_id": sid, "symbol": sym, "stock_name": name,
            "company_legal_name": legal_name, "exchange": sym.split(".")[1], "asset_type": "stock",
            "list_date": listing, "delist_date": delisting, "snapshot_date": snapshot,
            "symbol_valid_from": symbol_start, "symbol_valid_to": symbol_end,
            "name_valid_from": _day(row.get("name_valid_from")) or snapshot,
            "name_valid_to": _day(row.get("name_valid_to")), "risk_warning": row.get("risk_warning"),
            "risk_warning_basis": row.get("risk_warning_basis"), "issuer_id": issuer_id,
            "identity_quality": row.get("identity_quality", "source_security_identifier"), **p})
        if symbol_start:
            _append(tables, "security_identifiers", {"stock_id": sid, "symbol": sym,
                "valid_from": symbol_start, "valid_to": symbol_end,
                "verification_status": "source_reported", "evidence": p["source_ref"], **p})
        _append(tables, "entities", {"entity_id": issuer_id, "entity_type": "listed_company",
            "canonical_name": legal_name or name, "name_type": "company_legal_name" if legal_name else "security_short_name_label",
            "identity_quality": "source_legal_name" if legal_name else "issuer_placeholder",
            "valid_from": stock["name_valid_from"], "valid_to": stock["name_valid_to"], **p})
        _append(tables, "stock_entity_links", {"stock_id": sid, "entity_id": issuer_id,
            "relation": "issuer", "valid_from": listing, "valid_to": None,
            "verification_status": "source_reported", **p})
        for alias, kind in ((name, "security_short_name"), (legal_name, "company_legal_name")):
            if alias:
                _append(tables, "entity_aliases", {"entity_id": issuer_id, "alias": alias,
                    "alias_type": kind, "valid_from": stock["name_valid_from"],
                    "valid_to": stock["name_valid_to"], "evidence": p["source_ref"],
                    "verification_status": "source_reported", **p})
        for alias in row.get("aliases", []):
            if not isinstance(alias, dict) or not alias.get("alias") or not alias.get("evidence"):
                raise ValueError("Aliases require an explicit alias and evidence")
            _append(tables, "entity_aliases", {"entity_id": issuer_id,
                "alias": alias["alias"], "alias_type": alias.get("alias_type", "other"),
                "valid_from": _day(alias.get("valid_from")) or snapshot, "valid_to": _day(alias.get("valid_to")),
                "verification_status": alias.get("verification_status", "needs_review"),
                "evidence": alias["evidence"], **_provenance({**row, **alias}, built)})
        if row.get("prev_symbol") and not any(l["new_symbol"] == sym for l in links):
            _append(tables, "issues", {"kind": "unverified_previous_symbol", "symbol": sym,
                "prev_symbol": row["prev_symbol"], "status": "needs_review"})
        if row.get("legacy_security_id"):
            _append(tables, "identity_crosswalk", {"stock_id": sid,
                "namespace": "finlm_rc1", "external_id": row["legacy_security_id"],
                "verification_status": row.get("crosswalk_status", "needs_review"), **p})
    for link in links:
        sid = by_symbol[link["new_symbol"]]
        if sid not in existing_ids:
            continue
        p = _provenance(link, built)
        incoming = [l["effective_date"] for l in links if l["new_symbol"] == link["old_symbol"]]
        outgoing = [l["effective_date"] for l in links if l["old_symbol"] == link["new_symbol"]]
        incoming.extend(r["valid_from"] for r in tables["security_identifiers"]
                        if r["stock_id"] == sid and r["symbol"] == link["old_symbol"]
                        and r.get("valid_from") and r["valid_from"] < link["effective_date"])
        outgoing.extend(r["valid_to"] for r in tables["security_identifiers"]
                        if r["stock_id"] == sid and r["symbol"] == link["new_symbol"]
                        and r["verification_status"] == "verified" and r.get("valid_to"))
        old_start = min(incoming) if incoming else _day(link.get("old_valid_from")) or _day(link.get("source_published_at"))
        new_end = min(outgoing) if outgoing else None
        for sym, start, end in ((link["old_symbol"], old_start, link["effective_date"]),
                                (link["new_symbol"], link["effective_date"], new_end)):
            if start is None:
                _append(tables, "issues", {"kind": "predecessor_code_start_unknown", "symbol": sym,
                    "status": "needs_review", "source_ref": link["evidence"]})
                continue
            _append(tables, "security_identifiers", {"stock_id": sid, "symbol": sym,
                "valid_from": start, "valid_to": end, "verification_status": "verified",
                "evidence": link["evidence"], **p})
    members = [dict(r) for r in industry_members]
    for row in members:
        sym = _symbol(row["symbol"])
        sid = by_symbol.get(sym)
        if sid is None:
            _append(tables, "issues", {"kind": "industry_without_security", "symbol": sym,
                "snapshot_date": _day(row.get("as_of_date") or row.get("snapshot_date")), "status": "needs_review"})
            continue
        system = row.get("classification_system", "sw")
        taxonomy = row.get("taxonomy_id") or ("sw:2021" if system == "sw" else "eastmoney:board" if system == "eastmoney" else None)
        if taxonomy is None:
            raise ValueError("Unknown classification requires an explicit taxonomy_id")
        snap = _day(row.get("as_of_date") or row.get("snapshot_date"))
        if not snap:
            raise ValueError("Industry membership requires snapshot date")
        if snap < "2023-01-01":
            continue
        p = _provenance(row, built)
        ids = {}
        for idx, level in enumerate(("F", "S", "T"), 1):
            code = _clean(row.get("l" + str(idx) + "_code"))
            ids[level.lower() + "_id"] = taxonomy + ":" + code if code else None
        for idx, level, parent in ((1, "F", taxonomy + ":MARKET"), (2, "S", ids["f_id"]), (3, "T", ids["s_id"])):
            node_id = ids[level.lower() + "_id"]
            if node_id:
                code = row.get("l" + str(idx) + "_code")
                name = _clean(row.get("l" + str(idx) + "_name"))
                if name == str(code):
                    name = None
                _append(tables, "industry_nodes", {"taxonomy_id": taxonomy, "industry_id": node_id,
                    "level": level, "industry_name": name, "parent_id": parent,
                    "taxonomy_version": taxonomy, "valid_from": snap, "valid_to": None,
                    "name_quality": "source_reported" if name else "missing", **p})
        _append(tables, "industry_nodes", {"taxonomy_id": taxonomy, "industry_id": taxonomy + ":MARKET",
            "level": "MARKET", "industry_name": "中国A股", "parent_id": None,
            "taxonomy_version": taxonomy, "valid_from": "2023-01-01", "valid_to": None,
            "name_quality": "project_scope_label", **p})
        _append(tables, "stock_industry_history", {"stock_id": sid, "symbol": sym,
            "taxonomy_id": taxonomy, **ids, "valid_from": _day(row.get("classification_valid_from")) or snap,
            "valid_to": _day(row.get("classification_valid_to")), "snapshot_date": snap,
            "assignment_quality": row.get("assignment_quality", "source_reconstructed"),
            "time_precision": row.get("time_precision", "day"), **p})
    for node in industry_nodes or []:
        node = dict(node)
        if not all(node.get(k) for k in ("taxonomy_id", "industry_id", "level")):
            raise ValueError("Industry nodes require namespaced identity and level")
        p = _provenance(node, built)
        _append(tables, "industry_nodes", {"taxonomy_id": node["taxonomy_id"],
            "industry_id": node["industry_id"], "level": node["level"],
            "industry_name": _clean(node.get("industry_name")), "parent_id": node.get("parent_id"),
            "taxonomy_version": node.get("taxonomy_version", node["taxonomy_id"]),
            "valid_from": _day(node.get("valid_from")) or _day(_instant(p["observed_at"]).astimezone(SHANGHAI)),
            "valid_to": _day(node.get("valid_to")), "name_quality": node.get("name_quality", "source_reported"), **p})
    meta = stock_order_metadata(tables)
    tables["metadata"] = [{"schema_version": SCHEMA_VERSION, "built_at": built,
        "history_start": "2023-01-01", "default_taxonomy_id": "sw:2021", **meta,
        "latest_snapshot_date": max((r["snapshot_date"] for r in tables["stock_industry_history"]), default=None),
        "is_demo": bool(tables["stocks"]) and all(bool(r.get("is_demo")) for r in tables["stocks"])}]
    errors = validate_tables(tables)
    if errors:
        raise ValueError("Invalid reference tables: " + "; ".join(errors[:10]))
    return tables


def _within(row, day, start="valid_from", end="valid_to"):
    return (not row.get(start) or row[start] <= day) and (not row.get(end) or day < row[end])


def _visible(row, cutoff):
    return bool(row.get("available_at")) and _instant(row["available_at"]) < cutoff


def _newest(rows):
    return max(rows, key=lambda r: (r.get("snapshot_date", r.get("valid_from") or ""),
                                   _instant(r["available_at"]) if r.get("available_at") else datetime.min.replace(tzinfo=timezone.utc),
                                   r.get("record_id", "")), default=None)


def stock_reference(tables, as_of_date, *, mode="strict", known_at=None,
                    taxonomy_id="sw:2021", stock_ids=None, include_inactive=False):
    """Return rows in stock_order (or exactly the explicit requested order).

    strict: actual availability < known_at, default noon of the requested day.
    reconstructed: use evidence of historical membership; current names do not
      become historical names. known_at is the reconstruction's evidence cutoff,
      defaulting to this release's build time, rather than the historical noon.
      Actual processing dates remain on canonical rows.
    latest_verified: current snapshot view, never a historical replay claim.
      The requested day must be the latest snapshot day for the chosen taxonomy.
    """
    day = _day(as_of_date)
    if day < "2023-01-01":
        raise ValueError("Reference research starts at 2023-01-01")
    if mode not in MODES:
        raise ValueError("Unknown availability mode: " + mode)
    meta = stock_order_metadata(tables)
    if tables.get("metadata") and tables["metadata"][0].get("stock_order_hash") != meta["stock_order_hash"]:
        raise ValueError("stock_order_hash mismatch")
    histories = [r for r in tables["stock_industry_history"] if r["taxonomy_id"] == taxonomy_id]
    latest = max((r["snapshot_date"] for r in histories), default=None)
    if mode == "latest_verified" and latest is not None and day != latest:
        raise ValueError("latest_verified only accepts the latest snapshot day; use reconstructed for history")
    if known_at:
        cutoff = _instant(known_at)
    elif mode == "strict":
        cutoff = datetime.combine(date.fromisoformat(day), time(12), tzinfo=SHANGHAI)
    else:
        built = tables.get("metadata", [{}])[0].get("built_at")
        cutoff = _instant(built) + timedelta(microseconds=1) if built else datetime.combine(date.fromisoformat(day), time.max, tzinfo=SHANGHAI)
    orders = {r["stock_id"]: r for r in tables["stock_order"]}
    ids = meta["ordered_stock_ids"] if stock_ids is None else list(stock_ids)
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate requested stock_id")
    if any(s not in orders for s in ids):
        raise KeyError("Unknown requested stock_id")
    stocks = defaultdict(list)
    histories_by_stock = defaultdict(list)
    identifiers = defaultdict(list)
    for row in tables["stocks"]:
        stocks[row["stock_id"]].append(row)
    for row in histories:
        histories_by_stock[row["stock_id"]].append(row)
    for row in tables["security_identifiers"]:
        identifiers[row["stock_id"]].append(row)
    nodes = defaultdict(list)
    aliases_by_entity = defaultdict(list)
    for row in tables["entity_aliases"]:
        aliases_by_entity[row["entity_id"]].append(row)
    for row in tables["industry_nodes"]:
        if _within(row, day) and _visible(row, cutoff):
            nodes[row["industry_id"]].append(row)
    selected_nodes = {key: _newest([n for n in values if n.get("industry_name")] or values)
                      for key, values in nodes.items()}
    output = []
    for sid in ids:
        choices = [r for r in stocks[sid] if _visible(r, cutoff)]
        id_choices = [r for r in identifiers[sid] if _within(r, day) and _visible(r, cutoff)]
        verified = [r for r in id_choices if r["verification_status"] == "verified"]
        identity = _newest(verified or id_choices)
        current_code_choices = [r for r in choices if identity and r["symbol"] == identity["symbol"]]
        stock = _newest(current_code_choices or choices)
        if stock is None:
            if not include_inactive:
                continue
            output.append({"stock_id": sid, "row_id": orders[sid]["row_id"], "symbol": None,
                "stock_name": None, "company_legal_name": None, "other_names": [],
                "f_id": None, "f_name": None, "s_id": None, "s_name": None, "t_id": None, "t_name": None,
                "taxonomy_id": taxonomy_id, "mapping_date": None, "mapping_quality": "missing",
                "mapping_missing_reason": "security_not_yet_available", "listed_on_date": None,
                "mode": mode, "known_at": cutoff.isoformat(), "stock_order_hash": meta["stock_order_hash"]})
            continue
        listed = None if not stock.get("list_date") else stock["list_date"] <= day and (not stock.get("delist_date") or day <= stock["delist_date"])
        if not include_inactive and listed is not True:
            continue
        dated_claims = [r for r in histories_by_stock[sid] if r["snapshot_date"] <= day and _within(r, day)
                        and _visible(r, cutoff)]
        # Identity continuity does not extend a retired code's source claims.
        # A current classification for a predecessor code cannot overwrite or
        # substitute for classification of its evidenced successor code.
        eligible = [r for r in dated_claims if identity is None or r["symbol"] == identity["symbol"]]
        if identity is None:
            verified_by_symbol = defaultdict(list)
            for identifier in identifiers[sid]:
                if identifier["verification_status"] == "verified" and _visible(identifier, cutoff):
                    verified_by_symbol[identifier["symbol"]].append(identifier)
            eligible = [r for r in eligible if not verified_by_symbol[r["symbol"]]
                        or any(_within(i, day) for i in verified_by_symbol[r["symbol"]])]
        mapping = _newest(eligible)
        quality, reason = "missing", "no_eligible_industry_snapshot"
        if dated_claims and not eligible:
            reason = "only_inactive_identifier_industry_claims"
        if mapping:
            quality = mapping["assignment_quality"]
            tied = [r for r in eligible if r["snapshot_date"] == mapping["snapshot_date"]]
            if len({(r["f_id"], r["s_id"], r["t_id"]) for r in tied}) > 1:
                quality, reason, mapping = "conflict", "conflicting_industry_assignments", None
            else:
                reason = None
                if mode == "latest_verified" and mapping["snapshot_date"] != day:
                    quality = "stale_snapshot"
        name_record = _newest([r for r in (current_code_choices or choices)
                              if _within(r, day, "name_valid_from", "name_valid_to")])
        names_known = name_record is not None
        row = {"stock_id": sid, "row_id": orders[sid]["row_id"],
            "symbol": identity["symbol"] if identity else stock["symbol"] if include_inactive else None,
            "symbol_valid_on_date": identity is not None,
            "stock_name": name_record["stock_name"] if names_known else None,
            "company_legal_name": name_record["company_legal_name"] if names_known else None,
            "exchange": stock["exchange"], "asset_type": stock["asset_type"],
            "list_date": stock["list_date"], "delist_date": stock["delist_date"],
            "other_names": [], "taxonomy_id": taxonomy_id, "mapping_date": mapping["snapshot_date"] if mapping else None,
            "mapping_quality": quality, "mapping_missing_reason": reason,
            "mapping_source": mapping["source"] if mapping else None,
            "mapping_source_ref": mapping["source_ref"] if mapping else None,
            "mapping_available_at": mapping["available_at"] if mapping else None,
            "mapping_record_id": mapping["record_id"] if mapping else None,
            "stock_record_id": stock["record_id"], "listed_on_date": listed,
            "risk_warning": stock.get("risk_warning") if stock["snapshot_date"] == day else None,
            "mode": mode, "known_at": cutoff.isoformat(), "stock_order_hash": meta["stock_order_hash"],
            "is_current_verified": bool(mapping and quality == "current_snapshot" and mapping["snapshot_date"] == day),
            "is_demo": stock.get("is_demo", False), "name_quality": "source_reported" if names_known else "historical_name_unavailable"}
        for level in ("f", "s", "t"):
            node_id = mapping[level + "_id"] if mapping else None
            node = selected_nodes.get(node_id)
            row[level + "_id"] = node_id
            row[level + "_name"] = node.get("industry_name") if node else None
        for alias in aliases_by_entity[stock["issuer_id"]]:
            if _within(alias, day) and alias["verification_status"] in {"verified", "source_reported"} and _visible(alias, cutoff):
                if alias["alias"] not in {row["stock_name"], row["company_legal_name"]}:
                    row["other_names"].append(alias["alias"])
        row["other_names"] = sorted(set(row["other_names"]))
        output.append(row)
    return output


def resolve_alias(tables, alias, *, as_of_date=None, known_at=None):
    candidates = []
    for row in tables.get("entity_aliases", []):
        if row["alias"] != alias:
            continue
        if as_of_date and not _within(row, _day(as_of_date)):
            continue
        if known_at and not _visible(row, _instant(known_at)):
            continue
        candidates.append({"entity_id": row["entity_id"], "verification_status": row["verification_status"],
                           "evidence": row.get("evidence"), "record_id": row.get("record_id")})
    entity_ids = {r["entity_id"] for r in candidates}
    verified = all(r["verification_status"] in {"verified", "source_reported"} for r in candidates)
    status = "resolved" if len(entity_ids) == 1 and verified else "needs_review" if candidates else "not_found"
    return {"status": status, "candidates": candidates}


def coverage_report(tables, as_of_date, mode="latest_verified", known_at=None):
    rows = stock_reference(tables, as_of_date, mode=mode, known_at=known_at)
    all_rows = stock_reference(tables, as_of_date, mode=mode, known_at=known_at, include_inactive=True)
    def summarize(group):
        total = len(group)
        complete = sum(all(r.get(k + "_id") for k in ("f", "s", "t")) for r in group)
        named = sum(all(r.get(k + "_name") for k in ("f", "s", "t")) for r in group)
        verified = sum(bool(r.get("is_current_verified")) for r in group)
        return {"securities": total, "complete_three_level_codes": complete,
            "complete_three_level_names": named, "current_snapshot_verified": verified,
            "code_coverage": complete / total if total else None,
            "name_coverage": named / total if total else None,
            "quality_counts": dict(Counter(r["mapping_quality"] for r in group))}
    ipo = [r for r in rows if r.get("list_date") and "2025-01-01" <= r["list_date"] <= "2026-09-30"]
    missing = [{k: r.get(k) for k in ("stock_id", "symbol", "stock_name", "exchange", "list_date", "mapping_quality", "mapping_missing_reason")}
               for r in rows if not all(r.get(k + "_id") for k in ("f", "s", "t"))]
    return {"schema_version": SCHEMA_VERSION, "as_of_date": _day(as_of_date), "mode": mode,
        "denominator_scope": "observed_source_security_master; not independently certified complete exchange universe",
        "denominator_completeness": "not_independently_verified", "overall": summarize(rows),
        "master_order_count": len(tables["stock_order"]),
        "unknown_listing_count": sum(r.get("listed_on_date") is None for r in all_rows),
        "excluded_from_active_denominator": [{"stock_id": r["stock_id"], "symbol": r.get("symbol"),
            "reason": "security_not_yet_available" if r.get("mapping_missing_reason") == "security_not_yet_available"
            else "listing_date_unknown" if r.get("listed_on_date") is None else "outside_listing_period"}
            for r in all_rows if r.get("listed_on_date") is not True],
        "by_exchange": {ex: summarize([r for r in rows if r.get("exchange") == ex]) for ex in ("SH", "SZ", "BJ")},
        "ipo_2025_to_2026q3": {"start": "2025-01-01", "end": "2026-09-30", **summarize(ipo),
            "by_exchange": {ex: summarize([r for r in ipo if r.get("exchange") == ex]) for ex in ("SH", "SZ", "BJ")},
            "missing": [r for r in missing if r.get("list_date") and "2025-01-01" <= r["list_date"] <= "2026-09-30"]},
        "missing_industry": missing,
        "missing_industry_names": [{"stock_id": r["stock_id"], "symbol": r["symbol"],
            "missing_levels": [k.upper() for k in ("f", "s", "t") if not r.get(k + "_name")]}
            for r in rows if not all(r.get(k + "_name") for k in ("f", "s", "t"))],
        "stock_order": stock_order_metadata(tables),
        "table_row_counts": {k: len(v) for k, v in tables.items()},
        "is_demo": bool(tables.get("metadata") and tables["metadata"][0].get("is_demo"))}


def validate_tables(tables):
    errors = []
    try:
        order = stock_order_metadata(tables)
        if tables.get("metadata") and tables["metadata"][0].get("stock_order_hash") != order["stock_order_hash"]:
            errors.append("stock_order_hash mismatch")
    except (ValueError, KeyError, TypeError) as exc:
        errors.append(str(exc))
    ids = {r.get("stock_id") for r in tables.get("stock_order", [])}
    for name in TABLE_NAMES:
        seen = set()
        for row in tables.get(name, []):
            if row.get("record_id"):
                if row["record_id"] in seen:
                    errors.append(name + ": duplicate record_id")
                seen.add(row["record_id"])
            if name not in {"issues", "metadata"} and "stock_id" in row and row["stock_id"] not in ids:
                errors.append(name + ": unknown stock_id")
            if row.get("valid_from") and row.get("valid_to") and row["valid_from"] >= row["valid_to"]:
                errors.append(name + ": invalid validity interval")
            for field in ("observed_at", "available_at", "created_at", "built_at"):
                if row.get(field):
                    try:
                        _instant(row[field])
                    except (ValueError, TypeError):
                        errors.append(name + ": invalid timezone in " + field)
            if row.get("available_at") and row.get("observed_at"):
                try:
                    if _instant(row["available_at"]) < _instant(row["observed_at"]):
                        errors.append(name + ": available_at before observed_at")
                except ValueError:
                    pass
    node_ids = {r.get("industry_id") for r in tables.get("industry_nodes", [])}
    nodes_by_id = defaultdict(list)
    node_levels = defaultdict(set)
    for node in tables.get("industry_nodes", []):
        nodes_by_id[node.get("industry_id")].append(node)
        node_levels[node.get("industry_id")].add(node.get("level"))
    parent_levels = {"F": "MARKET", "S": "F", "T": "S"}
    for node in tables.get("industry_nodes", []):
        if node.get("parent_id") and node["parent_id"] not in node_ids:
            errors.append("industry_nodes: missing parent " + node["parent_id"])
        if node.get("parent_id") and not node["parent_id"].startswith(node["taxonomy_id"] + ":"):
            errors.append("industry_nodes: mixed taxonomy parent")
        if node.get("level") not in {"MARKET", "F", "S", "T"}:
            errors.append("industry_nodes: unknown level")
        if node.get("level") == "MARKET" and node.get("parent_id"):
            errors.append("industry_nodes: MARKET must have no parent")
        if node.get("parent_id") and node.get("level") in parent_levels:
            # There can be thousands of evidence observations for one node.
            # Inspect their level set once rather than scanning all observations
            # again for every child observation. Conflicting levels still fail.
            if node_levels.get(node["parent_id"]) != {parent_levels[node["level"]]}:
                errors.append("industry_nodes: invalid parent level for " + node["industry_id"])
    path_validity = {}
    for row in tables.get("stock_industry_history", []):
        for key in ("f_id", "s_id", "t_id"):
            if row.get(key) and (row[key] not in node_ids or not row[key].startswith(row["taxonomy_id"] + ":")):
                errors.append("stock_industry_history: unresolved or mixed taxonomy node " + row[key])
        for key, parent_key, level in (("t_id", "s_id", "T"), ("s_id", "f_id", "S")):
            if row.get(key) and row.get(parent_key):
                signature = (row[key], row[parent_key], level, row["snapshot_date"])
                if signature not in path_validity:
                    path_validity[signature] = any(
                        n["parent_id"] == row[parent_key] and n["level"] == level
                        and _within(n, row["snapshot_date"])
                        for n in nodes_by_id.get(row[key], [])
                    )
                if not path_validity[signature]:
                    errors.append("stock_industry_history: hierarchy path mismatch for " + row[key])
    return errors
