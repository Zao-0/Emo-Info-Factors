"""One-off serializer for explicit reviews of assigned Jin10 jobs 00005/00006."""
try:
    from workspace_paths import workspace_path
except ModuleNotFoundError:
    from _workspace import workspace_path
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
WORK=ROOT/'data/structured_events/jin10/_work/through_20260929_v1'
QUEUE=json.loads((WORK/'queue.json').read_text(encoding='utf-8'))
RAW=json.loads((WORK/'raw/20260914.json').read_text(encoding='utf-8'))
BYID={r['record_id']:r for r in RAW}
TAX=json.loads((workspace_path('registries/event_taxonomy_v1.json', root=ROOT)).read_text(encoding='utf-8'))['families']
MAPS=json.loads((workspace_path('registries/taxonomy_channel_mappings_v1.json', root=ROOT)).read_text(encoding='utf-8'))['entries']
SUB={s:t for ts in TAX.values() for t,ss in ts.items() for s in ss}
MODEL={'model':'gpt-5.6-sol','model_version':'gpt-5.6-sol','reasoning_effort':'high'}

def p(mention,entity_type=None,role='subject',**extra):
    x={'mention':mention,'role':role,**extra}
    if entity_type:x['entity_type']=entity_type
    return x

def effect(direction,entity,state,reason):return (direction,entity,state,reason)

def measure(metric,raw,value,unit,value_type='level',label=None,**extra):
    return {'metric':metric,'raw':raw,'value':value,'unit':unit,'value_type':value_type,'label':label or metric,**extra}

def event(subtype,verb,summary,quote,participants,effects=None,measurements=None,functions=None,
          assertion='fact',status='reported',certainty='confirmed',stage='formal_announcement',conditions=None,**extra):
    effects=effects or {};eligible=[m for m in MAPS if m['event_type']==SUB[subtype] and subtype in m['event_subtypes']]
    decisions=[]
    for mapping in eligible:
        channel=mapping['channel_id']
        if channel in effects:
            direction,entity,state,reason=effects[channel]
            decisions.append({'channel_id':channel,'decision':'emit','direction':direction,'entity':entity,'state':state,'reason':reason})
        else:decisions.append({'channel_id':channel,'decision':'reject','reason':'原文未提供该通道的独立方向证据。'})
    x={'subtype':subtype,'verb':verb,'summary':summary,'quote':quote,'participants':participants,
       'channel_decisions':decisions,'measurements':measurements or [],'assertion':assertion,'status':status,
       'certainty':certainty,'stage':stage,'conditions':conditions or []}
    if functions is not None:x['information_functions']=functions
    x.update(extra);return x

def span(raw,field,quote,**extra):
    text=raw[field];start=text.index(quote)
    return {'field':field,'quote':quote,'start_char':start,'end_char':start+len(quote),**extra}

def annotation(raw,events,reason,functions,**extra):
    attrs=[span(raw,'publisher',raw['publisher'],mention=raw['publisher'],role='publisher')]
    seen={(raw['publisher'],'publisher')}
    for e in events:
        for part in e['participants']:
            mention=part['mention']
            if part.get('evidence_field')=='publisher' or mention not in raw['body'] or (mention,'described_subject') in seen:continue
            attrs.append(span(raw,'body',mention,mention=mention,role='described_subject'));seen.add((mention,'described_subject'))
    review={'whole_source_read':True,'review_meta':dict(MODEL),'communication_functions':functions,
        'attributions':attrs,'evidence':[span(raw,'body',raw['body'])],
        'incrementality':{'status':'context_missing','reason':'已通读本条及本批来源；无经逐条复核的更早公开比较，不把本地首次出现解释为市场首次获知。','prior_context':[]}}
    x={'source_record_id':raw['record_id'],'content_hash':raw['content_hash']['value'],'whole_source_read':True,
       'decision':'retain' if events else 'exclude','reason':reason,'events':events,'information_review':review,'review_meta':dict(MODEL)}
    x.update(extra);return x

def rows(job_id,builder):
    job=next(j for j in QUEUE['jobs'] if j['job_id']==job_id);raw=[BYID[x] for x in job['record_ids']]
    output=builder(raw)
    indexed={x['source_record_id']:x for x in output}
    assert len(output)==len(indexed)==len(raw) and set(indexed)==set(job['record_ids'])
    output=[indexed[x] for x in job['record_ids']]
    path=WORK/'candidates'/(job_id+'.jsonl')
    path.write_text(''.join(json.dumps(x,ensure_ascii=False,separators=(',',':'))+'\n' for x in output),encoding='utf-8')

