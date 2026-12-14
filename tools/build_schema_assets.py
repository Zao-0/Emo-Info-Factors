"""Deterministically author v1 contracts and synthetic fixtures. No network access.

Run from any directory. Checked-in JSON is the runtime contract; this authoring
script keeps repeated constraints identical and is not required by consumers.
"""
try:
    from workspace_paths import workspace_path
except ModuleNotFoundError:
    from _workspace import workspace_path
from copy import deepcopy
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://schemas.finlm.example/1.0.0-rc1/"
VERSION = "1.0.0-rc1"
DRAFT = "https://json-schema.org/draft/2020-12/schema"


def save(path, value):
    path = workspace_path(path, root=ROOT)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def obj(properties, required=None, **kw):
    return {"type": "object", "properties": properties,
            "required": list(properties) if required is None else required,
            "additionalProperties": False, **kw}


def arr(items, minimum=0, unique=False):
    return {"type": "array", "items": items, "minItems": minimum,
            **({"uniqueItems": True} if unique else {})}


def enum(*values):
    return {"enum": list(values)}


def ref(name):
    return {"$ref": f"common.schema.json#/$defs/{name}"}


def local(name):
    return {"$ref": f"#/$defs/{name}"}


def nullable(schema):
    return {"oneOf": [schema, {"type": "null"}]}


def cond(field, value, then, otherwise=None):
    return {"if": {"properties": {field: {"const": value}}, "required": [field]},
            "then": then, **({"else": otherwise} if otherwise is not None else {})}


