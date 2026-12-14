"""Evidence-preserving structured news. Reference access is injected through the mapper."""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from copy import deepcopy
from datetime import datetime, time, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

import pyarrow as pa
import pyarrow.parquet as pq

from tools.news_comparison.inputs import DIMS, LEVELS
from tools.reference_data.storage import atomic_json
from tools.scope_news.identity import canonical_groups, apply_score_groups
from tools.scope_news.routing import classify_route, classify_record
from tools.scope_news.semantics import assess_fact, score_fact


ZONE = ZoneInfo("Asia/Shanghai")
TABLE_NAMES = ("news_records", "news_clusters", "news_units", "news_unit_targets",
               "news_unit_etf_links", "entity_registry", "news_unresolved")
RELATION_PRIORITY = {name: i for i,name in enumerate(("primary", "same_fact", "complement", "context",
                                                     "identity_only", "partial_support", "incidental_mention"))}


def merge_spans(destination, incoming):
    """Equivalent copies never lose primary support because of input order."""
    for key, value in incoming.items():
        old = destination.get(key)
        if old is None or RELATION_PRIORITY[value["relation"]] < RELATION_PRIORITY[old["relation"]]:
            destination[key] = value


def remap_evidence_refs(value, original_spans, published_spans):
    """Rebind nested metadata refs to the published span order, or omit it.

    References are relative to the input fact at extraction/review time. The
    published evidence can be sorted, deduplicated, merged or time-filtered.
    A missing dependency invalidates the metadata object as a whole.
    """
    def key(span):
        return (span["news_id"], span.get("field") or "full_text", span["start"], span["end"])
    positions = {key(span): i for i,span in enumerate(published_spans)}
    missing = False
    def visit(node):
        nonlocal missing
        if isinstance(node, list):
            return [visit(item) for item in node]
        if not isinstance(node, dict):
            return deepcopy(node)
        output = {}
        for field, item in node.items():
            if field != "evidence_refs":
                output[field] = visit(item)
                continue
            if not isinstance(item, list):
                raise ValueError("Metadata evidence_refs must be an array of original span indices")
            refs = []
            for index in item:
                if type(index) is not int or not 0 <= index < len(original_spans):
                    raise ValueError("Metadata evidence references an unknown original span")
                position = positions.get(key(original_spans[index]))
                if position is None:
                    missing = True
                else:
                    refs.append(position)
            output[field] = list(dict.fromkeys(refs))
        return output
    result = visit(value)
    return None if missing else result


def stamp(value):
    value = value if isinstance(value, datetime) else datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.tzinfo is None:
        raise ValueError("A news timestamp must include its UTC offset")
    return value.astimezone(ZONE)


def stable_id(kind, *parts):
    key = json.dumps(parts, ensure_ascii=False, separators=(",", ":"))
    return kind + "_" + sha256(key.encode()).hexdigest()[:24]


def effective_session(instant, sessions):
    local = stamp(instant)
    day = local.date().isoformat()
    search = bisect_left if local.time() < time(12) else bisect_right
    index = search(sessions, day)
    if not sessions or day[:4] < sessions[0][:4] or index >= len(sessions):
        raise ValueError(f"Calendar does not cover the next eligible session for {local}")
    return sessions[index]


def dimension_values(fact, scorer):
    raw = (scorer or score_fact)(fact)
    if raw is None:
        return dict.fromkeys(DIMS)
    if set(raw) - set(DIMS) or any(v not in (None, -2, -1, 0, 1, 2) or isinstance(v, bool) for v in raw.values()):
        raise ValueError("Unknown economic dimension or unsupported impact")
    return {dimension: raw.get(dimension, 0) for dimension in DIMS}


