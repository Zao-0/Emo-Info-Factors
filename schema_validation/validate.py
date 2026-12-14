"""Offline JSON Schema + controlled vocabulary + point-in-time join validation.

The bundle is a closed reference set of (schema_name, record) pairs. Production
callers supply versioned exchange session calendars to check return offsets.
No crawler, market provider, feature computation or model is implemented here.
"""
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
from zoneinfo import ZoneInfo

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource
from workspace_paths import PROJECT_ROOT, resolve_contract_root

ROOT = PROJECT_ROOT


class ContractError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise ContractError(message)


def instant(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def point_start(point):
    value = point["value"]
    if point["precision"] == "instant":
        return instant(value)
    if point["precision"] == "year":
        value += "-01-01"
    elif point["precision"] == "month":
        value += "-01"
    return instant(value + "T00:00:00Z")


def walk(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk(child)


def known(record):
    return record.get("temporal", record.get("availability", record)).get("known_from", record["recorded_at"])


def available(record):
    return record.get("temporal", record.get("availability", record)).get("available_at", record["recorded_at"])


def as_of_time(record, mode):
    return instant(known(record) if mode == "public_information_replay" else available(record))


def canonical_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


class SchemaSuite:
    def __init__(self, root=ROOT):
        self.root = resolve_contract_root(root)
        self.schemas = {p.name.removesuffix(".schema.json"): json.loads(p.read_text(encoding="utf-8")) for p in (self.root / "schemas").glob("*.schema.json")}
        ontology_schemas = [json.loads(p.read_text(encoding="utf-8")) for p in (self.root / "ontology/v1/schemas").glob("*.schema.json")]
        self.registry = Registry().with_resources((s["$id"], Resource.from_contents(s)) for s in list(self.schemas.values()) + ontology_schemas)
        self.formats = FormatChecker()
        for schema in self.schemas.values():
            Draft202012Validator.check_schema(schema)
        self.vocab = {}; self.taxonomies = {}; self.sources = {}
        for prefix, target in [("vocabulary", self.vocab), ("event_taxonomy", self.taxonomies), ("sources", self.sources)]:
            for path in (self.root / "registries").glob(prefix + "_*.json"):
                data = json.loads(path.read_text(encoding="utf-8"))
                require(data["registry_version"] not in target, "duplicate registry version")
                target[data["registry_version"]] = data

    def validate(self, name, record):
        require(name in self.schemas and name != "common", "unknown record schema: " + name)
        if isinstance(record, dict):
            for key, label in [('labels','label'),('learned_predictions','prediction')]:
                items=record.get(key)
                if isinstance(items,list) and all(isinstance(x,dict) and isinstance(x.get('horizon_sessions'),int) for x in items):
                    require(len({x['horizon_sessions'] for x in items})==len(items), 'duplicate '+label+' horizon')
        validator = Draft202012Validator(self.schemas[name], registry=self.registry, format_checker=self.formats)
        errors = sorted(validator.iter_errors(record), key=lambda e: str(list(e.absolute_path)))
        require(not errors, f"{name}: " + "; ".join(f"{list(e.absolute_path)}: " + ('does not match an allowed schema branch' if e.validator in ['oneOf','anyOf'] else e.message[:500]) for e in errors[:3]))
        # Python's JSON parser accepts NaN/Infinity by default; JSON contracts do not.
        def finite(value):
            if isinstance(value, float):
                require(math.isfinite(value), "nonfinite JSON number")
            elif isinstance(value, dict):
                for child in value.values(): finite(child)
            elif isinstance(value, list):
                for child in value: finite(child)
        finite(record)

    def semantic(self, name, record):
        versions = record.get("registry_versions")
        if versions:
            require(versions["vocabulary"] in self.vocab, "unknown vocabulary version")
            require(versions["event_taxonomy"] in self.taxonomies, "unknown taxonomy version")
            require(versions["sources"] in self.sources, "unknown source registry version")
            vocabulary = self.vocab[versions["vocabulary"]]
            taxonomy = self.taxonomies[versions["event_taxonomy"]]["families"]
            sources = self.sources[versions["sources"]]["sources"]
            keys = {"entity_type": "entity_types", "relationship_type": "relationship_types", "channel": "semantic_channels",
                'channel_id':'semantic_channels','driver_channel_id':'semantic_channels','target_channel_id':'semantic_channels',
                "stage": "lifecycle_stages", "previous_stage": "lifecycle_stages", "day_type": "day_types", "linkage_method": "link_types",
                "security_type": "security_types", "instrument_type": "instrument_types", "family": "factor_families", "model_type": "model_types",
                "document_type": "document_types", "market": "markets"}
            for node in walk(record):
                for field, registry in keys.items():
                    if field in node:
                        require(node[field] in vocabulary[registry], f"unregistered {field}: {node[field]}")
                if "source_type" in node and node["source_type"] not in ["observed", "inferred", "enriched", "derived"]:
                    require(node["source_type"] in vocabulary["source_types"], "unregistered document source type")
                if "code" in node:
                    require(node["code"] in vocabulary["units"], "unregistered unit")
                for field in ["source", "source_id", "provider", "outlet_id"]:
                    if field in node:
                        require(node[field] in sources, "unregistered source: " + node[field])
                if "event_family" in node:
                    require(node["event_family"] in taxonomy, "unknown event family")
                    family = taxonomy[node["event_family"]]
                    require(node["event_type"] in family, "event type does not belong to family")
                    if "event_subtype" in node:
                        require(node["event_subtype"] in family[node["event_type"]], "event subtype does not belong to type")
        for node in walk(record):
            if "known_from" in node and "available_at" in node:
                require(instant(node["known_from"]) <= instant(node["available_at"]), "availability precedes public knowledge")
                require(instant(node["available_at"]) <= instant(record["recorded_at"]), "availability after record creation")
            if "valid_from" in node and node["valid_from"] and node.get("valid_to"):
                require(point_start(node["valid_from"]) < point_start(node["valid_to"]), "inverted economic interval")
            if "start_char" in node:
                require(node["start_char"] < node["end_char"], "empty or inverted evidence span")
            if node.get("kind") == "interval" and "start" in node:
                require(point_start(node["start"]) < point_start(node["end"]), "inverted reference period")
            if "metric" in node and "measurement" in node:
                unit = node["unit"]["code"]; value = node["measurement"]
                if unit == "unit_unknown":
                    require(value == {"status": "missing", "reason": "unit_ambiguous"}, "unknown unit needs ambiguous-unit missingness")
                if node["value_type"] == "count" and value["status"] == "present":
                    require(unit == "count" and value["value"] >= 0 and float(value["value"]).is_integer(), "invalid count measurement")
        if name == "raw_news":
            self.raw(record)
        if name == "structured_event":
            require(len({e["event_id"] for e in record["events"]}) == len(record["events"]), "duplicate event ID within extraction")
            no_events = record["extraction_meta"]["coverage"] == "no_events"
            require(no_events == (len(record["events"]) == 0), "coverage contradicts event set")
            require(instant(record["extraction_meta"]["generated_at"]) <= instant(record["recorded_at"]), "extraction generation after record")
            for event in record["events"]:
                require(instant(event["time"]["known_from"]) >= instant(record["document_meta"]["published_at"]), "event predates source publication")
                life = event["lifecycle"]
                if "actual_effective_at" in life:
                    require(point_start(life["actual_effective_at"]) <= instant(event["time"]["known_from"]), "future realization leaked into lifecycle")
                if "resolution" in life:
                    require(instant(life["resolution"]["resolved_at"]) <= instant(event["time"]["known_from"]), "future resolution leaked into lifecycle")
                from .rc1 import validate_event
                validate_event(event, self.root)
                self.provenance(event, event["time"]["known_from"], record["extraction_meta"]["mode"] == "source_grounded")
        elif "evidence" in record:
            self.provenance(record, known(record))

    def provenance(self, container, cutoff, grounded=False):
        evidence = {e["evidence_id"]: e for e in container["evidence"]}
        require(len(evidence) == len(container["evidence"]), "duplicate evidence IDs")
        for e in evidence.values():
            require(instant(e["known_from"]) <= instant(cutoff), "future evidence")
        for node in walk(container):
            if node.get("source_type") in ["observed", "inferred", "enriched", "derived"]:
                if grounded:
                    require(node["source_type"] != "enriched", "source-grounded extraction cannot contain enrichment")
                for eid in node.get("evidence_ids", []):
                    require(eid in evidence, "unresolved local evidence reference")
                    if node["source_type"] in ["observed", "inferred"]:
                        require(evidence[eid]["source_role"] == "supplied_document", "external evidence mislabeled observed/inferred")
                for source in node.get("external_sources", []):
                    require(instant(source["known_from"]) <= instant(cutoff), "future external enrichment")
                    if "recorded_at" in container:
                        require(instant(source["retrieved_at"]) <= instant(container["recorded_at"]), "external source retrieved after record")

    def raw(self, record):
        published = instant(record["published_at_utc"])
        for field, zone in [("published_at_et", "America/New_York"), ("published_at_bjt", "Asia/Shanghai")]:
            timestamp = instant(record[field])
            expected = published.astimezone(ZoneInfo(zone))
            require(timestamp == expected and timestamp.utcoffset() == expected.utcoffset(), "timezone conversion or DST mismatch")
        require(instant(record["first_received_at"]) >= published, "received before publication")
        require(instant(record["retrieved_at_utc"]) >= instant(record["first_received_at"]), "retrieval before first receipt")
        require(instant(record["availability"]["known_from"]) >= published, "raw knowledge precedes publication")
        require(instant(record["availability"]["available_at"]) >= instant(record["retrieved_at_utc"]), "raw available before retrieval")
        labels = record["market_day_labels"]
        require(len({x["market"] for x in labels}) == len(labels), "duplicate market-day labels")
        for label in labels:
            require(label["local_date"] == published.astimezone(ZoneInfo(label["timezone"])).date().isoformat(), "market label is not publication local date")
            require(label["timezone"] == self.vocab[record["registry_versions"]["vocabulary"]]["markets"][label["market"]], "market timezone mismatch")
        basis = record["content_hash"]["basis"].removesuffix("_utf8")
        require(basis in record, "hash basis content absent")
        require(hashlib.sha256(record[basis].encode("utf-8")).hexdigest() == record["content_hash"]["value"], "content hash mismatch")
        if record["collection_metadata"]["collection_phase"] == "frozen_historical":
            require("2020-01-01" <= published.date().isoformat() <= "2026-09-01", "publication outside frozen historical range")


def validate_bundle(records, calendars=None, suite=None):
    try:
        return _validate_bundle(records, calendars, suite)
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        if isinstance(exc, ContractError): raise
        raise ContractError('invalid bundle reference or value: ' + str(exc)) from exc


def _validate_bundle(records, calendars=None, suite=None):
    """Validate a closed collection; raises ContractError on first semantic failure.

    calendars maps (calendar_id, calendar_version) to ordered ISO session dates.
    Required when realized labels are present; never infer weekdays as sessions.
    """
    suite = suite or SchemaSuite()
    records = list(records); calendars = calendars or {}
    from .rc1 import validate_actions
    # Structural pass before cross-record semantic access.
    for kind, record in records: suite.validate(kind, record)
    index = {}
    for kind, record in records:
        suite.validate(kind, record)
        suite.semantic(kind, record)
        require(record["record_id"] not in index, "duplicate immutable record ID")
        index[record["record_id"]] = (kind, record)

    validate_actions(records)
    successors = {}
    for other_kind, other in records:
        if other.get("supersedes_record_id"):
            successors.setdefault((other_kind, other["supersedes_record_id"]), []).append(other)
    resolved_actions = {r['economic_action_id'] for k,r in records if k=='economic_action' and r['identity_status']=='resolved'}

    def resolve(reference, kind=None):
        require(reference["record_id"] in index, "unresolved record reference: " + reference["record_id"])
        actual_kind, target = index[reference["record_id"]]
        if kind:
            require(actual_kind == kind, "reference targets wrong schema")
        for key, value in reference.items():
            if key.endswith("_id") and key != "record_id":
                if key == "event_id":
                    require(actual_kind == "structured_event", "event reference targets wrong schema")
                    require(any(e["event_id"] == value for e in target["events"]), "event ID/record mismatch")
                else:
                    require(target.get(key) == value, "stable ID/record mismatch: " + key)
        return target

    def event_ref(reference):
        record = resolve(reference, "structured_event")
        return next(e for e in record["events"] if e["event_id"] == reference["event_id"]), record

    def pit(record, decision):
        require(as_of_time(record, decision["availability_mode"]) < instant(decision["decision_cutoff"]), "future information at decision cutoff")

    def economically_active(record, decision):
        temporal = record["temporal"]
        cutoff = instant(decision["decision_cutoff"])
        require(temporal["valid_from"] is None or point_start(temporal["valid_from"]) < cutoff, "relationship or security not economically effective")
        require(temporal["valid_to"] is None or cutoff < point_start(temporal["valid_to"]), "relationship or security expired")

    def snapshot_set(record):
        output = {}
        for kind, reference in record["snapshots"].items():
            snap = resolve(reference, "snapshot")
            require(snap["kind"] == kind and snap["snapshot_version"] == reference["snapshot_version"], "snapshot kind/version mismatch")
            require(snap["status"] == "frozen", "research reference to unfrozen snapshot")
            require(snap["availability_mode"] == record["decision"]["availability_mode"], "snapshot availability mode mismatch")
            require(instant(snap["knowledge_cutoff"]) < instant(record["decision"]["decision_cutoff"]), "snapshot after decision cutoff")
            if record["decision"]["availability_mode"] == "operational_replay":
                require(instant(snap["recorded_at"]) < instant(record["decision"]["decision_cutoff"]), "operational snapshot not yet created")
            output[kind] = {rid: index[rid][1] for rid in snap["members"]}
        entity_ids = {e["entity_id"] for e in output["entity"].values()}
        for relationship in output.get("relationship", {}).values():
            require({relationship["source_entity_id"], relationship["target_entity_id"]} <= entity_ids, "graph snapshot endpoints absent from entity snapshot")
        return output

    def check_feature(feature, decision):
        factor = resolve(feature["factor"], "factor_definition")
        key = "known_from" if decision["availability_mode"] == "public_information_replay" else "available_at"
        require(instant(feature[key]) < instant(decision["decision_cutoff"]), "future feature value")
        if factor["normalization_policy"]["method"] == "training_fitted":
            require(instant(factor["normalization_policy"]["fit_cutoff"]) < instant(decision["decision_cutoff"]), "future fitted normalization")
        for rid in feature["lineage_record_ids"]:
            dependency = resolve({"record_id": rid})
            require(index[rid][0] != "quant_dataset", "feature lineage cannot depend on label-bearing dataset")
            pit(dependency, decision)
            require(instant(known(dependency)) <= instant(feature["known_from"]), "feature knowledge predates input")
            require(instant(available(dependency)) <= instant(feature["available_at"]), "feature availability predates input")
        for source in feature.get("input_artifacts", []):
            require(instant(source[key]) < instant(decision["decision_cutoff"]), "future market input artifact")
            require(instant(source["known_from"]) <= instant(feature["known_from"]), "feature knowledge predates artifact")
            require(instant(source["available_at"]) <= instant(feature["available_at"]), "feature availability predates artifact")
        if factor["factor_type"] in ["learned_impact", "latent_representation"]:
            require("generated_by" in feature, "model-generated feature missing model provenance")
            require(feature["generated_by"]["model_type"] != "rule", "learned feature attributed to rule")
        if "generated_by" in feature:
            model = feature["generated_by"]
            require("training_cutoff" in model and instant(model["training_cutoff"]) < instant(decision["decision_cutoff"]), "feature model fitted on future data")
            require(model["prediction_protocol"] == "out_of_sample", "research learned feature must be out of sample")
        return factor

    # Resolve typed references anywhere, including nested evidence and model lineage.
    expected_kinds = {"document_id": "raw_news", "entity_id": "entity", "relationship_id": "relationship", "security_id": "security_mapping",
        "event_cluster_id": "event_cluster", "factor_id": "factor_definition", "snapshot_id": "snapshot", "event_asset_id": "event_asset", "impact_id": "impact_output", "context_id": "market_context"}
    for kind, record in records:
        for node in walk(record):
            if node is not record and "record_id" in node:
                fields = [key for key in node if key.endswith("_id") and key != "record_id"]
                resolve(node, expected_kinds.get(fields[0]) if fields else None)
            if "evidence_id" in node and "document" in node:
                raw = resolve(node["document"], "raw_news")
                require(instant(node["known_from"]) >= instant(known(raw)), "evidence predates raw knowledge")
                require(node["content_sha256"] == raw["content_hash"]["value"], "evidence hash differs from source")
        if "supersedes_record_id" in record:
            old = resolve({"record_id": record["supersedes_record_id"]}, kind)
            require(instant(old["recorded_at"]) < instant(record["recorded_at"]), "revision must append after predecessor")
            require(instant(known(old)) <= instant(known(record)), "revision moves knowledge backward")
            for key in ["document_id", "entity_id", "relationship_id", "mapping_id", "exposure_id", "event_cluster_id"]:
                if key in record:
                    require(old[key] == record[key], "revision changes stable identity")
        if kind == "structured_event":
            raw = resolve(record["source_document"], "raw_news")
            require(record["document_id"] == raw["document_id"], "extraction document mismatch")
            meta = record["document_meta"]
            for a, b in [("published_at", "published_at_utc"), ("source", "source"), ("language", "language"), ("title", "headline"), ("market_day_labels", "market_day_labels")]:
                require(meta[a] == raw[b], "document metadata drift: " + a)
            for event in record["events"]:
                require(instant(event["time"]["available_at"]) >= instant(available(raw)), "event available before raw source")
                for evidence in event["evidence"]:
                    if evidence["source_role"] == "supplied_document":
                        require(evidence["document"] == record["source_document"], "supplied evidence references different document")
                if "previous_event" in event["lifecycle"]:
                    previous, _ = event_ref(event["lifecycle"]["previous_event"])
                    require(previous["event_id"] != event["event_id"], "lifecycle predecessor is self")
                    require(previous.get("event_episode_id") == event.get("event_episode_id") and "event_episode_id" in event, "lifecycle predecessor in different episode")
                    require(previous["lifecycle"]["stage"] == event["lifecycle"]["previous_stage"], "previous stage mismatch")
                    require(instant(previous["time"]["known_from"]) <= instant(event["time"]["known_from"]), "future lifecycle predecessor")
        if kind == "snapshot":
            require(record["members_sha256"] == canonical_hash(sorted(record["members"])), "snapshot member hash mismatch")
            require(instant(record["knowledge_cutoff"]) < instant(record["first_decision_cutoff"]), "snapshot not before first decision")
            if record["mode"] == "quarterly_historical":
                first = instant(record["first_decision_cutoff"])
                require(record["quarter"] == f"{first.year}Q{(first.month-1)//3+1}", "snapshot first decision outside quarter")
            stable_ids = set()
            id_field = {"entity": "entity_id", "relationship": "relationship_id", "security_mapping": "mapping_id", "exposure": "exposure_id"}[record["kind"]]
            for rid in record["members"]:
                member = resolve({"record_id": rid}, record["kind"])
                require(as_of_time(member, record["availability_mode"]) <= instant(record["knowledge_cutoff"]), "snapshot contains future knowledge")
                require(member[id_field] not in stable_ids, "multiple states of same identity in snapshot")
                stable_ids.add(member[id_field])
                for other in successors.get((record["kind"], rid), []):
                    require(as_of_time(other, record["availability_mode"]) > instant(record["knowledge_cutoff"]), "snapshot selects superseded state")
        if kind == "event_cluster":
            require(len({canonical_hash(m["event"]) for m in record["members"]}) == len(record["members"]), "duplicate cluster membership")
            require(record["canonical_event"] in [m["event"] for m in record["members"]], "canonical event outside cluster")
            reports = record["reports"]
            require(len({r["report_id"] for r in reports}) == len(reports), "duplicate report identity")
            actions = {m["action_id"] for m in record["members"]}
            expected = {"report_count": len(reports), "unique_outlet_count": len({r["outlet_id"] for r in reports}),
                        "provenance_root_count": len({r["provenance_root_id"] for r in reports}), "independent_action_count": len(actions & resolved_actions)}
            require(record["counts"] == expected, "cluster counts conflate reports, roots or actions")
            if record["cluster_kind"] == "same_action":
                require(len(actions) == 1, "same-action cluster has independent actions")
            require(instant(record["first_observed_at"]) == min(instant(r["observed_at"]) for r in reports), "cluster first-observed mismatch")
            require(instant(record["last_observed_at"]) == max(instant(r["observed_at"]) for r in reports), "cluster last-observed mismatch")
            for report in reports:
                require(instant(report["observed_at"]) <= instant(known(record)), "cluster includes future report")
                raw_report = resolve(report["document"], "raw_news")
                require(report["outlet_id"] == raw_report["source"], "report outlet differs from raw source")
                require(instant(report["observed_at"]) >= instant(known(raw_report)), "report observed before source")
                member_ids = {m["event"]["event_id"] for m in record["members"]}
                require(set(report["event_ids"]) <= member_ids, "report cites nonmember event")
            for member in record["members"]:
                event, source = event_ref(member["event"])
                require(instant(event["time"]["known_from"]) <= instant(known(record)), "cluster includes future event")
                require(any(source["source_document"] == r["document"] and event["event_id"] in r["event_ids"] for r in reports), "cluster member missing report provenance")
        if kind in ["event_asset", "impact_output"] or (kind == "quant_dataset" and record["record_type"] == "row"):
            decision = record["decision"]
            require(instant(decision["decision_cutoff"]).astimezone(ZoneInfo(decision["timezone"])).date().isoformat() == decision["decision_date"], "cutoff not on decision local date")
            if decision["decision_cutoff_version"] == "local-eod-v1":
                require(instant(decision["decision_cutoff"]).astimezone(ZoneInfo(decision["timezone"])).strftime("%H:%M:%S.%f") == "23:59:59.999999", "local-eod-v1 requires end-of-day cutoff")
            snapshots = snapshot_set(record)
            security = resolve(decision["security"], "security_mapping")
            require(security["record_id"] in snapshots["security_mapping"], "security mapping not in pinned snapshot")
            require(security["status"] == "active", "inactive security mapping")
            economically_active(security, decision)
            if kind == "event_asset":
                event, source = event_ref(record["event"]); pit(source, decision)
                key = "known_from" if decision["availability_mode"] == "public_information_replay" else "available_at"
                require(instant(event["time"][key]) < instant(decision["decision_cutoff"]), "future event state")
                require(record["target_entity_id"] == security["entity_id"], "link target differs from security issuer")
                roles = {"direct_entity": "direct", "entity_hierarchy": "direct", "one_hop_supplier": "upstream", "one_hop_customer": "downstream",
                    "one_hop_competitor": "competitor", "industry_scope": "industry", "macro_exposure": "macro", "regulatory_exposure": "regulatory"}
                if record["linkage_method"] in roles:
                    require(record["event_role"] == roles[record["linkage_method"]], "event role contradicts link rule")
                entity_ids = {e["entity_id"] for e in snapshots["entity"].values()}
                require({record["origin_entity_id"], record["target_entity_id"]} <= entity_ids, "link entity absent from snapshot")
                require(record["origin_entity_id"] in {p.get("entity_id") for p in event["participants"]}, "link origin is not event participant")
                require(len(record.get("graph_path", [])) == record.get("graph_distance", 0) <= record.get("max_graph_distance", 0), "graph distance mismatch")
                cursor = record["origin_entity_id"]
                for edge in record.get("graph_path", []):
                    relation = resolve(edge["relationship"], "relationship")
                    require(relation["record_id"] in snapshots["relationship"], "edge not in relationship snapshot")
                    require(relation["status"] == "active", "inactive graph edge")
                    economically_active(relation, decision)
                    pair = (relation["source_entity_id"], relation["target_entity_id"])
                    if edge["traversal"] == "reverse": pair = pair[::-1]
                    require(pair == (edge["from_entity_id"], edge["to_entity_id"]), "graph traversal direction mismatch")
                    require(cursor == pair[0], "disconnected graph path")
                    units = relation["scope"].get("business_unit_ids", [])
                    require(not units or record["origin_entity_id"] in units, "business-unit scope contamination")
                    cursor = pair[1]
                if record.get("graph_path", []) or record["linkage_method"] == "direct_entity":
                    require(cursor == record["target_entity_id"], "path does not reach target")
                if record["linkage_method"].startswith("one_hop_"):
                    require(record.get("graph_distance", 0) == 1, "one-hop rule requires one edge")
                    relation = resolve(record.get("graph_path", [])[0]["relationship"], "relationship")
                    oriented = (relation["source_entity_id"], relation["target_entity_id"])
                    relation_type = relation["relationship_type"]
                    if relation_type == "customer_of":
                        oriented = oriented[::-1]
                        relation_type = "supplier_of"
                    if record["linkage_method"] == "one_hop_supplier":
                        require(relation_type == "supplier_of" and oriented == (record["origin_entity_id"], record["target_entity_id"]), "supplier link direction mismatch")
                    if record["linkage_method"] == "one_hop_customer":
                        require(relation_type == "supplier_of" and oriented == (record["target_entity_id"], record["origin_entity_id"]), "customer link direction mismatch")
                    if record["linkage_method"] == "one_hop_competitor":
                        require(relation_type == "competitor_of", "competitor link type mismatch")
                from .rc1 import validate_link
                validate_link(record, event, snapshots, suite.root)
                pit(record, decision)
            elif kind == "impact_output":
                for link_ref in record["event_assets"]:
                    linked = resolve(link_ref, "event_asset")
                    require(linked["decision"] == decision and linked["snapshots"] == record["snapshots"], "impact uses different stock-day or snapshots")
                    pit(linked, decision)
                for cluster_ref in record["event_clusters"]:
                    pit(resolve(cluster_ref, "event_cluster"), decision)
                for section, factor_type in [("semantic_measurements", "event_semantic"), ("information_state", "event_information")]:
                    seen = set()
                    for feature in record[section]:
                        factor = check_feature(feature, decision)
                        require(factor["factor_type"] == factor_type, "impact feature in wrong semantic section")
                        require(factor["factor_id"] not in seen, "duplicate feature")
                        seen.add(factor["factor_id"])
                if record["learned_predictions"] is not None:
                    require(instant(record["model"]["training_cutoff"]) < instant(decision["decision_cutoff"]), "future model training")
                    target = record["target_definition"]
                    require(len({p["horizon_sessions"] for p in record["learned_predictions"]}) == len(record["learned_predictions"]), "duplicate prediction horizon")
                    for pred in record["learned_predictions"]:
                        require((pred["target_id"], pred["target_version"]) == (target["target_id"], target["target_version"]), "prediction target mismatch")
                        require(pred["horizon_sessions"] in target["horizons"], "unsupported target horizon")
                        require(pred["unit"] == {"code": "ratio"}, "return prediction must use ratio unit")
            else:
                manifest = resolve({"record_id": record["manifest_record_id"]}, "quant_dataset")
                require(manifest["record_type"] == "manifest", "row references another row")
                require((record["dataset_id"], record["dataset_version"]) == (manifest["dataset_id"], manifest["dataset_version"]), "dataset version mismatch")
                policy = manifest["decision_cutoff_policy"]
                require(decision["decision_cutoff_version"] == policy["version"] and decision["availability_mode"] == policy["availability_mode"], "decision policy mismatch")
                require(manifest["dataset_period"]["start"] <= decision["decision_date"] <= manifest["dataset_period"]["end"], "row outside dataset period")
                expected = {canonical_hash(f) for f in manifest["feature_definitions"]}
                actual = [canonical_hash(f["factor"]) for f in record["features"]]
                require(set(actual) == expected and len(actual) == len(expected), "row feature layout differs from manifest; encode missing cells explicitly")
                for feature in record["features"]: check_feature(feature, decision)
                for impact_ref in record["impact_outputs"]:
                    impact = resolve(impact_ref, "impact_output")
                    require(impact["decision"] == decision and impact["snapshots"] == record["snapshots"], "row impact stock-day mismatch")
                    pit(impact, decision)
                    row_features = {canonical_hash(f["factor"]): f for f in record["features"]}
                    for feature in impact["semantic_measurements"] + impact["information_state"]:
                        require(row_features.get(canonical_hash(feature["factor"])) == feature, "row changes impact measurement")
                require(any(s["start"] <= decision["decision_date"] <= s["end"] for s in manifest["splits"]), "row not in chronological split")
                validate_labels(record, manifest, calendars)
        if kind == "quant_dataset" and record["record_type"] == "manifest":
            require(record["content_sha256"] == canonical_hash(record["row_shards"]), "dataset shard-list hash mismatch")
            splits = record["splits"]
            require(len({s["name"] for s in splits}) == len(splits), "duplicate split")
            require([s["name"] for s in splits] == sorted([s["name"] for s in splits], key=["train", "validation", "test"].index), "split roles are not chronological")
            for i, split in enumerate(splits):
                require(record["dataset_period"]["start"] <= split["start"] <= split["end"] <= record["dataset_period"]["end"], "invalid split interval")
                if i: require(splits[i-1]["end"] < split["start"], "overlapping or shuffled splits")
            train = next((s for s in splits if s["name"] == "train"), None)
            if train:
                require(record["preprocessing"]["fit_cutoff"][:10] <= train["end"], "preprocessing fitted past training split")

    # Snapshot-local hierarchy, graph endpoints, and cycle detection.
    all_entities = {r["entity_id"] for k, r in records if k == "entity"}
    for kind, record in records:
        if kind == "relationship":
            require({record["source_entity_id"], record["target_entity_id"]} <= all_entities, "relationship endpoint missing")
            require(record["source_entity_id"] != record["target_entity_id"], "self relationship")
        if kind == "snapshot" and record["kind"] == "entity":
            entities = {index[rid][1]["entity_id"]: index[rid][1] for rid in record["members"]}
            def visit(eid, path):
                require(eid in entities, "parent missing from snapshot")
                require(eid not in path, "entity hierarchy cycle")
                for parent in entities[eid]["parent_entity_ids"]: visit(parent, path | {eid})
            for eid in entities: visit(eid, set())
    return {"records": len(records), "schemas": len(suite.schemas), "status": "passed"}


def validate_labels(row, manifest, calendars):
    labels = row["labels"]; target = manifest["target_definition"]
    require(len({l["horizon_sessions"] for l in labels}) == len(labels), "duplicate label horizon")
    require(set(l["horizon_sessions"] for l in labels) <= set(target["horizons"]), "label horizon outside experiment configuration")
    calendar_key = (row["decision"]["calendar_id"], row["decision"]["calendar_version"])
    if any(label["measurement"]["status"] == "present" for label in labels):
        require(calendar_key in calendars, "realized labels require a versioned session calendar")
        sessions = calendars[calendar_key]
        require(sessions == sorted(set(sessions)), "calendar sessions not unique and ordered")
        require(row["decision"]["decision_date"] in sessions, "decision date is not a session")
        t = sessions.index(row["decision"]["decision_date"])
    for label in labels:
        if label["measurement"]["status"] == "missing": continue
        exit_offset = t + 1 + label["horizon_sessions"]
        require(exit_offset < len(sessions), "calendar does not cover label horizon")
        require(label["entry_session"] == sessions[t+1] and label["exit_session"] == sessions[exit_offset], "return offsets are not t+1 and t+1+h trading sessions")
        require(instant(label["observed_at"]) > instant(row["decision"]["decision_cutoff"]), "realized label must be future-only")
        require(instant(label["observed_at"]).astimezone(ZoneInfo(row["decision"]["timezone"])).date().isoformat() >= label["exit_session"], "label observed before exit")
        expected = label["exit_close"] / label["entry_close"] - 1
        if target["mode"] in ["market_adjusted_return", "industry_adjusted_return"]:
            require("benchmark_return" in label, "adjusted label missing benchmark")
            expected -= label["benchmark_return"]
        if target["mode"] == "quant_residual":
            require("residual_prediction" in label and "residual_model" in label, "residual label missing OOS baseline")
            require(label["residual_model"] == target["residual_baseline"], "residual label baseline differs from target")
            require(label["residual_model"]["prediction_protocol"] == "out_of_sample", "residual baseline not out of sample")
            require(instant(label["residual_model"]["training_cutoff"]) < instant(row["decision"]["decision_cutoff"]), "future residual baseline fit")
            expected -= label["residual_prediction"]
        require(math.isclose(label["measurement"]["value"], expected, rel_tol=1e-9, abs_tol=1e-12), "return label formula mismatch")


def load_examples(root=ROOT):
    root = resolve_contract_root(root)
    manifest = json.loads((root / "examples/manifest.json").read_text(encoding="utf-8"))
    records = [(item["schema"], json.loads((root / "examples" / item["path"]).read_text(encoding="utf-8"))) for item in manifest["valid"]]
    calendar = json.loads((root / "examples/calendar_fixture.json").read_text(encoding="utf-8"))
    return records, {(calendar["calendar_id"], calendar["calendar_version"]): calendar["sessions"]}


def validate_initial_factor_pool(factors, suite=None):
    """Library-wide market-only/window-share check; ~100 is a planning target."""
    suite = suite or SchemaSuite()
    factors = list(factors)
    require(bool(factors), "empty initial factor pool")
    seen = set()
    for factor in factors:
        suite.validate("factor_definition", factor)
        suite.semantic("factor_definition", factor)
        require(factor["factor_type"] == "traditional", "initial pool must be traditional")
        require(factor["factor_id"] not in seen, "duplicate factor in initial pool")
        seen.add(factor["factor_id"])
    window_count = sum(f["lookback"]["window_derived"] for f in factors)
    require(window_count * 10 <= len(factors) * 3, "initial window-derived share exceeds 30 percent")
    return {"factor_count": len(factors), "window_derived_count": window_count, "planned_factor_count": 100}


if __name__ == "__main__":
    from .check import main
    try: main()
    except (ValueError, OSError) as exc:
        print(json.dumps({'status':'failed','error':str(exc)}))
        raise SystemExit(1)
