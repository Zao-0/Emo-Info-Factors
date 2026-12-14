"""Author the consumable ontology release. No extraction or model implementation."""
import hashlib
import json
from pathlib import Path
from workspace_paths import ONTOLOGY_ROOT

ROOT = ONTOLOGY_ROOT
VERSION = "1.0.0-rc1"


def save(path, data):
    destination = ROOT / path
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def table(text):
    return [line.strip().split("|") for line in text.strip().splitlines() if line.strip()]


def registry(name, entries, **extra):
    save("registries/" + name + "_v1.json", {"registry_namespace": "finlm.ontology", "registry_id": name, "registry_version": VERSION, "entries": entries, **extra})


def build_registries():
    directions = table("""
increase|同口径经济量上升|必须存在可比较基准或明确上升陈述|成本上升，不代表资产回报上升|仅给出10亿元支出水平不能推断同比增加
decrease|同口径经济量下降|必须存在可比较基准或明确下降陈述|谷物价格变动-0.36%|负利润水平不等于利润继续下降
unchanged|明确表示稳定或无重大变化|需要明确稳定陈述或同口径零变化|维持全年产能指引|未披露产能不能标成不变
mixed|同维度内存在重要且相反的已支持变化|至少两个不同范围的上升与下降成分，且当前汇总口径无法用一个方向充分表示|区域订单下降而其他区域销售强劲，总出货+1%仍为mixed|模型不确定不是混合；总量稳定不覆盖重要相反内部发展
unknown|维度已知但方向证据不足|缺少基准、明确方向或方向被相互冲突的来源否定|审查定价安排|不知道属于什么通道应进入待标注队列，而非任意选通道
not_applicable|该维度没有有意义的有序变化轴|只用于结构通道|CEO更替、客户从B2B转向D2C|新增2个品牌不等于组织结构上升
""")
    registry("economic_directions", [{"direction_id": i, "definition": d, "valid_usage": v, "example": e, "invalid_usage": x,
        "allowed_modes": ["structural"] if i == "not_applicable" else ["scalar", "ordinal"]} for i,d,v,e,x in directions],
        decision_order=["无有序轴→not_applicable", "重要相反内部发展→mixed；总量另存measurement", "无重要相反发展且明确稳定→unchanged", "同口径明确变化→increase/decrease", "剩余方向不足→unknown"],
        notes=["不新增positive/negative；certainty、conditionality和lifecycle独立存储", "unknown不表示零；unchanged允许近似稳定但阈值必须来自源或版本化标注规则", "来源互相矛盾用unknown加conflicting_sources，不当作mixed"])

    # id, label, mode, positive axis, representative metric, exclusion, related channels
    channels = table("""
revenue|收入|scalar|同一收入定义、币种、期间和业务范围的收入更高|revenue|销量增长不能单独证明收入增长|demand,pricing
profitability|盈利水平或比率|scalar|所声明利润或利润率指标更高；两者不可直接合并|profit_margin|负利润水平不能据此判断变化方向|revenue,cost
cash_flow|现金流|scalar|所声明现金流净额更大；经营与投资现金流分开|operating_cash_flow|利润不等于现金流|liquidity,profitability
liquidity|资金流动性|scalar|可支配现金和短期融资余量更大|cash_balance|市值不是可支配现金|cash_flow,debt
debt|债务负担|scalar|所声明有息债务余额或杠杆指标更大|debt_balance|发债所得不等于净债务增加|liquidity,cost
capital_expenditure|资本投入|scalar|可比期间或计划下的资本开支金额更大|capex|新计划总额没有基准时方向unknown；不是当期经营费用|capacity,research_resources
capital_distribution|资本分配给出资人|scalar|现金股利或回购所声明支出更大|distribution_amount|宣布回购额度不等于已经实施|equity_share_count,liquidity
equity_share_count|权益份额数量|scalar|同类已发行或流通股份数量更大|share_count|股价改变不是份额改变|capital_distribution,market_structure
demand|需求和订单|scalar|同一订单、销量或购买意愿口径的需求更大|order_volume|新增销售渠道不直接证明订单增加|customer_base,revenue
production|实际产出|scalar|同一期间实际生产的产品或服务数量更大|production_volume|建设新厂不等于当期产出增加|capacity,supply_availability
capacity|生产服务能力|scalar|指定设施或系统可实现的生产服务能力更大|capacity_change|潜在产能不能当作已投产产量|production,capacity_utilization
capacity_utilization|产能利用率|scalar|同一产能基准下已使用比例更高|utilization_rate|产能扩张本身不决定利用率|capacity,production
inventory|存货|scalar|同一品类和计量口径的存货量或账面金额更大|inventory_level|存货量和存货价格应区分|demand,production
pricing|产品服务价格|scalar|同一产品条款、币种和基准的售价或报价更高|price_change|收入增长不直接证明提价|revenue,customer_base
cost|经济成本|scalar|指定成本组成、总成本或单位成本口径更高|cost_change|原料现货价格变化不能直接等同全公司成本变化|commodity_pricing,profitability
supply_availability|供给可获得性|scalar|指定产品投入的可用数量或交付能力更大|supply_volume|供应商股价下跌不是供给减少|supplier_risk,production
customer_base|客户覆盖规模|scalar|已获取客户数量或有证据支持的可服务客户覆盖扩大|customer_count|产品面向新群体但尚无渠道或需求证据不证明已获客户|customer_composition,demand
customer_risk|客户经济风险|ordinal|既有客户购买、付款、留存或集中依赖风险更高|customer_concentration|客户数变多不等于风险变高；集中度是风险代理|customer_base,liquidity
supplier_risk|供应商经济风险|ordinal|投入供应中断、合规、质量或依赖风险更高|supplier_concentration|供应商扩产不是自动降低风险|supply_availability,operational_risk
workforce|员工和人才数量|scalar|指定职能、技能和用工口径的人数更大|headcount_change|成立研究所不证明已经增员|research_resources,organizational_structure
research_resources|研发资源|scalar|所声明研发投入、设施或资源数量更大|research_spending|研发支出不等于技术成功|workforce,technology_capability
technology_capability|技术能力|ordinal|针对明确性能、成熟度或可行性的技术能力更强|benchmark_performance|发布产品或增加研发不能无证据升级技术能力|research_resources,product_portfolio
market_access|市场准入与覆盖|ordinal|合法或运营上可进入的市场范围更广|accessible_markets|可进入市场不等于已实现销售|customer_base,trade_barriers
regulatory_burden|合规要求负担|ordinal|指定主体所需遵守的义务、限制或合规负担更高|compliance_cost|获批新产品本身不意味着合规负担减少|market_access,legal_risk
legal_risk|法律风险|ordinal|诉讼、执法或责任暴露的风险更高|claim_amount|索赔金额不是确定赔偿金额|regulatory_burden,operational_risk
environmental_impact|环境影响|scalar|指定排放、资源消耗或环境负荷指标更高|emissions|降低排放不等于提高盈利；不同污染物不可相加|regulatory_burden,operational_risk
operational_risk|运营中断风险|ordinal|安全、网络、设施或运营连续性风险更高|outage_duration|计划维护不自动代表风险上升|supplier_risk,production
policy_rate|政策利率|scalar|同一政策工具的利率数值更高|policy_rate_change|货币收紧指引未必表示加息|monetary_stance,cost
monetary_stance|货币约束程度|ordinal|相对基准的货币条件或政策立场更紧|reserve_requirement_change|加息不能自动确定银行收益方向|policy_rate,liquidity
fiscal_spending|财政支出|scalar|同一预算、执行或计划口径下的公共支出更大|fiscal_spending_change|预算批准不等于现金已经支出|macro_activity,tax_burden
tax_burden|税负|scalar|同一税种与税基口径的法定税率或税款更高|tax_rate_change|税收收入增长不直接等于税率提高|cost,fiscal_spending
trade_barriers|跨境贸易限制|ordinal|关税、配额、许可或禁止条件更严|tariff_change|签署合作声明不自动降低实际壁垒|market_access,cost
macro_activity|宏观经济活动|scalar|明确实际GDP、投资或活动量指标更高|gdp_growth|GDP增长率放缓不等于GDP水平下降|employment,demand
inflation|通胀速度|scalar|同一价格指数的通胀率更高|inflation_rate_change|通胀下降仍可能伴随价格水平上涨|commodity_pricing,policy_rate
employment|宏观就业|scalar|就业人数或就业率更高；失业率需显式反向换轴|employment_change|失业率上升不能标就业increase|workforce,macro_activity
fx_rate|汇率报价|scalar|指定基础货币和报价货币的一单位基础货币报价更高|fx_quote_change|未声明货币对不得描述本币升贬值|cost,pricing
commodity_pricing|大宗商品价格|scalar|同一品种、等级、交割、币种及现货或期货基准价格更高|commodity_price_change|期货换月价差不能当作经济价格变化|cost,pricing
market_liquidity|市场交易流动性|ordinal|按明确深度、成交便利度等口径的交易流动性更好|market_depth|价差升高不是流动性increase|market_volatility,market_structure
market_volatility|市场波动|scalar|同一资产、窗口及估计方法的波动幅度更高|volatility_change|单次上涨不是波动率增加|market_liquidity,narrative_intensity
narrative_sentiment|叙事语气|ordinal|对指定经济主体或主题的语气更乐观、更有利；不表示证券收益方向|sentiment_score|报道数量增加不代表语气更乐观；正式评级另存动作|narrative_intensity
research_rating|正式研究评级|ordinal|同一机构、评级体系和覆盖对象下正式研究评价更有利；表示发布者意见而非本系统收益判断|research_rating_score|评级初次覆盖无前值时unknown；语气更乐观不等于评级上调|narrative_sentiment,valuation
valuation|估值评估|scalar|同一证券或经济资产、币种、模型和期限下的目标估值或估值倍数更高|target_price_change|分析师目标价不等于企业产品售价或已实现证券回报|research_rating,pricing
credit_risk|信用风险|ordinal|明确债务主体或债项的违约或信用损失风险更高|credit_spread|评级调升需按评级刻度反向映射风险；ST标记本身为类别状态|legal_risk,liquidity
governance_risk|治理风险|ordinal|有证据的治理失效、控制缺陷或诚信风险更高|governance_risk_score|治理成员更替不自动提高治理风险|governance_structure,legal_risk
narrative_intensity|叙事关注度|scalar|指定主题的有去重和覆盖说明的讨论或关注强度更高|mention_count|新闻语气不代表实际事件数量或价格预测|demand,market_volatility
governance_structure|治理结构|structural|无统一正轴|board_member_count|CEO更替不能标治理increase|organizational_structure,legal_risk
organizational_structure|组织结构|structural|无统一正轴|new_brand_count|新增两个品牌不能代表组织质量或方向|governance_structure,workforce
customer_composition|客户构成|structural|无统一正轴|segment_share|B2B转D2C不是客户数量自动增加|customer_base,business_model
business_model|商业模式|structural|无统一正轴|subscription_share|转订阅制不自动等于收入提高|customer_composition,pricing
product_portfolio|产品组合|structural|无统一正轴|product_count|发布新产品不自动等于技术性能提高|technology_capability,customer_base
strategic_relationship|战略合作状态|structural|无统一正轴|partner_count|合作签约不等于供应已发生|supplier_risk,organizational_structure
market_structure|市场制度和证券状态|structural|无统一正轴|lot_size|停牌、上市、指数调整不预设收益方向|market_liquidity,equity_share_count
""")
    channel_entries = []
    for cid, name, mode, axis, metric, exclusion, related in channels:
        channel_entries.append({"channel_id": cid, "name": name, "definition": axis if mode != "structural" else name + "的类别、构成、组织安排或状态发生变化",
            "positive_axis_definition": None if mode == "structural" else axis, "direction_mode": mode,
            "whether_direction_is_applicable": mode != "structural", "allowed_directions": ["not_applicable"] if mode == "structural" else ["increase", "decrease", "unchanged", "mixed", "unknown"],
            "typical_measurements": [metric], "measurement_policy": "optional_explanatory" if mode == "structural" else "optional_direct_or_proxy",
            "examples": [(name + "发生明确结构变更") if mode == "structural" else ("同口径" + name + "指标明确高于上期")],
            "counterexamples": [exclusion], "related_channels": related.split(","), "typical_event_mappings": []})

    next(c for c in channel_entries if c['channel_id']=='profitability')['typical_measurements'].append('earnings_estimate')
    # Families carry breadth; type and subtype identify economic actions, not their return sign.
    rows = table("""
financial_performance|performance_report|财务经营指标披露|periodic_results,earnings_guidance,results_restatement|revenue,profitability,cash_flow
financial_performance|revenue_update|收入和销售指标更新|revenue_measurement,sales_measurement|revenue,pricing,demand
financial_performance|profit_update|利润和利润率更新|profit_measurement,margin_measurement,impairment|profitability,cost
financial_performance|cash_update|现金流与营运资金更新|cash_flow_measurement,working_capital_update|cash_flow,liquidity
operations|demand_update|订单与需求信息|order_measurement,order_contract,demand_guidance|demand,revenue
operations|production_update|产出量与生产计划|production_measurement,production_plan|production,supply_availability
operations|capacity_update|能力变化或能力指引|capacity_measurement,capacity_plan,capacity_guidance|capacity,capital_expenditure
operations|facility_action|设施运行行为|factory_opening,factory_closure,facility_suspension,facility_restart|capacity,production,operational_risk
operations|inventory_update|存货信息|inventory_measurement,inventory_writeoff|inventory,cost
operations|price_update|企业报价或定价安排|price_measurement,pricing_review,price_contract|pricing
operations|cost_update|成本变动或安排|cost_measurement,cost_guidance|cost,profitability
operations|utilization_update|能力利用状态|utilization_measurement|capacity_utilization
commercial|customer_action|客户获取或终止关系|customer_acquisition,customer_loss,customer_contract|customer_base,customer_risk,demand
commercial|customer_composition_update|客户群构成改变|customer_segment_entry,channel_model_transition|customer_composition,customer_base,business_model
commercial|customer_risk_update|客户付款留存或集中风险|payment_deterioration,concentration_update,purchase_review|customer_risk,demand
commercial|supplier_action|供应安排改变|supplier_onboarding,supplier_termination,supply_contract|strategic_relationship,supplier_risk,supply_availability
commercial|supply_chain_update|供应物流状态|supply_disruption,logistics_disruption,supply_restoration|supply_availability,supplier_risk,cost
commercial|business_expansion|市场渠道拓展|market_entry,distribution_channel_launch,market_exit|market_access,customer_base
innovation|product_action|产品组合行为|product_launch,product_discontinuation,product_recall|product_portfolio,technology_capability,operational_risk
innovation|technology_update|技术性能或成熟度变化|performance_demonstration,technology_milestone,technology_failure|technology_capability
innovation|research_action|研发设施或项目行为|research_facility_creation,research_program,research_spending_update|research_resources,capital_expenditure
innovation|intellectual_property_action|知识产权安排|patent_grant,license_agreement,license_termination|technology_capability,strategic_relationship,legal_risk
people_organization|workforce_action|人员聘用离职或数量变化|hiring,layoffs,headcount_measurement,labour_dispute|workforce,cost,operational_risk
people_organization|organization_action|组织单元创建重组|brand_creation,unit_creation,unit_reorganization,unit_dissolution|organizational_structure
people_organization|management_action|管理职位人员更替|executive_appointment,executive_departure,executive_replacement|governance_structure
people_organization|governance_action|治理制度改变|board_reconstitution,control_rights_change,governance_policy|governance_structure
corporate_transactions|ma_action|合并收购及资产处置|acquisition,merger,divestiture,spin_off|organizational_structure,strategic_relationship,liquidity
corporate_transactions|partnership_action|合作协议与合资|partnership_agreement,partnership_termination,joint_venture_formation|strategic_relationship
financing_capital|financing_action|取得或重组融资|debt_issuance,credit_facility,debt_refinancing,equity_issuance|debt,liquidity,equity_share_count
financing_capital|capital_allocation|资金使用或返还|share_buyback,dividend,investment_program,debt_repayment|capital_distribution,capital_expenditure,debt,liquidity
financing_capital|distress_action|财务困境程序|payment_default,bankruptcy_filing,restructuring_agreement|debt,liquidity,legal_risk
legal_regulatory|legal_action|法律程序事件|lawsuit_filing,legal_judgment,legal_settlement|legal_risk,cost
legal_regulatory|regulatory_action|监管义务许可或执法|rule_adoption,rule_repeal,permit_grant,permit_revocation,enforcement_investigation|regulatory_burden,market_access,legal_risk
esg|controversy_action|被指称的环境社会治理事件|environmental_allegation,social_allegation,governance_allegation|environmental_impact,legal_risk,operational_risk,governance_risk
esg|investigation_action|独立主体开展核查|customer_investigation,regulatory_investigation,internal_investigation,routine_supplier_review,allegation_triggered_investigation,confirmed_supplier_violation|customer_risk,supplier_risk,legal_risk,strategic_relationship
esg|remediation_action|针对争议的纠正与解决|remediation_program,remediation_completion,controversy_resolution|environmental_impact,operational_risk,legal_risk
esg|sustainability_update|环境社会指标及承诺|emissions_measurement,sustainability_commitment|environmental_impact,capital_expenditure
monetary_policy|policy_communication|央行政策沟通|forward_guidance,policy_assessment|monetary_stance,policy_rate
monetary_policy|rate_action|政策利率设定|policy_rate_setting|policy_rate,monetary_stance
monetary_policy|balance_sheet_action|政策资产负债表与准备金工具|asset_purchase_program,asset_runoff_program,reserve_requirement_setting,liquidity_operation|monetary_stance,liquidity
fiscal_trade|fiscal_action|财政预算与支出|budget_adoption,spending_program,subsidy_program|fiscal_spending,tax_burden
fiscal_trade|tax_action|税收制度或税率变更|tax_rate_setting,tax_base_revision|tax_burden,cost
fiscal_trade|trade_action|贸易限制或协定|tariff_setting,quota_setting,sanction_imposition,sanction_removal,trade_agreement|trade_barriers,market_access,cost
macro_commodity|macro_release|宏观统计发布|activity_release,inflation_release,employment_release|macro_activity,inflation,employment
macro_commodity|commodity_update|商品价格与供需|commodity_price_measurement,commodity_supply_update,commodity_inventory_update|commodity_pricing,supply_availability,inventory
macro_commodity|fx_update|汇率报价信息|fx_measurement,fx_policy_action|fx_rate,monetary_stance
industry_geopolitics|industry_update|行业需求产能存货及结构|industry_demand_update,industry_capacity_update,industry_inventory_update,industry_consolidation|demand,capacity,inventory,organizational_structure
industry_geopolitics|geopolitical_action|地缘冲突和外交事件|conflict_outbreak,ceasefire_agreement,diplomatic_agreement,transport_restriction|operational_risk,trade_barriers,supply_availability
industry_geopolitics|disaster_action|自然灾害与经济中断|natural_disaster,public_health_emergency|operational_risk,production,supply_availability
narrative_market|narrative_update|可追溯的市场叙事与关注|narrative_emergence,coverage_update,sentiment_report|narrative_intensity,narrative_sentiment
narrative_market|market_status_action|市场或证券交易状态|listing,delisting,trading_halt,trading_resumption,index_rebalance,stock_split,st_designation,st_removal,star_st_designation,star_st_removal,risk_warning_designation,risk_warning_removal|market_structure,equity_share_count
narrative_market|market_condition_update|市场交易条件指标|liquidity_measurement,volatility_measurement|market_liquidity,market_volatility
""")
    rows.extend(table("""
research_ratings|analyst_rating_action|正式证券研究评级行为|rating_initiation,rating_upgrade,rating_downgrade|research_rating
research_ratings|analyst_estimate_action|研究估值与预测修订|target_price_revision,earnings_estimate_revision,revenue_estimate_revision|valuation,profitability,revenue
research_ratings|research_publication|研究建议或行业展望发布|industry_outlook_revision,recommendation_publication|narrative_sentiment
research_ratings|credit_rating_action|正式主体或债项信用评级行为|credit_rating_initial,credit_rating_upgrade,credit_rating_downgrade,credit_outlook_revision,credit_watch_placement,credit_watch_removal|credit_risk
"""))
    # Narrow candidates by subtype; these never automatically emit effects.
    narrow = {
        "environmental_allegation": {"environmental_impact", "legal_risk"},
        "governance_allegation": {"governance_risk", "legal_risk"},
        "social_allegation": {"operational_risk", "legal_risk"},
        "routine_supplier_review": {"strategic_relationship"},
        "customer_investigation": {"customer_risk", "legal_risk"},
        "regulatory_investigation": {"legal_risk"},
        "internal_investigation": {"legal_risk"},
        "allegation_triggered_investigation": {"supplier_risk", "legal_risk"},
        "confirmed_supplier_violation": {"supplier_risk", "legal_risk"},
        "target_price_revision": {"valuation"},
        "earnings_estimate_revision": {"profitability"},
        "revenue_estimate_revision": {"revenue"},
        "sentiment_report": {"narrative_sentiment"},
        "narrative_emergence": {"narrative_intensity"},
        "coverage_update": {"narrative_intensity"},
        "inflation_release": {"inflation"},
        "activity_release": {"macro_activity"},
        "employment_release": {"employment"},
    }
    for subtype in "st_designation st_removal star_st_designation star_st_removal risk_warning_designation risk_warning_removal".split():
        narrow[subtype] = {"market_structure"}
    taxonomy = []; mappings = []
    channel_by_id = {c["channel_id"]: c for c in channel_entries}
    for family, typ, definition, subtypes, eligible in rows:
        nodes = []
        for subtype in subtypes.split(","):
            nodes.append({"event_subtype": subtype, "name": subtype.replace("_", " "), "definition": definition + "：" + subtype.replace("_", " "),
                "excludes": "数值的上升下降、行业、地域、时间阶段和消息来源由独立字段表达"})
        taxonomy.append({"event_family": family, "event_type": typ, "definition": definition, "subtypes": nodes,
            "scope_policy": "企业/业务单元/产品/地区/行业/时间作为scope，不创建同义类型",
            "lifecycle_policy": "指导、公告、决定、实施、修订和撤销保留在lifecycle，不自动生成新子类"})
        for channel in eligible.split(","):
            applicable = [s for s in subtypes.split(",") if s not in narrow or channel in narrow[s]]
            if not applicable: continue
            rule_id = "map_" + typ + "__" + channel
            mappings.append({"rule_id": rule_id, "event_type": typ, "event_subtypes": applicable, "channel_id": channel,
                "eligibility": "candidate_only", "activation": "存在该经济维度的直接陈述或单独登记并满足条件的推断规则",
                "direction_source": "categorical_transition" if channel_by_id[channel]["direction_mode"] == "structural" else "evidence_or_comparable_measurement",
                "measurement_mapping": {"eligible_metrics": channel_by_id[channel]["typical_measurements"], "require_same_scope_period_axis": True,
                    "missing_number": "retain_effect_with_empty_measurement_refs", "copy_magnitude_to_other_channel": False},
                "provenance_policy": "observed_for_direct_axis_statement; inferred_for_semantic_effect; enriched_for_external_fact; derived_for_arithmetic_measurement",
                "default_emission": False})
            channel_by_id[channel]["typical_event_mappings"].append(rule_id)
    registry("semantic_channels", channel_entries, scope_rules={"new_channel": "只有不同经济轴且可跨实体复用时新增",
        "scope_split": "对象、指标、时间或正式披露口径不同且下游需要分开解释时拆effect，仍共用channel_id",
        "mixed": "重要相反内部发展优先mixed，包括总体稳定或微增；组件保留scope和证据",
        "aggregate": "总体稳定或微增单独保留measurement，不覆盖mixed；仅无重要相反发展时unchanged；禁止总体和子项重复求和"})
    registry("event_taxonomy", taxonomy, family_ids=sorted({r[0] for r in rows}),
        design_rule="混合式：纯指标变动用无方向类型，实质不同的行为保留不同子类",
        pair_decisions={"factory_opening/factory_closure": "保留；运行与终止是不同动作", "hiring/layoffs": "保留；人员进入和集体解除用工的动作不同",
            "customer_acquisition/customer_loss": "保留；关系创建与终止不同", "rate_hike/rate_cut": "合并为policy_rate_setting，方向分开",
            "sanction_imposition/sanction_removal": "保留；法律限制的设立与解除不同", "product_launch/product_discontinuation": "保留；产品生命周期动作不同",
            "share_buyback/equity_issuance": "保留；资金流和权益交易机制不同"})
    registry("taxonomy_channel_mappings", mappings, rule_combination="union_of_eligible_candidates_then_evidence_gate",
        inference_rules=[
            {"rule_id": "infer_capacity_to_potential_supply", "from_channel": "capacity", "to_channel": "supply_availability", "conditions": ["产能确实针对同一产品", "标注潜在供给而非已交付产量"], "direction": "preserve", "magnitude": "do_not_copy", "state": "inherit_conditional_or_planned"},
            {"rule_id": "infer_input_price_to_cost", "from_channel": "commodity_pricing", "to_channel": "cost", "conditions": ["截止时刻可用的投入成本暴露", "明确正向价格敏感性", "相同原料等级基准或解释基准差异", "以其他条件不变的成本压力表示"], "direction": "preserve", "magnitude": "proxy_only_not_total_cost", "state": "conditional"},
            {"rule_id": "infer_customer_concentration_risk", "from_channel": "customer_base", "to_channel": "customer_risk", "conditions": ["显式披露集中度相对基准提高", "集中度作为风险代理并披露假设"], "direction": "increase", "magnitude": "proxy_only_not_risk_percentage", "state": "inherit"},
            {"rule_id": "infer_investigation_to_customer_risk", "from_channel": "strategic_relationship", "to_channel": "customer_risk", "conditions": ["具名具体负面指控或已确认违规触发核查；常规政策审查不满足", "仅表述可能采购或留存风险"], "direction": "increase", "magnitude": "none", "state": "conditional"}],
        explicit_edges=[{"event_subtype": "investment_program", "channel_id": "capacity", "requires": "源另有明确产能信息"},
                        {"event_subtype": "capacity_plan", "channel_id": "supply_availability", "requires": "infer_capacity_to_potential_supply"}])

    relations = []
    pairs = table("""
supplier_of|customer_of|实体向另一实体供给货物或服务|organization|organization|upstream|downstream
subsidiary_of|parent_of|实体是另一实体控制下的法律或运营子公司|organization|organization|group_member|parent
owned_by|owner_of|实体存在可证明的所有权持有人|organization|organization_or_person|investee|investor
investor_in|investee_of|实体持有对另一实体的经济投资权益|organization_or_person|organization|investor|investee
technology_supplier_to|technology_customer_of|实体向对方提供明确技术产品服务|organization|organization|upstream|downstream
technology_dependency_on|technology_depended_on_by|实体依赖明确技术实体或具名技术提供者|organization|technology_or_organization|dependent|provider
cloud_provider_to|cloud_customer_of|实体向对方提供具名云服务|organization|organization|upstream|downstream
distribution_partner_of|distributed_by|实体为目标分销产品；不隐含生产|organization|organization|distributor|producer
licensor_to|licensee_of|实体向目标授予使用知识产权的许可|organization_or_person|organization|licensor|licensee
commodity_supplier_to|commodity_customer_of|实体向目标供应具名实物商品|organization|organization|upstream|downstream
financing_provider_to|financed_by|实体为目标提供具名信贷或融资|organization|organization|financier|borrower
joint_venture_participant_in|joint_venture_has_participant|实体参与具名合资企业|organization|organization|participant|venture
""")
    for forward, inverse, definition, src, dst, forward_role, reverse_role in pairs:
        for rid, inv, source, target, role, inverted in [(forward,inverse,src,dst,forward_role,False),(inverse,forward,dst,src,reverse_role,True)]:
            relations.append({"relationship_type": rid, "definition": ("上述方向的逆关系：" + definition) if inverted else definition,
                "directed": True, "inverse": inv, "canonical_storage_type": forward, "canonicalize_by_swapping": inverted,
                "typical_source_entity": source, "typical_target_entity": target, "scope_dimensions": ["business_unit", "product", "technology", "geography", "contract"],
                "propagation": "eligible_with_event_scope_and_time_evidence", "source_event_role_for_target": role,
                "return_sign": None, "exclusions": ["广义宏观、行业或原材料价格敏感性不是具名实体交易关系"]})
    for rid, definition in [("competitor_of", "同一产品市场存在竞争"), ("strategic_partner_of", "具名战略合作协议"), ("joint_venture_with", "两个实体共同参与具名合资安排")]:
        relations.append({"relationship_type": rid, "definition": definition, "directed": False, "inverse": rid, "canonical_storage_type": rid,
            "canonicalize_by_swapping": False, "typical_source_entity": "organization", "typical_target_entity": "organization", "scope_dimensions": ["business_unit", "product", "geography", "agreement"],
            "propagation": "eligible_with_event_scope_and_time_evidence", "source_event_role_for_target": "competitor" if rid == "competitor_of" else "partner",
            "return_sign": None, "exclusions": ["共同出现于新闻不证明合作；合资伙伴关系不代替合资企业实体"]})
    registry("relationship_types", relations, symmetric_storage="按entity_id字典序保存一条边；反向检索不新增边",
        exposure_boundary="具名交易/控制/依赖主体之间可证明的连接入图；商品价格、利率、行业和监管敏感性存入profile_exposure",
        legacy_aliases={"cloud_dependency": {"maps_to": "cloud_customer_of", "manual_review": False}, "technology_dependency": {"maps_to": "technology_dependency_on", "manual_review": True},
            "commodity_dependency": {"maps_to": "profile_exposure", "manual_review": True}, "distribution_partner": {"maps_to": "distribution_partner_of", "manual_review": True},
            "joint_venture": {"maps_to": "joint_venture_participant_in", "manual_review": True}})
    linkage = table("""
direct_entity|证券发行实体是已消歧的事件主体、对象或其他直接参与方|resolved_event_participant,security_mapping|entity,security_mapping|none|公司财报→该公司股票|同名公司或新闻仅提到同行
entity_hierarchy|最窄业务实体沿已证明父级到证券发行实体|parent_membership,scope_match,security_mapping|entity,security_mapping|hierarchy|昇腾业务单元→母公司证券（若存在）|昇腾事件横向传到汽车业务单元
relationship_graph|经具名时点有效经济边关联|relationship_record,scope_match,security_mapping|entity,relationship,security_mapping|relationship|供应中断→供应商的客户|无边、过期边、另一产品业务的边
profile_exposure|已披露的实体投入或收入暴露匹配经济驱动|exposure_record,driver_match,security_mapping|entity,security_mapping|none|谷物价格→具名饲料成本暴露|仅凭畜牧行业名称填0.36%全公司成本降幅
industry_scope|事件行业与当时实体所属行业一致|industry_membership,industry_match,security_mapping|entity,security_mapping|none|行业存货消息→该行业成员|现今行业分类回填到历史
macro_exposure|政策或宏观驱动匹配实体经济暴露|exposure_record,driver_match,security_mapping|entity,security_mapping|none|政策利率→有相关利率暴露的银行|建立央行到每家公司的虚构供应商边
regulatory_exposure|监管对象、地域和实体业务相匹配|exposure_record,jurisdiction_match,security_mapping|entity,security_mapping|none|游戏监管→受管辖游戏业务|海外无适用性的同名监管规则
""")
    registry("linkage_methods", [{"linkage_method": i, "definition": definition, "required_evidence": evidence.split(","), "required_snapshots": snapshots.split(",") + (["exposure"] if i in ["profile_exposure", "macro_exposure", "regulatory_exposure"] else []),
        "path_kind": path, "deterministic": True, "default_max_relationship_hops": 1, "example": example, "invalid_example": invalid,
        "semantic_policy": "关联不等于因果；目标effect必须另存视角、规则、假设、来源和scope，禁止自动复制源测量数值"}
        for i,definition,evidence,snapshots,path,example,invalid in linkage])
    registry("concepts", [{"concept": key, "definition": value} for key,value in {
        "event_taxonomy": "事件发生了哪一种经济动作或信息发布", "semantic_channel": "被描述的经济维度及其固定正轴", "economic_direction": "该经济维度在同口径下的绝对变化方向",
        "measurement": "有单位、口径、期间及provenance的数值或类别；derived用于可复算数学结果", "relationship": "具名经济实体之间可证明且时点有效的连接", "exposure": "实体业务对经济驱动的范围化敏感性；不等于交易关系",
        "linkage_method": "依据什么已知事实将事件纳入某证券的候选事件集合", "event_cluster": "同一经济动作的多个报道或抽取断言的集合",
        "economic_action": "同一主体、动作机制、对象、范围和发生锚点定义的独立经济行为或信息发布", "event_episode": "多个独立动作共同属于的持续经济发展过程"}.items()])


if __name__ == "__main__":
    build_registries()