def prepare_records(records, sessions):
    by_id, by_text = {}, defaultdict(list)
    for record in records:
        row = dict(record)
        if row["source"] not in {"cls", "jin10"}:
            raise ValueError(f"Unsupported raw source {row['source']}")
        body = row.get("full_text") or row.get("title") or ""
        digest = sha256(body.encode()).hexdigest()
        if row.get("content_hash", digest) != digest:
            raise ValueError(f"Original body hash differs: {row['news_id']}")
        pub = stamp(row["published_at"])
        seen = stamp(row["first_seen_at"]) if row.get("first_seen_at") else None
        observed = max(pub, seen) if seen else pub
        row.update(content_hash=digest, published_at=pub.isoformat(),
                   first_seen_at=seen.isoformat() if seen else None,
                   available_at=observed.isoformat(), effective_trade_date=effective_session(observed, sessions),
                   availability_quality="observed" if seen else "publication_proxy",
                   boring=row.get("boring", False), duplicate_of=None)
        if row["news_id"] in by_id:
            if row != by_id[row["news_id"]]:
                raise ValueError("Conflicting revisions require distinct source record IDs")
            continue
        by_id[row["news_id"]] = row
        if body:
            by_text[digest].append(row)
    for rows in by_text.values():
        rows.sort(key=lambda r: (r["published_at"], r["news_id"]))
        for row in rows[1:]:
            row["duplicate_of"] = rows[0]["news_id"]
    return by_id, by_text


def checked_spans(fact, by_id, by_text):
    evidence = {}
    for span in fact["spans"]:
        doc = by_id[span["news_id"]]
        field = span.get("field") or ("full_text" if doc.get("full_text") else "title")
        start, end, quote = span["start"], span["end"], span["quote"]
        relation = span.get("relation", "primary")
        if relation not in RELATION_PRIORITY:
            raise ValueError("Unknown evidence relation")
        if (field not in {"title", "full_text"} or not quote or type(start) is not int or type(end) is not int
                or not 0 <= start < end <= len(doc.get(field) or "")
                or doc[field][start:end] != quote):
            raise ValueError(f"Evidence does not match {doc['news_id']} [{start}, {end})")
        for peer in by_text[doc["content_hash"]]:
            if (peer.get(field) or "")[start:end] == quote:
                key = (peer["news_id"], field, start, end)
                merge_spans(evidence, {key: dict(news_id=key[0], field=field, start=start, end=end, quote=quote,
                                     content_hash=peer["content_hash"], first_seen_at=peer["first_seen_at"],
                                     relation=relation, available_at=peer["available_at"], published_at=peer["published_at"])})
    if not evidence:
        raise ValueError("Each extracted fact needs an original-text span")
    return evidence


def support_clocks(evidence):
    """Each primary document contributes a required piece, identical reposts are substitutes."""
    required = defaultdict(list)
    alternatives = defaultdict(list)
    for span in evidence.values():
        if span["relation"] in {"partial_support", "incidental_mention"}:
            continue
        grouping = alternatives if span["relation"] == "same_fact" else required
        grouping[span["content_hash"]].append(span)
    bundles = [[spans] for spans in alternatives.values()]
    if required:
        bundles.append(list(required.values()))
    if not bundles:
        raise ValueError("Partial corroboration alone cannot establish a fact")
    for bundle in bundles:
        # Every part is required. Prefer the earliest observed copy of each part.
        observed = [[s for s in copies if s["first_seen_at"]] for copies in bundle]
        strict = max(min(s["available_at"] for s in copies) for copies in observed) if all(observed) else None
        first = max(min(s["first_seen_at"] for s in copies) for copies in observed) if all(observed) else None
        published = max(min(s["published_at"] for s in copies) for copies in bundle)
        yield published, strict, first