def build5(r):
    out=[]
    b=r[0]['body'];out.append(annotation(r[0],[event('coverage_update','states_development_and_opening_plan','中国国家主席表示十五五规划同时是对外合作清单，并将扩大开放和共建一带一路。',b,[p('中国','government')],functions=['public_statement','expectation_guidance'])],
        '完整保留对发展、开放和国际合作的政策表述；RC1无对应发展合作纲领子类。',['public_statement','expectation_guidance'],taxonomy_fit_gap=['发展开放与国际合作纲领无精确RC1子类。']))
    b=r[1]['body'];out.append(annotation(r[1],[event('coverage_update','calls_for_multilateral_governance_reforms','中国国家主席提出国际法治、多边机构改革、国际金融架构、气候和人工智能治理主张。',b,[p('中国','government'),p('世界贸易组织','organization','object'),p('联合国','organization','object')],functions=['public_statement','expectation_guidance'])],
        '完整保留多项全球治理政策主张；不把倡议写成已实施规则。',['public_statement','expectation_guidance'],taxonomy_fit_gap=['多边治理改革倡议无精确RC1动作子类。']))
    out.append(annotation(r[2],[],'仅报道两位国家领导人在峰会间隙会见，未提供协议、政策决定或经济事实。',['ceremonial']))
    b=r[3]['body'];out.append(annotation(r[3],[event('logistics_disruption','strikes_military_logistics_center','俄罗斯方面称打击用于军事运输的乌克兰物流中心。',b,[p('俄罗斯','government'),p('乌克兰','government','object')],
        {'supply_availability':effect('unknown','俄罗斯','actual','原文确认打击物流节点，但未量化对供给可用性的实际影响。')},functions=['fact_update'],assertion='allegation',certainty='uncertain')],
        '保留俄方关于物流中心受打击的归因性主张，不升级为独立核实事实。',['fact_update']))
    for i,verb,summary in [(4,'states_brics_plus_value','俄罗斯总统称金砖+模式已证明价值。'),(5,'states_equal_development_opportunity','俄罗斯总统称金砖国家主张平等且不受限制的发展机会。'),(6,'states_multipolar_world_role','俄罗斯总统称金砖国家帮助塑造更公平的多极世界。'),(7,'states_complementary_economies_engine','俄罗斯总统称互补经济是金砖国家发展的核心引擎。')]:
        b=r[i]['body'];brics='金砖+' if i==4 else '金砖国家';out.append(annotation(r[i],[event('coverage_update',verb,summary,b,[p(brics,'organization'),p('俄罗斯','government','object')],functions=['public_statement','promotion_positioning'])],
            '保留具名政治经济表述和组织定位，不推断已发生的经济效果。',['public_statement','promotion_positioning'],taxonomy_fit_gap=['国际组织定位与一般政策表述无精确RC1子类。']))
    b=r[8]['body'];out.append(annotation(r[8],[event('sentiment_report','publishes_chancellor_suitability_poll','INSA民调显示78%受访德国人认为默茨不适合担任总理，14%认为适合，8%未回答。',b,[p('INSA','organization'),p('德国','region','object')],
        {'narrative_sentiment':effect('decrease','INSA','actual','民调结果对所述总理适任性的评价明显偏负面。')},[
        measure('negative_response_share','78%',78,{'code':'percent'},'share','认为不适合比例'),measure('positive_response_share','14%',14,{'code':'percent'},'share','认为适合比例'),measure('nonresponse_share','8%',8,{'code':'percent'},'share','未回答比例'),measure('historical_support_level','超过30%','超过30%',{'code':'category'},'categorical','2025年年中认可度下界')],['fact_update','historical_context'])],
        '保留民调机构、调查结论、全部当前回答比例及2025年中历史支持率下界。',['fact_update','historical_context'],unit_gaps=['超过30%是严格下界，RC1数值单元不能无损表达，保留类别原文。']))
    b=r[9]['body'];out.append(annotation(r[9],[event('coverage_update','welcomes_mediation_proposal','克里姆林宫称莫迪提出乌克兰问题解决方案，普京表示欢迎。',b,[p('俄罗斯','government'),p('印度','government','object')],functions=['public_statement'])],
        '保留对调停提议的官方回应；并无已达成外交协议。',['public_statement'],taxonomy_fit_gap=['欢迎调停提议不等同外交协议，RC1无精确提议回应子类。']))
    out.append(annotation(r[10],[],'仅称埃及总统与伊朗总统会见，没有协议、政策或其他实质内容。',['ceremonial']))
    b=r[11]['body'];out.append(annotation(r[11],[event('facility_suspension','stops_hospital_generators','加沙卫生部门称燃料和备件短缺导致医院多台发电机停止运转。',b,[p('医院','organization'),p('加沙','region','object')],
        {'capacity':effect('decrease','医院','actual','多台发电机停止运转，明确降低医院可用设施能力。'),'operational_risk':effect('increase','医院','actual','燃料和备件短缺导致关键发电设备停运。')},functions=['fact_update'])],
        '保留燃料与备件短缺造成医院发电机停运的运营事实。',['fact_update']))
    b=r[12]['body'];out.append(annotation(r[12],[event('conflict_outbreak','attacks_nuclear_plant_fuel_trucks','俄罗斯核能负责人称乌克兰袭击燃料卡车并危及扎波罗热核电站。',b,[p('乌克兰','government'),p('扎波罗热核电站','organization','object')],
        {'operational_risk':effect('increase','乌克兰','actual','所述袭击直接增加核电站燃料运输与运行风险。'),'supply_availability':effect('decrease','乌克兰','actual','所述袭击针对燃料卡车，降低该运输供给的可用性。')},functions=['fact_update'],assertion='allegation',certainty='uncertain')],
        '保留俄方归因的袭击及核电站风险，不将单方说法升级为确认。',['fact_update']))
    b=r[13]['body'];out.append(annotation(r[13],[event('coverage_update','accepts_talks_location','俄罗斯总统助理称阿布扎比是乌克兰问题会谈的可接受地点。',b,[p('俄罗斯','government'),p('阿布扎比','region','object')],functions=['public_statement','expectation_guidance'])],
        '保留会谈地点立场，不虚构会谈已经举行或达成协议。',['public_statement','expectation_guidance'],taxonomy_fit_gap=['会谈地点意愿无精确RC1外交子类。']))
    out.append(annotation(r[14],[],'报道两次空袭但未识别行为主体；RC1动作要求至少一个可辩护的已解析主体，候选进入未解析审计。',['fact_update'],unresolved_candidates=[{'quote':r[14]['body'],'reason':'空袭实施者未披露，不能把媒体或地点伪装为行动者。'}]))
    b=r[15]['body'];out.append(annotation(r[15],[event('coverage_update','reports_index_decline','沙特阿拉伯基准指数早盘下跌1%。',b,[p('沙特阿拉伯基准指数','product')],measurements=[measure('index_relative_change','1%',-1,{'code':'percent'},'relative_change','早盘跌幅')],functions=['fact_update'])],
        '保留明确市场指数变动；RC1没有通用股指价格变动动作子类。',['fact_update'],taxonomy_fit_gap=['通用股指涨跌无精确RC1事件子类。']))
    b=r[16]['body'];out.append(annotation(r[16],[event('supply_restoration','allows_most_strait_transit','胡塞武装称曼德海峡除沙特船只外的国际船只通航已接近正常。',b,[p('胡塞武装','organization'),p('曼德海峡','region','object')],
        {'supply_availability':effect('increase','胡塞武装','actual','通航量恢复至所述正常水平的98.6%，提高航运通道可用性。')},[
        measure('vessel_transit_count','73艘',73,{'code':'count'},'count','48小时过境船只',period={'kind':'unspecified','label':'过去48小时'}),measure('transit_normalization_ratio','98.6%',98.6,{'code':'percent'},'ratio','相对7月20日禁运前日均通航量',period={'kind':'comparison','comparison':'baseline','label':'今年7月20日禁运前日均通航量'},reference_period_type='explicit_other_reference')],['fact_update'])],
        '保留通航恢复水平及沙特船只仍受限的边界。',['fact_update']))
    b=r[17]['body'];out.append(annotation(r[17],[event('coverage_update','rejects_iaea_resolution_and_calls_for_regional_security','伊朗否认核计划不履约并批评欧美施压，同时主张地区安全机制。',b,[p('伊朗','government'),p('国际原子能机构','organization','object')],functions=['public_statement','denial_clarification','expectation_guidance'],assertion='statement')],
        '保留伊朗的否认、批评和地区安全主张，均按来源归因。',['public_statement','denial_clarification','expectation_guidance'],taxonomy_fit_gap=['核查争议与地区安全机制主张无单一精确RC1子类。']))
    b=r[18]['body'];out.append(annotation(r[18],[event('activity_release','reports_intra_brics_trade_value','普京称金砖国家内部贸易额已达1.2万亿美元。',b,[p('金砖国家','organization')],
        {'macro_activity':effect('unknown','金砖国家','actual','原文给出贸易额水平但没有可比基准，方向未知。')},[measure('intra_brics_trade_value','1.2万亿美元',1200000000000,{'code':'currency','currency':'USD'},'level','金砖内部贸易额')],['fact_update'])],
        '保留金砖内部贸易额的来源归因和美元规模。',['fact_update']))
    scope={'description':'中信建投关于美联储加息预期落地与A股配置的同一份研报观点。'}
    for i in [19,23]:
        b=r[i]['body'];out.append(annotation(r[i],[event('recommendation_publication','publishes_a_share_outlook','中信建投认为美联储加息预期落地后A股或迎反攻，并给出行业配置建议。',b,[p('中信建投','organization'),p('A股','region','object')],
            {'narrative_sentiment':effect('increase','中信建投','expected','研报对A股后续行情给出明确偏积极判断。')},functions=['expectation_guidance','public_statement'],assertion='expectation',status='planned',certainty='possible',stage='market_expectation',same_action_group='jin10-20260913-csc-a-share-outlook',same_action_reason='两条快讯措辞、机构、观点和配置建议实质一致，是同一研报的重复报道。',scope=scope)],
            '保留分析机构的条件性行情判断和配置建议，不写成市场已上涨。',['expectation_guidance','public_statement']))
    b=r[20]['body'];out.append(annotation(r[20],[event('coverage_update','rejects_proposed_direct_talks_venue','克里姆林宫称普京未接受在美国G20峰会期间直接谈判的建议，并坚持会面只能在莫斯科。',b,[p('俄罗斯','government'),p('乌克兰','government','object')],functions=['denial_clarification','public_statement'])],
        '保留对谈判建议的拒绝及地点条件，不伪装成谈判或协议。',['denial_clarification','public_statement'],taxonomy_fit_gap=['拒绝谈判地点建议无精确RC1外交子类。']))
    b=r[21]['body'];out.append(annotation(r[21],[event('share_buyback','repurchases_shares','三一重工首次回购62.39万股，交易金额1230.87万元。',b,[p('三一重工','listed_company')],
        {'capital_distribution':effect('increase','三一重工','actual','公司实际回购股份，形成股东资本分配。'),'liquidity':effect('decrease','三一重工','actual','实际支付回购资金降低公司现金流动性。')},[
        measure('shares_repurchased','62.39万股',623900,{'code':'count'},'count','首次回购股数'),measure('share_buyback_cash','1230.87万元',12308700,{'code':'currency','currency':'CNY'},'level','回购交易金额'),measure('share_buyback_share','0.0068%',0.0068,{'code':'percent'},'share','占总股本比例'),measure('buyback_high_price','19.78元/股',19.78,{'code':'currency_per_unit','currency':'CNY','denominator':'share'},'level','最高回购价'),measure('buyback_low_price','19.65元/股',19.65,{'code':'currency_per_unit','currency':'CNY','denominator':'share'},'level','最低回购价'),measure('approved_buyback_amount_lower','4亿元',400000000,{'code':'currency','currency':'CNY'},'level','此前计划回购金额下限'),measure('approved_buyback_amount_upper','8亿元',800000000,{'code':'currency','currency':'CNY'},'level','此前计划回购金额上限'),measure('approved_buyback_price_cap','27.96元/股',27.96,{'code':'currency_per_unit','currency':'CNY','denominator':'share'},'level','此前计划回购价格上限')],['fact_update','historical_context'],stage='implementation')],
        '保留首次实际回购及股数、比例、金额和价格范围；此前计划仅作上下文。',['fact_update']))
    b=r[22]['body'];out.append(annotation(r[22],[
        event('coverage_update','denies_supplier_certification_and_supply','超声电子否认高频板通过英伟达认证，并称目前没有产品供货给英伟达。',b,[p('超声电子','listed_company'),p('英伟达','organization','object')],measurements=[measure('abnormal_move_sessions','2个交易日',2,{'code':'trading_session'},'level','异常波动统计交易日'),measure('cumulative_price_deviation','20%',20,{'code':'percent'},'relative_change','累计涨幅偏离值')],functions=['denial_clarification','fact_update'],assertion='denial'),
        event('research_program','continues_optical_module_pcb_research','超声电子称800G和1.6T光模块配套PCB处于研发跟进阶段，尚未规模供货或产生营收。',b,[p('超声电子','listed_company'),p('800G、1.6T光模块配套PCB','product','object')],
            {'research_resources':effect('unknown','超声电子','actual','原文确认研发阶段，但未给出研发资源相对变化。')},functions=['fact_update'],status='ongoing')],
        '完整保留供应链传言否认、研发阶段与未形成营收；不把研发写成认证或供货。',['denial_clarification','fact_update'],taxonomy_fit_gap=['供应链认证与供货否认无精确RC1否认子类。']))
    b=r[24]['body'];out.append(annotation(r[24],[event('coverage_update','plans_sale_of_repurchased_shares','尚品宅配拟于2026年10月14日至2027年4月13日通过集中竞价出售不超过449.03万股已回购股份，所得补充流动资金。',b,[p('尚品宅配','listed_company')],measurements=[
        measure('treasury_shares_sale_cap','449.03万股',4490300,{'code':'count'},'count','拟出售股数上限'),measure('treasury_shares_sale_share_cap','2%',2,{'code':'percent'},'share','占总股本上限')],functions=['expectation_guidance','fact_update'],assertion='fact',status='planned',stage='official_decision')],
        '保留已回购股份出售计划、数量上限、期间和补流用途；RC1无库存股出售子类。',['expectation_guidance','fact_update'],taxonomy_fit_gap=['出售已回购股份不等同新股发行，RC1无精确子类。']))
    return out

