"""Same-day lexical overlap in the archived CLS and Jin10 feeds (offline)."""
import argparse
import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

from .inputs import read


STEMS = {"cls": ("tele", "article"), "jin10": ("flash", "news")}
DATES = ("20260915", "20260930", "20261112")
TITLE_FIELDS = {"separate_title", "bracketed_wire_heading"}
BYLINE = re.compile(r"^(?:财联社|金十数据)\d{1,2}月\d{1,2}日[电讯][，,：:\s]*")


def classify(row, stem):
    raw = (row.get("headline") or "").strip()
    body = (row.get("body") or "").strip()
    if not raw:
        return "missing", ""
    # Articles such as 【早报】<title> use the brackets for a column name.
    # Preserve their entire distinct headline, even if the body is unavailable.
    if stem in ("article", "news") and raw != body:
        return "separate_title", raw
    if stem in ("tele", "flash"):
        wrapped = re.match(r"^【([^】\n]+)】", raw)
        if wrapped and (raw == body or body.startswith(raw)):
            return "bracketed_wire_heading", wrapped[1]
    if raw == body:
        return "untitled_wire", raw
    if body and body.startswith(raw.rstrip("…")):
        return "body_prefix_teaser", raw
    return "separate_title", raw


def normalized_wire(text):
    # Strip only an anchored dateline and formatting. Preserve every number,
    # negation, issuer, punctuation mark (after NFKC) and modal verb.
    text = BYLINE.sub("", unicodedata.normalize("NFKC", text))
    return "".join(text.split())


def load_day(root, day):
    groups = {}
    files = []
    for source, stems in STEMS.items():
        latest = {}
        for stem in stems:
            path = root / "data/raw_news" / source / f"{stem}_{day}.json"
            rows = read(path)
            same_day = 0
            for pos, row in enumerate(rows):
                timestamp = row["published_at_bjt"]
                if timestamp[:10].replace("-", "") != day:
                    continue
                same_day += 1
                item_id = row["document_id"]
                kind, extracted = classify(row, stem)
                item = dict(document_id=item_id, record_id=row["record_id"], source=source,
                            stem=stem, day=day, published_at=timestamp,
                            path=path.relative_to(root).as_posix(), index=pos, kind=kind,
                            headline=row.get("headline") or "", extracted=extracted)
                order = (row.get("recorded_at") or "", row["record_id"], stem, pos)
                if item_id not in latest or order > latest[item_id][0]:
                    latest[item_id] = (order, item)
            files.append(dict(path=path.relative_to(root).as_posix(), rows=len(rows),
                              matching_publication_date=same_day,
                              sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
        groups[source] = [x[1] for x in sorted(latest.values(), key=lambda x: x[1]["document_id"])]
    return groups, files


def compare(groups, mode):
    per_key = {}
    for source, items in groups.items():
        lookup = defaultdict(list)
        for r in items:
            if mode == "raw_field_exact":
                key = r["headline"]
            elif mode == "heading_exact":
                key = r["extracted"] if r["kind"] in TITLE_FIELDS else ""
            else:
                key = normalized_wire(r["extracted"])
            if key:
                lookup[key].append(r["document_id"])
        per_key[source] = lookup
    shared = sorted(per_key["cls"].keys() & per_key["jin10"].keys())
    summary = {"shared_distinct_strings": len(shared)}
    for src, lookup in per_key.items():
        summary[src] = dict(archived_documents=len(groups[src]), eligible_documents=sum(map(len,lookup.values())),
                            matched_documents=sum(len(lookup[k]) for k in shared),
                            distinct_strings=len(lookup))
    return summary, [dict(text=k, cls=per_key["cls"][k], jin10=per_key["jin10"][k]) for k in shared]


def run(root, output, dates):
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    metrics, matches, manifests, evidence = {}, {}, [], []
    for day in dates:
        groups, inputs = load_day(root, day)
        manifests.extend(inputs)
        metrics[day] = {"forms": {s: Counter(r["kind"] for r in rows) for s,rows in groups.items()}}
        for mode in ("raw_field_exact", "heading_exact", "wire_normalized_exact"):
            totals, shared = compare(groups, mode)
            metrics[day][mode] = totals
            matches.setdefault(day, {})[mode] = shared
        for group in groups.values():
            evidence.extend(group)
    with TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp) / "result"
        stage.mkdir()
        for filename, data in (("metrics.json",metrics),("matches.json",matches),("source_files.json",manifests)):
            (stage/filename).write_text(json.dumps(data, ensure_ascii=False, indent=2),encoding="utf8")
        with (stage/"documents.jsonl").open("w",encoding="utf8") as f:
            for row in evidence:
                f.write(json.dumps(row,ensure_ascii=False)+"\n")
        stage.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--dates", nargs="+", default=DATES)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    run(args.root, args.out, tuple(dict.fromkeys(args.dates)))
