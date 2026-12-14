"""Adapt existing CLS/Jin10 typed events and released event views to reviewed facts.

No semantic matching of paraphrased evidence: raw spans or unique verbatim text
are required. Economic-action IDs group reports; exact assertions, not the
number of source event IDs, determine the number of facts.
"""
import json
import re
from collections import defaultdict
from hashlib import sha256
from pathlib import Path


# These types assert an actor's own operations. Attribution to a news source,
# policymaker or analyst does not establish a direct stock-level target.
ISSUER_ACTIONS = {
    "performance_report", "profit_update", "revenue_update", "capacity_update",
    "facility_action", "production_update", "utilization_update", "workforce_action",
    "product_action", "research_action", "capital_allocation", "business_expansion",
}


def _span(doc, quote, locator=None):
    if not quote:
        return None
    field = "title" if (locator or {}).get("reference", "").lower() in {"title", "headline"} else "full_text"
    text = doc.get(field) or ""
    start = (locator or {}).get("start_char")
    end = (locator or {}).get("end_char")
    if start is None or end is None:
        start = text.find(quote)
        if start < 0 or text.find(quote, start+1) >= 0:
            return None
        end = start + len(quote)
    if not 0 <= start < end <= len(text) or text[start:end] != quote:
        return None
    return dict(news_id=doc["news_id"], field=field, start=start, end=end, quote=quote)


def _fact(action, text, subjects, types, status, spans, path, event_ids):
    if not action or not text or not event_ids:
        raise ValueError("missing economic action, assertion text or event identity")
    if not spans or any(s is None for s in spans):
        raise ValueError("statement has missing, ambiguous or misaligned original evidence")
    if not subjects or not all(any(label in s["quote"] for s in spans) for label in subjects):
        raise ValueError("subject role not grounded in the original evidence")
    if len(types) != 1 or not set(types) <= ISSUER_ACTIONS:
        raise ValueError("event type requires a review of the directly affected object")
    # Avoid assigning a report about an acquisition or another firm to the
    # reporting firm solely because the latter is a participant.
    if not all(label in text for label in subjects):
        raise ValueError("assertion does not identify its subject explicitly")
    key = json.dumps([text, sorted(subjects), sorted(types), status], ensure_ascii=False)
    return dict(event_key=action, fact_key=sha256(key.encode()).hexdigest()[:24], summary=text,
                level_hint="stock", target_labels=sorted(subjects), dimensions=None, confidence=None,
                status=status, spans=spans, source=f"{path}#{','.join(sorted(event_ids))}")


def _status(state):
    if isinstance(state, str):
        return "reported" if state in {"reported_fact", "reported"} else state
    if state.get("assertion_type") in {"rumor", "rumour"}:
        return "rumor"
    if state.get("conditional"):
        return "conditional"
    if state.get("status") in {"planned", "proposed", "forecast"}:
        return state["status"]
    return "reported"


def typed_event_facts(records, documents, source_file):
    """Join RC1 typed-event documents to normalized raw records by original ID."""
    by_id = {r["news_id"]: r for r in records}
    facts, pending = [], []
    for document in documents:
        doc = by_id.get(document["document_id"])
        if not doc:
            continue
        if doc["source"] not in {"cls", "jin10"}:
            raise ValueError("Typed event points outside the supported wires")
        for e in document["events"]:
            try:
                evidence = {x["evidence_id"]: x for x in e["evidence"]}
                action = e["action"]
                subjects = [p for p in e["participants"] if p["role"] == "subject"]
                ids = set(action.get("provenance", {}).get("evidence_ids", []))
                if not ids or not ids <= evidence.keys():
                    raise ValueError("action has no resolvable evidence IDs")
                for p in subjects:
                    ids.update(p.get("provenance", {}).get("evidence_ids", []))
                spans = []
                for eid in sorted(ids):
                    ev = evidence.get(eid)
                    if not ev or ev.get("document", {}).get("document_id") != doc["news_id"]:
                        raise ValueError("evidence references another or unknown raw document")
                    if ev.get("content_sha256") and ev["content_sha256"] != doc["content_hash"]:
                        raise ValueError("evidence pins a different raw content hash")
                    spans.append(_span(doc, ev.get("quote"), ev.get("locator")))
                # V3 often appends an entire news story after the assertion.
                # Keep it in spans and test the subject against the assertion itself.
                summary = action["description"].partition("\n证据：")[0].strip()
                summary = re.sub(r"^摘要第\d+项[：:]\s*", "", summary)
                facts.append(_fact(e.get("economic_action_id"), summary,
                                   {p["mention"] for p in subjects}, {e["taxonomy"]["event_type"]},
                                   _status(e.get("event_status", {})), spans, source_file, [e["event_id"]]))
            except ValueError as err:
                pending.append(dict(news_id=doc["news_id"], event_ids=[e["event_id"]],
                                    economic_action_id=e.get("economic_action_id"), reason=str(err), source=source_file))
    return facts, pending


