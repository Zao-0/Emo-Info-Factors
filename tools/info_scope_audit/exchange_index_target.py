"""Resolve an already identified cash-index name in a news observation to its A-share members."""
import argparse
from collections import defaultdict
from datetime import datetime
import json
import unicodedata

import pyarrow.parquet as pq

from tools.info_scope_audit.client_index_links import load_links
from tools.info_scope_audit.exchange_release import CUTOFF, PREVIOUS, query, release_at


def resolve(name, *, available_by=CUTOFF, out=None):
    """Return one eligible stock list for this observation, preserving venue quote identities."""
    out = release_at(available_by, out)
    snapshot = json.loads((out / "index_summary.json").read_text(encoding="utf8"))
    cutoff = datetime.fromisoformat(available_by)
    if cutoff.tzinfo is None or cutoff < datetime.fromisoformat(snapshot["release_published_at"]):
        raise ValueError("The cutoff must include the published snapshot and specify a timezone")
    fields = ["quote_id", "name", "display_code", "status", "forwarded_issuer_name"]
    if "review_issuer_key" in pq.read_schema(out / "index_catalog.parquet").names:
        fields.append("review_issuer_key")
    directory = pq.read_table(out / "index_catalog.parquet", columns=fields).to_pylist()
    by_id = {r["quote_id"]: r for r in directory}
    def normalized(title):
        return "".join(unicodedata.normalize("NFKC", title).split()).casefold()

    wanted = normalized(name)
    named = {q for q, r in by_id.items() if any(title and normalized(title) == wanted
             for title in (r["name"], r["forwarded_issuer_name"]))}
    result = dict(name=name, as_of=snapshot["as_of"], available_by=available_by,
                  release_published_at=snapshot["release_published_at"], quotes=[], members=None)
    if not named:
        return dict(result, status="unknown_name")
    links, receipt = load_links(PREVIOUS)
    groups = {frozenset(s.split(",")): dict(file="client_index_link_evidence.zip#StockLink.ini:Stock_128_QH_X",
                                             sha256=receipt["sha256"])
              for s in links["Stock_128_QH_X"].values() if "," in s}
    verified = pq.read_table(PREVIOUS / "verified_client_index_catalog.parquet",
                             columns=["quote_identity", "node_id", "validation_issuer_code"]).to_pylist()
    issuer_nodes = defaultdict(set)
    for row in verified:
        if row["node_id"] and row["validation_issuer_code"] and row["quote_identity"] in by_id:
            issuer_nodes[row["node_id"], row["validation_issuer_code"]].add(row["quote_identity"])
    for (node, code), quotes in issuer_nodes.items():
        if len(quotes) > 1:
            groups[frozenset(quotes)] = dict(file="verified_client_index_catalog.parquet",
                                            node_id=node, validated_issuer_code=code)
    issuer_quotes = defaultdict(set)
    for q, info in by_id.items():
        if info.get("review_issuer_key"):
            issuer_quotes[info["review_issuer_key"]].add(q)
    for issuer, quotes in issuer_quotes.items():
        if len(quotes) > 1:
            groups[frozenset(quotes)] = dict(file="index_catalog.parquet", validated_issuer_key=issuer)
    compatible = [g for g in groups if named <= g and g <= by_id.keys()]
    if len(compatible) == 1:
        ids = compatible[0]
        result["alias_evidence"] = groups[ids]
    elif len(named) == 1 and not compatible:
        ids = named
    else:
        return dict(result, status="ambiguous_name", quotes=[by_id[q] for q in sorted(named)])
    result["quotes"] = [by_id[q] for q in sorted(ids)]
    if any(r["status"] == "source_conflict" for r in result["quotes"]):
        return dict(result, status="source_conflict")
    stock_sets = []
    evidence = []
    for quote in sorted(ids):
        selected = query(index=quote, available_by=available_by, out=out)
        if selected["members"] is not None:
            stock_sets.append({(r["stock_id"], r["symbol"]) for r in selected["members"]})
            evidence.append({k: selected["index"][k] for k in
                             ("quote_id", "source_as_of", "source_observed_at", "sha256")})
    if not stock_sets:
        return dict(result, status="no_eligible_roster")
    if any(stocks != stock_sets[0] for stocks in stock_sets[1:]):
        return dict(result, status="source_conflict")
    return dict(result, status="mapped", evidence=evidence,
                members=[dict(stock_id=sid, symbol=s) for sid, s in sorted(stock_sets[0])])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--name", required=True, help="Index name from the local THS directory or the issuer's forwarding notice")
    cli.add_argument("--available-by", default=CUTOFF)
    options = cli.parse_args()
    print(json.dumps(resolve(options.name, available_by=options.available_by), ensure_ascii=False, indent=2))
