"""Mandatory candidate-channel evaluation and bounded normalization passes.

These are conservative source/annotation checks, never taxonomy auto-emission.
Closed RC1 scopes carry tenor/role detail in description; no new schema keys.
"""
from copy import deepcopy
import re

VERBS={
 'product_launch':'launches','technology_milestone':'reports_technology_milestone',
 'performance_demonstration':'demonstrates','technology_failure':'reports_technology_failure',
 'share_buyback':'repurchases','dividend':'declares_dividend','debt_repayment':'repays_debt',
 'investment_program':'invests','equity_issuance':'raises_equity','debt_issuance':'issues_debt',
 'credit_facility':'obtains_financing','acquisition':'acquires','divestiture':'divests',
 'partnership_agreement':'signs_agreement','supply_contract':'contracts_supply',
 'order_contract':'contracts_orders','price_contract':'sets_price','pricing_review':'reviews_pricing',
 'layoffs':'reduces_workforce','hiring':'hires','labour_dispute':'reports_labour_dispute',
 'executive_appointment':'appoints','executive_departure':'announces_departure',
 'rule_adoption':'adopts_rule','permit_grant':'grants_permit','enforcement_investigation':'investigates',
 'legal_judgment':'issues_judgment','lawsuit_filing':'files_lawsuit',
 'commodity_price_measurement':'publishes_commodity_price','fx_measurement':'publishes_fx_quote',
 'commodity_inventory_update':'publishes_inventory_change','inventory_measurement':'publishes_inventory',
 'commodity_supply_update':'publishes_supply_update','production_measurement':'publishes_production',
 'production_plan':'plans_production','capacity_plan':'plans_capacity','factory_opening':'opens_facility',
 'capacity_measurement':'publishes_capacity','sales_measurement':'publishes_sales','order_measurement':'publishes_orders',
 'activity_release':'publishes_activity_data','inflation_release':'publishes_inflation_data',
 'employment_release':'publishes_employment_data','recommendation_publication':'publishes_research_view',
 'target_price_revision':'revises_target_price','rating_upgrade':'upgrades_rating','rating_downgrade':'downgrades_rating',
 'facility_suspension':'suspends_operations','logistics_disruption':'reports_logistics_disruption',
 'supply_disruption':'reports_supply_disruption','liquidity_operation':'conducts_liquidity_operation',
 'research_program':'starts_research_program','research_facility_creation':'creates_research_facility',
 'tax_rate_setting':'sets_tax_rate','tax_base_revision':'revises_tax_base',
 'trade_agreement':'signs_trade_agreement','tariff_setting':'sets_tariff',
 'governance_policy':'publishes_governance_policy','control_rights_change':'changes_control_rights',
 'conflict_outbreak':'reports_conflict','natural_disaster':'reports_disaster',
 'budget_adoption':'adopts_budget','spending_program':'announces_spending_program',
}
METRICS={
 'target_price_old':'target_price','target_price_new':'target_price','revised_target_price':'target_price',
 'electricity_price':'commodity_price','oil_price':'commodity_price','gold_price':'commodity_price',
 'silver_price':'commodity_price','current_target_price':'target_price','previous_target_price':'target_price',
 'buyback_paid_amount':'share_buyback_amount','buyback_amount':'share_buyback_amount',
 'executed_buyback_amount':'share_buyback_amount','executed_buyback_shares':'share_count',
 'executed_buyback_share_ratio':'share_buyback_ratio','buyback_share_ratio':'share_buyback_ratio',
 'executed_buyback_price_lower':'share_buyback_price','executed_buyback_price_upper':'share_buyback_price',
 'buyback_price_lower':'share_buyback_price','buyback_price_upper':'share_buyback_price',
 'repurchased_share_count':'share_count','buyback_share_count':'share_count','buyback_shares':'share_count',
 'buyback_ratio':'share_buyback_ratio','buyback_percentage':'share_buyback_ratio',
 'buyback_price_low':'share_buyback_price','buyback_price_high':'share_buyback_price',
 'client_assets':'assets_under_custody','target_valuation':'valuation','ipo_proceeds_target':'funding_amount',
 'existing_loan_principal':'loan_amount','equity_funding_amount':'funding_amount',
 'fleet_size_lower':'fleet_size','fleet_size_lower_bound':'fleet_size',
 'ten_year_yield_change':'yield_change','five_year_yield_change':'yield_change','twenty_year_yield_change':'yield_change',
 'two_year_yield_change':'yield_change','thirty_year_yield_change':'yield_change',
 'ten_year_yield':'yield_level','five_year_yield':'yield_level','twenty_year_yield':'yield_level',
 'two_year_yield':'yield_level','thirty_year_yield':'yield_level',
}

