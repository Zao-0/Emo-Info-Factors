"""Input selection and wire normalization for the bounded comparison experiment."""

import hashlib
import json
import re
from pathlib import Path

DIMS = (
    "BUSINESS_GROWTH PROFITABILITY COMPETITIVE_POSITION INNOVATION_PRODUCT OPERATIONS_SUPPLY "
    "CASH_LIQUIDITY BALANCE_SHEET CAPITAL_ALLOCATION ACCOUNTING_INTEGRITY GOVERNANCE LEGAL_REGULATORY POLICY_MACRO"
).split()
LEVELS = "market industry_l1 industry_l2 industry_l3 stock".split()
# Purposive selection frozen before extraction. The first 16 went to a separate reviewer.
SAMPLE = {
    "cls/tele_20260915": "2483713 2483876 2483901 2483935 2483944 2483071 2483156 2483785",
    "jin10/flash_20260915": "20260915104152625800 20260915115837604800 20260915141807674800 20260915163929474800 20260915092418250800 20260915144029804800 20260915100249985800 20260915164349240800",
    "cls/tele_20260330": "2329277 2329318",
    "cls/tele_20260210": "2286221",
    "cls/tele_20260928": "2493944 2494030 2494508",
    "cls/article_20260330": "2328310 2328592",
    "cls/article_20260915": "2482924 2483066 2483205",
    "jin10/news_20260915": "230101 230139 230145",
}
# Confirmed peers describe the same release/indicator, not identical articles.
PEERS = {
    "doc_cls_detail_2483785": ("jin10/flash_20260915", "20260915165856470800"),
    "doc_jin10_20260915100249985800": ("cls/tele_20260915", "2483076"),
    "doc_cls_detail_2483071": ("cls/article_20260915", "2483008"),
}


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write(path, obj):
    path = Path(path)
    if path.exists():
        if read(path) != obj:
            raise FileExistsError(
                "Output differs; use a fresh experiment directory: " + str(path)
            )
        return
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf8")


def digest(s):
    return hashlib.sha256(s.encode("utf8")).hexdigest()


def headline(raw):
    # The flash archive frequently stores the entire wire in the headline field.
    text = raw.get("headline") or ""
    match = re.match(r"^\s*【([^】\n]+)】", text)
    if match:
        return match[1], "original_bracketed_headline"
    if text == raw.get("body") and len(text) > 140:
        return None, "undifferentiated_wire"
    return text or None, "original_headline_field"


def normalize(raw, path, offset):
    body = raw.get("body") or None
    title = raw.get("headline") or None
    retained = raw.get("full_text_status") == "retained"
    sid = raw.get("source_reference") or ""
    sid_match = re.search(r"(?:detail[:/]|/article/)([0-9]+)(?:$|[?#])", sid)
    collection = raw.get("first_received_at") or raw.get("retrieved_at_utc")
    return dict(
        news_id=raw["document_id"],
        source=raw["source"],
        source_news_id=sid_match[1] if sid_match else sid or None,
        source_url=raw.get("source_url"),
        title=title,
        full_text=body if retained else None,
        summary=None,
        text_level="full_text"
        if body and retained
        else "headline"
        if title
        else "metadata_only",
        published_at=raw.get("published_at_bjt") or raw.get("published_at_utc"),
        first_seen_at=collection,
        content_hash=digest(body or title or ""),
        source_file=path,
        provenance=dict(
            record_id=raw.get("record_id"),
            array_index=offset,
            original_content_hash=raw.get("content_hash"),
            retention=raw.get("full_text_status"),
            retrieved_at_utc=raw.get("retrieved_at_utc"),
            source_reference=sid,
        ),
    )


def load_samples(root, selection=None):
    records = {}
    selected = SAMPLE if selection is None else selection
    selections = {k: set(v.split()) for k, v in selected.items()}
    peer_rows = [
        v
        for k, v in PEERS.items()
        if k.rsplit("_", 1)[-1] in set.union(set(), *selections.values())
    ]
    for key, suffix in peer_rows:
        selections.setdefault(key, set()).add(suffix)
    for key, ids in selections.items():
        path = Path("data/raw_news") / (key + ".json")
        for offset, raw in enumerate(read(root / path)):
            if raw["document_id"].split("_")[-1] in ids:
                rec = normalize(raw, path.as_posix(), offset)
                rec["mode_headline"], rec["headline_basis"] = headline(raw)
                records[rec["news_id"]] = rec
    ordered = [
        ("doc_cls_detail_" if k.startswith("cls/") else "doc_jin10_") + s
        for k, v in selected.items()
        for s in v.split()
    ]
    if len(ordered) != len(set(ordered)) or any(i not in records for i in ordered):
        raise ValueError("Sample identity changed in archive")
    return ordered, records


def control(body):
    """Extract a short lead from the original; never retrieve a missing real summary."""
    lead = re.sub(r"^\s*【[^】]+】\s*", "", body).strip()
    chunks = re.split(r"(?<=[。！？；])|\n+", lead)
    lead = next((part.strip() for part in chunks if part.strip()), "")
    if len(lead) > 110:
        clauses = re.split(r"(?<=[，,、])", lead)
        return (
            "".join(
                c
                for i, c in enumerate(clauses)
                if len("".join(clauses[: i + 1])) <= 110
            )
            or lead[:110]
        ).rstrip("，,、")
    return lead


def load_cnequity(lake):
    """Only canonical dataset. Keep latest observation of each id; audit fetch times."""
    result = {}
    for file in sorted((lake / "curated" / "news_headlines").rglob("*.parquet")):
        import pyarrow.parquet as pq

        for idx, x in enumerate(pq.ParquetFile(file).read().to_pylist()):
            key = x["news_id"]
            title = x.get("title")
            summary = x.get("summary")
            fetched = str(x.get("fetched_at") or "") or None
            date = str(x.get("publish_date") or "") or None
            tm = str(x.get("publish_time") or "")
            published = date
            if date and tm:
                published = tm if date in tm else date + " " + tm
            rec = dict(
                news_id="cnequity:" + key,
                source="cnequity",
                source_news_id=key,
                title=title,
                full_text=None,
                summary=summary,
                source_url=x.get("url"),
                published_at=published,
                text_level="summary"
                if summary
                else "headline"
                if title
                else "metadata_only",
                first_seen_at=fetched,
                content_hash=digest(json.dumps([title, summary], ensure_ascii=False)),
                source_file=str(file),
                provenance={
                    "dataset": "news_headlines",
                    "row": idx,
                    "source": x.get("source"),
                    "fetched_at": fetched,
                },
            )
            old = result.get(rec["news_id"])
            if old:
                earliest = min(
                    (v for v in [old["first_seen_at"], fetched] if v), default=None
                )
                if (old["provenance"]["fetched_at"] or "") > (fetched or ""):
                    rec = old
                rec["first_seen_at"] = earliest
            result[rec["news_id"]] = rec
    return result
