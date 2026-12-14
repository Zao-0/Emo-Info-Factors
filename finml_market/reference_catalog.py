"""Project Stage A's verified release into the portable scope-reference tables."""
from collections import defaultdict
from datetime import date, timedelta


LEVELS = ("industry_l1", "industry_l2", "industry_l3")


def following(day):
    return (date.fromisoformat(day) + timedelta(days=1)).isoformat() if day else None


def earliest(*values):
    return min((v for v in values if v), default=None)


def latest(*values):
    return max((v for v in values if v), default=None)


def distinct(rows, columns):
    # Multiple Stage A releases can assert identical facts. Retain first observation.
    selected = {}
    for row in sorted(rows, key=lambda r: (r.get("available_at") or "", r.get("record_id", ""))):
        selected.setdefault(tuple(row.get(c) for c in columns), row)
    return list(selected.values())


def stage_catalog(tables, extra_history=()):
    stocks = distinct(tables["stocks"], ["stock_id", "symbol", "list_date", "delist_date",
                                        "name_valid_from", "name_valid_to", "stock_name"])
    identifiers = distinct(tables["security_identifiers"], ["stock_id", "symbol", "valid_from",
                                                            "valid_to", "verification_status"])
    by_symbol = {(s["stock_id"], s["symbol"]): s for s in stocks}
    verified_ids = defaultdict(list)
    for ident in identifiers:
        if ident["verification_status"] == "verified":
            verified_ids[(ident["stock_id"], ident["symbol"])].append(ident)
    history = distinct([*tables["stock_industry_history"], *extra_history],
                       ["stock_id", "symbol", "taxonomy_id", "f_id", "s_id", "t_id",
                        "valid_from", "valid_to", "snapshot_date", "source"])
    members = []
    node_bounds = {}
    for h in history:
        key = (h["stock_id"], h["symbol"])
        stock = by_symbol.get(key)
        if not stock or not stock["list_date"]:
            continue
        for ident in verified_ids[key] or [{}]:
            start = latest(h["valid_from"], h["snapshot_date"], stock["list_date"], ident.get("valid_from"))
            end = earliest(h["valid_to"], following(stock["delist_date"]), ident.get("valid_to"))
            if end and end <= start:
                continue
            for level, col in zip(LEVELS, ("f_id", "s_id", "t_id")):
                iid = h[col]
                if not iid:
                    continue
                members.append(dict(stock_id=h["stock_id"], symbol=h["symbol"], industry_id=iid,
                                    industry_level=level, taxonomy_id=h["taxonomy_id"],
                                    valid_from=start, valid_to=end, source=h["source"],
                                    evidence=h["source_ref"], assignment_quality=h["assignment_quality"],
                                    snapshot_date=h["snapshot_date"], available_at=h["available_at"]))
                node_bounds[iid] = earliest(start, node_bounds.get(iid))
                market_id = h["taxonomy_id"] + ":MARKET"
                node_bounds[market_id] = earliest(start, node_bounds.get(market_id))
    nodes = []
    for iid, values in _by(tables["industry_nodes"], "industry_id").items():
        named = [v for v in values if v.get("industry_name")]
        # Decode historical codes using the dictionary for the exact same taxonomy
        # version. The label vintage remains separate from the assignment date.
        for n in distinct(named or values, ["industry_id", "industry_name", "parent_id", "level", "valid_to"]):
            system, version = n["taxonomy_id"].rsplit(":", 1)
            nodes.append(dict(industry_id=iid, industry_code=iid.rsplit(":", 1)[-1],
                              classification_system=system, classification_version=version,
                              industry_level={"F": LEVELS[0], "S": LEVELS[1], "T": LEVELS[2],
                                              "MARKET": "market"}[n["level"]],
                              industry_name=n["industry_name"], parent_industry_id=n["parent_id"],
                              valid_from=earliest(node_bounds.get(iid), n["valid_from"]),
                              valid_to=n["valid_to"], available_at=n["available_at"],
                              label_date=n["valid_from"], source=n["source"], evidence=n["source_ref"]))
    links = _by(tables["stock_entity_links"], "entity_id")
    entities = []
    aliases = distinct(tables["entity_aliases"], ["entity_id", "alias", "alias_type", "valid_from", "valid_to"])
    aliases_by_entity = _by(aliases, "entity_id")
    for e in distinct(tables["entities"], ["entity_id", "canonical_name", "valid_from", "valid_to"]):
        issuer_links = distinct(links.get(e["entity_id"], []), ["stock_id", "valid_from", "valid_to"])
        for link in issuer_links or [{}]:
            start = latest(e["valid_from"], link.get("valid_from"))
            end = earliest(e["valid_to"], link.get("valid_to"))
            if end and end <= start:
                continue
            entities.append(dict(entity_id=e["entity_id"], entity_type=e["entity_type"],
                                 canonical_name=e["canonical_name"], stock_id=link.get("stock_id"),
                                 is_listed=e["entity_type"] == "listed_company",
                                 valid_from=start, valid_to=end, source=e["source"],
                                 evidence=e["source_ref"], available_at=latest(e["available_at"], link.get("available_at")),
                                 aliases=sorted({a["alias"] for a in aliases_by_entity.get(e["entity_id"], [])
                                                 if (a["valid_from"], a["valid_to"]) == (start, end)})))
    return dict(stocks=stocks, identifiers=identifiers, industry_hierarchy=nodes,
                stock_industry_history=members, entity_records=entities, entity_aliases=aliases)


def _by(rows, field):
    result = defaultdict(list)
    for r in rows:
        result[r[field]].append(r)
    return result