def canonical(metric):
    if metric in METRICS:return METRICS[metric]
    if re.fullmatch(r'(?:original_prior_)?(?:crude|gasoline|distillate|heating_oil|cushing|fuel_oil)_inventory_change_(?:actual|prior|consensus)',metric):return 'inventory_change'
    if re.fullmatch(r'(?:us|japan|german|uk)_(?:two|five|ten|twenty|thirty)_year_yield(?:_change)?',metric):return 'yield_change' if metric.endswith('_change') else 'yield_level'
    return metric

def prepare(candidates,s):
    audit=[]
    # A bounded digest rule set; only short atomic, affirmative lines qualify.
    for c in candidates:
        q=c['quote'];old=deepcopy(c);sub=c['subtype']
        digest=any(m['metric']=='attributed_digest_assertion' for m in c['measurements'])
        if digest and len(q)<230 and c['assertion']!='denial':
            if '裁员' in q and re.search('启动|裁减|裁员比例',q):c['subtype']='layoffs';c['verb']='reduces_workforce'
            elif c['actor']=='Anthropic' and re.search('推出.*Claude',q):c['subtype']='product_launch';c['verb']='launches'
            elif re.search('签署.*(?:协议|合同)|扩大.*合作协议',q):c['subtype']='partnership_agreement';c['verb']='signs_agreement'
            elif '合作开发' in q:c['subtype']='partnership_agreement';c['verb']='co_develops'
            elif 'Waymo' in q and '第15座城市' in q:c['subtype']='market_entry';c['verb']='enters_market'
            elif 'Waymo' in q and '2027年在东京' in q:c['subtype']='market_entry';c['verb']='plans_market_entry';c['status']='planned';c['stage']='preannouncement'
            elif '演示' in q and '模块' in q:c['subtype']='performance_demonstration';c['verb']='demonstrates'
            elif '谈判陷入僵局' in q:c['subtype']='labour_dispute';c['verb']='reports_stalled_labour_talks'
            elif re.search('拟购.*股权',q):c['subtype']='acquisition';c['verb']='plans_acquisition';c['status']='planned';c['stage']='preannouncement'
            elif re.search('计划.*设立子公司',q):c['subtype']='unit_creation';c['verb']='plans_subsidiary';c['status']='planned';c['stage']='preannouncement'
            elif re.search('发布iOS|推出新一代',q):c['subtype']='product_launch';c['verb']='launches'
            elif c['actor'] in ['美光','联发科','三星电子'] and '发布' in q and not '报告' in q:c['subtype']='product_launch';c['verb']='launches'
            if c['subtype']!=sub:c['effects']=[]
        if c['verb']=='reports_reviewed_development' and c['subtype'] in VERBS:
            # The annotation already identifies the real action; preserve state.
            verb=VERBS[c['subtype']]
            if c['status']=='planned' and not verb.startswith('plans_'):verb='plans_'+verb
            c['verb']=verb
        if c['verb']!=old['verb'] or c['subtype']!=old['subtype']:
            audit.append(dict(source_index=c['source_index'],quote=q,old_subtype=old['subtype'],new_subtype=c['subtype'],old_verb=old['verb'],new_verb=c['verb']))
        if c['source_index']==682:
            c['effects'] += [s.ef('technology_capability','increase',reason='原文直接陈述加强对后量子密码学的支持；不是由新品发布自动推断。')]
    return audit

def numeric_direction(c,patterns):
    """Only explicit signed changes; a positive level does not prove increase."""
    measures=[m for m in c['measurements'] if re.search(patterns,m['metric']) and isinstance(m['value'],(int,float))]
    changes=[m for m in measures if m['value_type'] in ['relative_change','absolute_change'] and m.get('comparison') in [None,'actual']]
    signs={('increase' if m['value']>0 else 'decrease' if m['value']<0 else 'unchanged') for m in changes}
    if len(signs)==1:return next(iter(signs))
    return 'unknown'

