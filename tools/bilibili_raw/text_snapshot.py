"""Publish and check an in-month text batch using an existing space observation."""
import argparse
from datetime import datetime, timedelta

from . import check_month_text, collect_month_text, monthly_text_release as release, review_month_text


def run(month, snapshot, workers):
    collect_month_text.run(month, None, snapshot)
    release.BASE = release.ROOT / "data/info_scope_audit" / f"bilibili_{month}"
    source = release.load(release.BASE / "sources/text_manifest.json")
    last = datetime.fromisoformat(source["end_exclusive"]) - timedelta(microseconds=1)
    release.OUT = release.ROOT / "data/raw_kol/bilibili/batches" / f"text_{month}01_{last:%Y%m%d}"
    release.build()
    check_month_text.run(month)
    review_month_text.run(month, workers)
    release.build()
    check_month_text.run(month, require_reviews=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("month")
    parser.add_argument("snapshot", help="Folder under sources/observations containing window.json and space feeds")
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    run(args.month, args.snapshot, args.workers)
