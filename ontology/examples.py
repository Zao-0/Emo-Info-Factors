"""Concrete synthetic cases for all required semantic distinctions."""
from workspace_paths import workspace_path
from copy import deepcopy
import hashlib
import json

from .build import ROOT, save, VERSION
from .validate import digest

T = "2024-04-02T08:00:00Z"
EARLY = "2024-03-20T08:00:00Z"


def scope(entity="ent_company", products=None, regions=None, basis="stated source metric", period="2024 report period", units=None):
    return {"entity_ids": [entity], "products": products or [], "regions": regions or [], "business_units": units or [], "segments": [], "metric_basis": basis, "period": period}


def timed(key, at=T):
    return {"record_id": "rec_" + key, "known_from": at, "available_at": at}


def provenance(eids, inferred=None, deps=None, assumptions=None):
    return {"source_type": "inferred" if inferred else "observed", "evidence_ids": eids,
        **({"rule_id": inferred} if inferred else {}), "assumptions": assumptions or [], "dependency_record_ids": deps or []}


class Case:
    def __init__(self, key, description):
        self.data = {"ontology_version": VERSION, "case_id": key, "description": "SYNTHETIC / " + description,
            **{name: [] for name in ["evidence", "entities", "security_mappings", "relationships", "exposures", "snapshots", "events", "effects", "actions", "clusters", "episodes", "links"]}}
        self.types = {x["event_type"]: x for x in json.loads((workspace_path('registries/event_taxonomy_v1.json', root=ROOT)).read_text(encoding="utf-8"))["entries"]}
        self.entity("company", "示例上市公司", listed=True)

    def entity(self, key, name, listed=False, parents=None, industry=None, entity_type=None):
        entity = {**timed("entity_" + key, EARLY), "entity_id": "ent_" + key, "name": name, "entity_type": entity_type or ("listed_company" if listed else "business_unit" if parents else "private_company"),
            "parent_entity_ids": parents or [], "industry_ids": industry or [], "security_ids": ["sec_" + key] if listed else []}
        self.data["entities"].append(entity)
        if listed:
            self.data["security_mappings"].append({**timed("security_" + key, EARLY), "security_id": "sec_" + key, "entity_id": "ent_" + key,
                "symbol": key.upper() + ".FIXTURE", "exchange_mic": "XSHG", "currency": "CNY", "valid_from": {"precision": "year", "value": "2020"}, "valid_to": None})
        return entity

    def evidence(self, key, text, at=T, document=None, outlet="synthetic_fixture", root=None):
        evidence = {**timed("evidence_" + key, at), "evidence_id": "evd_" + key, "document_id": "doc_" + (document or key),
            "outlet_id": outlet, "provenance_root_id": "root_" + (root or document or key), "source_role": "supplied_document", "source_version": "fixture-1",
            "source_reference": "synthetic:" + key, "text": text, "content_sha256": hashlib.sha256(text.encode()).hexdigest()}
        self.data["evidence"].append(evidence)
        return evidence

    def event(self, key, typ, subtype, text, actor="ent_company", objects=None, state="actual", stage="formal_announcement", sc=None, at=T, evidence=None, occurrence=None):
        evidence = evidence or self.evidence(key, text, at)
        sc = sc or scope(actor)
        identity = {"actor_entity_ids": [actor], "object_entity_ids": sorted(objects or []), "event_type": typ, "event_subtype": subtype,
            "scope_key": json.dumps(sc, sort_keys=True, ensure_ascii=False), "occurrence_key": occurrence or "source-action:" + key}
        fingerprint = digest(identity); aid = "act_" + fingerprint[:24]
        event = {**timed("event_" + key, at), "event_id": "evt_" + key, "document_id": evidence["document_id"],
            "driver_ids": [], "industry_ids": [], "related_entity_ids": [],
            "taxonomy": {"event_family": self.types[typ]["event_family"], "event_type": typ, "event_subtype": subtype},
            "actor_entity_ids": [actor], "object_entity_ids": objects or [], "scope": sc, "statement": text,
            "assertion_status": "expectation" if state in ["conditional", "expected"] else "reported_fact", "lifecycle_stage": stage, "state": state,
            "economic_action_id": aid, "measurements": [], "evidence_ids": [evidence["evidence_id"]]}
        self.data["events"].append(event)
        action = next((a for a in self.data["actions"] if a["economic_action_id"] == aid), None)
        if action:
            action["event_ids"].append(event["event_id"])
            action["identity_evidence_ids"].append(evidence["evidence_id"])
            action["known_from"] = action["available_at"] = max(action["known_from"], at)
        else:
            self.data["actions"].append({**timed("action_" + key, at), "economic_action_id": aid, "identity": identity, "identity_fingerprint": fingerprint,
                "identity_status": "resolved", "identity_evidence_ids": [evidence["evidence_id"]], "identity_explanation": "同一主体、动作、对象、范围与具名源动作锚点；数值和转载机构不参与身份计算", "event_ids": [event["event_id"]]})
        return event

    def measurement(self, event, key, metric, value, unit="percent", value_type="relative_change", sc=None, currency=None):
        measurement = {"measurement_id": "msr_" + key, "metric": metric, "value": value, "unit": {"code": unit, **({"currency": currency} if currency else {})},
            "value_type": value_type, "scope": sc or event["scope"], "period":{'kind':'unspecified','label':(sc or event['scope'])['period']}, "evidence_ids": event["evidence_ids"], "provenance": provenance(event["evidence_ids"])}
        event["measurements"].append(measurement)
        return measurement

    def effect(self, event, key, channel, direction, measurement=None, role="direct", inferred=None, sc=None, target=None, link=None, components=None, state=None, unsigned=False, assumptions=None, deps=None):
        basis = {"unknown": "no_direction_evidence", "not_applicable": "categorical_transition", "mixed": "opposing_components", "unchanged": "explicit_stability"}.get(direction, "rule_inference" if inferred else "explicit_change")
        effect = {**timed("effect_" + key, event["known_from"]), "effect_id": "eff_" + key, "event_id": event["event_id"], "channel_id": channel,
            "economic_direction": direction, "direction_basis": basis, "direction_evidence_status": "insufficient" if direction == "unknown" else "supported",
            "perspective": "target" if target else "source", "entity_id": target or event["actor_entity_ids"][0], "scope": sc or event["scope"], "state": state or event["state"],
            "measurement_refs": [{"measurement_id": measurement["measurement_id"], "role": role}] if measurement else [], "components": components or [],
            "provenance": provenance(event["evidence_ids"], inferred, deps, assumptions or (["源内语义解释；不推断证券收益"] if inferred else []))}
        if link: effect["link_id"] = link["link_id"]
        if unsigned: effect["unsigned_change"] = {"value": abs(measurement["value"]), "measurement_id": measurement["measurement_id"]}
        self.data["effects"].append(effect)
        return effect

    def relation(self, key, source, target, typ, sc):
        e = self.evidence("relationship_" + key, "已披露具名技术产品的供应合同，经济关系自2023年存在。", EARLY)
        rel = {**timed("relationship_" + key, EARLY), "relationship_id": "rel_" + key, "source_entity_id": source, "target_entity_id": target,
            "relationship_type": typ, "scope": sc, "valid_from": {"precision": "month", "value": "2023-10"}, "valid_to": None, "status": "active", "provenance": provenance([e["evidence_id"]])}
        self.data["relationships"].append(rel)
        return rel

    def exposure(self, key, kind, driver, source_channel, target_channel, sc):
        e = self.evidence("exposure_" + key, "示例公司披露该驱动对应的业务暴露及适用区域。", EARLY)
        exposure = {**timed("exposure_" + key, EARLY), "exposure_id": "exp_" + key, "entity_id": "ent_company", "exposure_kind": kind,
            "driver_id": driver, "driver_channel_id": source_channel, "target_channel_id": target_channel, "sensitivity": "same_direction", "scope": sc,
            "valid_from": {"precision": "year", "value": "2023"}, "valid_to": None, "provenance": provenance([e["evidence_id"]])}
        self.data["exposures"].append(exposure)
        return exposure

    def link(self, event, key, method, support=None, path=None, hierarchy=None, driver=None, industry=None, sc=None):
        # Each fixture freezes a known support set; actual producers pin storage records.
        if not self.data["snapshots"]:
            for kind, collection in [("entity", "entities"), ("relationship", "relationships"), ("exposure", "exposures"), ("security_mapping", "security_mappings")]:
                self.data["snapshots"].append({"snapshot_id": "snp_" + kind, "version": "2024Q2-fixture-v1", "kind": kind, "known_from": "2024-03-31T23:00:00Z", "available_at": "2024-03-31T23:00:00Z",
                    "member_record_ids": [r["record_id"] for r in self.data[collection]]})
        link = {**timed("link_" + key, event["known_from"]), "link_id": "lnk_" + key, "event_id": event["event_id"], "target_entity_id": "ent_company", "security_id": "sec_company",
            "event_role": {"direct_entity": "direct", "entity_hierarchy": "direct", "relationship_graph": "upstream", "profile_exposure": "exposure", "industry_scope": "industry", "macro_exposure": "macro", "regulatory_exposure": "regulatory"}[method],
            "linkage_method": method, "decision_cutoff": event["known_from"][:10] + "T15:59:59.999999Z", "availability_mode": "public_information_replay",
            "snapshot_ids": [s["snapshot_id"] for s in self.data["snapshots"]], "support_record_ids": ["rec_entity_company", "rec_security_company"] + (support or []),
            "path": path or [], "hierarchy_path": hierarchy or [], "scope": sc or event["scope"], "rule_id": "link_" + method + "_v1",
            "explanation": "按本体登记规则及所引用的时点证据纳入目标资产候选集；不自动判断经济效应或证券回报", "max_graph_hops": 1}
        if method != "relationship_graph":
            del link["path"]; del link["max_graph_hops"]
        if method != "entity_hierarchy": del link["hierarchy_path"]
        if driver: link["driver_id"] = driver
        if industry: link["industry_id"] = industry
        self.data["links"].append(link)
        return link

    def finish(self, episode=False, transitions=None):
        for i, action in enumerate(self.data["actions"]):
            selected = [e for e in self.data["events"] if e["event_id"] in action["event_ids"]]
            eids = list(dict.fromkeys(eid for e in selected for eid in e["evidence_ids"]))
            ledger = [e for e in self.data["evidence"] if e["evidence_id"] in eids]
            self.data["clusters"].append({**timed("cluster_" + str(i), action["known_from"]), "event_cluster_id": "clu_action_" + str(i), "economic_action_id": action["economic_action_id"],
                "event_ids": action["event_ids"], "report_evidence_ids": eids, "counts": {"report_count": len({e["document_id"] for e in ledger}), "unique_outlet_count": len({e["outlet_id"] for e in ledger}),
                    "provenance_root_count": len({e["provenance_root_id"] for e in ledger}), "independent_action_count": 1}})
        if episode:
            at = max(a["known_from"] for a in self.data["actions"])
            self.data["episodes"].append({**timed("episode_" + self.data["case_id"], at), "event_episode_id": "epi_" + self.data["case_id"], "title": self.data["description"],
                "economic_action_ids": [a["economic_action_id"] for a in self.data["actions"]], "transitions": transitions or [], "independent_action_count": len(self.data["actions"])})
        save("examples/" + self.data["case_id"] + ".json", self.data)