class NewsProcessor:
    def __init__(self, mapper, sessions, scorer=None, *, reference_available_at=None, reference_revision=None):
        self.mapper = mapper
        self.sessions = sorted(set(sessions))
        self.scorer = scorer
        self.reference_available_at = stamp(reference_available_at).isoformat() if reference_available_at else None
        self.reference_revision = reference_revision

    def _projection(self, fact, spans, day, *, partial=False):
        projected = deepcopy(fact)
        projected["spans"] = spans
        if partial:
            visible = " ".join(s["quote"] for s in spans)
            projected["target_labels"] = [label for label in fact["target_labels"]
                                            if label in visible]
            if not projected["target_labels"]:
                projected["level_hint"] = None
            projected["etf_roles"] = {label: role for label, role in (fact.get("etf_roles") or {}).items()
                                      if label.split(".")[0].casefold() in visible.casefold()}
            # An offline summary/reason can incorporate a later corroborating
            # source. Use the retained primary text for an earlier reconstruction.
            projected["summary"] = " ".join(dict.fromkeys(s["quote"] for s in spans
                                          if s["relation"] in {"primary", "same_fact"}))
            projected["reason"] = "retrospective reconstruction from evidence visible at cutoff"
        resolved = self.mapper.resolve(projected, day)
        route = classify_route(projected, resolved)
        if route["route_status"] != "MAPPED":
            resolved.update(scope_level=None, scope_targets=[])
        level, targets = resolved["scope_level"], sorted(set(resolved["scope_targets"]))
        if (level and level not in LEVELS) or bool(level) != bool(targets):
            raise ValueError("A resolved unit needs one direct level and same-level targets")
        resolved["scope_targets"] = targets
        links = self.mapper.relevant_etfs(projected, resolved, day) if level else []
        scores = dimension_values(fact, self.scorer)
        dimension_evidence = deepcopy(fact.get("dimension_evidence"))
        semantic_review = remap_evidence_refs(fact.get("semantic_review"), fact["spans"], spans)
        if partial:
            visible_keys = {(s["news_id"], s["start"], s["end"]) for s in spans}
            # Per-dimension support is referenced against the original fact, not
            # the filtered list. Without that metadata no historical score is asserted.
            for dimension in DIMS:
                item = (dimension_evidence or {}).get(dimension) or {}
                refs = item.get("evidence_refs") or []
                supported = refs and all(type(i) is int and 0 <= i < len(fact["spans"])
                    and (fact["spans"][i]["news_id"], fact["spans"][i]["start"], fact["spans"][i]["end"]) in visible_keys
                    for i in refs)
                if not supported:
                    scores[dimension] = None
                    if dimension_evidence is not None:
                        dimension_evidence[dimension] = dict(value=None, reason="evidence_not_available_at_cutoff", evidence_refs=[])
            semantic_review = None
        if dimension_evidence:
            dimension_evidence = remap_evidence_refs(dimension_evidence, fact["spans"], spans)
        return dict(**resolved, **route, unit_summary=projected["summary"], target_labels=projected["target_labels"],
                    auxiliary_etf_mentions=[dict(label=k, role=v) for k,v in sorted((projected.get("etf_roles") or {}).items())],
                    dimension_values=scores, assessed_dimension_values=dict(scores),
                    dimension_evidence=dimension_evidence, semantic_review=semantic_review,
                    metric_observation=None if partial else remap_evidence_refs(fact.get("metric_observation"), fact["spans"], spans),
                    metric_observations=None if partial else remap_evidence_refs(fact.get("metric_observations"), fact["spans"], spans),
                    issuer_expectation=None if partial else remap_evidence_refs(fact.get("issuer_expectation"), fact["spans"], spans),
                    evidence_ref_basis="evidence_spans",
                    review_reasons=["partial_evidence_reconstruction"] if partial else fact.get("review_reasons", []),
                    scoring_status="partial_evidence_unknown" if partial else fact.get("scoring_status"),
                    extraction_confidence=None if partial else fact.get("confidence"),
                    evidence_spans=spans, evidence_news_ids=sorted({s["news_id"] for s in spans}),
                    relevant_etf_links=links,
                    direct_targets=[dict(scope_level=level, target_id=t, relation_type="direct", evidence_level=resolved["evidence_level"])
                                    for t in targets])

    def process(self, records, facts, *, completed_at=None):
        """Map an immutable input batch. completed_at is a clock injection for tests.

        Production callers omit it; completion is sampled after all derivations.
        Reference availability must be an observed release time, never a backdated
        snapshot date. Missing reference availability disables strict replay.
        """
        by_id, by_text = prepare_records(records, self.sessions)
        prepared = []
        for original in facts:
            fact = deepcopy(original)
            checked_spans(fact, by_id, by_text)
            for span in fact["spans"]:
                source_hash = by_id[span["news_id"]]["content_hash"]
                if span.get("content_hash") and span["content_hash"] != source_hash:
                    raise ValueError("Fact evidence content hash differs from retained original")
                span["content_hash"] = source_hash
                span["field"] = span.get("field") or ("full_text" if by_id[span["news_id"]].get("full_text") else "title")
            if not fact.get("semantic_review") and self.scorer in (None, score_fact):
                fact = assess_fact(fact, by_id, fact.get("dimension_evidence"),
                                   all_dimensions_reviewed=fact.get("all_dimensions_reviewed", False),
                                   review_completed_at=completed_at)
            prepared.append(fact)
        groups = canonical_groups(prepared, lambda f: checked_spans(f, by_id, by_text),
                                  lambda f: dimension_values(f, self.scorer), stable_id)
        tables = {name: [] for name in TABLE_NAMES}
        tables["entity_registry"] = self.mapper.entity_rows
        clusters = {}
        documents = defaultdict(set)
        for group in groups:
            f = group["fact"]
            event, key = group["event"], f["fact_key"]
            merged_spans, clocks = {}, []
            for variant in group["variants"]:
                merge_spans(merged_spans, variant["spans"])
                variant["clocks"] = list(support_clocks(variant["spans"]))
                clocks.extend(variant["clocks"])
            spans = sorted(merged_spans.values(), key=lambda s: (s["published_at"], s["news_id"], s["start"], s["end"]))
            pub = min(clock[0] for clock in clocks)
            observed = [clock for clock in clocks if clock[1]]
            first_seen = min((c[2] for c in observed), default=None)
            available = min((c[1] for c in observed), default=pub)
            day = pub[:10]
            projection = self._projection(f, spans, day)
            level, targets = projection["scope_level"], projection["scope_targets"]
            cid = stable_id("cluster", group["canonical_event_id"])
            uid = group["unit_id"]
            record = dict(unit_id=uid, cluster_id=cid, **projection,
                          canonical_fact_id=group["canonical_fact_id"], canonical_event_id=group["canonical_event_id"],
                          input_aliases=[dict(event_key=e["alias"][0], fact_key=e["alias"][1], source=e["fact"]["source"],
                                              source_fact_key=e["fact"].get("source_fact_key"),
                                              source_audit_unit_id=e["fact"].get("source_audit_unit_id"))
                                         for e in group["variants"]],
                          summary_variants=sorted({e["fact"]["summary"] for e in group["variants"]}),
                          score_group_id=stable_id("score", group["canonical_event_id"], f["score_group_key"])
                                         if f.get("score_group_key") else group["canonical_fact_id"],
                          score_priority=f.get("score_priority", 0), published_at=pub, first_seen_at=first_seen,
                          available_at=available, effective_trade_date=effective_session(available, self.sessions),
                          availability_quality="observed" if observed else "publication_proxy",
                          status=f.get("status") or "confirmed", correction_status=f.get("correction_status") or "none",
                          supersedes_unit_id=group["supersedes_unit_id"], revision=1, event_version=1,
                          merged_inputs=len(group["variants"]), assertion_type=f.get("assertion_type"),
                          confirmation_status=f.get("confirmation_status"), needs_review=f.get("needs_review", False),
                          source_fact_key=f.get("source_fact_key"), source_audit_unit_id=f.get("source_audit_unit_id"),
                          distinct_assertion_key=f.get("distinct_assertion_key"),
                          relation_type=f.get("relation_type"), revision_coverage=f.get("revision_coverage"),
                          semantic_review_completed_at=f.get("semantic_review_completed_at"),
                          extraction_completed_at=f.get("extraction_completed_at"))
            record["provenance"] = dict(extractor=f["source"], event_key=event, fact_key=key,
                                        reference_mode="reconstructed_at_publication_date", reference_revision=self.reference_revision,
                                        schema_version="news-scope-2")
            snapshots = []
            for cutoff in sorted({s["available_at"] for s in spans}):
                visible = [s for s in spans if s["available_at"] <= cutoff]
                eligible = [v for v in group["variants"] if any((c[1] or c[0]) <= cutoff for c in v["clocks"])]
                if not eligible:
                    continue
                active = eligible[0]["fact"]
                projection_at = self._projection(active, visible, day, partial=len(visible) != len(spans))
                projection_at.update(snapshot_available_at=cutoff,
                                     publication_proxy_required=not any(c[1] and c[1] <= cutoff for v in eligible for c in v["clocks"]),
                                     input_aliases=[dict(event_key=e["alias"][0], fact_key=e["alias"][1], source=e["fact"]["source"],
                                                         source_fact_key=e["fact"].get("source_fact_key"),
                                                         source_audit_unit_id=e["fact"].get("source_audit_unit_id"))
                                                    for e in eligible])
                snapshots.append(projection_at)
            record["reconstruction_snapshots"] = json.dumps(snapshots, ensure_ascii=False, sort_keys=True)
            table = "news_units" if level else "news_unresolved"
            tables[table].append(record)
            cluster = clusters.setdefault(cid, dict(cluster_id=cid, event_key=event, unit_ids=[],
                                                     unresolved_ids=[], evidence_news_ids=set()))
            cluster["unit_ids" if level else "unresolved_ids"].append(uid)
            cluster["evidence_news_ids"].update(record["evidence_news_ids"])
            for nid in record["evidence_news_ids"]:
                documents[nid].add(cid)
            if level:
                tables["news_unit_targets"].extend(dict(unit_id=uid, scope_level=level, target_id=t,
                                                       relation_type="direct", evidence_level=record["evidence_level"])
                                                  for t in targets)
                links = record["relevant_etf_links"]
                tables["news_unit_etf_links"].extend(dict(link, unit_id=uid) for link in links)
        all_facts = [*tables["news_units"], *tables["news_unresolved"]]
        by_unit = {r["unit_id"]: r for r in all_facts}
        times = defaultdict(set)
        for r in all_facts:
            times[r["cluster_id"]].add(r["published_at"])
        for r in all_facts:
            r["event_version"] = 1 + sorted(times[r["cluster_id"]]).index(r["published_at"])
            prior = r["supersedes_unit_id"]
            visited = {r["unit_id"]}
            while prior:
                if prior in visited or by_unit[prior]["published_at"] > r["published_at"]:
                    raise ValueError("Cyclic or future supersession")
                visited.add(prior)
                prior = by_unit[prior]["supersedes_unit_id"]
            r["revision"] = len(visited)
        # Resolve score groups after supersession metadata is complete. Historical
        # queries repeat this on visible, non-superseded members only.
        active_ids = {r["unit_id"] for r in all_facts} - {r["supersedes_unit_id"] for r in all_facts}
        apply_score_groups([r for r in all_facts if r["unit_id"] in active_ids])
        for r in all_facts:
            if r["unit_id"] not in active_ids:
                r.update(scoring_eligible=False, score_owner_unit_id=None, related_fact_ids=[],
                         dimension_values=dict(r["assessed_dimension_values"]))
        completion = stamp(completed_at or datetime.now(timezone.utc)).isoformat()
        for r in all_facts:
            r["mapping_completed_at"] = completion
            r["extraction_completed_at"] = r["extraction_completed_at"] or completion
            if r.get("semantic_review") and not r["semantic_review_completed_at"]:
                r["semantic_review_completed_at"] = completion
            r["reference_available_at"] = self.reference_available_at
            dependency_times = [completion, r["extraction_completed_at"], r.get("semantic_review_completed_at"),
                                self.reference_available_at, *[s["available_at"] for s in r["evidence_spans"]]]
            derived = max(stamp(t) for t in dependency_times if t).isoformat() if self.reference_available_at else None
            r["derived_available_at"] = derived
            try:
                r["derived_effective_trade_date"] = effective_session(derived, self.sessions) if derived else None
            except ValueError:
                r["derived_effective_trade_date"] = None
        for c in clusters.values():
            c["evidence_news_ids"] = sorted(c["evidence_news_ids"])
        tables["news_clusters"] = list(clusters.values())
        for record in sorted(by_id.values(), key=lambda r: (r["published_at"], r["news_id"])):
            record["cluster_ids"] = sorted(documents[record["news_id"]])
            record.update(classify_record(record, [f for f in all_facts if record["news_id"] in f["evidence_news_ids"]]))
            tables["news_records"].append(record)
        return tables


