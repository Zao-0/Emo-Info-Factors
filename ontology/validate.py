"""Validate the ontology registry release and concrete interchange bundles offline."""
from workspace_paths import workspace_path
import argparse
import hashlib
import json
from datetime import datetime
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

from workspace_paths import ONTOLOGY_ROOT, PROJECT_ROOT, CONTRACT_ROOT

ROOT = ONTOLOGY_ROOT
PROJECT = PROJECT_ROOT


class OntologyError(ValueError):
    pass


def check(condition, message):
    if not condition: raise OntologyError(message)


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def instant(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def start(point):
    value = point["value"]
    if point["precision"] == "year": value += "-01-01"
    if point["precision"] == "month": value += "-01"
    if "T" not in value: value += "T00:00:00Z"
    return instant(value)


def walk(value):
    if isinstance(value, dict):
        yield value
        for item in value.values(): yield from walk(item)
    elif isinstance(value, list):
        for item in value: yield from walk(item)


class Ontology:
    def __init__(self, root=ROOT):
        self.root = Path(root)
        storage_root = self.root.parents[1]
        self.contract_root = storage_root
        schemas = [json.loads(p.read_text(encoding="utf-8")) for folder in [storage_root / "schemas", self.root / "schemas"] for p in folder.glob("*.schema.json")]
        self.resolver = Registry().with_resources((s["$id"], Resource.from_contents(s)) for s in schemas)
        self.schemas = {s["$id"].rsplit("/", 1)[1]: s for s in schemas if "/ontology/" in s["$id"]}
        for schema in schemas:
            Draft202012Validator.check_schema(schema)
            for node in walk(schema):
                if "$ref" in node: self.resolver.resolver(schema["$id"]).lookup(node["$ref"])
        self.registries = {p.name.removesuffix("_v1.json"): json.loads(p.read_text(encoding="utf-8")) for p in (self.root / "registries").glob("*_v1.json")}
        self.validate_registries()

    def structural(self, schema_name, record):
        try: json.dumps(record, allow_nan=False)
        except ValueError as exc: raise OntologyError("nonfinite number") from exc
        schema = self.schemas[schema_name + ".schema.json"]
        validator = Draft202012Validator(schema, registry=self.resolver, format_checker=FormatChecker())
        errors = list(validator.iter_errors(record))
        check(not errors, "schema: " + "; ".join(f"{list(e.absolute_path)} {e.message}" for e in errors[:2]))

    def validate_registries(self):
        id_fields = {"economic_directions": "direction_id", "semantic_channels": "channel_id", "event_taxonomy": "event_type", "taxonomy_channel_mappings": "rule_id",
            "relationship_types": "relationship_type", "linkage_methods": "linkage_method", "concepts": "concept"}
        check(set(self.registries) == set(id_fields), "missing registry")
        indexed = {}
        for name, data in self.registries.items():
            self.structural("registry", data)
            check(data["registry_id"] == name, "registry filename/id mismatch")
            indexed[name] = {entry[id_fields[name]]: entry for entry in data["entries"]}
            check(len(indexed[name]) == len(data["entries"]), "duplicate registry identifier")
        self.channels = indexed["semantic_channels"]
        self.types = indexed["event_taxonomy"]
        self.directions = indexed["economic_directions"]
        self.relations = indexed["relationship_types"]
        self.methods = indexed["linkage_methods"]
        self.mappings = indexed["taxonomy_channel_mappings"]
        check(set(self.directions) == {"increase", "decrease", "unchanged", "mixed", "unknown", "not_applicable"}, "direction vocabulary changed")
        for channel in self.channels.values():
            structural = channel["direction_mode"] == "structural"
            check(channel["direction_mode"] in ["scalar", "ordinal", "structural"], "unknown channel mode")
            check(structural == (channel["positive_axis_definition"] is None), "channel axis missing or invalid")
            check(channel["whether_direction_is_applicable"] != structural, "direction applicability mismatch")
            expected = {"not_applicable"} if structural else set(self.directions) - {"not_applicable"}
            check(set(channel["allowed_directions"]) == expected, "channel directions mismatch")
            check(set(channel["related_channels"]) <= set(self.channels), "unresolved related channel")
            check(set(channel["typical_event_mappings"]) <= set(self.mappings), "unresolved channel mapping")
        seen_subtypes = set()
        for typ in self.types.values():
            for subtype in typ["subtypes"]:
                check(subtype["event_subtype"] not in seen_subtypes, "ambiguous subtype identity")
                seen_subtypes.add(subtype["event_subtype"])
        for mapping in self.mappings.values():
            check(mapping["event_type"] in self.types and mapping["channel_id"] in self.channels, "mapping endpoint absent")
            check(set(mapping["event_subtypes"]) <= {s["event_subtype"] for s in self.types[mapping["event_type"]]["subtypes"]}, "mapping subtype mismatch")
            check(mapping["default_emission"] is False, "taxonomy cannot automatically emit economic effects")
            check(mapping["measurement_mapping"]["copy_magnitude_to_other_channel"] is False, "cross-channel magnitude copying")
        for typ in self.types.values():
            for subtype in typ["subtypes"]:
                check(any(m["event_type"] == typ["event_type"] and subtype["event_subtype"] in m["event_subtypes"] for m in self.mappings.values()), "unmapped taxonomy leaf")
        for relation in self.relations.values():
            check(relation["inverse"] in self.relations, "missing inverse")
            inverse = self.relations[relation["inverse"]]
            check(inverse["inverse"] == relation["relationship_type"], "nonreciprocal inverse")
            check(relation["directed"] == inverse["directed"], "inverse directionality mismatch")
            check(relation["canonical_storage_type"] in self.relations, "missing canonical relation")
            check(relation["return_sign"] is None, "relationship carries expected return sign")
        for family in indexed.values():
            for identifier in family:
                check(not any(token in identifier.split("_") for token in ["bullish", "bearish", "positive", "negative"]), "direction leaked into canonical ID")

    def validate(self, bundle):
        try:
            return self._validate(bundle)
        except (KeyError, TypeError, IndexError, ValueError) as exc:
            if isinstance(exc, OntologyError): raise
            raise OntologyError("invalid bundle reference or value: " + str(exc)) from exc

    def _validate(self, bundle):
        self.structural("ontology_bundle", bundle)
        def index(name, key):
            records = {row[key]: row for row in bundle[name]}
            check(len(records) == len(bundle[name]), "duplicate " + key)
            return records
        evidence = index("evidence", "evidence_id"); entities = index("entities", "entity_id")
        events = index("events", "event_id"); effects = index("effects", "effect_id")
        actions = index("actions", "economic_action_id"); clusters = index("clusters", "event_cluster_id")
        episodes = index("episodes", "event_episode_id"); relations = index("relationships", "relationship_id")
        exposures = index("exposures", "exposure_id"); links = index("links", "link_id")
        snapshots = index("snapshots", "snapshot_id"); securities = index("security_mappings", "security_id")
        records = {}
        for node in walk(bundle):
            if "record_id" in node:
                check(node["record_id"] not in records, "duplicate immutable record ID")
                records[node["record_id"]] = node
            if "known_from" in node and "available_at" in node:
                check(instant(node["known_from"]) <= instant(node["available_at"]), "availability predates knowledge")
            if node.get("valid_to"):
                check(start(node["valid_from"]) < start(node["valid_to"]), "inverted economic interval")

        def evid(ids, owner, role=None):
            for eid in ids:
                check(eid in evidence, "unresolved evidence")
                e = evidence[eid]
                check(instant(e["known_from"]) <= instant(owner["known_from"]), "future evidence")
                check(instant(e["available_at"]) <= instant(owner["available_at"]), "evidence unavailable at processing")
                if role: check(e["source_role"] == role, "external fact mislabeled source observation")

        def provenance(p, owner):
            evid(p["evidence_ids"], owner, "external_source" if p["source_type"] == "enriched" else None)
            for rid in p["dependency_record_ids"]:
                check(rid in records, "unresolved provenance dependency")
                check(instant(records[rid]["known_from"]) <= instant(owner["known_from"]), "future provenance dependency")
                check(instant(records[rid]["available_at"]) <= instant(owner["available_at"]), "provenance dependency not processed")
            if p["source_type"] == "observed":
                evid(p["evidence_ids"], owner, "supplied_document")

        for e in evidence.values():
            check(hashlib.sha256(e["text"].encode()).hexdigest() == e["content_sha256"], "evidence digest mismatch")
            sources = json.loads((self.contract_root/'registries/sources_v1.json').read_text(encoding='utf-8'))['sources']
            check(e['outlet_id'] in sources, 'unregistered evidence outlet')
        for entity in entities.values():
            vocabulary = json.loads((self.contract_root/'registries/vocabulary_v1.json').read_text(encoding='utf-8'))
            check(entity['entity_type'] in vocabulary['entity_types'], 'unregistered entity type')
            check(set(entity["parent_entity_ids"]) <= set(entities), "unknown parent entity")
            check(set(entity["security_ids"]) <= set(securities), "unknown security mapping")
        def visit(eid, stack):
            check(eid not in stack, "hierarchy cycle")
            for parent in entities[eid]["parent_entity_ids"]: visit(parent, stack | {eid})
        for eid in entities: visit(eid, set())
        for security in securities.values(): check(security["entity_id"] in entities, "security issuer absent")
        for relation in relations.values():
            check(relation["relationship_type"] in self.relations, "unknown relationship type")
            check({relation["source_entity_id"], relation["target_entity_id"]} <= set(entities), "relationship endpoint missing")
            check(relation["source_entity_id"] != relation["target_entity_id"], "self relationship")
            rt = self.relations[relation["relationship_type"]]
            check(not rt["canonicalize_by_swapping"], "inverse edge must be canonicalized before storage")
            if not rt["directed"]: check(relation["source_entity_id"] < relation["target_entity_id"], "symmetric edge not canonical")
            provenance(relation["provenance"], relation)
        for exposure in exposures.values():
            check(exposure["entity_id"] in entities, "exposure entity missing")
            check(exposure["driver_channel_id"] in self.channels and exposure["target_channel_id"] in self.channels, "exposure channel absent")
            provenance(exposure["provenance"], exposure)
        measures = {}
        for event in events.values():
            t = event["taxonomy"]
            check(t["event_type"] in self.types, "unknown taxonomy type")
            typ = self.types[t["event_type"]]
            check(t["event_family"] == typ["event_family"] and t["event_subtype"] in {s["event_subtype"] for s in typ["subtypes"]}, "taxonomy hierarchy mismatch")
            check(set(event["actor_entity_ids"] + event["object_entity_ids"] + event["related_entity_ids"]) <= set(entities), "event entity missing")
            check(event["economic_action_id"] in actions, "event action missing")
            check(event['event_id'] in actions[event['economic_action_id']]['event_ids'], 'event absent from action membership')
            evid(event["evidence_ids"], event, "supplied_document")
            check(all(evidence[eid]["document_id"] == event["document_id"] for eid in event["evidence_ids"]), "event source document mismatch")
            for measurement in event["measurements"]:
                check(measurement["measurement_id"] not in measures, "duplicate measurement ID")
                provenance(measurement["provenance"], event)
                for comparison in measurement.get('comparisons', []): provenance(comparison['reference']['provenance'], event)
                evid(measurement["evidence_ids"], event)
                check(set(measurement["evidence_ids"]) == set(measurement["provenance"]["evidence_ids"]), "measurement evidence/provenance mismatch")
                measures[measurement["measurement_id"]] = (measurement, event)
            from schema_validation.measurements import validate_measurements
            validate_measurements(event["measurements"], check)
        for effect in effects.values():
            check(effect["event_id"] in events, "effect event missing")
            event = events[effect["event_id"]]
            check(effect["entity_id"] in entities, "effect entity missing")
            check(effect["channel_id"] in self.channels, "unknown channel")
            channel = self.channels[effect["channel_id"]]; direction = effect["economic_direction"]
            check(direction in channel["allowed_directions"], "direction invalid for channel axis")
            check(instant(event["known_from"]) <= instant(effect["known_from"]), "effect predates event")
            if event["state"] in ["conditional", "planned", "expected"]:
                check(effect["state"] == event["state"], "future realization backfilled into effect")
            p = effect["provenance"]; provenance(p, effect)
            check(p['source_type'] != 'derived', 'mathematical derivation belongs to measurement')
            if direction != 'unknown': check(effect['direction_evidence_status'] == 'supported', 'direction needs supported evidence')
            if effect["perspective"] == "source":
                check(effect["entity_id"] in event["actor_entity_ids"] + event["object_entity_ids"] + event["related_entity_ids"], "source perspective is unrelated entity")
                if p["source_type"] in ["observed", "inferred"]:
                    check(set(p["evidence_ids"]) <= set(event["evidence_ids"]), "source-only interpretation uses outside evidence")
            opposite = {"increase", "decrease"} <= {c["direction"] for c in effect["components"]}
            check(not opposite or direction == "mixed", "material opposing components require mixed even with stable aggregate")
            if effect["channel_id"] in ["supplier_risk", "customer_risk"] and direction == "increase" and event["taxonomy"]["event_type"] == "investigation_action":
                check(event.get("review_trigger") in ["concrete_allegation", "confirmed_violation"], "routine review cannot imply increased risk")
            if direction == "unknown":
                check(effect["direction_basis"] == "no_direction_evidence" and effect["direction_evidence_status"] in ["insufficient", "conflicting_sources"], "unknown direction misused")
            elif direction == "mixed":
                check(effect["direction_basis"] == "opposing_components", "mixed is not uncertainty")
                check({"increase", "decrease"} <= {c["direction"] for c in effect["components"]}, "mixed needs opposite movements")
                check(len({digest(c["scope"]) for c in effect["components"]}) > 1, "conflicting claims at identical scope are not mixed")
                for c in effect["components"]: evid(c["evidence_ids"], effect)
            elif direction == "unchanged":
                check(effect["direction_basis"] == "explicit_stability", "absence cannot imply unchanged")
            elif direction == "not_applicable":
                check(effect["direction_basis"] == "categorical_transition", "structural change has no scalar axis")
            else:
                check(effect["direction_basis"] in ["explicit_change", "rule_inference"], "direction requires change evidence")
            eligible = any(m["event_type"] == event["taxonomy"]["event_type"] and effect["channel_id"] == m["channel_id"] and event["taxonomy"]["event_subtype"] in m["event_subtypes"] for m in self.mappings.values())
            inference_rules = {r["rule_id"]: r for r in self.registries["taxonomy_channel_mappings"]["inference_rules"]}
            if p["source_type"] == "inferred":
                check(p["rule_id"] in self.mappings or p["rule_id"] in inference_rules, "unknown inference rule")
                if p["rule_id"] in self.mappings:
                    m = self.mappings[p["rule_id"]]
                    check(m["channel_id"] == effect["channel_id"] and m["event_type"] == event["taxonomy"]["event_type"] and event["taxonomy"]["event_subtype"] in m["event_subtypes"], "inference mapping mismatch")
                else:
                    check(inference_rules[p["rule_id"]]["to_channel"] == effect["channel_id"], "inference output channel mismatch")
                    eligible = True
                check(bool(p["assumptions"]), "inference needs explicit assumptions")
            check(eligible, "no eligible taxonomy-channel mapping")
            for mr in effect["measurement_refs"]:
                check(mr["measurement_id"] in measures, "measurement reference missing")
                measurement, parent = measures[mr["measurement_id"]]
                check(parent["event_id"] == effect["event_id"], "measurement belongs to different event")
                if mr["role"] == "direct":
                    check(digest(measurement["scope"]) == digest(effect["scope"]), "direct measurement scope mismatch")
                    check(measurement["metric"] in channel["typical_measurements"], "measurement axis does not match channel")
                    if measurement["value_type"] in ["absolute_change", "relative_change"] and direction in ["increase", "decrease", "unchanged"]:
                        expected = "increase" if measurement["value"] > 0 else "decrease" if measurement["value"] < 0 else "unchanged"
                        check(direction == expected, "direction contradicts signed source change")
            if "unsigned_change" in effect:
                magnitude = effect["unsigned_change"]
                check({"measurement_id": magnitude["measurement_id"], "role": "direct"} in effect["measurement_refs"], "magnitude needs direct same-axis measurement")
                measurement, _ = measures[magnitude["measurement_id"]]
                check(measurement["value_type"] in ["absolute_change", "relative_change"], "level is not a change magnitude")
                check(magnitude["value"] == abs(measurement["value"]), "magnitude must preserve absolute source change")
            if effect["perspective"] == "target":
                check(effect["link_id"] in links, "target effect missing link")
                link = links[effect["link_id"]]
                check(link["target_entity_id"] == effect["entity_id"] and link["event_id"] == effect["event_id"], "target effect link mismatch")
                check(p["source_type"] == "inferred" and effect["direction_basis"] in ["rule_inference", "no_direction_evidence", "categorical_transition"], "propagated effect must disclose inference")
                check("unsigned_change" not in effect and all(mr["role"] != "direct" for mr in effect["measurement_refs"]), "cross-entity magnitude transfer forbidden")
                key = "known_from" if link["availability_mode"] == "public_information_replay" else "available_at"
                check(instant(effect[key]) < instant(link["decision_cutoff"]), "target effect contains future information")
                if p["rule_id"] == "infer_input_price_to_cost":
                    candidates = [x for x in exposures.values() if x["record_id"] in link["support_record_ids"] and x["record_id"] in p["dependency_record_ids"] and x["entity_id"] == effect["entity_id"] and x["driver_id"] == link.get("driver_id")]
                    check(any(x["sensitivity"] == "same_direction" and x["exposure_kind"] == "input_commodity" for x in candidates), "input-cost inference lacks matching sensitivity exposure")
                    check(effect["state"] == "conditional", "cost pressure inference is conditional")
        # Deterministic identities exclude mutable amounts, extracted wording and reporting outlets.
        for action in actions.values():
            check(action["identity_fingerprint"] == digest(action["identity"]), "action fingerprint mismatch")
            check(action["economic_action_id"] == "act_" + action["identity_fingerprint"][:24], "action ID does not encode documented identity")
            evid(action["identity_evidence_ids"], action)
            check(set(action["event_ids"]) <= set(events), "action member event missing")
            if action["identity_status"] == "provisional": check(len(action["event_ids"]) == 1, "provisional identity must not deduplicate independent reports")
            for eid in action["event_ids"]:
                event = events[eid]
                check(event["economic_action_id"] == action["economic_action_id"], "action membership mismatch")
                for field in ["actor_entity_ids", "object_entity_ids"]:
                    check(sorted(event[field]) == action["identity"][field], "independent actor/object merged into action")
                check(event["taxonomy"]["event_type"] == action["identity"]["event_type"] and event["taxonomy"]["event_subtype"] == action["identity"]["event_subtype"], "different action mechanisms merged")
                check(action['identity']['scope_key']==json.dumps(event['scope'],sort_keys=True,ensure_ascii=False), 'action scope identity mismatch')
                check(instant(event["known_from"]) <= instant(action["known_from"]), "action contains future member")
        clustered = set()
        for cluster in clusters.values():
            check(cluster["economic_action_id"] in actions, "cluster action missing")
            action = actions[cluster["economic_action_id"]]
            check(cluster["economic_action_id"] not in clustered, "multiple canonical clusters for action")
            clustered.add(cluster["economic_action_id"])
            check(set(cluster["event_ids"]) == set(action["event_ids"]), "cluster must represent one complete action")
            evid(cluster["report_evidence_ids"], cluster)
            ledger = [evidence[eid] for eid in cluster["report_evidence_ids"]]
            check({events[eid]["document_id"] for eid in cluster["event_ids"]} == {e["document_id"] for e in ledger}, "cluster report ledger incomplete")
            expected = {"report_count": len({e["document_id"] for e in ledger}), "unique_outlet_count": len({e["outlet_id"] for e in ledger}),
                "provenance_root_count": len({e["provenance_root_id"] for e in ledger}), "independent_action_count": int(action['identity_status']=='resolved')}
            check(cluster["counts"] == expected, "reports and actions conflated")
        for episode in episodes.values():
            check(set(episode["economic_action_ids"]) <= set(actions), "episode action absent")
            check(episode["independent_action_count"] == sum(actions[aid]['identity_status']=='resolved' for aid in episode['economic_action_ids']), "episode action count mismatch")
            for aid in episode["economic_action_ids"]:
                check(instant(actions[aid]["known_from"]) <= instant(episode["known_from"]), "future action backfilled into episode")
            for edge in episode["transitions"]:
                check({edge["from_action_id"], edge["to_action_id"]} <= set(episode["economic_action_ids"]), "episode edge outside membership")
                check(edge["from_action_id"] != edge["to_action_id"], "self episode transition")
                check(instant(edge["known_from"]) <= instant(episode["known_from"]), "future episode transition")
                evid(edge["evidence_ids"], episode)
        check(clustered == set(actions), "action missing canonical cluster")
        for snap in snapshots.values():
            check(set(snap["member_record_ids"]) <= set(records), "snapshot member missing")
            for rid in snap["member_record_ids"]:
                check(instant(records[rid]["known_from"]) <= instant(snap["known_from"]), "snapshot contains future public information")
        for link in links.values():
            self.validate_link(link, events, entities, relations, exposures, securities, snapshots, records)
        return {"case_id": bundle["case_id"], "events": len(events), "effects": len(effects), "actions": len(actions), "status": "passed"}

    def validate_link(self, link, events, entities, relations, exposures, securities, snapshots, records):
        check(link["linkage_method"] in self.methods, "unknown linkage method")
        method = self.methods[link["linkage_method"]]
        check(link["event_id"] in events and link["target_entity_id"] in entities and link["security_id"] in securities, "link endpoint missing")
        event = events[link["event_id"]]; security = securities[link["security_id"]]
        check(security["entity_id"] == link["target_entity_id"], "link issuer mismatch")
        cutoff = instant(link["decision_cutoff"]); key = "known_from" if link["availability_mode"] == "public_information_replay" else "available_at"
        check(set(link["snapshot_ids"]) <= set(snapshots), "link snapshot missing")
        snaps = [snapshots[sid] for sid in link["snapshot_ids"]]
        check(set(method["required_snapshots"]) <= {s["kind"] for s in snaps}, "required snapshot kind missing")
        members = set().union(*(set(s["member_record_ids"]) for s in snaps))
        for snap in snaps: check(instant(snap[key]) < cutoff, "snapshot not available at decision")
        check(set(link["support_record_ids"]) <= members, "link support not in pinned snapshots")
        check(security["record_id"] in members and entities[link["target_entity_id"]]["record_id"] in members, "issuer or mapping not in snapshots")
        for node in [event, link, security] + [records[rid] for rid in link["support_record_ids"]]:
            check(instant(node[key]) < cutoff, "future link information")
            if "valid_from" in node:
                check(start(node["valid_from"]) < cutoff and (node["valid_to"] is None or cutoff < start(node["valid_to"])), "inactive economic link interval")
        m = link["linkage_method"]
        if m != "relationship_graph": check(not link.get("path"), "non-graph link has artificial corporate edge")
        if m == "direct_entity": check(link["target_entity_id"] in event["actor_entity_ids"] + event["object_entity_ids"] + event["related_entity_ids"], "direct link lacks participant")
        if m == "entity_hierarchy":
            path = link["hierarchy_path"]
            check(len(path) >= 2 and path[0] in event["actor_entity_ids"] + event["object_entity_ids"] + event["related_entity_ids"] and path[-1] == link["target_entity_id"], "invalid hierarchy endpoints")
            for a,b in zip(path, path[1:]):
                check(a in entities and b in entities[a]["parent_entity_ids"], "hierarchy crosses siblings")
                check(entities[a]["record_id"] in members, "hierarchy node not in snapshot")
        if m == "relationship_graph":
            check(0 < len(link["path"]) <= link["max_graph_hops"], "graph hop limit violated")
            cursor = None
            for edge in link["path"]:
                check(edge["relationship_id"] in relations, "missing graph edge")
                relation = relations[edge["relationship_id"]]
                check(relation["record_id"] in link["support_record_ids"], "graph edge not in link provenance")
                check(relation["status"] == "active", "inactive graph relation")
                check({edge["from_entity_id"], edge["to_entity_id"]} == {relation["source_entity_id"], relation["target_entity_id"]}, "graph edge endpoint mismatch")
                check(cursor == edge["from_entity_id"] if cursor else edge["from_entity_id"] in event["actor_entity_ids"] + event["object_entity_ids"] + event["related_entity_ids"], "disconnected graph path")
                check(not relation["scope"]["business_units"] or set(event["scope"]["business_units"]) & set(relation["scope"]["business_units"]), "business-unit scope contamination")
                check(not relation["scope"]["products"] or set(event["scope"]["products"]) & set(relation["scope"]["products"]), "product scope contamination")
                cursor = edge["to_entity_id"]
            check(cursor == link["target_entity_id"], "graph does not reach target")
        if m in ["profile_exposure", "macro_exposure", "regulatory_exposure"]:
            check("driver_id" in link, "exposure link needs driver")
            check(link["driver_id"] in event["driver_ids"], "exposure driver does not match event")
            check("exposure" in {s["kind"] for s in snaps}, "exposure snapshot required")
            candidates = [e for e in exposures.values() if e["record_id"] in link["support_record_ids"] and e["entity_id"] == link["target_entity_id"] and e["driver_id"] == link["driver_id"]]
            check(bool(candidates), "no evidenced exposure for driver")
            if m == "regulatory_exposure":
                check(any(e["exposure_kind"] == "regulatory" and set(e["scope"]["regions"]) & set(event["scope"]["regions"]) for e in candidates), "regulatory jurisdiction mismatch")
        if m == "industry_scope":
            check(link.get("industry_id") in entities[link["target_entity_id"]]["industry_ids"] and link.get("industry_id") in event["industry_ids"], "industry mismatch")
        roles = {"direct_entity": "direct", "entity_hierarchy": "direct", "profile_exposure": "exposure", "industry_scope": "industry", "macro_exposure": "macro", "regulatory_exposure": "regulatory"}
        if m in roles: check(link["event_role"] == roles[m], "link role mismatch")
        if m == "relationship_graph" and len(link["path"]) == 1:
            edge = link["path"][0]; relation = relations[edge["relationship_id"]]
            rt = self.relations[relation["relationship_type"]]
            if edge["from_entity_id"] != relation["source_entity_id"]: rt = self.relations[rt["inverse"]]
            check(link["event_role"] == rt["source_event_role_for_target"], "graph role contradicts direction")


def main():
    parser = argparse.ArgumentParser(description="Validate financial ontology registries and input bundle JSON files")
    parser.add_argument("paths", nargs="*", type=Path)
    args = parser.parse_args()
    if not args.paths:
        from schema_validation.check import main as full_check
        full_check()
        return
    ontology = Ontology()
    paths = args.paths or sorted((workspace_path('examples', root=ROOT)).glob("*.json"))
    check(bool(paths), "no input bundles to validate")
    reports = [ontology.validate(json.loads(p.read_text(encoding="utf-8"))) for p in paths]
    print(json.dumps({"registries": len(ontology.registries), "channels": len(ontology.channels), "event_types": len(ontology.types),
        "event_subtypes": sum(len(t["subtypes"]) for t in ontology.types.values()), "relationship_types": len(ontology.relations),
        "mapping_rules": len(ontology.mappings), "cases": reports, "status": "passed"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try: main()
    except (OntologyError, OSError, json.JSONDecodeError) as exc:
        parser_message = {'status':'failed','error':str(exc)}
        print(json.dumps(parser_message,ensure_ascii=False))
        raise SystemExit(1)
