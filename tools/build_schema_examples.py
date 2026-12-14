"""Synthetic, connected examples; these are not claims about real companies."""
try:
    from workspace_paths import workspace_path
except ModuleNotFoundError:
    from _workspace import workspace_path
from copy import deepcopy
from datetime import datetime
import hashlib
import json
from pathlib import Path

from build_schema_assets import ROOT, VERSION, save

V = {"vocabulary": VERSION, "event_taxonomy": VERSION, "sources": VERSION}
T = "2024-04-02T08:00:00Z"
OLD = "2024-03-20T08:00:00Z"
CUTOFF = "2024-04-02T15:59:59.999999Z"
RECORDS = []


def h(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def base(key, time=T):
    return {"schema_version": VERSION, "record_id": "rec_" + key, "recorded_at": time}


def put(schema, key, data):
    save(f"examples/valid/{schema}.{key}.json", data)
    RECORDS.append({"schema": schema, "path": f"valid/{schema}.{key}.json"})
    return data


def pin(kind, record):
    return {kind + "_id": record[kind + "_id"], "record_id": record["record_id"]}


def tp(value):
    return {"precision": "instant" if "T" in value else "date" if len(value) == 10 else "month" if len(value) == 7 else "year", "value": value}


def temporal(known=OLD, valid="2023-10", available=None):
    return {"valid_from": tp(valid) if valid else None, "valid_to": None, "known_from": known, "available_at": available or known}


def avail(time=T):
    return {"known_from": time, "available_at": time}


def external():
    return {"source_type": "enriched", "external_sources": [{"source_id": "synthetic_database", "reference": "Synthetic profile fixture, not a real assertion",
        "source_version": "fixture-v1", "known_from": OLD, "retrieved_at": OLD}]}


def prov(eid, inferred=False):
    return {"source_type": "inferred" if inferred else "observed", "evidence_ids": [eid],
            **({"method": "Source-only semantic classification"} if inferred else {})}


def cell(value):
    return {"status": "present", "value": value}


def artifact(name):
    return {"uri": "urn:finlm:fixture:" + name, "sha256": h(name), "version": "fixture-v1"}


def main():
    entities = {}
    names = {"supplier": ("Example Supplier", "listed_company"), "customer_a": ("Example Customer A", "listed_company"),
        "customer_b": ("Example Customer B", "listed_company"), "customer_c": ("Example Customer C", "listed_company"),
        "central_bank": ("Example Central Bank", "central_bank"), "huawei": ("Huawei (synthetic profile)", "unlisted_company"),
        "ascend": ("Ascend Computing (synthetic profile)", "business_unit"), "automotive": ("Automotive Solutions (synthetic profile)", "business_unit"),
        "openai": ("OpenAI (synthetic profile)", "private_company"), "anthropic": ("Anthropic (synthetic profile)", "private_company"),
        "spacex": ("SpaceX (synthetic profile)", "private_company"), "deepseek": ("DeepSeek (synthetic profile)", "private_company")}
    for key, (name, kind) in names.items():
        data = {**base("entity_" + key, OLD), "entity_id": "ent_" + key, "registry_versions": V, "canonical_name": name, "entity_type": kind,
            "aliases": [], "listing_status": "listed" if kind == "listed_company" else "private" if kind == "private_company" else "unlisted" if kind == "unlisted_company" else "not_applicable",
            "parent_entity_ids": ["ent_huawei"] if key in ["ascend", "automotive"] else [], "business_scope": {"description": name},
            "profile": {"description": {"text": "Synthetic entity profile for schema validation", "provenance": external()}, "provenance": external(),
                "products": ["AI accelerator"] if key == "ascend" else [], "business_segments": [key]},
            "temporal": temporal(), "snapshot_version": "2024Q2-fixture-v1", "status": "active", "provenance": external(), "evidence": []}
        entities[key] = put("entity", key, data)
    relationships = []
    for key, source, target in [("supplier_customer_a", "supplier", "customer_a"), ("supplier_customer_b", "supplier", "customer_b"),
                                ("supplier_customer_c", "supplier", "customer_c"), ("ascend_supplier", "ascend", "supplier")]:
        relationships.append(put("relationship", key, {**base("relationship_" + key, OLD), "relationship_id": "rel_" + key,
            "registry_versions": V, "source_entity_id": "ent_" + source, "target_entity_id": "ent_" + target,
            "relationship_type": "supplier_of", "scope": {"description": "Only the named unit's accelerator supply", "business_unit_ids": ["ent_ascend"]} if source == "ascend" else {"description": "Example components"},
            "temporal": temporal(), "status": "active", "confidence": 1, "snapshot_version": "2024Q2-fixture-v1", "provenance": external(), "evidence": []}))
    mapping = put("security_mapping", "supplier", {**base("mapping_supplier", OLD), "mapping_id": "map_supplier", "entity_id": "ent_supplier", "security_id": "sec_supplier_common",
        "registry_versions": V, "symbol": "600000.FIXTURE", "exchange_mic": "XSHG", "currency": "CNY", "security_type": "common_stock", "mapping_role": "issuer",
        "temporal": temporal(), "snapshot_version": "2024Q2-fixture-v1", "status": "active", "provenance": external(), "evidence": []})
    snaps = {}
    for kind, members in [("entity", list(entities.values())), ("relationship", relationships), ("security_mapping", [mapping])]:
        ids = sorted(r["record_id"] for r in members)
        snapshot = put("snapshot", kind, {**base("snapshot_" + kind, "2024-04-01T00:00:00Z"), "snapshot_id": "snp_" + kind, "snapshot_version": "2024Q2-fixture-v1",
            "kind": kind, "quarter": "2024Q2", "mode": "quarterly_historical", "status": "frozen", "knowledge_cutoff": "2024-03-31T23:59:59Z",
            "availability_mode": "public_information_replay", "first_decision_cutoff": "2024-04-01T15:59:59.999999Z", "members": ids,
            "members_sha256": h(json.dumps(ids, separators=(",", ":"))), "registry_versions": V})
        snaps[kind] = {**pin("snapshot", snapshot), "snapshot_version": snapshot["snapshot_version"]}
    market_labels = [{"market": "cn", "calendar_id": "XSHG", "calendar_version": "fixture-calendar-v1", "timezone": "Asia/Shanghai", "local_date": "2024-04-02", "day_type": "trading_day"},
                     {"market": "us", "calendar_id": "XNYS", "calendar_version": "fixture-calendar-v1", "timezone": "America/New_York", "local_date": "2024-04-02", "day_type": "trading_day"}]
    docs = {}; structured = {}

    def document(key, text, dtype="news"):
        raw = put("raw_news", key, {**base("raw_" + key), "document_id": "doc_" + key, "registry_versions": V, "source": "synthetic_fixture", "publisher": "Synthetic test publisher",
            "source_reference": "fixture:" + key, "source_url": "https://example.invalid/" + key, "headline": "SYNTHETIC: " + key,
            "body": text, "language": "en", "full_text_status": "retained", "retention_basis": "Original synthetic fixture",
            "published_at_original": "2024-04-02 16:00:00 +08:00", "original_timezone": "Asia/Shanghai", "published_at_utc": T,
            "published_at_et": "2024-04-02T04:00:00-04:00", "published_at_bjt": "2024-04-02T16:00:00+08:00",
            "retrieved_at_utc": T, "first_received_at": T, "availability": avail(), "keywords": [], "mentioned_entities_raw": [],
            "market_day_labels": market_labels, "content_hash": {"algorithm": "sha256", "value": h(text), "basis": "body_utf8"},
            "collection_metadata": {"collector_version": "fixture-v1", "collection_rule_version": "fixture-v1", "scope_type": "systematic_scope",
                "scope_topics": ["financial_events"], "scope_selected_at": "2020-01-01T00:00:00Z", "dataset_version": "fixture-v1",
                "collection_phase": "frozen_historical", "historical_start": "2020-01-01", "historical_end": "2026-09-01"}})
        docs[key] = raw
        data = {**base("extraction_" + key), "document_id": raw["document_id"], "source_document": pin("document", raw), "registry_versions": V,
            "document_meta": {"published_at": T, "source": "synthetic_fixture", "source_type": "primary_document", "language": "en", "document_type": dtype,
                              "title": raw["headline"], "market_day_labels": market_labels},
            "document_scope": {"primary_entities": [], "mentioned_entities": [], "industries": [], "regions": [], "topics": []},
            "availability": avail(), "events": [], "extraction_meta": {"model": "synthetic_fixture", "model_version": "fixture-v1", "prompt_version": "fixture-v1", "extractor_version": "fixture-v1",
                "generated_at": T, "mode": "source_grounded", "validation_status": "unvalidated", "coverage": "complete"}}
        structured[key] = data
        return data

    def event(doc, key, subject, family, etype, subtype, stage="formal_announcement", numbers=None, conditional=False, obj_entity=None):
        eid = "evd_" + key
        p = prov(eid)
        participants = [{"role": "subject", "mention": entities[subject]["canonical_name"], "resolution_status": "resolved", "entity_id": "ent_" + subject, "provenance": p}]
        if obj_entity:
            participants.append({"role": "object", "mention": entities[obj_entity]["canonical_name"], "resolution_status": "resolved", "entity_id": "ent_" + obj_entity, "provenance": p})
        data = {"event_id": "evt_" + key, "event_episode_id": "epi_" + ("supplier_esg" if family == "esg" else "policy_tightening" if family == "monetary_policy" else key),
            "taxonomy": {"event_family": family, "event_type": etype, "event_subtype": subtype, "provenance": prov(eid, True)},
            "participants": participants, "action": {"verb": "reports", "description": docs[doc]["body"], "provenance": p},
            "event_status": {"assertion_type": "statement", "status": "planned" if family == "monetary_policy" else "reported", "certainty": "possible" if conditional else "confirmed", "conditional": conditional, "provenance": p},
            "time": temporal(T, None if conditional else "2024-04-02"), "lifecycle": {"stage": stage, "status": "active", "provenance": p},
            "quantitative_evidence": [], "conditions": [{"text": "Subject to upcoming CPI allowing further tightening", "provenance": p}] if conditional else [],
            "semantic_channels": [], "interpretations": [],
            "evidence": [{"evidence_id": eid, "document": pin("document", docs[doc]), "source_role": "supplied_document", "known_from": T,
                "locator": {"kind": "table_cell" if doc == "interim" else "document", "reference": "Table 1, capacity row" if doc == "interim" else "Body"}, "quote": docs[doc]["body"], "content_sha256": docs[doc]["content_hash"]["value"]}]}
        for metric, value, unit, vtype in numbers or []:
            data["quantitative_evidence"].append({"metric": metric, "measurement": cell(value), "unit": {"code": unit}, "value_type": vtype,
                "period": {"kind": "comparison", "comparison": "yoy", "label": "H2 2023 versus H2 2022"} if doc == "interim" else {"kind": "instant", "start": tp("2024-04-03")},
                "scope": {"description": entities[subject]["canonical_name"], "entity_ids": ["ent_" + subject]}, "provenance": p})
        structured[doc]["events"].append(data)
        return data

    document("interim", "Illustrative interim report: capacity grew 23.3% YoY; revenue grew 8% YoY; Customer A accounted for 11% of revenue. Reference period: H2 2023.", "earnings_report")
    event("interim", "capacity", "supplier", "corporate", "operating_update", "capacity_change", numbers=[("capacity_growth", 23.3, "percent", "relative_change")])
    event("interim", "revenue", "supplier", "corporate", "operating_update", "revenue_change", numbers=[("revenue_growth", 8, "percent", "relative_change")])
    share = event("interim", "customer_share", "supplier", "corporate", "operating_update", "customer_concentration", numbers=[("customer_revenue_share", 11, "percent", "share")], obj_entity="customer_a")
    share["quantitative_evidence"][0]["period"] = {"kind": "interval", "start": tp("2023-07-01"), "end": tp("2024-01-01")}
    document("guidance", "Upcoming CPI data may provide room for further tightening. No numerical rate change was specified.", "central_bank_communication")
    guidance = event("guidance", "guidance", "central_bank", "monetary_policy", "policy_guidance", "conditional_tightening", "policymaker_guidance", conditional=True)
    guidance["semantic_channels"] = [{"channel": "conditional_tightening", "provenance": prov("evd_guidance", True)}]
    document("decision", "The Example Central Bank decides to raise its policy rate by 25 basis points effective April 3, 2024.", "policy_document")
    decision_event = event("decision", "rate_decision", "central_bank", "monetary_policy", "rate_decision", "rate_increase", "official_decision", numbers=[("policy_rate_change", 25, "basis_point", "absolute_change")])
    decision_event["lifecycle"].update({"expected_effective_at": tp("2024-04-03"), "previous_stage": "policymaker_guidance", "previous_event": {"event_id": "evt_guidance", "record_id": "rec_extraction_guidance"}})
    document("supplier_esg", "An allegation of environmental violations concerns Example Supplier. Customers A, B and C each independently announce a supplier investigation.")
    event("supplier_esg", "esg_allegation", "supplier", "esg", "controversy", "supplier_allegation")
    structured["supplier_esg"]["events"][0]["event_status"].update({"assertion_type": "allegation", "certainty": "uncertain"})
    for customer in ["customer_a", "customer_b", "customer_c"]:
        event("supplier_esg", "investigation_" + customer, customer, "esg", "investigation", "customer_investigation", obj_entity="supplier")
    document("technology", "Synthetic scenario: Huawei Ascend Computing announces an accelerator product; the example supplier uses this unit's technology.", "company_announcement")
    event("technology", "accelerator", "ascend", "corporate", "technology_announcement", "product_launch")
    document("repeat", "Another publication quotes the same Example Supplier environmental allegation, with no new customer action.")
    repeated = event("repeat", "esg_repeat", "supplier", "esg", "controversy", "supplier_allegation")
    repeated["event_status"].update({"assertion_type": "allegation", "certainty": "uncertain"})
    for key, data in structured.items():
        put("structured_event", key, data)
    esg = structured["supplier_esg"]
    members = [{"event": {"event_id": e["event_id"], "record_id": esg["record_id"]}, "action_id": "act_" + e["event_id"][4:]} for e in esg["events"]]
    members.append({"event": {"event_id": "evt_esg_repeat", "record_id": "rec_extraction_repeat"}, "action_id": "act_esg_allegation"})
    cluster = put("event_cluster", "supplier_esg", {**base("cluster_supplier_esg"), "event_cluster_id": "clu_supplier_esg", "registry_versions": V,
        "cluster_kind": "development", "canonical_event": members[0]["event"], "event_episode_id": "epi_supplier_esg", "child_clusters": [], "members": members,
        "reports": [{"report_id": "rpt_supplier_esg", "document": pin("document", docs["supplier_esg"]), "outlet_id": "synthetic_fixture", "provenance_root_id": "root_supplier_statement",
            "event_ids": [e["event_id"] for e in esg["events"]], "observed_at": T},
            {"report_id": "rpt_repeat", "document": pin("document", docs["repeat"]), "outlet_id": "synthetic_fixture", "provenance_root_id": "root_supplier_statement", "event_ids": ["evt_esg_repeat"], "observed_at": T}],
        "counts": {"report_count": 2, "unique_outlet_count": 1, "provenance_root_count": 1, "independent_action_count": 4},
        "first_observed_at": T, "last_observed_at": T, "availability": avail(), "status": "active", "clustering_method_version": "fixture-v1"})
    decision = {"security": {"security_id": mapping["security_id"], "record_id": mapping["record_id"]}, "decision_date": "2024-04-02", "decision_cutoff": CUTOFF,
        "market": "cn", "timezone": "Asia/Shanghai", "calendar_id": "XSHG", "calendar_version": "fixture-calendar-v1", "decision_cutoff_version": "local-eod-v1", "availability_mode": "public_information_replay"}
    link = put("event_asset", "technology", {**base("link_technology"), "event_asset_id": "lnk_technology", "registry_versions": V,
        "event": {"event_id": "evt_accelerator", "record_id": "rec_extraction_technology"}, "decision": decision,
        "target_entity_id": "ent_supplier", "origin_entity_id": "ent_ascend", "link_type": "one_hop_supplier", "event_role": "upstream",
        "graph_path": [{"relationship": pin("relationship", relationships[-1]), "from_entity_id": "ent_ascend", "to_entity_id": "ent_supplier", "traversal": "forward"}],
        "graph_distance": 1, "max_graph_distance": 1, "snapshots": snaps, "availability": avail(), "method": "deterministic", "rule_version": "one-hop-v1",
        "link_provenance": {"explanation": "Ascend unit supplies the listed target; automotive-unit links are excluded.", "supporting_entity_ids": ["ent_ascend", "ent_supplier"]}})
    context = put("market_context", "wti", {**base("context_wti", OLD), "context_id": "ctx_wti", "registry_versions": V, "name": "Synthetic WTI continuous-return definition", "instrument_type": "continuous_future",
        "universe_role": "market_context", "symbol": "WTI.CONT.FIXTURE", "provider": "synthetic_database", "provider_symbol": "WTI.CONT.FIXTURE", "natural_currency": "USD", "quote_unit": {"code": "currency_per_unit", "currency": "USD", "denominator": "barrel"},
        "timezone": "America/New_York", "calendar_id": "XCME", "calendar_version": "fixture-calendar-v1", "definition_version": "fixture-v1", "temporal": temporal(),
        "data_contract": artifact("context-row-contract"), "continuous_futures": {"roll_rule": "Roll five exchange sessions before expiry using prior session settlement; calculate returns within the active contract.",
            "roll_method_version": "fixture-v1", "adjustment": "unadjusted_returns", "decision_lag_sessions": 1, "historical_vintage_policy": "immutable_as_of",
            "required_row_fields": ["observed_at", "available_at", "active_contract_id", "raw_contract_price", "roll_event", "continuous_return", "vintage_id"], "construction_documentation": artifact("roll-method")},
        "provenance": external(), "evidence": []})
    factors = []
    specs = [("intraday_return", "traditional", "price_geometry", "close/open-1", "ratio", "market_statistics", ["close", "open"]),
        ("capacity_change", "event_semantic", "event_operations", "observed_capacity_growth_percent/100", "ratio", "event", ["capacity_growth"]),
        ("independent_action_count", "event_information", "information_state", "count(distinct action_id in selected clusters)", "count", "event", ["action_id"]),
        ("context_return", "market_context", "market_context", "latest point-in-time WTI continuous_return", "ratio", "market_context", ["continuous_return"])]
    for key, kind, family, formula, unit, namespace, fields in specs:
        factors.append(put("factor_definition", key, {**base("factor_" + key, OLD), "factor_id": "fac_" + key, "registry_versions": V, "factor_version": VERSION,
            "factor_name": key.replace("_", " "), "family": family, "factor_type": kind, "formula": {"language": "mathematical_text", "expression": formula},
            "required_fields": [{"namespace": namespace, "field": field} for field in fields], "lookback": {"sessions": 0, "window_derived": False},
            "interpretation": "Synthetic definition: " + formula, "unit": {"code": unit}, "missing_value_policy": {"method": "preserve_missing", "description": "Keep reason-coded missing values"},
            "normalization_policy": {"method": "none", "description": "Retain declared unit"}, "availability_rule": "All dependencies known before target cutoff", "status": "active"}))

    def feature(i, value, lineage):
        return {"factor": pin("factor", factors[i]), "measurement": cell(value), "known_from": T, "available_at": T, "lineage_record_ids": lineage}

    market_inputs = {"description": "Synthetic values only", "known_from": T, "available_at": T,
        "security_id": "sec_supplier_common", "open": 100, "close": 101, "continuous_return": 0.005, "currency": "CNY", "context_currency": "USD"}
    save("examples/market_inputs.json", market_inputs)
    market_artifact = {"uri": "urn:finlm:fixture:market-inputs", "sha256": hashlib.sha256((workspace_path('examples/market_inputs.json', root=ROOT)).read_bytes()).hexdigest(), "version": "fixture-v1"}

    # Add the direct capacity event to the same stock-day set.
    capacity_link = deepcopy(link)
    capacity_link.update({**base("link_capacity"), "event_asset_id": "lnk_capacity", "event": {"event_id": "evt_capacity", "record_id": "rec_extraction_interim"},
        "origin_entity_id": "ent_supplier", "link_type": "direct_mention", "event_role": "direct", "graph_path": [], "graph_distance": 0,
        "link_provenance": {"explanation": "Issuer is the capacity event's subject", "supporting_entity_ids": ["ent_supplier"]}})
    put("event_asset", "capacity", capacity_link)
    impact = put("impact_output", "rule", {**base("impact_rule"), "impact_id": "imp_rule", "decision": decision, "registry_versions": V, "snapshots": snaps,
        "model": {"model_type": "rule", "model_version": "fixture-v1", "artifact": artifact("rule")}, "availability": avail(),
        "event_assets": [pin("event_asset", link), pin("event_asset", capacity_link)], "event_clusters": [pin("event_cluster", cluster)],
        "semantic_measurements": [feature(1, 0.233, ["rec_extraction_interim"])], "information_state": [feature(2, 4, [cluster["record_id"]])],
        "learned_predictions": None, "prediction_status": "not_applicable", "prediction_missing_reason": "not_applicable"})
    target = {"target_id": "next_close_return", "target_version": "1.0.0", "mode": "raw_return", "horizons": [1, 3, 5], "offset_unit": "trading_session",
        "entry_offset": 1, "base_formula": "close[t+1+h]/close[t+1]-1", "price_convention": "total_return", "adjustment_methodology": "Point-in-time split/dividend ledger; future adjustments confined to realized labels."}
    learned = deepcopy(impact)
    learned.update({**base("impact_linear"), "impact_id": "imp_linear", "model": {"model_type": "linear", "model_version": "fixture-linear-v1",
        "artifact": artifact("linear"), "training_cutoff": "2023-12-31T00:00:00Z", "prediction_protocol": "out_of_sample", "preprocessing_version": "identity-v1"},
        "prediction_status": "available", "target_definition": target,
        "learned_predictions": [{"target_id": target["target_id"], "target_version": target["target_version"], "horizon_sessions": horizon, "measurement": cell(value), "unit": {"code": "ratio"}}
            for horizon, value in [(1, 0.001), (3, 0.002), (5, -0.001)]]})
    del learned["prediction_missing_reason"]
    put("impact_output", "linear", learned)
    manifest = {**base("manifest_fixture", "2026-09-10T00:00:00Z"), "record_type": "manifest", "dataset_id": "ds_fixture", "dataset_version": "fixture-v1", "status": "frozen",
        "schema_versions": {k: VERSION for k in ["factor", "event", "impact", "entity", "relationship"]}, "registry_versions": V,
        "feature_definitions": [pin("factor", f) for f in factors], "market_context_definitions": [pin("context", context)],
        "universe": {"universe_version": "fixture-v1", "universe_mode": "current_survivors_mvp", "definition": "Shanghai A-share engineering fixture, including STAR; synthetic security only", "membership": artifact("universe-membership"),
            "minimum_trading_age": 60, "max_continuous_suspension_sessions": 20, "exclude_statuses": ["ST", "*ST", "delisted"]}, "target_definition": target,
        "decision_cutoff_policy": {"version": "local-eod-v1", "rule": "End of target local calendar day; exclusive comparison", "availability_mode": "public_information_replay"},
        "dataset_period": {"start": "2020-01-01", "end": "2026-09-01"}, "source_dataset_version": "fixture-v1",
        "splits": [{"name": "train", "start": "2020-01-01", "end": "2022-12-31"}, {"name": "validation", "start": "2023-01-01", "end": "2023-12-31"}, {"name": "test", "start": "2024-01-01", "end": "2026-09-01"}],
        "preprocessing": {"version": "identity-v1", "fit_cutoff": "2022-12-31T15:59:59Z", "artifact": artifact("identity-preprocess")}, "row_shards": [artifact("quant-row")], "content_sha256": h("pending")}
    row = {**base("row_supplier", "2026-09-10T00:00:00Z"), "record_type": "row", "row_id": "row_supplier", "dataset_id": "ds_fixture", "dataset_version": "fixture-v1",
        "manifest_record_id": manifest["record_id"], "decision": decision, "snapshots": snaps, "impact_outputs": [pin("impact", impact)],
        "features": [feature(0, 0.01, ["rec_mapping_supplier"]), *impact["semantic_measurements"], *impact["information_state"], feature(3, 0.005, [context["record_id"]])],
        "labels": [{"horizon_sessions": horizon, "measurement": cell(ret), "entry_session": "2024-04-03", "exit_session": exit_date, "entry_close": 100,
            "exit_close": close, "observed_at": exit_date + "T07:00:00Z", "price_data_version": "fixture-total-return-v1"}
            for horizon, exit_date, close, ret in [(1, "2024-04-08", 101, 0.01), (3, "2024-04-10", 103, 0.03), (5, "2024-04-12", 105, 0.05)]]}
    row["features"][0]["lineage_record_ids"] = []
    for i in [0, 3]:
        row["features"][i]["input_artifacts"] = [{"artifact": market_artifact, "known_from": T, "available_at": T}]
    put("quant_dataset", "row", row)
    row_bytes = (workspace_path('examples/valid/quant_dataset.row.json', root=ROOT)).read_bytes()
    manifest["row_shards"] = [{"uri": "urn:finlm:fixture:quant-row", "sha256": hashlib.sha256(row_bytes).hexdigest(), "version": "fixture-v1"}]
    manifest["content_sha256"] = h(json.dumps(manifest["row_shards"], sort_keys=True, separators=(",", ":")))
    put("quant_dataset", "manifest", manifest)
    # Later lifecycle and profile states coexist with the earlier pinned history.
    later = "2024-04-04T08:00:00Z"
    raw_implementation = deepcopy(docs["decision"])
    raw_implementation.update({**base("raw_implementation", later), "document_id": "doc_implementation", "source_reference": "fixture:implementation",
        "source_url": "https://example.invalid/implementation", "headline": "SYNTHETIC: implementation", "body": "The previously announced policy rate increase took effect on April 3, 2024.",
        "published_at_original": "2024-04-04 16:00:00 +08:00", "published_at_utc": later, "published_at_et": "2024-04-04T04:00:00-04:00", "published_at_bjt": "2024-04-04T16:00:00+08:00",
        "retrieved_at_utc": later, "first_received_at": later, "availability": avail(later)})
    for label in raw_implementation["market_day_labels"]:
        label["local_date"] = "2024-04-04"
        if label["market"] == "cn":
            label.update({"day_type": "public_holiday", "holiday_name": "Qingming"})
    raw_implementation["content_hash"]["value"] = h(raw_implementation["body"])
    put("raw_news", "implementation", raw_implementation)
    implementation = deepcopy(structured["decision"])
    implementation.update({**base("extraction_implementation", later), "document_id": "doc_implementation", "source_document": pin("document", raw_implementation), "availability": avail(later)})
    implementation["document_meta"].update({"published_at": later, "title": raw_implementation["headline"], "market_day_labels": raw_implementation["market_day_labels"]})
    implementation["extraction_meta"]["generated_at"] = later
    realized = implementation["events"][0]
    realized.update({"event_id": "evt_rate_implementation", "time": temporal(later, "2024-04-03"), "quantitative_evidence": []})
    realized["action"]["description"] = raw_implementation["body"]
    realized["event_status"]["status"] = "completed"
    realized["lifecycle"] = {"stage": "implementation", "status": "active", "previous_stage": "official_decision",
        "previous_event": {"event_id": "evt_rate_decision", "record_id": "rec_extraction_decision"}, "actual_effective_at": tp("2024-04-03"), "provenance": prov("evd_rate_decision")}
    realized["evidence"][0].update({"document": pin("document", raw_implementation), "known_from": later, "quote": raw_implementation["body"], "content_sha256": h(raw_implementation["body"])})
    put("structured_event", "implementation", implementation)
    revised = deepcopy(entities["supplier"])
    revised.update({**base("entity_supplier_revision", later), "supersedes_record_id": entities["supplier"]["record_id"], "temporal": temporal(later), "snapshot_version": "2024Q2-update-v2"})
    revised["profile"]["products"] = ["Newly disclosed product scope"]
    put("entity", "supplier_revision", revised)
    limited = deepcopy(docs["guidance"])
    limited.update({**base("raw_metadata"), "document_id": "doc_metadata", "full_text_status": "not_licensed", "retention_basis": "Metadata-only synthetic licensing case"})
    del limited["body"]
    limited["content_hash"] = {"algorithm": "sha256", "value": h(limited["headline"]), "basis": "headline_utf8"}
    put("raw_news", "metadata_only", limited)
    save("examples/calendar_fixture.json", {"description": "Small synthetic validation calendar; April Qingming closures are represented. Not a production calendar feed.",
        "calendar_id": "XSHG", "calendar_version": "fixture-calendar-v1", "sessions": ["2024-04-01", "2024-04-02", "2024-04-03", "2024-04-08", "2024-04-09", "2024-04-10", "2024-04-11", "2024-04-12"]})
    invalids = []

    def invalid(key, schema, record, reason):
        save(f"examples/invalid/{key}.json", record)
        invalids.append({"schema": schema, "path": f"invalid/{key}.json", "reason": reason})

    bad = deepcopy(structured["guidance"]); del bad["events"][0]["event_id"]
    invalid("missing_event_id", "structured_event", bad, "Event identity is required")
    bad = deepcopy(docs["guidance"]); bad["published_at_utc"] = "2024-02-30T08:00:00Z"
    invalid("invalid_timestamp", "raw_news", bad, "Format checker rejects impossible dates")
    bad = deepcopy(structured["guidance"]); bad["events"][0]["lifecycle"]["actual_effective_at"] = tp("2024-04-03")
    invalid("future_lifecycle", "structured_event", bad, "Guidance cannot carry actual realization")
    bad = deepcopy(structured["decision"]); bad["events"][0]["quantitative_evidence"] = [{"magnitude": 0.0025}]
    invalid("ambiguous_measurement", "structured_event", bad, "Metric, unit, period, scope and provenance required")
    bad = deepcopy(link); bad["event"] = "evt_accelerator"
    invalid("invalid_reference", "event_asset", bad, "References pin stable ID and record ID")
    save("examples/manifest.json", {"description": "All examples are synthetic. No real-world financial assertions or usable price data.", "valid": RECORDS, "invalid": invalids})


if __name__ == "__main__":
    main()
    from align_schema_examples import align
    align()