_LISTS = {"aliases", "unit_ids", "cluster_ids", "unresolved_ids", "evidence_news_ids", "target_labels", "unverified_etf_labels",
          "related_fact_ids", "summary_variants", "review_reasons", "direct_unlisted_entity_ids",
          "mentioned_entity_ids", "mentioned_stock_ids", "mentioned_etf_ids", "scope_targets", "candidates"}
_EMPTY_COLUMNS = {
    "news_records": "news_id source title full_text published_at first_seen_at available_at effective_trade_date",
    "news_clusters": "cluster_id event_key unit_ids evidence_news_ids",
    "news_units": "unit_id cluster_id unit_summary scope_level scope_targets published_at first_seen_at effective_trade_date",
    "news_unit_targets": "unit_id scope_level target_id relation_type evidence_level",
    "news_unit_etf_links": "unit_id etf_id relation_type evidence_level as_of_date evidence role",
    "entity_registry": "entity_id entity_type canonical_name aliases stock_id valid_from valid_to",
    "news_unresolved": "unit_id cluster_id unit_summary reason candidates",
}


def as_table(name, rows):
    columns = dict.fromkeys([*_EMPTY_COLUMNS[name].split(), *(k for r in rows for k in r)])
    arrays = {}
    for k in columns:
        values = [r.get(k) for r in rows]
        dtype = pa.list_(pa.string()) if k in _LISTS else None
        if k == "auxiliary_etf_mentions":
            dtype = pa.list_(pa.struct([("label",pa.string()),("role",pa.string())]))
        if k in {"dimension_values", "assessed_dimension_values"}:
            dtype = pa.struct([(d, pa.int8()) for d in DIMS])
        if k == "dimension_score_owners":
            dtype = pa.struct([(d, pa.string()) for d in DIMS])
        if k == "provenance" and name == "news_records":
            # Nested provider-specific raw metadata may evolve independently.
            values = [json.dumps(v, ensure_ascii=False, sort_keys=True) for v in values]
        if k in {"metric_observation", "metric_observations", "issuer_expectation"}:
            values = [json.dumps(v, ensure_ascii=False, sort_keys=True) if v is not None else None for v in values]
            dtype = pa.string()
        if not any(v is not None for v in values) and dtype is None:
            dtype = pa.string()
        arrays[k] = pa.array(values, type=dtype)
    return pa.table(arrays)


