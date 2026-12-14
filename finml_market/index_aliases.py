"""Materialize dated issuer aliases with separate validity and observation clocks."""
from collections import defaultdict
from datetime import date, timedelta
from itertools import groupby


def dated_names(provider, observations):
    rows = sorted((r for r in observations if r.get("security_name_zh")), key=lambda r: (
        r["as_of_date"], r["symbol"], r["first_seen_at"], r["evidence"]))
    entities, aliases = [], []
    for day, group in groupby(rows, lambda r: r["as_of_date"]):
        issuers = defaultdict(list)
        for s in provider.get_stock_registry(day):
            if s.get("symbol") and s.get("entity_id"):
                issuers[s["symbol"]].append((s["stock_id"], s["entity_id"], s.get("listed_at")))
        for symbol, issuer_group in groupby(group, lambda r: r["symbol"]):
            if len(issuers[symbol]) != 1:
                continue
            sid, eid, listed = issuers[symbol][0]
            source_rows = list(issuer_group)
            seen_aliases = set()
            seen_names = set()
            for r in source_rows:
                start = max(r.get("valid_from") or day, listed or day)
                end = r.get("valid_to") or (date.fromisoformat(day) + timedelta(days=1)).isoformat()
                basis = r.get("validity_basis", "dated_snapshot")
                if start != day and (basis not in {"last_disclosed_listing_name", "last_disclosed_issuer_name"}
                                     or not r.get("source_published_at")
                                     or r["source_published_at"] > start):
                    raise ValueError("Historical alias intervals require an explicit dated issuer declaration")
                if start >= end:
                    raise ValueError("Empty issuer-name validity interval")
                names = sorted({r[k] for k in ("company_legal_name", "security_name_zh", "security_name_en")
                                if r.get(k)})
                for field, kind in (("security_name_zh", "security_short_name"),
                                    ("security_name_en", "issuer_english_name"),
                                    ("company_legal_name", "company_legal_name")):
                    name = r.get(field)
                    if not name or (name, kind, start, end) in seen_aliases:
                        continue
                    aliases.append(dict(entity_id=eid, valid_from=start, valid_to=end, alias=name,
                                        alias_type=kind, source=r["source"], available_at=r["first_seen_at"],
                                        evidence=r["evidence"], verification_status="source_reported",
                                        validity_basis=basis, source_published_at=r.get("source_published_at")))
                    seen_aliases.add((name, kind, start, end))
                # Preserve each distinguishable contemporaneous name assertion.
                key = (tuple(names), start, end)
                if key not in seen_names:
                    entities.append(dict(entity_id=eid, stock_id=sid, entity_type="listed_company", is_listed=True,
                                         canonical_name=r.get("company_legal_name") or r["security_name_zh"],
                                         aliases=names, source=r["source"], evidence=r["evidence"],
                                         available_at=r["first_seen_at"], valid_from=start, valid_to=end,
                                         validity_basis=basis, source_published_at=r.get("source_published_at")))
                    seen_names.add(key)
    return entities, aliases
