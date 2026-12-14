"""Propose cross-source candidates for explicit verification (no automatic same-event labels)."""

import argparse
from collections import defaultdict
from difflib import SequenceMatcher
import gzip
import json
from pathlib import Path
import re
from .inputs import load_cnequity, write


def title_key(title):
    title = (title or "").strip()
    bracket = re.match(r"^【([^】]+)】", title)
    return re.sub(r"[\W_]+", "", bracket[1] if bracket else title).lower()


def candidates(records, canonical):
    dates = defaultdict(list)
    for c in canonical.values():
        if c.get("summary") and c.get("published_at"):
            dates[c["published_at"][:10]].append(c)
    if not dates:
        return []
    output = []
    for r in records:
        if r["text_level"] != "full_text":
            continue
        a = title_key(r.get("title"))
        for c in dates.get((r["published_at"] or "")[:10], []):
            b = title_key(c["title"])
            same_url = bool(r["source_url"]) and r["source_url"] == c.get("source_url")
            similarity = (
                SequenceMatcher(None, a, b, autojunk=False) if a and b else None
            )
            if not same_url and (not similarity or similarity.quick_ratio() < 0.6):
                continue
            score = similarity.ratio() if similarity else 0
            if same_url or score >= 0.6:
                output.append(
                    dict(
                        news_id=r["news_id"],
                        source_file=r["source_file"],
                        cnequity_id=c["news_id"],
                        archive_title=r["title"],
                        cnequity_title=c["title"],
                        cnequity_summary=c["summary"],
                        title_similarity=round(score, 3),
                        relation="same_article" if same_url else "requires_review",
                        basis="identical URL"
                        if same_url
                        else "same local date and similar title; verify article or event manually",
                    )
                )
    return sorted(
        output,
        key=lambda x: (
            x["relation"] != "same_article",
            -x["title_similarity"],
            x["news_id"],
        ),
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--lake", type=Path, default=Path("data/cnequity"))
    ap.add_argument("--normalized", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    with gzip.open(a.normalized, "rt", encoding="utf8") as f:
        write(
            a.out, candidates((json.loads(line) for line in f), load_cnequity(a.lake))
        )