S = {"type": "string", "minLength": 1}
N = {"type": "number"}
I = {"type": "integer", "minimum": 0}
B = {"type": "boolean"}
UTC = {"type": "string", "format": "date-time", "pattern": r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z$"}
DATE = {"type": "string", "format": "date"}
CODE = {"type": "string", "pattern": "^[a-z][a-z0-9_]{1,95}$"}
HASH = {"type": "string", "pattern": "^[a-f0-9]{64}$"}
LANG = {"type": "string", "pattern": "^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$"}
CURRENCY = {"type": "string", "pattern": "^[A-Z]{3}$"}


def identifier(prefix):
    return {"type": "string", "pattern": f"^{prefix}_[a-z0-9][a-z0-9_-]{{2,95}}$"}


def header():
    return {"schema_version": {"const": VERSION}, "record_id": ref("record_id"),
            "recorded_at": UTC, "supersedes_record_id": ref("record_id")}


def contract(name, properties, required=None, defs=None, **kw):
    props = {**header(), **properties}
    required = ["schema_version", "record_id", "recorded_at"] + (list(properties) if required is None else required)
    schema = {"$schema": DRAFT, "$id": BASE + name + ".schema.json",
              "title": "FinLM " + name.replace("_", " ") + " v1",
              **obj(props, required, **kw)}
    if defs:
        schema["$defs"] = defs
    save(f"schemas/{name}.schema.json", schema)
    return schema


def make_schemas():
    defs = {name + "_id": identifier(prefix) for name, prefix in {
        "record": "rec", "document": "doc", "event": "evt", "event_episode": "epi",
        "event_cluster": "clu", "entity": "ent", "relationship": "rel", "security": "sec",
        "factor": "fac", "snapshot": "snp", "evidence": "evd", "event_asset": "lnk",
        "impact": "imp", "dataset": "ds", "row": "row", "context": "ctx", "action": "act",
        "root": "root", "report": "rpt", "mapping": "map"}.items()}
    defs.update({"utc": UTC, "code": CODE, "sha256": HASH, "currency": CURRENCY})
    for kind in ["document", "event", "event_cluster", "entity", "relationship", "security", "factor", "event_asset", "impact", "mapping", "context"]:
        defs[kind + "_ref"] = obj({kind + "_id": ref(kind + "_id"), "record_id": ref("record_id")})
    defs["snapshot_ref"] = obj({"snapshot_id": ref("snapshot_id"), "record_id": ref("record_id"), "snapshot_version": S})
    defs["time_point"] = obj({"precision": enum("year", "month", "date", "instant"), "value": S}, allOf=[
        cond("precision", "year", {"properties": {"value": {"pattern": r"^\d{4}$"}}}),
        cond("precision", "month", {"properties": {"value": {"pattern": r"^\d{4}-(0[1-9]|1[0-2])$"}}}),
        cond("precision", "date", {"properties": {"value": DATE}}),
        cond("precision", "instant", {"properties": {"value": UTC}})])
    defs["temporal"] = obj({"valid_from": nullable(ref("time_point")), "valid_to": nullable(ref("time_point")),
        "known_from": UTC, "available_at": UTC}, description="Economic interval [valid_from, valid_to); null bounds mean unknown/unbounded, never unavailable knowledge time. Knowledge revisions append; supersession is derived as of cutoff.")
    defs["availability"] = obj({"known_from": UTC, "available_at": UTC})
    defs["scope"] = obj({"entity_ids": arr(ref("entity_id"), unique=True), "business_unit_ids": arr(ref("entity_id"), unique=True),
        "products": arr(S, unique=True), "technologies": arr(S, unique=True), "business_segments": arr(S, unique=True),
        "geographies": arr(S, unique=True), "description": S}, ["description"])
    defs["external_source"] = obj({"source_id": CODE, "reference": S, "source_version": S, "known_from": UTC, "retrieved_at": UTC})
    defs["provenance"] = obj({"source_type": enum("observed", "inferred", "enriched"),
        "evidence_ids": arr(ref("evidence_id"), 1, True), "external_sources": arr(ref("external_source"), 1),
        "method": S, "confidence": {"type": "number", "minimum": 0, "maximum": 1}}, ["source_type"], allOf=[
        cond("source_type", "observed", {"required": ["evidence_ids"], "not": {"required": ["external_sources"]}}),
        cond("source_type", "inferred", {"required": ["evidence_ids", "method"], "not": {"required": ["external_sources"]}}),
        cond("source_type", "enriched", {"required": ["external_sources"]})])
    defs["evidence"] = obj({"evidence_id": ref("evidence_id"), "document": ref("document_ref"),
        "source_role": enum("supplied_document", "external_document"), "known_from": UTC,
        "locator": obj({"kind": enum("text_span", "table_cell", "page", "document"), "reference": S,
                        "start_char": I, "end_char": I}, ["kind", "reference"],
                       dependentRequired={"start_char": ["end_char"], "end_char": ["start_char"]}),
        "quote": S, "content_sha256": HASH}, ["evidence_id", "document", "source_role", "known_from", "locator", "content_sha256"])
    defs["unit"] = obj({"code": CODE, "currency": CURRENCY, "denominator": S}, ["code"], allOf=[
        cond("code", "currency", {"required": ["currency"]}),
        cond("code", "currency_per_unit", {"required": ["currency", "denominator"]})])
    missing = enum("not_reported", "not_applicable", "feed_missing", "entity_link_failed", "unit_ambiguous", "no_event", "insufficient_history", "not_yet_observed", "model_unavailable")
    defs["missing_reason"] = missing
    defs["value_cell"] = obj({"status": enum("present", "missing"), "value": N, "reason": missing}, ["status"], allOf=[
        cond("status", "present", {"required": ["value"], "not": {"required": ["reason"]}},
             {"required": ["reason"], "not": {"required": ["value"]}})])
    defs["period"] = obj({"kind": enum("instant", "interval", "comparison", "unspecified"),
        "start": ref("time_point"), "end": ref("time_point"), "comparison": enum("yoy", "qoq", "mom", "prior_period", "baseline"),
        "label": S}, ["kind"], allOf=[cond("kind", "interval", {"required": ["start", "end"]}),
            cond("kind", "instant", {"required": ["start"]}), cond("kind", "comparison", {"required": ["comparison", "label"]})])
    defs["measurement"] = obj({"metric": CODE, "measurement": ref("value_cell"), "unit": ref("unit"),
        "value_type": enum("level", "absolute_change", "relative_change", "share", "count", "ratio"),
        "period": ref("period"), "scope": ref("scope"), "provenance": ref("provenance"), "raw_value_text": S},
        ["metric", "measurement", "unit", "value_type", "period", "scope", "provenance"])
    defs["assertion"] = obj({"text": S, "provenance": ref("provenance")})
    defs["market_day_label"] = obj({"market": CODE, "calendar_id": S, "calendar_version": S,
        "timezone": S, "local_date": DATE, "day_type": CODE, "holiday_name": S},
        ["market", "calendar_id", "calendar_version", "timezone", "local_date", "day_type"],
        description="Publication-date classification only; calendar and timezone require semantic validation.")
    defs["registry_versions"] = obj({"vocabulary": S, "event_taxonomy": S, "sources": S})
    defs["decision"] = obj({"security": ref("security_ref"), "decision_date": DATE, "decision_cutoff": UTC,
        "market": CODE, "timezone": S, "calendar_id": S, "calendar_version": S,
        "decision_cutoff_version": S, "availability_mode": enum("public_information_replay", "operational_replay")})
    defs["snapshots"] = obj({"entity": ref("snapshot_ref"), "relationship": ref("snapshot_ref"), "security_mapping": ref("snapshot_ref")})
    defs["artifact"] = obj({"uri": {"type": "string", "format": "uri"}, "sha256": HASH, "version": S})
    defs["model"] = obj({"model_type": CODE, "model_version": S, "artifact": ref("artifact"),
        "training_cutoff": UTC, "prediction_protocol": enum("out_of_sample", "inference"), "preprocessing_version": S},
        ["model_type", "model_version", "artifact"], allOf=[
            cond("model_type", "rule", {}, {"required": ["training_cutoff", "prediction_protocol", "preprocessing_version"]})])
    defs["target"] = obj({"target_id": CODE, "target_version": S, "mode": enum("raw_return", "market_adjusted_return", "industry_adjusted_return", "quant_residual"),
        "horizons": arr({"type":"integer","minimum":1,"maximum":20},1,True), "offset_unit": {"const": "trading_session"}, "entry_offset": {"const": 1},
        "base_formula": {"const": "close[t+1+h]/close[t+1]-1"}, "price_convention": enum("total_return", "adjusted_close"),
        "adjustment_methodology": S, "benchmark": ref("artifact"), "residual_baseline": ref("model")},
        ["target_id", "target_version", "mode", "horizons", "offset_unit", "entry_offset", "base_formula", "price_convention", "adjustment_methodology"], allOf=[
            cond("mode", "market_adjusted_return", {"required": ["benchmark"]}),
            cond("mode", "industry_adjusted_return", {"required": ["benchmark"]}),
            cond("mode", "quant_residual", {"required": ["residual_baseline"], "properties": {"residual_baseline": {"properties": {
                "prediction_protocol": {"const": "out_of_sample"}, "model_type": {"not": {"const": "rule"}}}, "required": ["prediction_protocol"]}}})])
    save("schemas/common.schema.json", {"$schema": DRAFT, "$id": BASE + "common.schema.json", "title": "FinLM shared definitions v1", "$defs": defs})

    contract("raw_news", {
        "document_id": ref("document_id"), "revision_of": ref("document_ref"), "registry_versions": ref("registry_versions"),
        "source": CODE, "publisher": S, "source_reference": S, "source_url": {"type": "string", "format": "uri"},
        "headline": S, "body": S, "permitted_excerpt": S, "language": LANG,
        "full_text_status": enum("retained", "not_licensed", "unavailable", "metadata_only"), "retention_basis": S,
        "published_at_original": S, "original_timezone": S, "published_at_utc": UTC,
        "published_at_et": {"type": "string", "format": "date-time", "pattern": r"-0[45]:00$"},
        "published_at_bjt": {"type": "string", "format": "date-time", "pattern": r"\+08:00$"},
        "retrieved_at_utc": UTC, "first_received_at": UTC, "availability": ref("availability"),
        "keywords": arr(S, unique=True), "mentioned_entities_raw": arr(S, unique=True),
        "market_day_labels": arr(ref("market_day_label"), 1),
        "content_hash": obj({"algorithm": {"const": "sha256"}, "value": HASH,
            "basis": enum("body_utf8", "headline_utf8", "permitted_excerpt_utf8")}),
        "collection_metadata": obj({"collector_version": S, "collection_rule_version": S,
            "scope_type": enum("systematic_scope", "hotspot_scope"), "scope_topics": arr(S, 1, True),
            "scope_selected_at": UTC, "hotspot_rule_version": S, "dataset_version": S,
            "collection_phase": enum("frozen_historical", "gap_backfill", "live"),
            "historical_start": {"const": "2020-01-01"}, "historical_end": {"const": "2026-09-01"}},
            ["collector_version", "collection_rule_version", "scope_type", "scope_topics", "scope_selected_at", "dataset_version", "collection_phase"],
            allOf=[cond("scope_type", "hotspot_scope", {"required": ["hotspot_rule_version"]}),
                   cond("collection_phase", "frozen_historical", {"required": ["historical_start", "historical_end"]})])},
        ["document_id", "registry_versions", "source", "publisher", "source_reference", "headline", "language", "full_text_status", "retention_basis",
         "published_at_original", "original_timezone", "published_at_utc", "published_at_et", "published_at_bjt", "retrieved_at_utc", "first_received_at",
         "availability", "keywords", "mentioned_entities_raw", "market_day_labels", "content_hash", "collection_metadata"],
        allOf=[cond("full_text_status", "retained", {"required": ["body"]}, {"not": {"required": ["body"]}})])

    participant = obj({"role": enum("subject", "object", "related"), "mention": S,
        "resolution_status": enum("resolved", "unresolved", "not_applicable"), "entity_id": ref("entity_id"), "provenance": ref("provenance")},
        ["role", "mention", "resolution_status", "provenance"], allOf=[cond("resolution_status", "resolved", {"required": ["entity_id"]}, {"not": {"required": ["entity_id"]}})])
    lifecycle = obj({"stage": CODE, "previous_stage": CODE, "previous_event": ref("event_ref"),
        "status": enum("active", "resolved", "cancelled", "unrealized"),
        "expected_effective_at": ref("time_point"), "actual_effective_at": ref("time_point"),
        "resolution": obj({"resolved_at": UTC, "outcome": S, "provenance": ref("provenance")}), "provenance": ref("provenance")},
        ["stage", "status", "provenance"], dependentRequired={"previous_stage": ["previous_event"]},
        allOf=[{"if": {"properties": {"stage": {"enum": ["market_expectation", "rumor", "policymaker_guidance", "corporate_guidance", "preannouncement", "formal_announcement", "official_decision"]}}},
                "then": {"not": {"anyOf": [{"required": ["actual_effective_at"]}, {"required": ["resolution"]}]}}},
               cond("status", "active", {"not": {"required": ["resolution"]}}, {"required": ["resolution"]})])
    event = obj({"event_id": ref("event_id"), "event_episode_id": ref("event_episode_id"),
        "taxonomy": obj({"event_family": CODE, "event_type": CODE, "event_subtype": CODE, "provenance": ref("provenance")}, ["event_family", "event_type", "provenance"]),
        "participants": arr(participant, 1), "action": obj({"verb": CODE, "description": S, "provenance": ref("provenance")}),
        "event_status": obj({"assertion_type": enum("fact", "statement", "expectation", "allegation", "denial"),
            "status": enum("reported", "ongoing", "completed", "planned", "cancelled"), "certainty": enum("confirmed", "probable", "possible", "uncertain"),
            "conditional": B, "provenance": ref("provenance")}),
        "time": ref("temporal"), "lifecycle": lifecycle, "quantitative_evidence": arr(ref("measurement")),
        "conditions": arr(ref("assertion")), "semantic_channels": arr(obj({"channel": CODE, "provenance": ref("provenance")})),
        "interpretations": arr(ref("assertion")), "evidence": arr(ref("evidence"), 1)},
        ["event_id", "taxonomy", "participants", "action", "event_status", "time", "lifecycle", "evidence"],
        allOf=[{"if": {"properties": {"event_status": {"properties": {"conditional": {"const": True}}}}},
                "then": {"required": ["conditions"], "properties": {"conditions": {"minItems": 1}}}}])
    contract("structured_event", {"document_id": ref("document_id"), "source_document": ref("document_ref"),
        "registry_versions": ref("registry_versions"),
        "document_meta": obj({"published_at": UTC, "source": CODE, "source_type": CODE, "language": LANG, "document_type": CODE, "title": S,
            "market_day_labels": arr(ref("market_day_label"), 1)}),
        "document_scope": obj({"primary_entities": arr(ref("entity_id"), unique=True), "mentioned_entities": arr(ref("entity_id"), unique=True),
            "industries": arr(S, unique=True), "regions": arr(S, unique=True), "topics": arr(S, unique=True)}),
        "availability": ref("availability"), "events": arr(local("event")),
        "extraction_meta": obj({"model": S, "model_version": S, "prompt_version": S, "extractor_version": S,
            "generated_at": UTC, "mode": enum("source_grounded", "enrichment_enabled"),
            "validation_status": enum("unvalidated", "structural_passed", "semantic_passed"), "coverage": enum("complete", "partial", "no_events"),
            "missing_reason": ref("missing_reason")}, ["model", "model_version", "prompt_version", "extractor_version", "generated_at", "mode", "validation_status", "coverage"],
            allOf=[cond("coverage", "partial", {"required": ["missing_reason"]})])}, defs={"event": event})

    profile = obj({"industry": arr(S), "business_segments": arr(S), "products": arr(S), "technologies": arr(S),
        "geographic_exposures": arr(S), "economic_exposures": arr(ref("assertion")), "regulatory_exposures": arr(ref("assertion")),
        "description": ref("assertion"), "measurements": arr(ref("measurement")), "provenance": ref("provenance")}, ["description", "provenance"])
    contract("entity", {"entity_id": ref("entity_id"), "registry_versions": ref("registry_versions"), "canonical_name": S,
        "entity_type": CODE, "aliases": arr(obj({"name": S, "language": LANG, "alias_type": enum("legal", "trade", "abbreviation", "former")})),
        "listing_status": enum("listed", "private", "unlisted", "not_applicable", "unknown"),
        "parent_entity_ids": arr(ref("entity_id"), unique=True), "business_scope": ref("scope"), "profile": profile,
        "temporal": ref("temporal"), "snapshot_version": S, "status": enum("active", "inactive", "merged", "dissolved"),
        "provenance": ref("provenance"), "evidence": arr(ref("evidence"))})
    contract("relationship", {"relationship_id": ref("relationship_id"), "registry_versions": ref("registry_versions"),
        "source_entity_id": ref("entity_id"), "target_entity_id": ref("entity_id"), "relationship_type": CODE,
        "scope": ref("scope"), "temporal": ref("temporal"), "status": enum("active", "inactive", "disputed"),
        "confidence": {"type": "number", "minimum": 0, "maximum": 1}, "snapshot_version": S,
        "measurements": arr(ref("measurement")), "provenance": ref("provenance"), "evidence": arr(ref("evidence"))},
        ["relationship_id", "registry_versions", "source_entity_id", "target_entity_id", "relationship_type", "scope", "temporal", "status", "snapshot_version", "provenance", "evidence"])
    contract("security_mapping", {"mapping_id": ref("mapping_id"), "entity_id": ref("entity_id"), "security_id": ref("security_id"),
        "registry_versions": ref("registry_versions"), "symbol": S, "exchange_mic": {"type": "string", "pattern": "^[A-Z0-9]{4}$"},
        "currency": CURRENCY, "security_type": CODE, "mapping_role": enum("issuer", "fund_vehicle", "depositary_underlying"),
        "temporal": ref("temporal"), "snapshot_version": S, "status": enum("active", "inactive"),
        "provenance": ref("provenance"), "evidence": arr(ref("evidence"))})
    contract("snapshot", {"snapshot_id": ref("snapshot_id"), "snapshot_version": S,
        "kind": enum("entity", "relationship", "security_mapping"), "quarter": {"type": "string", "pattern": "^20[0-9]{2}Q[1-4]$"},
        "mode": enum("quarterly_historical", "latest"), "status": enum("draft", "frozen"), "knowledge_cutoff": UTC,
        "availability_mode": enum("public_information_replay", "operational_replay"), "first_decision_cutoff": UTC,
        "members": arr(ref("record_id"), unique=True), "members_sha256": HASH, "registry_versions": ref("registry_versions")},
        ["snapshot_id", "snapshot_version", "kind", "mode", "status", "knowledge_cutoff", "availability_mode", "first_decision_cutoff", "members", "members_sha256", "registry_versions"],
        allOf=[cond("mode", "quarterly_historical", {"required": ["quarter"]})])

    contract("event_cluster", {"event_cluster_id": ref("event_cluster_id"), "registry_versions": ref("registry_versions"),
        "cluster_kind": enum("same_action", "development"), "canonical_event": ref("event_ref"),
        "event_episode_id": ref("event_episode_id"), "parent_cluster": ref("event_cluster_ref"), "child_clusters": arr(ref("event_cluster_ref"), unique=True),
        "members": arr(obj({"event": ref("event_ref"), "action_id": ref("action_id")}), 1),
        "reports": arr(obj({"report_id": ref("report_id"), "document": ref("document_ref"), "outlet_id": CODE,
            "provenance_root_id": ref("root_id"), "event_ids": arr(ref("event_id"), 1, True), "observed_at": UTC}), 1),
        "counts": obj({"report_count": I, "unique_outlet_count": I, "provenance_root_count": I, "independent_action_count": I}),
        "first_observed_at": UTC, "last_observed_at": UTC, "availability": ref("availability"),
        "status": enum("active", "merged", "retired"), "merged_into": ref("event_cluster_ref"), "clustering_method_version": S},
        ["event_cluster_id", "registry_versions", "cluster_kind", "canonical_event", "child_clusters", "members", "reports", "counts", "first_observed_at", "last_observed_at", "availability", "status", "clustering_method_version"],
        allOf=[cond("status", "merged", {"required": ["merged_into"]})])
    edge = obj({"relationship": ref("relationship_ref"), "from_entity_id": ref("entity_id"), "to_entity_id": ref("entity_id"), "traversal": enum("forward", "reverse")})
    contract("event_asset", {"event_asset_id": ref("event_asset_id"), "registry_versions": ref("registry_versions"), "event": ref("event_ref"),
        "decision": ref("decision"), "target_entity_id": ref("entity_id"), "origin_entity_id": ref("entity_id"),
        "link_type": CODE, "event_role": enum("direct", "upstream", "downstream", "competitor", "industry", "macro", "regulatory"),
        "graph_path": arr(edge), "graph_distance": I, "max_graph_distance": {"type": "integer", "minimum": 0, "default": 1},
        "graph_depth_override_reason": S, "snapshots": ref("snapshots"), "availability": ref("availability"),
        "method": {"const": "deterministic"}, "rule_version": S, "link_provenance": obj({"explanation": S, "supporting_entity_ids": arr(ref("entity_id"), 1, True)})},
        ["event_asset_id", "registry_versions", "event", "decision", "target_entity_id", "origin_entity_id", "link_type", "event_role", "graph_path", "graph_distance", "max_graph_distance", "snapshots", "availability", "method", "rule_version", "link_provenance"],
        allOf=[{"if": {"properties": {"max_graph_distance": {"minimum": 2}}}, "then": {"required": ["graph_depth_override_reason"]}}])
    contract("market_context", {"context_id": ref("context_id"), "registry_versions": ref("registry_versions"), "name": S, "instrument_type": CODE,
        "universe_role": {"const": "market_context"}, "symbol": S, "provider": CODE, "provider_symbol": S,
        "natural_currency": CURRENCY, "quote_unit": ref("unit"), "timezone": S, "calendar_id": S, "calendar_version": S,
        "definition_version": S, "temporal": ref("temporal"), "data_contract": ref("artifact"),
        "fx_definition": obj({"base_currency": CURRENCY, "quote_currency": CURRENCY}),
        "continuous_futures": obj({"roll_rule": S, "roll_method_version": S, "adjustment": enum("unadjusted_returns", "ratio_adjusted", "difference_adjusted"),
            "decision_lag_sessions": I, "historical_vintage_policy": {"const": "immutable_as_of"},
            "required_row_fields": {"const": ["observed_at", "available_at", "active_contract_id", "raw_contract_price", "roll_event", "continuous_return", "vintage_id"]},
            "construction_documentation": ref("artifact")}), "provenance": ref("provenance"), "evidence": arr(ref("evidence"))},
        ["context_id", "registry_versions", "name", "instrument_type", "universe_role", "symbol", "provider", "provider_symbol", "natural_currency", "quote_unit", "timezone", "calendar_id", "calendar_version", "definition_version", "temporal", "data_contract", "provenance", "evidence"],
        allOf=[cond("instrument_type", "continuous_future", {"required": ["continuous_futures"]}, {"not": {"required": ["continuous_futures"]}}),
               cond("instrument_type", "fx_pair", {"required": ["fx_definition"]})])
    contract("factor_definition", {"factor_id": ref("factor_id"), "registry_versions": ref("registry_versions"), "factor_version": S,
        "factor_name": S, "family": CODE, "factor_type": enum("traditional", "event_semantic", "event_information", "learned_impact", "market_context", "latent_representation"),
        "formula": obj({"language": enum("finlm_expression_v1", "mathematical_text"), "expression": S, "implementation": ref("artifact")}, ["language", "expression"]),
        "required_fields": arr(obj({"namespace": enum("market_statistics", "event", "impact", "market_context", "representation"), "field": CODE}), 1, True),
        "lookback": obj({"sessions": I, "window_derived": B}), "interpretation": S, "unit": ref("unit"),
        "missing_value_policy": obj({"method": enum("preserve_missing", "drop_row", "causal_imputation"), "description": S, "fitted_artifact": ref("artifact")}, ["method", "description"]),
        "normalization_policy": obj({"method": enum("none", "cross_sectional_rank", "cross_sectional_zscore", "training_fitted"), "description": S,
            "fitted_artifact": ref("artifact"), "fit_cutoff": UTC}, ["method", "description"],
            allOf=[cond("method", "training_fitted", {"required": ["fitted_artifact", "fit_cutoff"]})]),
        "availability_rule": S, "status": enum("draft", "active", "deprecated")}, allOf=[cond("factor_type", "traditional", {
            "properties": {"required_fields": {"items": {"properties": {"namespace": {"const": "market_statistics"},
                "field": enum("open", "high", "low", "close", "volume", "amount", "turnover")}}}}})])
    feature = obj({"factor": ref("factor_ref"), "measurement": ref("value_cell"), "known_from": UTC, "available_at": UTC,
        "lineage_record_ids": arr(ref("record_id"), unique=True),
        "input_artifacts": arr(obj({"artifact": ref("artifact"), "known_from": UTC, "available_at": UTC}), 1),
        "generated_by": ref("model")}, ["factor", "measurement", "known_from", "available_at", "lineage_record_ids"],
        anyOf=[{"properties": {"lineage_record_ids": {"minItems": 1}}}, {"required": ["input_artifacts"]}])
    prediction = obj({"target_id": CODE, "target_version": S, "horizon_sessions": {"type": "integer", "minimum": 1},
        "measurement": ref("value_cell"), "unit": ref("unit")})
    contract("impact_output", {"impact_id": ref("impact_id"), "decision": ref("decision"), "registry_versions": ref("registry_versions"),
        "snapshots": ref("snapshots"), "model": ref("model"), "availability": ref("availability"),
        "event_assets": arr(ref("event_asset_ref"), unique=True), "event_clusters": arr(ref("event_cluster_ref"), unique=True),
        "semantic_measurements": arr(feature), "information_state": arr(feature), "learned_predictions": nullable(arr(prediction, 1)),
        "prediction_status": enum("available", "unavailable", "not_applicable"), "prediction_missing_reason": ref("missing_reason"),
        "target_definition": ref("target")},
        ["impact_id", "decision", "registry_versions", "snapshots", "model", "availability", "event_assets", "event_clusters", "semantic_measurements", "information_state", "learned_predictions", "prediction_status"],
        allOf=[cond("prediction_status", "available", {"required": ["target_definition"], "properties": {"learned_predictions": {"type": "array"}},
                   "not": {"required": ["prediction_missing_reason"]}},
                  {"required": ["prediction_missing_reason"], "properties": {"learned_predictions": {"type": "null"}}}),
               {"if": {"properties": {"model": {"properties": {"model_type": {"const": "rule"}}}}},
                "then": {"properties": {"learned_predictions": {"type": "null"}, "prediction_status": enum("unavailable", "not_applicable")}}}])
    schema_versions = obj({"factor": {"const": VERSION}, "event": {"const": VERSION}, "impact": {"const": VERSION}, "entity": {"const": VERSION}, "relationship": {"const": VERSION}})
    universe = obj({"universe_version": S, "universe_mode": enum("current_survivors_mvp", "point_in_time_universe"),
        "definition": S, "membership": ref("artifact"), "minimum_trading_age": I, "max_continuous_suspension_sessions": I,
        "exclude_statuses": arr(enum("ST", "*ST", "delisted"), unique=True), "nasdaq_definition": enum("nasdaq_listed", "nasdaq_100", "explicit_other")},
        ["universe_version", "universe_mode", "definition", "membership", "minimum_trading_age", "max_continuous_suspension_sessions", "exclude_statuses"])
    manifest_props = {"record_type": {"const": "manifest"}, "dataset_id": ref("dataset_id"), "dataset_version": S,
        "status": enum("draft", "frozen"), "schema_versions": schema_versions, "registry_versions": ref("registry_versions"),
        "feature_definitions": arr(ref("factor_ref"), 1, True), "market_context_definitions": arr(ref("context_ref"), unique=True),
        "universe": universe, "target_definition": ref("target"), "decision_cutoff_policy": obj({"version": S, "rule": S,
            "availability_mode": enum("public_information_replay", "operational_replay")}),
        "dataset_period": obj({"start": DATE, "end": DATE}), "source_dataset_version": S,
        "splits": arr(obj({"name": enum("train", "validation", "test"), "start": DATE, "end": DATE}), 1),
        "preprocessing": obj({"version": S, "fit_cutoff": UTC, "artifact": ref("artifact")}),
        "row_shards": arr(ref("artifact"), 1), "content_sha256": HASH}
    label = obj({"horizon_sessions": enum(1, 3, 5), "measurement": ref("value_cell"),
        "entry_session": DATE, "exit_session": DATE, "entry_close": {"type": "number", "exclusiveMinimum": 0},
        "exit_close": {"type": "number", "minimum": 0}, "observed_at": UTC, "price_data_version": S,
        "benchmark_return": N, "residual_prediction": N, "residual_model": ref("model")},
        ["horizon_sessions", "measurement"], allOf=[{"if": {"properties": {"measurement": {"properties": {"status": {"const": "present"}}}}},
            "then": {"required": ["entry_session", "exit_session", "entry_close", "exit_close", "observed_at", "price_data_version"]}}])
    row_props = {"record_type": {"const": "row"}, "row_id": ref("row_id"), "dataset_id": ref("dataset_id"), "dataset_version": S,
        "manifest_record_id": ref("record_id"), "decision": ref("decision"), "snapshots": ref("snapshots"),
        "impact_outputs": arr(ref("impact_ref"), unique=True), "features": arr(feature, 1), "labels": arr(label, 3)}
    qdefs = {"manifest": obj({**header(), **manifest_props}, ["schema_version", "record_id", "recorded_at"] + list(manifest_props)),
             "row": obj({**header(), **row_props}, ["schema_version", "record_id", "recorded_at"] + list(row_props)), "feature": feature}
    save("schemas/quant_dataset.schema.json", {"$schema": DRAFT, "$id": BASE + "quant_dataset.schema.json", "title": "FinLM dataset manifest or row v1",
        "oneOf": [local("manifest"), local("row")], "$defs": qdefs})


def make_registries():
    vocab = {
        "entity_types": "listed_company private_company unlisted_company subsidiary business_unit product technology industry government regulator central_bank commodity region organization".split(),
        "relationship_types": {},
        "semantic_channels": [],
        "lifecycle_stages": "market_expectation rumor policymaker_guidance corporate_guidance preannouncement formal_announcement official_decision implementation revision cancellation non_realization resolution".split(),
        "day_types": "trading_day weekend public_holiday special_non_trading_day half_trading_day emergency_market_closure".split(),
        "link_types": [],
        "security_types": "common_stock preferred_stock depositary_receipt etf".split(),
        "instrument_types": "equity_index index_future commodity_future continuous_future rate_indicator bond_indicator fx_pair currency_index volatility_index".split(),
        "factor_families": "price_geometry liquidity volume market_return event_operations event_risk information_state market_context learned_return latent".split(),
        "model_types": "rule linear mlp set_attention".split(),
        "document_types": "news flash_news financial_statement earnings_report policy_document central_bank_communication table company_announcement industry_report media_narrative".split(),
        "source_types": "newswire media primary_document data_provider".split(),
        "units": {"percent": "1 means one percent; 23.3 means 23.3%", "basis_point": "1 means 0.01 percentage point",
            "percentage_point": "1 means one percentage point", "ratio": "dimensionless; 0.233 means 23.3%", "count": "nonnegative integer count",
            "currency": "amount in explicit ISO 4217 currency", "currency_per_unit": "explicit currency per named denominator", "index_point": "provider index points",
            "trading_session": "exchange calendar session count", "calendar_day": "24-hour duration", "megawatt": "MW", "unit_unknown": "ambiguous source unit; only missing measurement allowed"},
        "markets": {"cn": "Asia/Shanghai", "us": "America/New_York"},
    }
    canonical = {p.stem.removesuffix("_v1"): json.loads(p.read_text(encoding="utf-8")) for p in (workspace_path('ontology/v1/registries', root=ROOT)).glob("*.json")}
    vocab["semantic_channels"] = [x["channel_id"] for x in canonical["semantic_channels"]["entries"]]
    vocab["relationship_types"] = {x["relationship_type"]: x["definition"] for x in canonical["relationship_types"]["entries"]}
    vocab["link_types"] = [x["linkage_method"] for x in canonical["linkage_methods"]["entries"]]
    vocab["units"]["category"] = "Non-ordinal categorical state; never used as arithmetic"
    save("registries/vocabulary_v1.json", {"registry_version": VERSION, "description": "Initial controlled vocabulary. Keys are stable; append in new immutable registry versions.", **vocab})
    taxonomy = {}
    for entry in canonical["event_taxonomy"]["entries"]:
        taxonomy.setdefault(entry["event_family"], {})[entry["event_type"]] = [s["event_subtype"] for s in entry["subtypes"]]
    for name,data in canonical.items():
        if name == "event_taxonomy": data["families"] = taxonomy
        save("registries/"+name+"_v1.json", data)
    sources = {"ths": "同花顺", "cls": "财联社", "jin10": "金十数据", "gelonghui": "格隆汇", "reuters": "Reuters",
               "bloomberg": "Bloomberg", "nytimes": "The New York Times"}
    save("registries/sources_v1.json", {"registry_version": VERSION, "sources": {k: {"name": v, "production": True} for k, v in sources.items()} |
        {"synthetic_fixture": {"name": "Synthetic test publisher", "production": False}, "synthetic_database": {"name": "Synthetic profile database", "production": False}}})


if __name__ == "__main__":
    from ontology.build import build_registries
    from ontology.contracts import generate
    from schema_rc1 import apply
    build_registries()
    make_schemas()
    generate()
    apply()
    make_registries()
