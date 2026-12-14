"""Schema authoring for the ontology interchange bundle and individual records."""
from .build import save, VERSION

BASE = "https://schemas.finlm.example/ontology/1.0.0-rc1/"
DRAFT = "https://json-schema.org/draft/2020-12/schema"
S = {"type": "string", "minLength": 1}
CODE = {"type": "string", "pattern": "^[a-z][a-z0-9_]+$"}
TIME = {"type": "string", "format": "date-time", "pattern": "Z$"}
HASH = {"type": "string", "pattern": "^[a-f0-9]{64}$"}


def obj(p, required=None, **kwargs):
    return {"type": "object", "properties": p, "required": list(p) if required is None else required, "additionalProperties": False, **kwargs}


def array(item, n=0, unique=False):
    return {"type": "array", "items": item, "minItems": n, **({"uniqueItems": True} if unique else {})}


def enum(*items):
    return {"enum": list(items)}


def ref(name):
    return {"$ref": "ontology_bundle.schema.json#/$defs/" + name}


def common(name):
    return {"$ref": "https://schemas.finlm.example/1.0.0-rc1/common.schema.json#/$defs/" + name}


def identifier(prefix):
    return {"type": "string", "pattern": "^" + prefix + "_[a-z0-9][a-z0-9_-]{2,95}$"}


def timed(fields):
    return obj({"record_id": identifier("rec"), "known_from": TIME, "available_at": TIME, **fields})


