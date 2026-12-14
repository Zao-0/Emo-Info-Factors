"""Load bounded, reviewable facts from retained CLS and Jin10 articles only."""
from __future__ import annotations

from collections import defaultdict
import gzip
import json
from pathlib import Path
import re

from tools.news_comparison.inputs import DIMS, digest, load_samples, normalize, read


MARKET_SERIES = {"中国劳动力市场", "中国就业市场", "中国固定资产投资", "中国社会消费品零售", "中国货币市场"}
QUOTE_REPAIRS = {
    ("doc_cls_detail_2483008", "第三产业投资174166亿元，同比下降9.9%。"): "第三产业投资174166亿元，下降9.9%。",
    ("doc_cls_detail_2483071", "第三产业投资174166亿元，同比下降9.9%。"): "第三产业投资174166亿元，下降9.9%。",
    ("doc_cls_detail_2483008", "东北地区投资同比下降25.5%。"): "东北地区投资下降25.5%。",
}
REVIEWED_UNIT_QUOTES = {
    "doc_jin10_230101/full_text/6": "伊朗持续袭击途经霍尔木兹海峡的油轮，胡塞武装则从也门攻击沙特基础设施和军事目标，并破坏了连接阿布盖格油田与红海港口延布的东西输油管道",
    "doc_jin10_230101/full_text/11": "他还否认白宫正在认真考虑暂时禁止柴油等成品油出口",
}


def _span(record, quote, start=None):
    body = record["full_text"]
    if start is None or body[start:start + len(quote)] != quote:
        start = body.find(quote)
    if not quote or start < 0:
        raise ValueError(f"Evidence not found in {record['news_id']}: {quote}")
    return dict(news_id=record["news_id"], start=start, end=start + len(quote), quote=quote,
                content_hash=record["content_hash"])


def _cited_ticker(label, spans, records):
    """Only an adjacent issuer/code citation in the fact's primary article qualifies."""
    pattern = re.compile(re.escape(label) + r"\s*[（(]\s*(\d{6}(?:\.(?:SH|SZ|BJ))?)\s*[)）]", re.I)
    identities = {}
    for news_id in dict.fromkeys(s["news_id"] for s in spans if s["relation"] == "primary"):
        raw = records[news_id]
        for m in pattern.finditer(raw["full_text"]):
            identities.setdefault(m[1].upper(), _span(raw, m[0], m.start()))
    if len(identities) != 1:
        return label
    code, evidence = next(iter(identities.items()))
    if not any(s["news_id"] == evidence["news_id"] and s["start"] <= evidence["start"]
               and s["end"] >= evidence["end"] for s in spans):
        spans.append(dict(evidence, relation="identity_only"))
    return code


def _graph_facts(root, records):
    path = "data/news/comparison_v1/graph_reviewed/information_units.json"
    for u in read(root / path):
        spans = []
        for e in u["source_evidence"]:
            r = records[e["news_id"]]
            if e["input_sha256"] != r["content_hash"]:
                raise ValueError(f"Reviewed input changed for {r['news_id']}")
            q = e["quote"]
            if q not in r["full_text"]:
                q = QUOTE_REPAIRS.get((r["news_id"], q), REVIEWED_UNIT_QUOTES.get(u["unit_id"], q))
            s = _span(r, q, e["start"])
            s["relation"] = e.get("relation", "primary")
            spans.append(s)
        label, level = u["scope_label"], u["scope_level"]
        labels, reason = [label], None
        if level == "market":
            subgroup = any(s in u["unit_description"] for s in (
                "30—59岁", "部分行业就业人数", "餐饮收入"))
            if label in MARKET_SERIES and not subgroup:
                labels = ["中国A股"]
            else:
                level = None
                reason = (f"{label}的数据仅涉及部分群体，缺少全市场作用证据" if subgroup
                          else f"报道直接涉及{label}，缺少中国全市场作用证据")
        elif level == "stock":
            labels = [_cited_ticker(label, spans, records)]
        elif level.startswith("industry") and any(x in label for x in ("海湾", "沙特", "美国", "全球")):
            level, reason = None, f"{label}缺少中国行业直接作用依据"
        yield dict(event_key=u["cluster_id"], fact_key=u["unit_id"], summary=u["unit_description"],
                   spans=spans, level_hint=level, target_labels=labels,
                   market_series=label if level == "market" else None,
                   dimensions=u["information_dimensions"], confidence=u["extraction_confidence"],
                   status="confirmed", source=path, reason=reason)


def _additional_facts(root, records):
    """Frozen editorial selections pin exact offsets and SHA256 of the entire source."""
    spec = read(root / "config/scope_news_demo.json")
    by_file = defaultdict(dict)
    for row in spec["documents"]:
        by_file[row["source_file"]][row["news_id"]] = row
    for file, expected in by_file.items():
        for offset, raw in enumerate(read(root / file)):
            doc = raw["document_id"]
            if doc not in expected:
                continue
            if doc in records:
                raise ValueError(f"Ambiguous supplemental document: {doc}")
            r = normalize(raw, file, offset)
            if r["content_hash"] != expected[doc]["sha256"]:
                raise ValueError(f"Frozen source changed: {doc}")
            records[doc] = r
        missing = expected.keys() - records.keys()
        if missing:
            raise ValueError(f"Missing selected source documents: {missing}")
    for fact in spec["facts"]:
        spans = [dict(_span(records[s["news_id"]], s["quote"], s["start"]),
                      relation=s.get("relation", "primary")) for s in fact["spans"]]
        yield dict(fact, spans=spans, source="config/scope_news_demo.json")


def _link_prior_events(root, records):
    """Use the existing delivery index. A linked review's availability is distinct from publication."""
    archive = root / "data/news/normalized_v1/news_records.jsonl.gz"
    index = root / "data/news/normalized_v1/archive_manifest.json"
    manifest = read(index)
    for r in records.values():
        r["provenance"]["structured_event_refs"] = []
        r["provenance"]["structured_event_index"] = index.relative_to(root).as_posix()
        r["provenance"]["structured_event_index_end"] = manifest["publication_date_range"][r["source"]][1]
    # The normalized archive places news_id first in its JSON line. Parse a line
    # fully only when wanted, or when the index layout does not match this prefix.
    wanted = {doc.encode() for doc in records}
    prefix = re.compile(rb'^\{"news_id":"([^"]+)"')
    with gzip.open(archive, "rb") as stream:
        for line in stream:
            match = prefix.match(line)
            if match and match[1] not in wanted:
                continue
            r = json.loads(line)
            record = records.get(r["news_id"])
            if not record or record["content_hash"] != r["content_hash"]:
                continue
            refs = r["provenance"]["structured_event_refs"]
            record["provenance"]["structured_event_refs"] = refs
            record["provenance"]["structured_event_index_match"] = True


def load_demo(root):
    root = Path(root)
    _, records = load_samples(root)
    facts = list(_graph_facts(root, records))
    facts.extend(_additional_facts(root, records))
    _link_prior_events(root, records)
    for r in records.values():
        r["boring"] = False
        if r["source"] not in {"cls", "jin10"} or digest(r["full_text"]) != r["content_hash"]:
            raise ValueError(f"Input integrity failure for {r['news_id']}")
    for f in facts:
        dims = f["dimensions"]
        if dims is not None and (set(dims) - set(DIMS) or set(dims.values()) - {-2, -1, 0, 1, 2}):
            raise ValueError(f"Unknown dimension or value in {f['fact_key']}")
    from tools.scope_news.semantics import apply_semantic_review
    normalized = list(records.values())
    return normalized, apply_semantic_review(normalized, facts, root)
