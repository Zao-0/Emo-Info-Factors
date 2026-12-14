"""Write a streaming normalized archive and references into existing event deliveries."""

import argparse
from collections import Counter, defaultdict
import gzip
import json
from pathlib import Path
from .inputs import normalize, read, write


def rows(path):
    with path.open(encoding="utf-8-sig") as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def normalize_archive(root, out):
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise FileExistsError("Choose a new normalization output")
    event_links = defaultdict(list)
    counts = Counter()
    for src, version in [("cls", "light_20261020"), ("jin10", "revised_20261020")]:
        delivery = root / "data/structured_events" / src / version / "delivery"
        source_id = {}
        for path in (
            sorted((delivery / "sources").glob("*.jsonl"))
            if src == "cls"
            else [delivery / "sources.jsonl"]
        ):
            if not path.exists():
                continue
            for row in rows(path):
                source_id[row["source_id"]] = row["document_id"]
        for path in sorted((delivery / "events").glob("event_documents*.json")):
            for pos, event in enumerate(read(path)):
                for sid in event["source_ids"]:
                    key = source_id.get(sid)
                    if key:
                        event_links[key].append(
                            dict(
                                source_id=sid,
                                source_event_ids=event.get("source_event_ids", []),
                                event_document_id=event["document_id"],
                                source_file=path.relative_to(root).as_posix(),
                                array_index=pos,
                            )
                        )
    ranges = {}
    with gzip.open(
        out / "news_records.jsonl.gz", "wt", compresslevel=2, encoding="utf8"
    ) as stream:
        for source, stems in [
            ("cls", ("tele", "article")),
            ("jin10", ("flash", "news")),
        ]:
            dates = []
            for stem in stems:
                for path in sorted(
                    (root / "data/raw_news" / source).glob(stem + "_????????.json")
                ):
                    for pos, row in enumerate(read(path)):
                        r = normalize(row, path.relative_to(root).as_posix(), pos)
                        r["provenance"]["structured_event_refs"] = event_links.get(
                            r["news_id"], []
                        )
                        if r["provenance"]["structured_event_refs"]:
                            counts[source + "_linked"] += 1
                        counts[source + "_" + r["text_level"]] += 1
                        dates.append((r["published_at"] or "")[:10])
                        stream.write(
                            json.dumps(r, ensure_ascii=False, separators=(",", ":"))
                            + "\n"
                        )
            ranges[source] = [min(filter(None, dates)), max(filter(None, dates))]
    write(
        out / "archive_manifest.json",
        dict(
            rows_by_source_and_level=counts,
            publication_date_range=ranges,
            count_basis="physical source rows; preserve revisions and source record IDs",
            event_link_scope=[
                "data/structured_events/cls/light_20261020/delivery",
                "data/structured_events/jin10/revised_20261020/delivery",
            ],
            event_link_basis="delivery.source_id -> source document_id; original event source_file + array_index",
            normalization="Exact original title and retained body. Original fields fully recoverable at source_file/array_index.",
        ),
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=Path("."))
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    normalize_archive(a.root, a.out)