def _cli():
    import argparse
    from collections import Counter
    from tools.news_comparison.inputs import normalize, read

    parser = argparse.ArgumentParser(description="Review bounded CLS/Jin10 RC1 inputs and anchored facts")
    parser.add_argument("--raw", type=Path, nargs="+", required=True, help="retained original wire JSON arrays")
    parser.add_argument("--events", type=Path, required=True, help="typed structured_event JSON array")
    args = parser.parse_args()
    records = [normalize(r, file.as_posix(), i) for file in args.raw for i,r in enumerate(read(file))]
    facts, pending = typed_event_facts(records, read(args.events), args.events.as_posix())
    print(json.dumps(dict(accepted=len(facts), pending_by_reason=Counter(r["reason"] for r in pending),
                          example_facts=[{k: f[k] for k in ("event_key","summary","target_labels","source")}
                                         for f in facts[:3]]), ensure_ascii=False, indent=2))


def event_facts(records, root):
    """Load light event-document references already attached to raw records."""
    root = Path(root).resolve()
    by_file = defaultdict(list)
    for doc in records:
        if doc["source"] not in {"cls", "jin10"}:
            raise ValueError("Unsupported wire")
        for ref in doc.get("provenance", {}).get("structured_event_refs", []):
            path = (root / ref["source_file"]).resolve()
            allowed = root / "data" / "structured_events" / doc["source"]
            if not path.is_relative_to(allowed) or path.suffix != ".json":
                raise ValueError("Structured-event reference escapes the wire's event directory")
            by_file[path].append((doc, ref))
    facts, pending = [], []
    for path, entries in by_file.items():
        events = json.loads(path.read_text("utf-8-sig"))
        relative = path.relative_to(root).as_posix()
        for doc, ref in entries:
            index = ref["array_index"]
            if not 0 <= index < len(events):
                raise ValueError("Structured-event reference index is out of range")
            view = events[index]
            if view["document_id"] != ref["event_document_id"] or ref["source_id"] not in view["source_ids"]:
                raise ValueError("Structured-event reference no longer matches the delivery")
            for assertion in view["facts"]:
                ids = set(assertion["event_ids"])
                def related(field):
                    return [r["value"] for r in view[field] if ids.intersection(r["event_ids"])]
                actors = {r["mention"] for r in related("participants")
                          if isinstance(r, dict) and r.get("role") in {"subject", "主体"} and r.get("mention")}
                types = {r["event_type"] for r in related("types") if isinstance(r,dict) and r.get("event_type")}
                states = {_status(r) for r in related("states")}
                quote = assertion["text"]
                try:
                    if not ids <= set(ref["source_event_ids"]) or len(states) != 1:
                        raise ValueError("assertion scope or version is ambiguous")
                    facts.append(_fact(view["economic_action_id"], quote, actors, types, states.pop(),
                                       [_span(doc, quote)], relative, ids))
                except ValueError as err:
                    pending.append(dict(news_id=doc["news_id"], event_ids=sorted(ids), source=relative,
                                        economic_action_id=view["economic_action_id"], reason=str(err)))
    return facts, pending


if __name__ == "__main__":
    _cli()