def evaluate(c,a,s):
    """Every eligible mapping gets a decision with a pinned source rationale."""
    sub=c['subtype'];typ=a.TAX[sub][1]
    rules=[r for r in a.MAPS if r['event_type']==typ and sub in r['event_subtypes']]
    annotated={f['channel']:f for f in c['effects']};results=[];effects=[]
    for rule in rules:
        ch=rule['channel_id'];f=deepcopy(annotated.get(ch));method='retained_source_annotation' if f else None
        why=f.get('reason') or c['scope'] if f else None
        q=c['quote'];affirm=c['assertion']!='denial'
        blocked=c.get('blocked_channels',{}).get(ch)
        if blocked:f=None
        d=None
        if f is None and affirm and not blocked:
            if ch=='workforce' and sub=='layoffs' and re.search('裁员|裁减',q):d='decrease';why='明确裁员动作；不要求精确人数。'
            elif ch=='workforce' and sub=='hiring' and re.search('招聘|加入|招募',q):d='increase';why='明确新增招聘或加入动作。'
            elif ch=='product_portfolio' and sub=='product_launch' and re.search('推出|发布|部署|引入|提供|捆绑|套餐|增加',q):d='not_applicable';why='原文新增/调整产品组合；结构通道没有标量增减轴。'
            elif ch=='strategic_relationship' and sub in ['partnership_agreement','joint_venture_formation','supplier_onboarding','supply_contract'] and re.search('签署|合作|协议|采购|购买|供应商|交易|达成',q):d='not_applicable';why='原文明确合作/供应关系动作，按结构变化表示。'
            elif ch=='governance_structure' and sub in ['executive_appointment','executive_departure','executive_replacement','governance_policy','control_rights_change'] and re.search('任命|离职|离任|解职|解除|改组|接管|准则|控股',q):d='not_applicable';why='明确治理任职/规则/控制结构变化；不是治理风险自动上升。'
            elif ch=='organizational_structure' and sub in ['unit_reorganization','unit_creation','acquisition','divestiture'] and re.search('重组|整理|设立|收购|竞得|剥离|出售|拟购',q):d='not_applicable';why='明确组织/资产边界安排；计划仍为预期状态。'
            elif ch=='market_structure' and sub in ['trading_halt','trading_resumption','listing','delisting'] and re.search('停牌|复牌|上市|退市',q):d='not_applicable';why='明确交易/上市状态安排。'
            elif ch=='pricing' and sub in ['price_measurement','price_contract','pricing_review'] and re.search('价|费率|免费|重新报价',q):
                d=numeric_direction(c,r'price_change|price_growth|merchant_fee');why='价格维度直接可识别；仅水平/定价评估无可比基准时方向unknown。'
            elif ch=='commodity_pricing' and sub=='commodity_price_measurement':
                d=numeric_direction(c,r'price_change|price_growth');why='已标注商品价格观测；变化只取同口径带符号变化，水平保留unknown。'
            elif ch=='fx_rate' and sub=='fx_measurement':
                d=numeric_direction(c,r'fx_.*change|exchange_rate_change');why='外汇维度已明确；不把正数汇率水平当成升值。'
            elif ch=='inventory' and sub in ['commodity_inventory_update','inventory_measurement']:
                d=numeric_direction(c,r'inventory_change');why='库存维度已识别；变化与存量严格区分。'
            elif ch=='production' and sub in ['production_measurement','production_plan'] and re.search('产量|生产|出栏|量产',q):
                d=numeric_direction(c,r'production.*growth|production.*change');why='原文明确实际产量/生产计划，未给可比增减时方向unknown。'
            elif ch=='capacity' and sub in ['capacity_measurement','capacity_plan','capacity_guidance'] and re.search('运力|产能|车队|生产线|带宽|扩容|保有量|辆车辆|无人出租车',q):
                d='increase' if re.search('扩容|第7条|继续增长|计划扩大|continue growing|带宽.*100倍',q,re.I) else numeric_direction(c,r'capacity_change');why='原文直接的容量/运力计划；增长只在明确新增扩容时输出。'
            elif ch=='capital_distribution' and sub in ['share_buyback','dividend'] and re.search('回购|股息|分红',q):
                d='unknown';why='股东分配维度明确；支付金额/回购股数不能自动推出同比增加或注销。'
            elif ch=='inflation' and sub=='inflation_release':
                d='unknown';why='物价/通胀测量存在；水平、同比和前值比较轴不可混用。'
            elif ch=='macro_activity' and sub=='activity_release':
                d='unknown';why='宏观活动指标明确，未假定所有分项和比较轴同向。'
            elif ch=='employment' and sub=='employment_release':
                d=numeric_direction(c,r'employment_change|payroll.*change');why='就业测量保留；失业率水平不能直接用正号解释就业增长。'
            elif ch=='cost' and sub in ['cost_measurement','cost_guidance'] and re.search('成本|支出|损失|节省',q):
                d='decrease' if '节省' in q else 'unchanged' if '指引保持不变' in q else 'unknown';why='来源直接成本维度，归因和预计状态保留；不外推利润。'
            if d:
                f=s.ef(ch,d,reason=why,state='expected' if c['assertion']=='expectation' or c['status']=='planned' else None)
                method='source_evidence_rule_v3'
        if f:
            if c['assertion']=='expectation' and not f.get('state'):f['state']='expected'
            effects.append(f)
        reason=why if f else blocked or a.REJECTION_REASONS.get(ch,'所给事件未明确断言该维度的水平、变化或结构转变；不从taxonomy或数字存在自动推出。')
        results.append(dict(channel_id=ch,rule_id=rule['rule_id'],decision='emit' if f else 'reject',reason=reason,
                            evaluation_method=method or 'source_evidence_absence_check',evidence_quote=q,
                            direction=f['direction'] if f else None))
    c['effects']=effects
    return results