class StructuredNewsStore:
    """Pin a reader to a complete release. Publish data before replacing CURRENT."""
    def __init__(self, directory):
        self.directory = Path(directory)
        pointer = self.directory / "CURRENT.json"
        self.release = self.directory / "releases" / json.loads(pointer.read_text("utf8"))["revision"] if pointer.exists() else None

    def write(self, tables):
        releases = self.directory / "releases"
        releases.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=self.directory) as tmp:
            stage = Path(tmp) / "stage"
            stage.mkdir()
            hashes = {}
            for name in TABLE_NAMES:
                path = stage / (name + ".parquet")
                pq.write_table(as_table(name, tables[name]), path, compression="zstd")
                hashes[name] = sha256(path.read_bytes()).hexdigest()
            revision = stable_id("scope_v2", hashes)
            target = releases / revision
            try:
                os.rename(stage, target)
            except OSError:
                if not target.is_dir() or any(sha256((target/(n+".parquet")).read_bytes()).hexdigest() != h
                                              for n,h in hashes.items()):
                    raise
            atomic_json(self.directory / "CURRENT.json", {"revision": revision, "sha256": hashes})
            self.release = target
        return self.release

    def read(self, name):
        if name not in TABLE_NAMES or not self.release:
            raise ValueError("Unknown table or no published structured-news release")
        rows = pq.read_table(self.release / (name + ".parquet")).to_pylist()
        if name == "news_records":
            for r in rows:
                r["provenance"] = json.loads(r["provenance"])
        for r in rows:
            for field in ("metric_observation", "metric_observations", "issuer_expectation"):
                if isinstance(r.get(field), str):
                    r[field] = json.loads(r[field])
        return rows

    def available_units(self, as_of, *, allow_publication_proxy=False, allow_legacy_reconstruction=False):
        """Strictly available structured units, or explicitly labelled research.

        Strict mode requires actual extraction/mapping and observed reference
        release clocks. Research mode replays saved derivations made only from
        evidence visible then. Legacy releases with hidden evidence and no saved
        projection are excluded, rather than retaining future derived fields.
        """
        instant = stamp(as_of)
        day = instant.date().isoformat()
        rows, replaced = [], set()
        stored = [*self.read("news_units"), *self.read("news_unresolved")]
        predecessor = {r["unit_id"]: r.get("supersedes_unit_id") for r in stored}
        for r in stored:
            source_cutoff = allow_legacy_reconstruction
            available = r.get("available_at") if source_cutoff else r.get("derived_available_at")
            trade_date = r.get("effective_trade_date") if source_cutoff else r.get("derived_effective_trade_date")
            if not available or not trade_date or trade_date > day or stamp(available) >= instant:
                continue
            if not source_cutoff and (not r.get("mapping_completed_at") or not r.get("extraction_completed_at")
                    or not r.get("reference_available_at") or not (r.get("provenance") or {}).get("reference_revision")):
                continue
            if r["availability_quality"] == "publication_proxy" and not allow_publication_proxy:
                continue
            visible = [s for s in r["evidence_spans"] if (s["first_seen_at"] or allow_publication_proxy)
                       and stamp(s["available_at"]) < instant]
            if not visible:
                continue
            if source_cutoff and r.get("reconstruction_snapshots"):
                snapshots = json.loads(r["reconstruction_snapshots"])
                snapshots = [s for s in snapshots if stamp(s["snapshot_available_at"]) < instant
                             and (allow_publication_proxy or not s["publication_proxy_required"])
                             and all((e["first_seen_at"] or allow_publication_proxy) and stamp(e["available_at"]) < instant
                                     for e in s["evidence_spans"])]
                if not snapshots:
                    continue
                r.update(snapshots[-1])
            elif len(visible) != len(r["evidence_spans"]):
                # No mapping context exists for an old release. Returning even
                # its summary/targets could leak the missing source, so fail closed.
                continue
            r.pop("reconstruction_snapshots", None)
            # These fields describe the complete offline batch and are not an
            # historical state. Recompute relation/scoring metadata below.
            r["summary_variants"] = [r["unit_summary"]]
            r["replay_mode"] = "retrospective_research" if source_cutoff else "strict_structured_availability"
            r["retrospective_reference"] = source_cutoff
            r["assessed_dimension_values"] = r.get("assessed_dimension_values") or dict(r["dimension_values"])
            r["canonical_fact_id"] = r.get("canonical_fact_id") or r["unit_id"]
            r["score_group_id"] = r.get("score_group_id") or r["canonical_fact_id"]
            r["score_priority"] = r.get("score_priority") or 0
            r["related_fact_ids"] = []
            prior = r.get("supersedes_unit_id")
            while prior and prior not in replaced:
                replaced.add(prior)
                prior = predecessor.get(prior)
            rows.append(r)
        times = defaultdict(set)
        for r in rows:
            times[r["cluster_id"]].add(r["published_at"])
        rows = [r for r in rows if r["unit_id"] not in replaced]
        apply_score_groups(rows)
        for r in rows:
            r["event_version"] = 1 + sorted(times[r["cluster_id"]]).index(r["published_at"])
        return [r for r in rows if r.get("scope_level")]
