"""Run the six dated lookups plus an IPO cohort check on the published reference."""
import argparse
import json
from collections import Counter

from finml_market.etf_reference import DEFAULT, MarketReferenceProvider


def query_demo(provider, day):
    manifest_path = provider.directory / "manifest.json"
    metadata = dict(reference_revision=json.loads(manifest_path.read_text("utf8"))["revision"]
                    if manifest_path.exists() else None,
                    reference_directory=str(provider.directory.resolve()),
                    source_observation_cutoff=provider.known_at.isoformat() if provider.known_at else None)
    stocks = provider.get_stock_registry(day)
    ipo = [s for s in stocks if "2025-01-01" <= s["listed_at"] <= "2026-09-30"]
    sample = []
    counts = Counter()
    for s in ipo:
        etfs = provider.get_stock_related_etfs(s["stock_id"], day)
        counts["has_industry"] += bool(s["industry_l1_id"])
        counts["has_related_etf"] += bool(etfs)
        if etfs and len(sample) < 5:
            sample.append(dict(stock_id=s["stock_id"], symbol=s["symbol"], listed_at=s["listed_at"],
                               industry_l1_id=s["industry_l1_id"], etfs=sorted({e["etf_id"] for e in etfs})))
    bank = next((r for r in provider.get_stock_registry(day) if r["symbol"] == "000001.SZ"), None)
    if not bank:
        return dict(**metadata, as_of=day, ipo_count=len(ipo), ipo_coverage=counts, ipo_examples=sample, bank=None)
    industries = provider.get_stock_industries(bank["stock_id"], day)
    iid = bank["industry_l1_id"]
    etfs = provider.get_industry_etfs(iid, day)
    primary = next((r for r in etfs if r["relation_type"] == "tracks_industry_index"), None)
    eid = primary["etf_id"] if primary else None
    return dict(**metadata, as_of=day,
                mode="effective-date reconstruction with observation cutoff" if provider.known_at else "effective-date reconstruction",
                stock=bank, stock_industries=industries,
                parent=provider.get_industry_parent(iid, day),
                children=[n["industry_id"] for n in provider.get_industry_children(iid, day)],
                industry_stock_count=len(provider.get_industry_stocks(iid, day)), industry_etfs=etfs,
                stock_related_etfs=provider.get_stock_related_etfs(bank["stock_id"], day),
                example_etf=eid, etf_exposures=provider.get_etf_industry_exposures(eid, day)[:5],
                tracked_index_constituents=provider.get_etf_constituents(eid, day)[:3],
                tracked_index_constituent_count=len(provider.get_etf_constituents(eid, day)),
                ipo_count=len(ipo), ipo_coverage=counts, ipo_examples=sample)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", default=DEFAULT)
    parser.add_argument("--as-of", default="2026-10-30")
    parser.add_argument("--known-at", help="Optional exclusive source observation cutoff, with UTC offset")
    args = parser.parse_args()
    print(json.dumps(query_demo(MarketReferenceProvider(args.reference, known_at=args.known_at), args.as_of),
                     ensure_ascii=False, indent=2))