def build6(r):
    out=[]
    b=r[0]['body'];out.append(annotation(r[0],[event('coverage_update','plans_shareholder_sale','雷电微力股东陈发树计划减持不超过741.64万股，占总股本2.9956%。',b,[p('雷电微力','listed_company')],measurements=[
        measure('shareholder_sale_cap','741.64万股',7416400,{'code':'count'},'count','拟减持股数上限'),measure('shareholder_sale_share_cap','2.9956%',2.9956,{'code':'percent'},'share','占总股本比例上限'),measure('disclosed_sale_share_cap','3%',3,{'code':'percent'},'share','公告口径不超过比例'),measure('notice_waiting_sessions','15个交易日',15,{'code':'trading_session'},'level','计划开始前等待交易日'),measure('planned_sale_window','3个月','3个月',{'code':'category'},'categorical','减持计划窗口')],functions=['expectation_guidance','fact_update'],status='planned',stage='formal_announcement')],
        '保留股东减持计划和精确上限，不把股东出售写成公司增发。',['expectation_guidance','fact_update'],taxonomy_fit_gap=['股东二级市场减持无精确RC1子类。']))
    b=r[1]['body'];out.append(annotation(r[1],[event('logistics_disruption','evacuates_attacked_ship_crew','地方当局正在撤离霍尔木兹海峡遭袭船员。',b,[p('地方当局','organization'),p('霍尔木兹海峡','region','object')],
        {'supply_availability':effect('unknown','地方当局','actual','船只遇袭并撤离船员涉及航运可用性，但影响规模未知。')},functions=['fact_update'],certainty='probable')],
        '保留海峡遇袭船只的人员撤离进展，攻击主体未被披露。',['fact_update']))
    b=r[2]['body'];out.append(annotation(r[2],[event('conflict_outbreak','strikes_krasnodar_refinery','乌克兰军方称击中俄罗斯克拉斯诺达尔地区一座炼油厂。',b,[p('乌克兰','government'),p('俄罗斯','government','object')],
        {'operational_risk':effect('increase','乌克兰','actual','所述打击直接提高炼油设施运营风险。'),'supply_availability':effect('unknown','乌克兰','actual','炼油厂被击中涉及供应能力，但原文未报告停产规模。')},functions=['fact_update'],assertion='allegation',certainty='uncertain')],
        '保留乌军关于击中炼油厂的主张，不推断停产量。',['fact_update']))
    b=r[3]['body'];out.append(annotation(r[3],[event('partnership_agreement','signs_research_cooperation_framework','江化微与上海化工研究院于2026年9月12日签署五年战略合作框架协议。',b,[p('江化微','listed_company'),p('上海化工研究院','organization','object')],
        {'strategic_relationship':effect('not_applicable','江化微','actual','签署协议是合作关系的类别状态形成，不使用数值增减方向。')},[measure('cooperation_duration','五年','五年',{'code':'category'},'categorical','合作期限')],['fact_update'])],
        '保留合作协议范围、五年期限及意向性文件边界。',['fact_update'],unit_gaps=['RC1未登记年作为期限单位，原文五年以类别无损保留。']))
    b=r[4]['body'];out.append(annotation(r[4],[
        event('coverage_update','denies_supplier_certification_and_business_ties','金安国纪否认产品纳入英伟达、华为供应链认证，并称未接触或开展合作。',b,[p('金安国纪','listed_company'),p('英伟达','organization','object'),p('华为','organization','object')],measurements=[measure('abnormal_move_sessions','两个交易日',2,{'code':'trading_session'},'level','异常波动统计交易日'),measure('cumulative_price_deviation','20%',20,{'code':'percent'},'relative_change','累计涨幅偏离值')],functions=['denial_clarification','fact_update'],assertion='denial'),
        event('research_program','develops_high_frequency_copper_clad_products','金安国纪称高频高速覆铜板仍在实验室研发和客户送样阶段，尚未形成收入。',b,[p('金安国纪','listed_company'),p('高频高速覆铜板产品','product','object')],
            {'research_resources':effect('unknown','金安国纪','actual','原文确认研发及送样阶段，但未给资源方向比较。')},functions=['fact_update'],status='ongoing'),
        event('equity_issuance','plans_private_a_share_issuance','金安国纪正在筹划2025年度向特定对象发行A股，已获注册但实施仍不确定。',b,[p('金安国纪','listed_company')],
            {'liquidity':effect('increase','金安国纪','conditional','若发行实施，公司融资流动性将增加。'),'equity_share_count':effect('increase','金安国纪','conditional','向特定对象发行A股将增加股本，但实施尚不确定。')},functions=['expectation_guidance','fact_update'],assertion='fact',status='planned',certainty='uncertain',stage='preannouncement',conditions=['能否实施尚存在不确定性'])],
        '完整保留供应链传言否认、研发送样阶段和有条件的定向增发。',['denial_clarification','fact_update','expectation_guidance'],taxonomy_fit_gap=['供应链认证与合作否认无精确RC1否认子类。']))
    out.append(annotation(r[5],[],'仅报道国家主席结束会议行程、返京及送行场景，没有新增经济行动。',['ceremonial']))
    b=r[6]['body'];out.append(annotation(r[6],[event('coverage_update','provides_subsidiary_financing_guarantees','银轮股份为多家子公司融资提供担保，并披露总额度和有效担保余额。',b,[p('银轮股份','listed_company')],measurements=[
        measure('approved_guarantee_limit','71.66亿元',7166000000,{'code':'currency','currency':'CNY'},'level','总担保额度'),measure('effective_guarantee_balance','53.51亿元',5351000000,{'code':'currency','currency':'CNY'},'level','累计有效担保金额'),measure('guarantee_to_net_assets','64.44%',64.44,{'code':'percent'},'share','占净资产比例'),measure('guarantee_to_total_assets','24.46%',24.46,{'code':'percent'},'share','占总资产比例'),measure('guarantee_zhejiang_trade','1.20亿元',120000000,{'code':'currency','currency':'CNY'},'level','浙江银轮国际贸易担保上限'),measure('guarantee_shanghai_heat_exchange','7.92亿元',792000000,{'code':'currency','currency':'CNY'},'level','上海银轮热交换担保上限'),measure('guarantee_intelligent_equipment','2000万元',20000000,{'code':'currency','currency':'CNY'},'level','浙江银轮智能装备合计担保上限'),measure('guarantee_hubei_meibiao','1.40亿元',140000000,{'code':'currency','currency':'CNY'},'level','湖北美标合计担保上限'),measure('guarantee_tiantai_yinshen','2000万元',20000000,{'code':'currency','currency':'CNY'},'level','天台银申担保上限'),measure('financing_term','约1年','约1年',{'code':'category'},'categorical','各项融资期限')],functions=['fact_update'])],
        '保留融资担保行为、总额度、有效余额和资产占比；RC1无公司担保动作子类。',['fact_update'],taxonomy_fit_gap=['为子公司融资提供担保无精确RC1子类。']))
    b=r[7]['body'];out.append(annotation(r[7],[event('coverage_update','calls_for_fiscal_stability_during_rate_hikes','意大利经济部长表示欧洲央行加息时保持公共财政稳定至关重要。',b,[p('意大利','government'),p('欧洲央行','central_bank','object')],functions=['public_statement','expectation_guidance'])],
        '保留财政稳定政策表态，不将其写成已通过预算或利率决定。',['public_statement','expectation_guidance'],taxonomy_fit_gap=['财政稳定政策表态无精确RC1动作子类。']))
    b=r[8]['body'];out.append(annotation(r[8],[event('conflict_outbreak','attacks_ukraine_poland_border_region','乌克兰外长更正称俄罗斯无人机袭击的是乌克兰—波兰边境地区，而非边境口岸。',b,[p('俄罗斯','government'),p('乌克兰','government','object')],
        {'operational_risk':effect('increase','俄罗斯','actual','所述无人机袭击直接提高边境地区运营和安全风险。')},functions=['fact_update','denial_clarification'],assertion='allegation',certainty='uncertain')],
        '保留袭击归因及对先前地点描述的明确更正。',['fact_update','denial_clarification']))
    b=r[9]['body'];pub=p(r[9]['publisher'],'organization',evidence_field='publisher');out.append(annotation(r[9],[event('coverage_update','reports_customs_union_recommendation','英国前财政大臣奥斯本称脱欧后英国经济下滑，并建议重新加入欧盟关税同盟。',b,[pub,p('英国','government','object')],functions=['public_statement','expectation_guidance'])],
        '保留具名人士的经济评价和政策建议；RC1没有person实体，使用真实出版者承载报道事件且不把出版者当原始观点主体。',['public_statement','expectation_guidance'],taxonomy_fit_gap=['前官员经济评价与关税同盟建议无精确RC1动作子类。']))
    b=r[10]['body'];out.append(annotation(r[10],[event('conflict_outbreak','strikes_taneco_refinery','乌克兰军方称袭击俄罗斯塔塔尔斯坦的塔内科炼油厂。',b,[p('乌克兰','government'),p('俄罗斯','government','object')],
        {'operational_risk':effect('increase','乌克兰','actual','所述打击直接提高炼油设施运营风险。'),'supply_availability':effect('unknown','乌克兰','actual','炼油厂遭袭涉及供应能力，但原文未报告停产。')},functions=['fact_update'],assertion='allegation',certainty='uncertain')],
        '保留乌军关于袭击炼油厂的来源归因，不推断停产规模。',['fact_update']))
    b=r[11]['body'];out.append(annotation(r[11],[event('coverage_update','forecasts_storm_dissipation','美国国家飓风中心称诺伯特略有增强，预计下周中旬在夏威夷东部消散。',b,[p('美国国家飓风中心','organization'),p('夏威夷','region','object')],functions=['fact_update','expectation_guidance'],assertion='expectation',status='planned',certainty='probable',stage='market_expectation')],
        '保留风暴增强观测和消散预测；RC1自然灾害动作要求适配的自然事件主体，而当前实体类型不支持。',['fact_update','expectation_guidance'],taxonomy_fit_gap=['热带气旋强度观测/路径预测无可解析自然事件实体类型。']))
    b=r[12]['body'];out.append(annotation(r[12],[event('conflict_outbreak','attacks_nuclear_plant_fuel_convoy','俄方称乌军袭击扎波罗热核电站柴油油罐车队，造成2人死亡和多人受伤。',b,[p('乌克兰','government'),p('扎波罗热核电站','organization','object')],
        {'operational_risk':effect('increase','乌克兰','actual','所述袭击导致伤亡并提高核电站燃料运输风险。'),'supply_availability':effect('decrease','乌克兰','actual','所述袭击针对核电站柴油运输车队。')},[measure('reported_deaths','2人死亡',2,{'code':'count'},'count','报告死亡人数')],['fact_update'],assertion='allegation',certainty='uncertain')],
        '保留俄方归因、袭击时间和伤亡，不把乌方未回应写成确认。',['fact_update']))
    b=r[13]['body'];out.append(annotation(r[13],[event('conflict_outbreak','launches_large_scale_attacks_on_ukraine','泽连斯基称俄罗斯本周向乌克兰发射约2100架无人机、近1700枚滑翔炸弹及78枚火箭。',b,[p('俄罗斯','government'),p('乌克兰','government','object')],
        {'operational_risk':effect('increase','俄罗斯','actual','所述大规模袭击针对能源、铁路、商业和住宅。')},[
        measure('reported_drone_count','约2100架无人机','约2100架',{'code':'category'},'categorical','约无人机数量'),measure('reported_glide_bomb_count','近1700枚滑翔制导炸弹','近1700枚',{'code':'category'},'categorical','近滑翔炸弹数量'),measure('reported_rocket_count','78枚不同类型的火箭',78,{'code':'count'},'count','火箭数量')],['fact_update'],assertion='allegation',certainty='uncertain')],
        '保留泽连斯基归因的攻击规模、目标和近似数量；近似值不伪装精确计数。',['fact_update'],unit_gaps=['约2100与近1700带有近似限定，RC1数值单元不能无损表达，保留类别原文。']))
    b=r[14]['body'];out.append(annotation(r[14],[event('supply_contract','signs_steel_material_price_lock_agreement','鸿路钢构签订暂定3.75亿元、10万吨钢结构材料锁价合作协议。',b,[p('鸿路钢构','listed_company'),p('福建中闽大秦工程管理有限公司','organization','object')],
        {'strategic_relationship':effect('not_applicable','鸿路钢构','actual','签署协议是合作关系的类别状态形成，不使用数值增减方向。'),'supply_availability':effect('increase','鸿路钢构','planned','协议约定暂定加工量，增强计划期材料供应安排。')},[
        measure('contract_value','3.75亿元',375000000,{'code':'currency','currency':'CNY'},'level','暂定含税材料总价'),measure('steel_processing_quantity','10万吨','10万吨',{'code':'category'},'categorical','暂定钢结构加工量'),measure('contract_revenue_share','1.70%',1.70,{'code':'percent'},'share','占主营业务收入比例')],['fact_update'])],
        '保留协议双方、暂定金额、加工量及收入占比。',['fact_update'],unit_gaps=['RC1未登记吨，10万吨以类别原文保留。']))
    b=r[15]['body'];pub=p(r[15]['publisher'],'organization',evidence_field='publisher');out.append(annotation(r[15],[event('coverage_update','reports_ai_sector_risk_assessment','市场观察人士认为Anthropic放缓AI发展的警告或短期拖累芯片股，但长期AI基础设施趋势仍较强。',b,[pub,p('Anthropic','organization','object')],functions=['public_statement','expectation_guidance'],assertion='expectation',status='planned',certainty='possible',stage='market_expectation')],
        '保留短期负面与长期韧性的双向行业判断；不把观点写成已发生的股价因果。',['public_statement','expectation_guidance'],taxonomy_fit_gap=['多来源行业风险评论无单一可解析研究机构主体，RC1无精确子类。']))
    out.append(annotation(r[16],[],'货轮遇袭和伤亡明确，但袭击者未披露；RC1动作要求已解析行动主体，候选进入未解析审计。',['fact_update'],unresolved_candidates=[{'quote':r[16]['body'],'reason':'不明投射物没有可解析施袭主体，不能把媒体、船只或地点伪装为行动者。'}]))
    for i,market,raw_value,value,direction,reason in [
        (17,'亚洲','升水0.00美元',0,'unchanged','标题明确售价保持不变，差价为零。'),
        (18,'欧洲','贴水4.85美元',-4.85,'unknown','只给出相对布伦特的贴水水平，没有上一期比较。'),
        (19,'北美和南美','升水4.10美元',4.10,'unknown','只给出相对阿格斯含硫原油的升水水平，没有上一期比较。')]:
        b=r[i]['body'];out.append(annotation(r[i],[event('commodity_price_measurement','sets_basra_medium_official_price','SOMO公布伊拉克十月巴士拉中质原油对%s的官方售价差价。'%market,b,[p('SOMO','organization'),p('巴士拉中质原油','commodity','object')],
            {'commodity_pricing':effect(direction,'SOMO','actual',reason)},[measure('official_price_differential',raw_value,value,{'code':'currency','currency':'USD'},'level',market+'官方售价差价')],['fact_update'])],
            '保留市场、月份、基准和官方售价差价；不把升贴水正负直接解释为环比涨跌。',['fact_update']))
    b=r[20]['body'];out.append(annotation(r[20],[event('investment_program','states_investment_caps','韩国工业部长称总投资上限2000亿美元，年度投资维持此前与美国达成的200亿美元。',b,[p('韩国','government'),p('美国','government','object')],
        {'capital_expenditure':effect('unknown','韩国','planned','原文给出投资上限与年度金额，但没有相对变化方向。')},[
        measure('total_investment_cap','2000亿美元',200000000000,{'code':'currency','currency':'USD'},'level','总投资上限'),measure('annual_investment_amount','200亿美元',20000000000,{'code':'currency','currency':'USD'},'level','年度投资金额')],['public_statement','expectation_guidance'],status='planned',stage='policymaker_guidance')],
        '保留政府所述投资总上限和年度安排，不推断已完成投资。',['public_statement','expectation_guidance']))
    b=r[21]['body'];out.append(annotation(r[21],[
        event('equity_issuance','completes_share_placement','智谱完成约20亿美元股份配售，配售价每股714港元。',b,[p('智谱','listed_company')],
            {'liquidity':effect('increase','智谱','actual','股份配售完成带来融资资金。'),'equity_share_count':effect('increase','智谱','actual','配售股份占扩大后股本4.50%。')},[
            measure('total_financing_amount','约50亿美元','约50亿美元',{'code':'category'},'categorical','约总融资金额'),measure('equity_placement_amount','约20亿美元','约20亿美元',{'code':'category'},'categorical','约股份配售金额'),measure('placement_price','每股714港元',714,{'code':'currency_per_unit','currency':'HKD','denominator':'share'},'level','配售价'),measure('placement_discount','9.96%',9.96,{'code':'percent'},'relative_change','较前收盘折让'),measure('placement_diluted_share','4.50%',4.50,{'code':'percent'},'share','占扩大后股本')],['fact_update'],stage='implementation'),
        event('debt_issuance','completes_zero_coupon_convertible_issue','智谱完成约30亿美元零息可转债发行，初始转股价每股892.50港元。',b,[p('智谱','listed_company')],
            {'debt':effect('increase','智谱','actual','完成可转债发行增加债务融资。'),'liquidity':effect('increase','智谱','actual','可转债发行带来融资资金。')},[
            measure('convertible_issue_amount','约30亿美元','约30亿美元',{'code':'category'},'categorical','约可转债金额'),measure('convertible_issue_price','本金的100.5%',100.5,{'code':'percent'},'ratio','发行价占本金'),measure('initial_conversion_price','每股892.50港元',892.50,{'code':'currency_per_unit','currency':'HKD','denominator':'share'},'level','初始转股价'),measure('conversion_premium_to_placement','25%',25,{'code':'percent'},'relative_change','较配售价溢价'),measure('conversion_premium_to_close','12.55%',12.55,{'code':'percent'},'relative_change','较公告前收盘溢价')],['fact_update'],stage='implementation')],
        '拆分已完成的股份配售和可转债发行，保留各自金额、价格、折溢价与资金用途。',['fact_update'],unit_gaps=['约20亿美元和约30亿美元带近似限定，以类别原文保留，不作为精确算术金额。']))
    b=r[22]['body'];out.append(annotation(r[22],[event('transport_restriction','closes_vilnius_airport_after_drone_sighting','立陶宛关闭维尔纽斯机场，北约因空域疑似发现无人机召集战机升空。',b,[p('立陶宛','government'),p('维尔纽斯机场','organization','object'),p('北约','organization','object')],
        {'operational_risk':effect('increase','立陶宛','actual','疑似无人机触发机场关闭和战机升空。'),'supply_availability':effect('decrease','立陶宛','actual','机场关闭降低航空运输通道可用性。')},functions=['fact_update'],certainty='probable')],
        '保留机场关闭、疑似无人机和北约响应，保持疑似状态。',['fact_update']))
    out.append(annotation(r[23],[],'仅报道伊朗外长与古巴外长会晤，没有协议、政策决定或经济事实。',['ceremonial']))
    b=r[24]['body'];out.append(annotation(r[24],[
        event('diplomatic_agreement','agrees_new_strait_channel_framework','伊朗称已与阿曼就霍尔木兹海峡新通道达成相关协议，并将介绍细节和路线图。',b,[p('伊朗','government'),p('阿曼','government','object'),p('霍尔木兹海峡','region','object')],
            {'operational_risk':effect('unknown','伊朗','planned','协议涉及新通道，但原文明确不等于海峡重开。'),'trade_barriers':effect('unknown','伊朗','planned','新通道规则尚待会议介绍，贸易限制方向不确定。'),'supply_availability':effect('unknown','伊朗','planned','协议并未使海峡重新开放，可用性影响未知。')},[measure('planned_meeting_day','14日','14日',{'code':'category'},'categorical','阿曼会议日期')],functions=['fact_update','expectation_guidance'],status='planned',stage='preannouncement'),
        event('transport_restriction','maintains_strait_reopening_condition','伊朗称霍尔木兹海峡重新开放以美国重新履行谅解备忘录承诺为前提。',b,[p('伊朗','government'),p('美国','government','object'),p('霍尔木兹海峡','region','object')],
            {'trade_barriers':effect('increase','伊朗','conditional','当前重开仍受所述政治条件约束。'),'supply_availability':effect('decrease','伊朗','conditional','海峡未重开，航运通道可用性仍受限制。')},functions=['denial_clarification','expectation_guidance'],assertion='statement',status='ongoing',stage='policymaker_guidance',conditions=['美国重新履行其在“伊斯兰堡谅解备忘录”中作出的承诺'])],
        '拆分新通道协议与海峡仍未重开的条件性限制，避免把协议误写为重开。',['fact_update','denial_clarification','expectation_guidance']))
    return out

if __name__ == '__main__':
    rows('jin10_20260914_00005',build5)
    rows('jin10_20260914_00006',build6)