def generate():
    defs = {}
    defs["scope"] = obj({"entity_ids": array(identifier("ent"), unique=True), "products": array(S, unique=True), "regions": array(S, unique=True),
        "business_units": array(identifier("ent"), unique=True), "segments": array(S, unique=True), "metric_basis": S, "period": S})
    defs["taxonomy"] = obj({"event_family": CODE, "event_type": CODE, "event_subtype": CODE})
    defs["provenance"] = obj({"source_type": enum("observed", "inferred", "enriched", "derived"), "evidence_ids": array(identifier("evd"), 1, True),
        "derivation": common("derivation"), "rule_id": CODE, "assumptions": array(S), "dependency_record_ids": array(identifier("rec"), unique=True)},
        ["source_type", "evidence_ids", "assumptions", "dependency_record_ids"],
        allOf=[{"if": {"properties": {"source_type": {"const": "inferred"}}}, "then": {"required": ["rule_id"]}}, {"if": {"properties": {"source_type": {"const": "derived"}}}, "then": {"required": ["derivation"]}, "else": {"not": {"required": ["derivation"]}}}])
    defs["evidence"] = timed({"evidence_id": identifier("evd"), "document_id": identifier("doc"), "outlet_id": CODE,
        "provenance_root_id": identifier("root"), "source_role": enum("supplied_document", "external_source"), "source_version": S,
        "source_reference": S, "text": S, "content_sha256": HASH})
    defs["measurement"] = obj({"measurement_id": identifier("msr"), "metric": CODE, "value": {"type": ["number", "string"]},
        "unit": common("unit"), "value_type": enum("level", "absolute_change", "relative_change", "share", "count", "ratio", "categorical"),
        "scope": ref("scope"), "period": common('period'), "evidence_ids": array(identifier("evd"), 1, True), "provenance": ref("provenance"), "comparisons": array(ref("comparison")),
        "reference_period_type": enum("prior_period", "prior_year_same_period", "previous_quarter", "explicit_other_reference")},
        ["measurement_id", "metric", "value", "unit", "value_type", "scope", "period", "evidence_ids", "provenance"],
        allOf=[{"if": {"properties": {"value_type": {"const": "categorical"}}}, "then": {"properties": {"value": S}}, "else": {"properties": {"value": {"type": "number"}}}}])
    defs["comparison"] = obj({"comparison_type": enum("prior_period", "prior_year_same_period", "previous_quarter", "consensus", "company_guidance", "analyst_estimate", "policy_target", "explicit_other_reference"),
        "reference": obj({"measurement_id": identifier("msr"), "value": {"type":"number"}, "unit": common("unit"), "period": common("period"), "provenance": ref("provenance")}, ["value","unit","period","provenance"]),
        "difference": obj({"measurement_id": identifier("msr"), "value": {"type":"number"}, "unit": common("unit"), "difference_type": enum("absolute","relative")})}, ["comparison_type","reference"])
    defs["event"] = timed({"event_id": identifier("evt"), "document_id": identifier("doc"), "taxonomy": ref("taxonomy"),
        "related_entity_ids": array(identifier("ent"), unique=True), "review_trigger": enum("routine_policy", "concrete_allegation", "confirmed_violation", "remediation", "resolution"),
        "driver_ids": array(S, unique=True), "industry_ids": array(CODE, unique=True),
        "actor_entity_ids": array(identifier("ent"), 1, True), "object_entity_ids": array(identifier("ent"), unique=True), "scope": ref("scope"),
        "statement": S, "assertion_status": enum("reported_fact", "allegation", "expectation", "denial"),
        "lifecycle_stage": CODE, "state": enum("actual", "planned", "conditional", "expected"),
        "economic_action_id": identifier("act"), "measurements": array(ref("measurement")), "evidence_ids": array(identifier("evd"), 1, True)})
    defs["event"]["required"].remove("review_trigger")
    defs["effect"] = timed({"effect_id": identifier("eff"), "event_id": identifier("evt"), "channel_id": CODE,
        "economic_direction": CODE, "direction_basis": enum("explicit_change", "explicit_stability", "opposing_components", "no_direction_evidence", "categorical_transition", "rule_inference"),
        "direction_evidence_status": enum("supported", "insufficient", "conflicting_sources"),
        "perspective": enum("source", "target"), "entity_id": identifier("ent"), "scope": ref("scope"), "state": enum("actual", "planned", "conditional", "expected"),
        "measurement_refs": array(obj({"measurement_id": identifier("msr"), "role": enum("direct", "proxy", "context")})),
        "unsigned_change": obj({"value": {"type": "number", "minimum": 0}, "measurement_id": identifier("msr")}),
        "components": array(obj({"direction": enum("increase", "decrease", "unchanged"), "scope": ref("scope"), "evidence_ids": array(identifier("evd"), 1, True)})),
        "provenance": ref("provenance"), "link_id": identifier("lnk")})
    # Truly optional values are omitted, not filled with artificial numbers.
    defs["effect"]["required"] = [k for k in defs["effect"]["required"] if k not in ["unsigned_change", "link_id"]]
    defs["effect"]["allOf"] = [
        {"if": {"properties": {"perspective": {"const": "target"}}}, "then": {"required": ["link_id"]}},
        {"if": {"properties": {"economic_direction": {"const": "mixed"}}}, "then": {"properties": {"components": {"minItems": 2}}}},
        {"if": {"properties": {"economic_direction": {"enum": ["mixed", "unknown", "not_applicable"]}}}, "then": {"not": {"required": ["unsigned_change"]}}}]
    defs["action_identity"] = obj({"actor_entity_ids": array(identifier("ent"), 1, True), "object_entity_ids": array(identifier("ent"), unique=True),
        "event_type": CODE, "event_subtype": CODE, "scope_key": S, "occurrence_key": S})
    defs["action"] = timed({"economic_action_id": identifier("act"), "identity": ref("action_identity"), "identity_fingerprint": HASH,
        "identity_status": enum("resolved", "provisional"), "identity_evidence_ids": array(identifier("evd"), 1, True),
        "identity_explanation": S, "event_ids": array(identifier("evt"), 1, True)})
    defs["cluster"] = timed({"event_cluster_id": identifier("clu"), "economic_action_id": identifier("act"),
        "event_ids": array(identifier("evt"), 1, True), "report_evidence_ids": array(identifier("evd"), 1, True),
        "counts": obj({"report_count": {"type": "integer", "minimum": 1}, "unique_outlet_count": {"type": "integer", "minimum": 1},
            "provenance_root_count": {"type": "integer", "minimum": 1}, "independent_action_count": {"type":"integer", "minimum":0, "maximum":1}})})
    defs["episode"] = timed({"event_episode_id": identifier("epi"), "title": S, "economic_action_ids": array(identifier("act"), 1, True),
        "transitions": array(obj({"from_action_id": identifier("act"), "to_action_id": identifier("act"), "relation": enum("responds_to", "decides_after", "implements", "revises", "cancels", "resolves", "related_to"),
            "known_from": TIME, "evidence_ids": array(identifier("evd"), 1, True)})), "independent_action_count": {"type": "integer", "minimum": 0},
        "supersedes_record_id": identifier("rec")})
    defs["episode"]["required"].remove("supersedes_record_id")
    defs["entity"] = timed({"entity_id": identifier("ent"), "name": S, "entity_type": CODE, "parent_entity_ids": array(identifier("ent"), unique=True),
        "industry_ids": array(CODE, unique=True), "security_ids": array(identifier("sec"), unique=True)})
    defs["relationship"] = timed({"relationship_id": identifier("rel"), "source_entity_id": identifier("ent"), "target_entity_id": identifier("ent"), "relationship_type": CODE,
        "scope": ref("scope"), "valid_from": common("time_point"), "valid_to": {"oneOf": [common("time_point"), {"type": "null"}]},
        "status": enum("active", "inactive"), "provenance": ref("provenance")})
    defs["exposure"] = timed({"exposure_id": identifier("exp"), "entity_id": identifier("ent"), "exposure_kind": enum("input_commodity", "revenue_driver", "macro", "regulatory", "industry"),
        "driver_id": S, "driver_channel_id": CODE, "target_channel_id": CODE,
        "sensitivity": enum("same_direction", "opposite_direction", "unknown", "structural"), "scope": ref("scope"),
        "valid_from": common("time_point"), "valid_to": {"oneOf": [common("time_point"), {"type": "null"}]}, "provenance": ref("provenance")})
    defs["snapshot"] = obj({"snapshot_id": identifier("snp"), "version": S, "kind": enum("entity", "relationship", "exposure", "security_mapping"),
        "known_from": TIME, "available_at": TIME, "member_record_ids": array(identifier("rec"), unique=True)})
    defs["security_mapping"] = timed({"security_id": identifier("sec"), "entity_id": identifier("ent"), "symbol": S, "exchange_mic": S,
        "currency": common("currency"), "valid_from": common("time_point"), "valid_to": {"oneOf": [common("time_point"), {"type": "null"}]}})
    defs["link"] = timed({"link_id": identifier("lnk"), "event_id": identifier("evt"), "target_entity_id": identifier("ent"), "security_id": identifier("sec"),
        "event_role": CODE,
        "linkage_method": CODE, "decision_cutoff": TIME, "availability_mode": enum("public_information_replay", "operational_replay"),
        "snapshot_ids": array(identifier("snp"), 1, True), "support_record_ids": array(identifier("rec"), 1, True),
        "path": array(obj({"relationship_id": identifier("rel"), "from_entity_id": identifier("ent"), "to_entity_id": identifier("ent")})),
        "hierarchy_path": array(identifier("ent")), "driver_id": S, "industry_id": CODE, "scope": ref("scope"),
        "rule_id": CODE, "explanation": S, "max_graph_hops": {"type": "integer", "minimum": 0}, "graph_override_reason": S})
    for field in ["driver_id", "industry_id", "graph_override_reason", "path", "hierarchy_path", "max_graph_hops"]: defs["link"]["required"].remove(field)
    defs["link"]["allOf"] = [
        {"if": {"required": ["max_graph_hops"], "properties": {"max_graph_hops": {"minimum": 2}}}, "then": {"required": ["graph_override_reason"]}},
        {"if": {"properties": {"linkage_method": {"const": "relationship_graph"}}}, "then": {"required": ["path", "max_graph_hops"], "properties": {"path": {"minItems": 1}}}, "else": {"not": {"anyOf": [{"required": ["path"]}, {"required": ["max_graph_hops"]}]}}},
        {"if": {"properties": {"linkage_method": {"const": "entity_hierarchy"}}}, "then": {"required": ["hierarchy_path"]}, "else": {"not": {"required": ["hierarchy_path"]}}}]
    names = {"evidence": "evidence", "entities": "entity", "security_mappings": "security_mapping", "relationships": "relationship", "exposures": "exposure", "snapshots": "snapshot",
             "events": "event", "effects": "effect", "actions": "action", "clusters": "cluster", "episodes": "episode", "links": "link"}
    schema = {"$schema": DRAFT, "$id": BASE + "ontology_bundle.schema.json", "title": "FinLM ontology interchange bundle " + VERSION,
        **obj({"ontology_version": {"const": VERSION}, "case_id": CODE, "description": S, **{key: array(ref(value)) for key,value in names.items()}}), "$defs": defs}
    save("schemas/ontology_bundle.schema.json", schema)
    for name in ["event", "effect", "action", "cluster", "episode", "relationship", "exposure", "link"]:
        save("schemas/" + name + ".schema.json", {"$schema": DRAFT, "$id": BASE + name + ".schema.json", "$ref": "ontology_bundle.schema.json#/$defs/" + name})
    # Registry schema verifies mandatory machine fields; prose metadata remains extensible.
    required = {"economic_directions": ["direction_id", "definition", "valid_usage", "invalid_usage", "example", "allowed_modes"],
        "semantic_channels": ["channel_id", "name", "definition", "positive_axis_definition", "direction_mode", "whether_direction_is_applicable", "typical_measurements", "typical_event_mappings", "counterexamples", "examples", "related_channels", "allowed_directions"],
        "event_taxonomy": ["event_family", "event_type", "definition", "subtypes"],
        "relationship_types": ["relationship_type", "definition", "directed", "inverse", "canonical_storage_type", "canonicalize_by_swapping", "typical_source_entity", "typical_target_entity", "scope_dimensions", "propagation", "source_event_role_for_target", "return_sign"],
        "taxonomy_channel_mappings": ["rule_id", "event_type", "event_subtypes", "channel_id", "direction_source", "measurement_mapping", "provenance_policy", "default_emission"],
        "linkage_methods": ["linkage_method", "definition", "required_evidence", "required_snapshots", "path_kind", "deterministic", "example", "invalid_example"],
        "concepts": ["concept", "definition"]}
    arrays = {"allowed_modes", "typical_measurements", "typical_event_mappings", "counterexamples", "examples", "related_channels", "allowed_directions", "event_subtypes", "scope_dimensions", "required_evidence", "required_snapshots"}
    bools = {"whether_direction_is_applicable", "directed", "canonicalize_by_swapping", "default_emission", "deterministic"}
    branches = []
    for key, fields in required.items():
        props = {}
        for field in fields:
            if field in arrays: props[field] = array(S, 1)
            elif field in bools: props[field] = {"type": "boolean"}
            elif field == "return_sign": props[field] = {"type": "null"}
            elif field == "positive_axis_definition": props[field] = {"oneOf": [S, {"type": "null"}]}
            elif field == "measurement_mapping": props[field] = {"type": "object", "required": ["eligible_metrics", "require_same_scope_period_axis", "copy_magnitude_to_other_channel"]}
            elif field == "subtypes": props[field] = array(obj({"event_subtype": CODE, "name": S, "definition": S, "excludes": S}), 1)
            else: props[field] = S
        branches.append({"properties": {"registry_id": {"const": key}, "entries": {"type": "array", "minItems": 1, "items": {"type": "object", "properties": props, "required": fields}}}, "required": ["registry_id", "entries"]})
    save("schemas/registry.schema.json", {"$schema": DRAFT, "$id": BASE + "registry.schema.json", "type": "object",
        "required": ["registry_id", "registry_version", "entries"], "properties": {"registry_version": {"const": VERSION}}, "oneOf": branches})


if __name__ == "__main__":
    generate()