def build():
    c = Case("mixed_regional_demand", "重要相反内部发展优先mixed；总量稳定独立保留测量，新渠道不是虚构新增订单")
    e = c.event("mixed_orders", "demand_update", "order_measurement", "国内订单下降10%，美洲订单上升12%，尚无可比汇总订单量。")
    c.effect(e, "mixed_orders", "demand", "mixed", components=[{"direction": "decrease", "scope": scope(regions=["CN"]), "evidence_ids": e["evidence_ids"]},
        {"direction": "increase", "scope": scope(regions=["Americas"]), "evidence_ids": e["evidence_ids"]}])
    e = c.event("stable_total", "demand_update", "order_measurement", "国内和欧洲订单下滑，澳洲和美洲新设销售渠道，总订单大致稳定。", sc=scope(basis="total_orders"))
    m = c.measurement(e, "stable_total", "total_order_change", 0)
    c.effect(e, "stable_total", "demand", "mixed", m, role="context", components=[
        {"direction": "decrease", "scope": scope(regions=["CN", "Europe"], basis="orders"), "evidence_ids": e["evidence_ids"]},
        {"direction": "increase", "scope": scope(regions=["Australia", "Americas"], basis="sales_channel_coverage; not realized orders"), "evidence_ids": e["evidence_ids"]}])
    e = c.event("small_total", "demand_update", "order_measurement", "欧洲订单下降18%，拉美与澳洲销售强劲增长，总出货同比仅增长1%。")
    m = c.measurement(e, "small_total", "shipment_change", 1)
    c.effect(e, "small_total", "demand", "mixed", m, role="context", components=[
        {"direction": "decrease", "scope": scope(regions=["Europe"], basis="orders"), "evidence_ids": e["evidence_ids"]},
        {"direction": "increase", "scope": scope(regions=["Latin_America", "Australia"], basis="sales"), "evidence_ids": e["evidence_ids"]}])
    e = c.event("genuine_stable", "demand_update", "order_measurement", "总订单与各地区订单均大致稳定，无重要相反内部变化。")
    c.effect(e, "genuine_stable", "demand", "unchanged")
    c.finish()

    c = Case("brands_facilities_hiring", "同一文件拆出品牌、工厂、研究设施和计划招聘四个动作")
    c.entity("brand_unit", "示例新品牌业务单元", parents=["ent_company"])
    source = c.evidence("expansion_document", "集团创建2个子品牌、设立新工厂和研究所，并计划未来两年新增70名工程师与科学家。")
    brand = c.event("brands", "organization_action", "brand_creation", source["text"], objects=["ent_brand_unit"], evidence=source)
    m = c.measurement(brand, "brands", "new_brand_count", 2, "count", "count")
    c.effect(brand, "brands", "organizational_structure", "not_applicable", m, role="context")
    c.link(brand, "brands", "entity_hierarchy", ["rec_entity_brand_unit"], hierarchy=["ent_brand_unit", "ent_company"])
    factory = c.event("factories", "facility_action", "factory_opening", source["text"], evidence=source)
    c.effect(factory, "factory_capacity", "capacity", "unknown")
    research = c.event("research", "research_action", "research_facility_creation", source["text"], evidence=source)
    c.effect(research, "research", "research_resources", "increase", inferred="map_research_action__research_resources", assumptions=["新设施增加研发资源；不代表研究成果或生产能力已经增加"])
    hiring = c.event("hiring", "workforce_action", "hiring", source["text"], state="planned", evidence=source, sc=scope(basis="technical_headcount", period="next_two_years"))
    m = c.measurement(hiring, "hiring", "headcount_change", 70, "count", "absolute_change")
    c.effect(hiring, "hiring", "workforce", "increase", m, unsigned=True)
    c.finish(episode=True)

    c = Case("customer_base_composition", "客户数量扩展与客户结构改变分别表示")
    e = c.event("customer_expansion", "customer_composition_update", "customer_segment_entry", "女性品牌成功进入男性品类并获得1000名新增男性客户。原有女性客户规模不变。", sc=scope(basis="new_male_customers"))
    m = c.measurement(e, "customer_count", "customer_count", 1000, "count", "absolute_change")
    c.effect(e, "customer_base", "customer_base", "increase", m, unsigned=True)
    c.effect(e, "composition", "customer_composition", "not_applicable", m, role="context")
    e = c.event("d2c", "customer_composition_update", "channel_model_transition", "公司从仅B2B进入D2C，未披露客户数量变化。")
    c.effect(e, "d2c", "customer_composition", "not_applicable")
    c.effect(e, "d2c_count", "customer_base", "unknown")
    c.finish()

    c = Case("customer_risk", "客户付款能力恶化不等同客户数量减少")
    c.entity("customer", "示例主要客户")
    e = c.event("customer_payment", "customer_risk_update", "payment_deterioration", "主要客户流动性恶化且延期付款，采购合同尚未取消。", objects=["ent_customer"])
    c.effect(e, "customer_payment", "customer_risk", "increase", inferred="map_customer_risk_update__customer_risk", assumptions=["延期付款提高回款风险；不声称客户已流失"])
    c.finish()

    c = Case("capacity_and_capex", "产能变化30%与100亿美元资本开支水平不可混为同一变化量")
    e = c.event("capacity_plan", "capacity_update", "capacity_plan", "计划产能增加30%，配套资本开支100亿美元；没有披露此前开支基准。", state="planned", sc=scope(products=["semiconductor"], period="announced_plan"))
    capacity = c.measurement(e, "capacity", "capacity_change", 30)
    capex = c.measurement(e, "capex", "capex", 10000000000, "currency", "level", currency="USD")
    c.effect(e, "capacity", "capacity", "increase", capacity, unsigned=True)
    c.effect(e, "capex", "capital_expenditure", "unknown", capex)
    c.effect(e, "potential_supply", "supply_availability", "increase", inferred="infer_capacity_to_potential_supply", assumptions=["同类芯片潜在供给能力；是否交付取决于投产和利用率"], state="planned")
    c.finish()

    c = Case("supplier_esg_episode", "三篇转载是一项争议动作；三家客户调查是另外三项独立动作")
    e = c.event("allegation", "controversy_action", "environmental_allegation", "示例供应商被指违反环境规定，尚未有最终认定。", occurrence="original_environmental_allegation:case_01")
    e["assertion_status"] = "allegation"
    c.effect(e, "allegation_risk", "legal_risk", "unknown")
    for key, outlet in [("repeat_a", "reuters"), ("repeat_b", "bloomberg")]:
        evd = c.evidence(key, "转载同一环境争议声明，没有新增事实。", outlet=outlet, root="allegation")
        repeated = c.event(key, "controversy_action", "environmental_allegation", evd["text"], evidence=evd, occurrence="original_environmental_allegation:case_01")
        repeated["assertion_status"] = "allegation"
    transitions = []
    for i in ["a", "b", "c"]:
        actor = "ent_customer_" + i
        c.entity("customer_" + i, "独立客户" + i)
        investigated = c.event("investigation_" + i, "investigation_action", "customer_investigation", "客户" + i + "独立宣布调查该供应商。", actor=actor, objects=["ent_company"])
        investigated['review_trigger'] = 'concrete_allegation'
        c.effect(investigated, "customer_risk_" + i, "customer_risk", "unknown")
        transitions.append({"from_action_id": e["economic_action_id"], "to_action_id": investigated["economic_action_id"], "relation": "responds_to", "known_from": T, "evidence_ids": investigated["evidence_ids"]})
    c.finish(episode=True, transitions=transitions)

    c = Case("policy_guidance_decision", "指引、决定和实施是连续过程中的不同动作，早期记录不含未来实现")
    c.entity("central_bank", "示例中央银行", entity_type="central_bank")
    e = c.event("guidance", "policy_communication", "forward_guidance", "未来CPI可能为进一步收紧提供空间；没有明确加息幅度。", actor="ent_central_bank", state="conditional", stage="policymaker_guidance")
    c.effect(e, "guidance", "monetary_stance", "increase", inferred="map_policy_communication__monetary_stance", assumptions=["仅表示条件性收紧倾向，未承诺调整利率"])
    c.effect(e, "guidance_rate", "policy_rate", "unknown")
    decision = c.event("rate_decision", "rate_action", "policy_rate_setting", "决定政策利率上调25个基点，次日生效。", actor="ent_central_bank", state="planned", stage="official_decision", at="2024-04-03T08:00:00Z", sc=scope("ent_central_bank", basis="policy_rate", period="effective_2024_04_04"))
    m = c.measurement(decision, "rate", "policy_rate_change", 25, "basis_point", "absolute_change")
    c.effect(decision, "rate", "policy_rate", "increase", m, unsigned=True)
    realization = c.event("rate_implementation", "rate_action", "policy_rate_setting", "此前宣布的政策利率上调现已实施。", actor="ent_central_bank", stage="implementation", at="2024-04-04T08:00:00Z")
    c.effect(realization, "rate_implementation", "policy_rate", "increase")
    exposure = c.exposure("bank_rates", "macro", "policy_rate_domestic", "policy_rate", "cost", scope(basis="funding_rate_exposure"))
    decision["driver_ids"] = ["policy_rate_domestic"]
    c.link(decision, "bank_rates", "macro_exposure", [exposure["record_id"]], driver="policy_rate_domestic")
    transitions = [{"from_action_id": source["economic_action_id"], "to_action_id": target["economic_action_id"], "relation": rel,
        "known_from": target["known_from"], "evidence_ids": target["evidence_ids"]} for source,target,rel in [(e,decision,"decides_after"),(decision,realization,"implements")]]
    c.finish(episode=True, transitions=transitions)

    c = Case("private_technology_link", "非上市技术业务通过时点供应关系连接上市使用方，发布产品不自动证明性能提升")
    c.entity("private_group", "示例非上市科技集团")
    c.entity("accelerator_unit", "示例加速器业务", parents=["ent_private_group"])
    c.entity("automotive_unit", "同集团汽车业务", parents=["ent_private_group"])
    sc = scope("ent_accelerator_unit", products=["accelerator"], units=["ent_accelerator_unit"])
    rel = c.relation("technology_supply", "ent_accelerator_unit", "ent_company", "technology_supplier_to", sc)
    e = c.event("release", "product_action", "product_launch", "示例非上市集团的加速器业务发布新产品，没有披露同口径性能提升。", actor="ent_accelerator_unit", sc=sc)
    c.effect(e, "release", "product_portfolio", "not_applicable")
    c.effect(e, "capability", "technology_capability", "unknown")
    c.link(e, "technology", "relationship_graph", [rel["record_id"], "rec_entity_accelerator_unit"], path=[{"relationship_id": rel["relationship_id"], "from_entity_id": "ent_accelerator_unit", "to_entity_id": "ent_company"}])
    c.finish()

    c = Case("commodity_cost_exposure", "谷物价格下降0.36%→饲料原料成本压力下降，不能直接复制为全公司成本降幅")
    c.entity("cereals", "示例谷物价格基准", entity_type="commodity")
    sc = scope("ent_cereals", products=["cereals"], basis="spot_price_index", period="2024 annual change")
    e = c.event("cereal_price", "commodity_update", "commodity_price_measurement", "同一谷物现货价格基准2024年净变动为-0.36%。", actor="ent_cereals", sc=sc)
    m = c.measurement(e, "cereal_price", "commodity_price_change", -0.36)
    c.effect(e, "cereal_price", "commodity_pricing", "decrease", m, unsigned=True)
    target_scope = scope(products=["cereal_feed"], basis="unhedged_input_cost_pressure", period="2024 annual change")
    exposure = c.exposure("cereal_input", "input_commodity", "cereal_spot_index", "commodity_pricing", "cost", target_scope)
    e["driver_ids"] = ["cereal_spot_index"]
    link = c.link(e, "cereal_cost", "profile_exposure", [exposure["record_id"]], driver="cereal_spot_index", sc=target_scope)
    c.effect(e, "cereal_cost", "cost", "decrease", m, role="proxy", inferred="infer_input_price_to_cost", target="ent_company", link=link,
        sc=target_scope, state="conditional", deps=[exposure["record_id"]], assumptions=["仅指匹配基准的未对冲投入部分", "采购时点、用量及其他投入价格不变", "没有成本权重、合同和套保数据，不能输出企业总成本百分比"])
    c.finish()

    c = Case("governance_change", "CEO更替属于结构状态变化，不假设治理水平升降")
    e = c.event("ceo", "management_action", "executive_replacement", "董事会任命新的CEO接替原任CEO。")
    c.effect(e, "governance", "governance_structure", "not_applicable")
    c.link(e, "governance", "direct_entity")
    c.finish()

    c = Case("industry_inventory", "行业范围按时点成员身份关联")
    c.data["entities"][0]["industry_ids"] = ["semiconductors"]
    c.entity("industry", "示例半导体行业", entity_type="industry")
    e = c.event("industry_inventory", "industry_update", "industry_inventory_update", "行业报告显示半导体行业库存上升，但未披露数值。", actor="ent_industry")
    c.effect(e, "industry_inventory", "inventory", "increase")
    e["industry_ids"] = ["semiconductors"]
    c.link(e, "industry_inventory", "industry_scope", industry="semiconductors")
    c.finish()

    c = Case("regulatory_scope", "监管关联必须匹配司法管辖和受影响业务")
    c.entity("regulator", "示例监管机构", entity_type="regulator")
    c.entity("gaming_industry", "示例游戏行业", entity_type="industry")
    e = c.event("gaming_rule", "regulatory_action", "rule_adoption", "中国境内网络游戏新增实名合规要求。", actor="ent_regulator", objects=["ent_gaming_industry"], sc=scope("ent_gaming_industry", products=["online_gaming"], regions=["CN"]))
    effect = c.effect(e, "gaming_rule", "regulatory_burden", "increase")
    effect["entity_id"] = "ent_gaming_industry"
    exposure = c.exposure("gaming_cn", "regulatory", "online_gaming_cn", "regulatory_burden", "regulatory_burden", scope(products=["online_gaming"], regions=["CN"]))
    e["driver_ids"] = ["online_gaming_cn"]
    c.link(e, "gaming", "regulatory_exposure", [exposure["record_id"]], driver="online_gaming_cn")
    c.finish()


if __name__ == "__main__": build()
