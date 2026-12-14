"""Source-specific corrective annotations, 2026-09-21.

This is a reviewed overlay for a frozen sample, not a production extractor.
Unreviewed legacy candidates stay explicitly uncertified. No schema is changed.
"""
from copy import deepcopy
import re


def apply(s, prior_catalog):
    audit = []
    s.REVIEWED_COMPLETE.clear()
    s.REPAIR_AUDIT = audit
    s.REVIEWED_SOURCES = set()
    # A token-similarity key is not a reviewed economic-action identity.
    for c in s.C:
        c['group'] = None

    def discard(i, reason, pred=lambda c: True):
        old = [c for c in s.C if c['source_index'] == i and pred(c)]
        audit.append(dict(source_index=i, decision='replace_candidates', reason=reason,
                          before=deepcopy(old)))
        s.C[:] = [c for c in s.C if c not in old]
        return old

    def reset(i, reason, complete=True):
        discard(i, reason)
        s.GAPS[:] = [g for g in s.GAPS if g['source_index'] != i]
        s.CONTEXT[:] = [g for g in s.CONTEXT if g['source_index'] != i]
        s.DISPOSITIONS.pop(i, None)
        s.REVIEWED_SOURCES.add(i)
        if complete:
            s.REVIEWED_COMPLETE.add(i)

    def add(i, sub, actor, verb, q=None, *, scope=None, related=(), etype='organization',
            status='reported', certainty='confirmed', assertion='statement',
            stage='formal_announcement', effects=(), condition=None, group=None):
        return s.add(i, sub, actor, verb, q or s.body(i), scope=scope,
                     related=related, etype=etype, status=status, certainty=certainty,
                     assertion=assertion, stage=stage, effects=effects,
                     condition=condition, group=group)

    def m(c, metric, value, raw, code='percent', *, label=None, vt='level',
          currency=None, denominator=None, comparison=None, qualifier=None):
        s.measure(c, metric, value, code, raw, label=label, value_type=vt,
                  currency=currency, denominator=denominator, qualifier=qualifier)
        c['measurements'][-1]['comparison'] = comparison

    def cat(c, metric, raw, label=None):
        m(c, metric, raw, raw, 'category', vt='categorical', label=label)

    def exclude(i, reason):
        reset(i, reason)
        s.DISPOSITIONS[i] = {'kind': 'low_information_excluded', 'reason': reason}
        s.context(i, s.body(i), 'reviewed_low_information', reason)

    # Currency denomination alone is never an FX observation. These sources
    # contain GBP/EUR/JPY budgets, bond yields or commentary, not a spot quote.
    for i in [15, 69, 92, 146, 163, 169, 231, 275, 391, 405, 951, 996]:
        discard(i, '货币为计价单位、债券语境或观点；不能据此生成外汇测量。',
                lambda c: c['subtype'] == 'fx_measurement')

    # Source-grounded filing and planned proceeds; no loan or investment budget.
    for i in [9, 10]:
        reset(i, 'IPO申请与拟募资分开；保留匿名消息来源和上市条件。')
        q = s.body(i)
        scope = '先正达香港IPO申请（2026年9月15日报道）'
        c = add(i, 'listing', '先正达', 'files_listing_application', q,
                scope=scope, certainty='uncertain', group='syngenta_hk_ipo_application')
        c = add(i, 'equity_issuance', '先正达', 'plans_ipo_fundraising', q,
                scope='先正达香港IPO拟募资', status='planned', certainty='possible',
                assertion='expectation', stage='preannouncement', group='syngenta_hk_ipo_fundraising')
        m(c, 'ipo_proceeds_target', 5e9, '50亿美元', 'currency', currency='USD',
          label='拟IPO募资；未完成', qualifier='approximately' if i == 10 else None)
        if i == 10:
            c['condition'] = '若获得监管部门批准，公司计划于明年上市'
            cat(c, 'listing_timing', '若获得监管部门批准，公司计划于明年上市')
            cat(c, 'terms_uncertainty', '包括IPO时间表和筹资规模在内的目标可能会发生变化')
            s.context(i, '企业已在香港完成总额47亿美元的IPO', 'market_context',
                      '香港全市场融资额，不是先正达已完成融资。')

    reset(12, '既有贷款条款修改申请，不是获得新增贷款。')
    c = add(12, 'credit_facility', '亚航集团', 'seeks_loan_amendment',
            related=('Ares Management Corp.', 'Indies Capital Partners'),
            status='planned', certainty='possible', stage='preannouncement',
            scope='亚航为向部分飞机出租商付款，寻求修改既有私募信贷条款')
    m(c, 'existing_loan_principal', 2e8, '2亿美元', 'currency', currency='USD')
    cat(c, 'borrower_financial_context', '连续两个季度亏损')

    reset(37, '具名机构实际延长久期及有条件的债券投资建议，不是投资预算。')
    c = add(37, 'recommendation_publication', 'Helaba Invest', 'publishes_duration_strategy',
            related=('Jens Bies',), scope='Helaba Invest主管说明公司正逐步拉长久期，偏好短端；长端吸引力取决于经济放缓')
    cat(c, 'investment_strategy', '公司正利用近期美债收益率上升的机会，逐步拉长投资组合的久期')
    cat(c, 'long_end_condition', '只有当经济增长开始放缓时，收益率曲线长端才会重新具备吸引力')
    cat(c, 'market_rate_pricing_context', '市场目前已消化了美联储将加息超过三次的预期')

    reset(38, '合作模式的拟调整；不是已签署新协议，也不是知情人士作为经济主体。')
    c = add(38, 'partnership_agreement', '华为', 'plans_partnership_revision',
            related=('赛力斯', '鸿蒙智行', '问界'), status='planned', certainty='probable',
            stage='preannouncement', scope='华为与赛力斯拟调整问界合作模式，由赛力斯主导产品营销销售服务、华为赋能',
            effects=(s.ef('strategic_relationship', 'not_applicable'),),
            group='huawei_seres_wenjie_20260915')
    cat(c, 'implementation_window', '将在本周进行调整')

    reset(132, '逐项保留就业、空缺、失业率；修订前值与预期独立比较。')
    q = s.body(132)
    c = add(132, 'employment_release', '英国国家统计局', 'discloses_payroll_change',
            scope='英国2026年8月工资单雇员人数变化', etype='government',
            effects=(s.ef('employment', 'decrease'),))
    for v, raw, role, label in [(-26000,'减少2.6万','actual','2026年8月，实际'),
                               (-19000,'减少1.9万','prior_period','2026年7月，修订后前值'),
                               (-5000,'减少5000人','consensus','2026年8月，经济学家预期')]:
        m(c,'payroll_employment_change',v,raw,'count',vt='absolute_change',comparison=role,label=label)
    c = add(132, 'employment_release', '英国国家统计局', 'discloses_vacancies',
            scope='英国职位空缺最新发布', etype='government',effects=(s.ef('employment','decrease'),))
    m(c,'vacancy_count_change',-8000,'减少8000个','count',vt='absolute_change')
    m(c,'vacancy_count',702000,'70.2万个','count',vt='count')
    cat(c,'historical_comparison','五年新低')
    c = add(132,'employment_release','英国国家统计局','discloses_unemployment_rate',
            scope='英国截至2026年7月的三个月失业率',etype='government',effects=(s.ef('employment','unchanged'),))
    m(c,'unemployment_rate',4.9,'4.9%',label='截至2026年7月的三个月')
    cat(c,'estimate_quality_warning','该估计仍受数据收集质量问题影响')
    s.context(132,q[q.index('这些数据表明'):],'economic_background','原文背景判断及预算不确定性，不另造已发生财政动作。')

    reset(146, '德国电力价格；EUR/MWh不是欧元汇率。')
    c = add(146,'commodity_price_measurement','基荷电力','discloses_electricity_price',
            etype='commodity',scope='德国日前交付基荷电力报价；保留原文交付措辞',
            effects=(s.ef('commodity_pricing','increase'),))
    m(c,'commodity_price_change',7.3,'7.3%',vt='relative_change')
    m(c,'electricity_price',187,'每兆瓦时187欧元','currency_per_unit',currency='EUR',denominator='MWh')

    reset(151,'技术标准文件发布，不是产品上市；不把指导性文件自动认定为监管负担上升。')
    c = add(151,'rule_adoption','市场监管总局','publishes_technical_standards',etype='government',
            scope='发布类脑计算、光电计算领域国家标准化指导性技术文件')
    m(c,'technical_document_count',5,'5项','count',vt='count')
    cat(c,'named_standards','《类脑计算 参考架构》《光电计算 光矩阵计算系统设计指南》')

    reset(165,'铁路运行受扰，蓄意破坏仍为报告判断；不是宏观活动数据或技术产品故障。')
    c = add(165,'logistics_disruption','ProRail','reports_rail_disruption',
            scope='荷兰中部和北部铁路服务严重中断，部分道口故障；疑似人为破坏',
            effects=(s.ef('supply_availability','decrease'),))
    cat(c,'suspected_cause','铁路区段故障似乎是由蓄意破坏造成的')
    cat(c,'remediation','其员工正在清理这些材料')

    # These are narrowly reviewed negative decisions, not a length-based rule.
    exclude(185,'未具名理事重复提示地缘风险，无具体变化、措施或新的评估依据；低信息背景。')
    exclude(562,'表达支持政治解决努力，未给出新协议、措施或进展。')
    exclude(591,'强调团结，未给出具体经济措施或进展。')
    exclude(615,'未来会见日程，没有已形成的政策或协议。')
    exclude(872,'重申迅速推进援助的意愿，未给金额、条件、时间表或落实进展；不能写成投资承诺。')
    reset(426,'听证会预告和情景分析不能生成已宣布债券发行。')
    s.DISPOSITIONS[426]={'kind':'non_event_or_missing_content','reason':'听证会预告；保留原文观察要点，不抽取尚未发生的财政决定。'}

    reset(437,'出售存量汽车贷款协议；不是泛化伙伴关系。')
    c=add(437,'divestiture','Truist','agrees_loan_portfolio_sale',scope='Truist达成汽车贷款组合出售协议')
    m(c,'loan_portfolio_face_value',5.5e9,'55亿美元','currency',currency='USD',label='被出售贷款规模；非已确认成交对价')

    reset(503,'具名政府间投资协议，金额与币种明确。')
    c=add(503,'investment_program','格陵兰岛','agrees_investment',related=('丹麦',),etype='region')
    m(c,'agreed_investment_amount',1.2e9,'12亿丹麦克朗','currency',currency='DKK')
    for i,actor,sub,verb,ch,di,st in [
        (521,'瑞典金融监管局','rule_adoption','tightens_research_rules','regulatory_burden','increase','reported'),
        (573,'加拿大','tax_base_revision','expands_immediate_deductions','tax_burden','decrease','planned'),
        (585,'美国国防部','rule_adoption','relaxes_compliance_rules','regulatory_burden','decrease','reported'),
        (665,'荷兰政府','tax_rate_setting','plans_capital_gains_tax','tax_burden','unknown','planned')]:
        reset(i,'移除市场消息伪主体；按明确的政策动作和阶段保留。')
        c=add(i,sub,actor,verb,etype='region' if i==573 else 'government',status=st,
              stage='policymaker_guidance' if st=='planned' else 'official_decision',
              certainty='possible' if st=='planned' else 'confirmed',effects=(s.ef(ch,di),))
    reset(587,'扩大供应协议，保留航空燃料对象；不假设当期交付量增加。')
    add(587,'supply_contract','联邦快递(FDX.N)','expands_fuel_agreement')

    reset(652,'分别保留两代芯片的未来部署/发布时点；没有已推出新品。')
    for product,verb,period in [('Arke','plans_chip_deployment','2027年上半年'),('Astrid','plans_chip_launch','2027年底')]:
        c=add(652,'product_launch','Meta Platforms(META.O)',verb,status='planned',certainty='possible',
              stage='preannouncement',related=(product,),scope=f'Meta自研{product}芯片，{period}')
        cat(c,'planned_product_timing',period)

    reset(869,'原油日产量未明显受影响；保留公司负责人归因和约数。')
    c=add(869,'production_measurement','利比亚国家石油公司','reports_national_oil_output',
          scope='公司负责人披露利比亚原油日产量，关闭措施未造成重大影响',effects=(s.ef('production','unchanged'),))
    s.physical(c,'oil_production_rate','约为140万桶/日',1.4e6,'barrel/day',qualifier='approximately')
    reset(870,'出口与特定油田产量分别保持正常，不写成供给下降。')
    add(870,'commodity_supply_update','利比亚国家石油公司','reports_normal_exports',
        scope='利比亚国家石油公司负责人称出口正常',effects=(s.ef('supply_availability','unchanged'),))
    add(870,'production_measurement','利比亚国家石油公司','reports_normal_field_output',
        scope='利比亚沙拉拉油田产量正常',effects=(s.ef('production','unchanged'),))

    # Draft budget assumptions are expectations; never realized macro releases.
    for i,actor,metric,value,raw,code,cur,scope in [
        (896,'阿根廷政府','budget_inflation_assumption',21.1,'21.1%','percent',None,'阿根廷2027年预算草案平均通胀假设'),
        (899,'阿根廷','budget_trade_surplus_assumption',15e9,'150亿美元','currency','USD','阿根廷2027年预算草案贸易顺差预测'),
        (932,'乌克兰','budget_revenue_target',5.65e12,'5.65万亿格里夫纳','currency','UAH','乌克兰2027年预算草案收入目标'),
        (933,'乌克兰','defence_spending_gdp_share',43.8,'43.8%','percent',None,'乌克兰2027年预算草案国防支出占GDP比重'),
        (934,'乌克兰','external_aid_requirement',52.6e9,'526亿美元','currency','USD','乌克兰2027年预算草案国际援助需求')]:
        reset(i,'预算草案中的计划与预测，不是已实现数据、获批预算或已到账援助。')
        c=add(i,'budget_adoption',actor,'proposes_budget_assumption',scope=scope,
              etype='government' if i==896 else 'region',status='planned',certainty='possible',
              assertion='expectation',stage='preannouncement',
              effects=(s.ef('fiscal_spending','unknown'),) if i==933 else ())
        m(c,metric,value,raw,code,currency=cur,label='2027年草案；未最终生效',vt='share' if i==933 else 'level')
        if i==932:m(c,'budget_revenue_usd_equivalent',126.7e9,'1267亿美元','currency',currency='USD',qualifier='approximately')
        s.GAPS.append(dict(source_index=i,kind='taxonomy_fit',reason='RC1无预算提案子类；budget_adoption搭配proposes/planned/preannouncement，仅表示草案阶段。'))

    reset(1055,'拟军售及美国融资机制；未获最终批准，不能作为已得订单或一般投资项目。')
    c=add(1055,'order_contract','特朗普政府','seeks_arms_sale_approval',related=('以色列',),
          etype='government',status='planned',certainty='possible',stage='preannouncement',
          scope='美国拟向以色列出售炸弹及穿透弹头，寻求国会委员会批准',
          condition='参议院外交关系委员会和众议院外交事务委员会领导人批准这笔出售')
    m(c,'proposed_arms_sale_value',2.8e9,'28亿美元','currency',currency='USD')
    m(c,'bomb_count',40000,'4万枚','count',vt='count')
    m(c,'mk84_bomb_count',20000,'2万枚为MK-84','count',vt='count')
    m(c,'blu117_bomb_count',20000,'2万枚为BLU-117','count',vt='count')
    m(c,'i2000_warhead_count',20000,'2万枚I-2000穿透弹头','count',vt='count')
    s.physical(c,'individual_bomb_weight','每枚重2000磅',2000,'pound')
    cat(c,'funding_mechanism','美国提供资金供以色列购买武器')
    cat(c,'delivery_horizon','交付时间可能长达数年')

    reset(1106,'当前经调整利润率、中期目标和长期范围不能混成一个百分比；删除AI伪主体。')
    c=add(1106,'earnings_guidance','联想集团','guides_long_term_margin',related=('郑孝明','戴尔'),
          status='planned',certainty='possible',assertion='expectation',stage='corporate_guidance',
          scope='CFO郑孝明给出的长期净利润率目标5%—8%；不与经调整利润率直接比较')
    m(c,'net_margin_target_lower',5,'5%—8%',label='长期范围下端',qualifier='range_lower')
    m(c,'net_margin_target_upper',8,'5%—8%',label='长期范围上端',qualifier='range_upper')
    c=add(1106,'margin_measurement','联想集团','discloses_adjusted_margin',scope='2026/2027财年第一财季，经调整净利率')
    m(c,'adjusted_net_margin',4,'4%',label='2026/2027财年第一财季；经调整口径')
    c=add(1106,'earnings_guidance','联想集团','recaps_medium_term_margin_guidance',status='planned',certainty='possible',
          stage='corporate_guidance',assertion='expectation',scope='原文回顾今年更早提出的中期净利润率目标')
    m(c,'medium_term_net_margin_target',5,'中期净利润率将达到5%',label='此前中期目标；非本次新修订')

    reset(1131,'分别保留股权收购审查事项、自研战略澄清和投资金额否认；否认不能变成确认。')
    c=add(1131,'acquisition','宁德时代','reports_acquisition_case',related=('重庆耀宁新能源科技有限公司','极氪汽车（上海）有限公司'),
          scope='原文披露宁德时代收购重庆耀宁股权案及参与集中经营者；未证明交割完成',
          status='planned',certainty='possible',stage='preannouncement')
    for scope in ['吉利否认放弃电池自研或调低自研比例','吉利否认85亿元为投资总额']:
        c=add(1131,'coverage_update','吉利','denies_investment_claim' if '85' in scope else 'clarifies_battery_strategy',
              assertion='denial',scope=scope)
        if '85' in scope:cat(c,'denied_amount_claim','不存在85亿元投资总额的说法')
    s.GAPS.append(dict(source_index=1131,kind='taxonomy_fit',reason='无通用企业辟谣子类，coverage_update+denial保留原文断言；否认金额仅类别化以防误作有效投资。'))

    # Corrections inside digests do not certify unreviewed neighbouring items.
    discard(164,'车百会研究院理事长的汽车市场预测不是央行政策评估。',
            lambda c: '张永伟' in c['quote'])
    q='车百会研究院理事长张永伟：预计2027年国内汽车市场进入修复期。'
    c=add(164,'recommendation_publication','车百会研究院','publishes_attributed_outlook',q,
          related=('张永伟',),assertion='expectation',certainty='possible',status='planned',
          stage='market_expectation',scope='车百会研究院理事长张永伟的汽车市场修复预测；不等同机构正式研究报告')
    cat(c,'forecast_horizon','2027年')
    discard(164,'以相同合作对象和安排核对摘要；保留摘要自身证据。',lambda c:'华为、赛力斯' in c['quote'])
    add(164,'partnership_agreement','华为','plans_partnership_revision',
        '华为、赛力斯合作生变，赛力斯将全面主导问界汽车。',related=('赛力斯','问界'),
        scope='华为与赛力斯拟调整问界合作模式，由赛力斯主导产品营销销售服务、华为赋能',
        status='planned',certainty='probable',stage='preannouncement',
        effects=(s.ef('strategic_relationship','not_applicable'),),group='huawei_seres_wenjie_20260915')
    # The scope must not import details absent from the digest. Use only the
    # common action description for both sources; richer facts stay in evidence.
    for c in s.C:
        if c.get('group')=='huawei_seres_wenjie_20260915':
            c['scope']='华为与赛力斯拟调整问界合作，由赛力斯主导'

    discard(936,'良好会谈是无具体成果背景，不是货币政策评估。',
            lambda c:'进行了良好会谈' in c['quote'])
    s.context(936,'美国财长贝森特：美国财政部官员最近访问阿联酋，进行了良好会谈。',
              'reviewed_low_information','无具体经济措施或会谈结果。')
    for c in s.C:
        if c['source_index']==936 and c['subtype']=='facility_restart':
            c.update(verb='forecasts_pipeline_restart',status='planned',certainty='possible',
                     assertion='expectation',stage='preannouncement',scope='美国能源部长称沙特东西输油管道将在数日内恢复；尚未实际恢复')
        if c['source_index']==936 and c['actor']=='伊媒':
            c['actor']='伊朗革命卫队';c['participants']=[('伊朗革命卫队','subject')]
            c['certainty']='uncertain'

    # Explicit catalog additions are reviewed local names/types. No blanket
    # promotion of arbitrary leading text to an entity.
    catalog = dict(prior_catalog)
    def approve(typ,names):
        for n in names.split('~'):
            if n:catalog[n]=typ
    approve('government','英国国家统计局~特朗普政府~塞内加尔总统府~埃及总统办公室~埃及总统府~瑞典金融监管局~荷兰政府~英国海事贸易行动办公室~英国海事贸易行动办公室（UKMTO）~阿根廷政府~日本财务省~司法部~国台办~国家卫健委~美国国家运输安全委员会~挪威统计局~匈牙利统计局~南非财政部~交通运输部~印度贸易部~印尼财政部~美国人口普查局~韩国首尔中央地方法院~肯尼亚法院~美国汽车安全局~美国联邦航空管理局（FAA）~克里姆林宫~克宫')
    approve('central_bank','马来西亚央行~安哥拉央行~厄瓜多尔央行~爱尔兰央行~法国央行')
    approve('organization','先正达~亚航集团~Ares Management Corp.~Indies Capital Partners~Helaba Invest~ProRail~Truist~吉利~宁德时代~重庆耀宁新能源科技有限公司~极氪汽车（上海）有限公司~联想集团~戴尔~中国电信研究院~伦敦标准银行~花旗~瑞穗证券~高盛集团~道明证券~花旗银行~三菱日联~汇丰银行~布朗兄弟哈里曼银行~荷兰国际银行~西班牙外换银行~牛津经济研究~渣打银行~Northern Trust~Yardeni Research~Sri-Kumar Global Strategies~Evercore ISI~英国皇家国际事务研究所~Zaye Capital Markets~传化智联~先导智能~粮农组织~灯塔专业版~贝伦贝格~IAEA~OPEC~杰富瑞~和谐黄金~汇丰~法国电力公司（EDF）~尼日利亚液化天然气公司NLNG~道通科技~联发科~中密控股~阿里云~马来西亚独立检验机构AmSpec~春秋航空~明泰铝业~珠免集团~华侨城A~伦敦金属交易所(LME)~道达尔能源公司~大北农~中国东航~阶跃~维康药业~世龙实业~Global X ETFs~安彩高科~恒瑞医药~华锡有色~百大集团~汉邦科技~国家超算互联网~孚能科技~华润置地(01109.HK)~中国国航~迪拜航空~德国智库ZEW~中孚实业~Telsey Advisory Group~鸿蒙智行~中国神华~路维光电~天承科技~抖音电商~旭辉集团~腾讯控股(00700.HK)~中钢协~世界贸易组织~世贸组织~伯恩斯坦~瑞穗银行~中国中冶~携程集团~快手电商~凯撒旅业~IDC~中债金融公司~凯雷集团~北方长龙~江天化学~Salesforce(CRM.N)~锦富技术~鼎泰高科~启明信息~甲骨文(ORCL.N)~苹果(AAPL.O)~谷歌A(GOOGL.O)~凯雷(CG.O)~美光科技(MU.O)~联邦快递(FDX.N)~利比亚国家石油公司~惠誉~南非电信公司Vodacom~Meta Platforms(META.O)~亚马逊(AMZN.O)~开云集团~中银香港~谷歌(GOOG.O)~AWS~美国国会预算办公室（CBO）~CBO~英伟达(NVDA.O)~摩根大通(JPM.N)~巴西谷物出口商协会（ANEC）~纽约商品交易所~世界银行国际开发协会~波罗的海交易所~微软(MSFT.O)~Meta~日本制铁~宇树科技股份有限公司~LSEG~光启技术~大和~摩根大通~箭元科技~中汽协~奕东电子~立昂技术~华侨银行~丰业银行~全国铁路~上海国投先导~中国汽车动力电池产业创新联盟~ZEW~马来西亚国家石油公司（PETRONAS）')
    approve('commodity','基荷电力~黄金~白银~美国柴油期货~纽约期金~纽约期银')
    approve('product','朱雀二号改进型遥七运载火箭~引力一号遥三运载火箭~韩元兑美元~新台币兑美元~日元兑美元~美元兑人民币~问界~Arke~Astrid')
    approve('region','欧元区~阿根廷~新西兰~匈牙利~芬兰~墨西哥~阿塞拜疆~泰国~挪威~印尼~尼日利亚')
    s.REVIEWED_CATALOG=catalog
    s.REPAIR_HELPERS=(reset,discard,add,m,cat,exclude)
    finish_review(s)
    from jin10_20260916_user_calibration import apply as apply_user_calibration
    apply_user_calibration(s)


def finish_review(s):
    reset,discard,add,m,cat,exclude=s.REPAIR_HELPERS
    # Human calibration received in this task, 2026-09-21.
    reset(167,'用户确认：保留重新报价进展与行业改善预期；不得升级为已涨价或已增订单。')
    c=add(167,'pricing_review','PCB','reviews_industry_quotations',etype='industry',
          scope='匿名市场分析所述PCB厂商已启动重新报价；新报价方向尚未实证',
          certainty='uncertain',effects=(s.ef('pricing','unknown'),))
    cat(c,'reported_quotation_progress','PCB厂商已陆续启动重新报价')
    c=add(167,'industry_outlook_revision','PCB','reports_attributed_industry_outlook',etype='industry',
          scope='匿名市场分析对PCB第三季度价格、产能利用率与订单结构改善的预期；不是已实现变化',
          status='planned',certainty='possible',assertion='expectation',stage='market_expectation')
    cat(c,'expected_industry_development','三季度有望成为产品价格、产能利用率与订单结构同步改善的起涨点')
    cat(c,'demand_context','高多层PCB与HDI需求旺盛')
    s.context(167,s.body(167),'trading_context','保留概念股涨停及华正新材累计涨幅背景；不推断未来回报。')
    s.REVIEWED_CATALOG['PCB']='industry'

    reset(0,'许可生产的拟议合作，不是已签署新协议或已实现生产扩张。')
    c=add(0,'license_agreement','德国','plans_production_licence',related=('美国',),etype='region',
          scope='德国与美国拟签署在欧洲许可生产部分美制武器的协议',status='planned',certainty='possible',stage='preannouncement')
    cat(c,'planned_licence_scope','使欧洲企业能够通过获得许可，在欧洲生产部分美国武器系统')
    s.context(0,'目前已有相关协议允许德国生产美国制造的F-35战斗机机身部件，以及爱国者防空系统使用的PAC-2制导导弹。',
              'historical_agreement_context','既有许可协议，不能作为本次新签协议。')

    reset(8,'英日土寻求规则纳入，与欧盟提议及其限制分别保留；未达成新协定。')
    c=add(8,'trade_agreement','英国','seeks_rule_inclusion',related=('日本','土耳其','欧盟'),etype='region',
          scope='英国、日本、土耳其寻求汽车制造业纳入欧盟欧洲制造规则',status='planned',certainty='possible',stage='preannouncement')
    c=add(8,'rule_adoption','欧盟','proposes_local_content_rules',etype='region',
          scope='欧盟欧洲制造提案对汽车组装地点、采购和补贴资格的限制',status='planned',certainty='possible',stage='preannouncement',
          effects=(s.ef('regulatory_burden','increase'),))
    cat(c,'eligibility_restriction','相关条款要求汽车必须在欧盟境内组装才能获得支持，同时将贸易伙伴排除在部分电动汽车补贴和车队政策之外')

    # Atomic FX observations, with the quote direction defined by the numerical
    # currency pair. No other paragraph can flip the direction or supply values.
    for i in [56,58,110,125,895,1046]:
        reset(i,'逐个汇率报价口径提取，保留水平/变化/前值，避免全文方向污染。',complete=i!=1046)
    def fx(i,actor,q,scope,di,cur,den,val,raw,change=None,change_raw=None,prior=None,prior_raw=None):
        c=add(i,'fx_measurement',actor,'discloses_fx_quote',q,scope=scope,etype='product',effects=(s.ef('fx_rate',di),))
        if val is not None:
            m(c,'fx_quote',val,raw,'currency_per_unit',currency=cur,denominator=den,
              label='本次报价',comparison='actual' if prior is not None else None)
        if prior is not None:
            m(c,'fx_quote',prior,prior_raw,'currency_per_unit',currency=cur,denominator=den,
              label='前一交易日报价',comparison='prior_period')
        if change is not None:m(c,'fx_quote_change',change,change_raw,vt='relative_change')
        s.REVIEWED_CATALOG[actor]='product'
        return c
    fx(56,'韩元兑美元',s.body(56),'韩元兑美元日内跌幅','decrease',None,None,None,None,-0.8,'0.8%')
    c=fx(58,'美元兑日元',s.body(58),'美元兑日元短线报价','increase','JPY','USD',154.9,'154.9')
    cat(c,'source_quote_point_change','短线上涨14点')
    fx(110,'英镑兑美元',s.body(110),'英镑兑美元报价','decrease','USD','GBP',1.3475,'1.3475',-0.16,'0.16%')
    # Native shorthand "新台币兑美元报31.888" uses TWD per USD. Preserve
    # denomination and do not assert that the 31.888 numerical quote decreased.
    c=fx(125,'新台币兑美元',s.body(125),'新台币报价，数值口径TWD/USD；新台币贬值','increase','TWD','USD',31.888,'31.888')
    cat(c,'source_depreciation','扩大贬幅至2角')
    q=s.body(895)
    seg=q[:q.index('截至纽约')]
    c=add(895,'fx_measurement','美元指数','discloses_dollar_index',seg,etype='product',scope='2026年9月15日美元指数收盘',effects=(s.ef('fx_rate','increase'),))
    m(c,'dollar_index',99.616,'99.616','index_point')
    m(c,'fx_quote_change',0.23,'0.23%',vt='relative_change')
    for actor,cur,den,v,p,di,start,end in [
        ('欧元','USD','EUR',1.1543,1.1557,'decrease','1欧元兑换','；'),
        ('英镑','USD','GBP',1.3481,1.3511,'decrease','1英镑兑换','。'),
        ('日元','JPY','USD',155.09,154.05,'increase','1美元兑换155','；'),
        ('瑞士法郎','CHF','USD',0.8185,0.8163,'increase','1美元兑换0.8185','；'),
        ('加元','CAD','USD',1.3917,1.3902,'increase','1美元兑换1.3917','；'),
        ('瑞典克朗','SEK','USD',9.7773,9.7412,'increase','1美元兑换9.7773','。')]:
        seg=q[q.index(start):];seg=seg[:seg.index(end)+1]
        fx(895,actor,seg,f'2026年9月15日纽约尾市 {cur}/{den}',di,cur,den,v,str(v),prior=p,prior_raw=str(p))
    q=s.body(1046)
    for actor,cur,den,v,chg,seg in [
        ('美元兑日元','JPY','USD',155.43,0.2,'美元兑日元盘中上涨0.2%，至155.43日元'),
        ('美元兑韩元','KRW','USD',1370.92,0.6,'美元兑韩元上涨0.6%，至1370.92韩元'),
        ('澳元兑美元','USD','AUD',0.7125,-0.1,'澳元兑美元下跌0.1%，至0.7125美元')]:
        fx(1046,actor,seg,f'2026年9月16日亚洲盘 {cur}/{den}','increase' if chg>0 else 'decrease',cur,den,v,str(v),chg,str(abs(chg))+'%')
    s.context(1046,'市场预计美联储加息25个基点的概率约为92%','market_expectation',
              '期货定价预期，不是央行决定；保留原文概率和幅度。')

    # Digest item splitting consumes one numbered line, not the next heading.
    reset(1087,'逐项重读20条利率研究意见；保留之前预期和分歧；不写央行决定。')
    for line in s.body(1087).splitlines():
        hit=re.match(r'\d+[.、]\s*(.*)',line)
        if not hit:continue
        q=hit.group(1);actor=q.split('：',1)[0]
        sub='coverage_update' if actor=='“美联储传声筒”' else 'recommendation_publication'
        c=add(1087,sub,actor,'publishes_attributed_rate_view',q,
              scope=q,status='planned',assertion='expectation',certainty='possible',stage='market_expectation')
        # The nickname does not establish a verifiable person or institution.
        if actor!='“美联储传声筒”':s.REVIEWED_CATALOG[actor]='organization'
        cat(c,'rate_path_view',q.split('：',1)[1])
        for hit in re.finditer(r'(\d+)个基点',q):
            m(c,'forecast_hike_size',int(hit.group(1)),hit.group(0),'basis_point',vt='absolute_change',label=q)
        if '此前' in q:cat(c,'previous_forecast',q[q.index('此前'):])
    # Resolve no nickname by inventing a known reporter. The remaining genuine
    # entity gap keeps this otherwise reviewed digest partial.

    reset(93,'金融摘要逐行重读：调查、市场定价、委员观点与央行操作分别处理。')
    for line in s.body(93).splitlines():
        hit=re.match(r'\d+[.、]\s*(.*)',line)
        if not hit:continue
        q=hit.group(1)
        if q.startswith('纽约联储'):
            c=add(93,'asset_purchase_program','纽约联储','plans_reinvestment_purchases',q,
                  etype='central_bank',status='planned',certainty='possible',stage='preannouncement')
            m(c,'reinvestment_purchase_amount',15.6e9,'156亿美元','currency',currency='USD',label='9月15日至10月14日',qualifier='approximately')
            cat(c,'reserve_management_purchase_plan','不进行储备管理购买')
        elif q.startswith('路透调查'):
            c=add(93,'recommendation_publication','路透调查','publishes_economist_survey',q,status='planned',
                  certainty='possible',assertion='expectation',stage='market_expectation')
            cat(c,'current_and_previous_survey',q)
            # Count roles remain explicit even though the two surveys have
            # different sample sizes; do not invent a comparable probability.
            nums=list(re.finditer(r'(\d+)(名经济学家|人)',q))
            for j,h in enumerate(nums):
                m(c,['current_sample_size','current_forecast_count','prior_sample_size','prior_forecast_count'][j],
                  int(h.group(1)),h.group(0),'count',vt='count',label='9月9日调查' if j>=2 else '最新调查')
        elif q.startswith('市场现已完全计价'):
            s.context(93,q,'market_expectation','市场定价，不是央行决定；未给数据提供方，保留原文路径。')
        elif q.startswith('欧洲央行管委'):
            speaker=q.split('：')[0]
            c=add(93,'policy_assessment',speaker,'expresses_policy_view',q,etype=None)
            cat(c,'individual_policy_view',q.split('：')[1])
        elif q.startswith('英国央行将'):
            c=add(93,'asset_runoff_program','英国央行','plans_long_bond_sale_halt',q,
                  etype='central_bank',status='planned',certainty='possible',stage='preannouncement')
            cat(c,'affected_maturities','20年和30年期国债')
        elif q.startswith('花旗预计'):
            c=add(93,'recommendation_publication','花旗','revises_boe_rate_forecast',q,
                  status='planned',certainty='possible',assertion='expectation',stage='market_expectation')
            for period in ['2026年第四季度','2027年第一季度']:
                m(c,'forecast_rate_change',25,'25个基点','basis_point',vt='absolute_change',label=period)
            cat(c,'previous_rate_forecast','之前的预测是利率将维持不变至2027年第二季度')
        elif q.startswith('印度央行抽走'):
            c=add(93,'liquidity_operation','印度央行','withdraws_liquidity',q,etype='central_bank')
            m(c,'liquidity_absorption_amount',1e12,'1万亿卢比','currency',currency='INR')
        elif '印度央行在外汇市场' in q:
            add(93,'fx_policy_action','印度央行','sells_dollars',q,etype='central_bank',certainty='uncertain')
        elif q.startswith('新台币兑美元'):
            fx(93,'新台币兑美元',q,'新台币报价TWD/USD，贬值至8月26日以来最低币值','increase','TWD','USD',31.836,'31.836')
        elif q.startswith('印度卢比'):
            c=fx(93,'印度卢比',q,'印度卢比报价INR/USD；源文汇率下跌描述卢比贬值','increase','INR','USD',95.75,'95.75')
            cat(c,'currency_depreciation','汇率下跌0.2%')
        else:
            s.context(93,q,'reviewed_context','债券报价、治理或未量化条件表态；不提升为央行已执行决定。')

    reset(1027,'黄金分析中的机制解释和条件场景不是新发布CPI、已加息或已采用新规则。',complete=False)
    q=s.body(1027)
    c=add(1027,'recommendation_publication','Zaye Capital Markets','publishes_conditional_gold_analysis',
          related=('阿斯拉姆',),scope='Zaye Capital Markets首席投资官对黄金政策信誉溢价的条件分析；不同利率结果取决于债券市场反应',
          assertion='expectation',certainty='possible',stage='market_expectation')
    for metric,raw in [
        ('gold_policy_risk_hypothesis','黄金可能正在从传统的通胀对冲工具和利率反向押注，逐渐转向一种针对政策框架不确定性的保险'),
        ('conditional_gold_downside','如果政策收紧后，债券市场恢复秩序，通胀预期趋稳，市场对美联储控制价格的信心重新增强，那么黄金可能承压'),
        ('counter_scenario','如果美联储加息后，长期收益率仍然继续攀升，市场可能是在告诉美联储：一次加息并不足以解决通胀问题，或者投资者正在要求更高的收益率，以补偿货币政策之外的风险')]:cat(c,metric,raw)
    q1=q[:q.index('数据公布后，交易员')].strip()
    c=add(1027,'inflation_release','美国','recaps_august_inflation',q1,etype='region',
          scope='原文回顾上周五公布的美国2026年8月CPI；此源并非首次发布')
    m(c,'cpi_mom',0.4,'0.4%',vt='relative_change',label='2026年8月环比')
    m(c,'cpi_yoy',3.4,'3.4%',vt='relative_change',label='2026年8月同比')
    m(c,'core_cpi_mom',0.3,'0.3%',vt='relative_change',label='2026年8月核心CPI环比')
    cat(c,'expectation_comparison','略高于预期')
    q2='但黄金没有崩跌。经历剧烈波动后，金价反而一度站上每盎司4360美元。'
    c=add(1027,'commodity_price_measurement','黄金','recaps_gold_price',q2,etype='commodity',
          scope='原文回顾CPI发布后黄金一度突破价格；不是文章发布时的即时价',effects=(s.ef('commodity_pricing','increase'),))
    m(c,'gold_price_threshold',4360,'每盎司4360美元','currency_per_unit',currency='USD',denominator='troy_ounce',qualifier='lower_bound')
    s.context(1027,q,'review_required_context','国债收益率、市场加息概率与原文其他背景保留，尚未全部量化；不认证完整。')

    # A completed review milestone is different from enactment of every bill.
    reset(1050,'法规施行、法案提请审议与37件审查完成分别保留，不把它们全写成已通过法律。')
    c=add(1050,'coverage_update','司法部','reports_legislative_review_progress',etype='government',
          scope='司法部副部长披露今年已审查完成37件立法项目')
    m(c,'reviewed_legislative_project_count',37,'37件','count',vt='count',label='2026年截至新闻发布会')
    c=add(1050,'rule_adoption','司法部','submits_draft_laws',etype='government',status='planned',certainty='possible',
          stage='preannouncement',scope='金融法、道路交通安全法等重要法律案提请全国人大常委会会议审议')
    c=add(1050,'rule_adoption','司法部','reports_regulations_in_force',etype='government',stage='implementation',
          scope='集成电路布图设计保护条例、住房公积金管理条例、矿产资源法实施条例等法规施行')

    reset(1065,'联合国全球风险调查是评估，不是战争已发生；概率属于受访者回答比例。')
    c=add(1065,'recommendation_publication','联合国','publishes_global_risk_survey',scope='联合国2026年全球风险报告，战争排名及受访者判断')
    m(c,'survey_risk_count',28,'28项','count',vt='count')
    m(c,'war_risk_rank_rise',16,'16位','count',vt='absolute_change',label='相对2024年首次调查')
    m(c,'respondent_share_one_year',36,'36%',vt='share',label='认为大规模战争一年内发生的受访者占比')
    m(c,'respondent_share_seven_year',76,'76%',vt='share',label='认为大规模战争七年内发生的受访者占比')
    cat(c,'other_risk_rank_changes','排名升幅较大的还有全球金融危机、供应链崩溃和网络空间安全问题。排名跌幅较大的则是生物多样性退化、大范围环境污染和自然资源匮乏。')

    # Review the material data rather than numeric syntax: specifications are
    # not economic values, and opposite product prices remain a mixed dimension.
    reset(1103,'三个内存规格各自的环比价格变化；不把16Gb/4800/5600当经济计数。')
    c=add(1103,'price_measurement','TrendForce','discloses_memory_price_changes',
          scope='2026年9月16日内存颗粒现货均价较上日变化',
          effects=(s.ef('pricing','mixed',components=[('increase','DDR5 16Gb及DDR4 8Gb'),('decrease','DDR4 16Gb')]),))
    for metric,v,raw,label in [
        ('ddr5_16gb_price_change',0.18,'上涨0.18%','DDR5 16Gb (2Gx8) 4800/5600'),
        ('ddr4_16gb_price_change',-0.28,'下跌0.28%','DDR4 16Gb (2Gx8) 3200'),
        ('ddr4_8gb_price_change',0.55,'上涨0.55%','DDR4 8Gb (1Gx8) 3200')]:
        m(c,metric,v,raw,vt='relative_change',label=label+'；较上日')

    # A reviewed annotation is complete only if all its actors can be resolved.
    # Unreviewed leftovers are explicitly not upgraded by quote/length matches.
    for i in list(s.REVIEWED_COMPLETE):
        if any(c['source_index']==i and c['actor'] not in s.REVIEWED_CATALOG for c in s.C):
            s.REVIEWED_COMPLETE.discard(i)

    s.REVIEWED_CATALOG.update({'华为':'organization','Rystad Energy':'organization',
        'Rabobank':'organization','欧洲央行员工委员会':'organization',
        '支付宝':'organization','美团金融':'organization','抖音月付':'organization',
        '京东白条':'organization','印度尼西亚':'region'})
    s.REVIEWED_COMPLETE.add(38)
    # Reclassify the concrete mistaken candidate identified during inspection.
    old=discard(24,'Rystad分析师的5至7天中断情景是条件研究判断，不是库存公布。',
                lambda c:c['actor']=='分析师' and 'Rystad Energy' in c['quote'])
    for x in old:
        c=add(24,'recommendation_publication','Rystad Energy','publishes_conditional_supply_assessment',x['quote'],
              related=('贾尼夫·沙阿',),scope='Rystad Energy分析师评估沙特管道中断持续超过5至7天的重新定价风险',
              assertion='expectation',certainty='possible',stage='market_expectation',
              condition='如果中断持续超过5至7天')
        m(c,'interruption_threshold_lower',5,'5至7天','calendar_day',label='条件阈值范围下端',qualifier='range_lower')
        m(c,'interruption_threshold_upper',7,'5至7天','calendar_day',label='条件阈值范围上端',qualifier='range_upper')
    # "传统模型" has been removed above, and "AI" cannot be Lenovo's actor.
    # Corrections to a candidate do not certify its entire surrounding article.
    discard(15,'历史预测回顾误识别为投资项目；相关信息保留于研究正文。',
            lambda c:c['subtype']=='investment_program' and c['actor']=='市场')
    discard(1,'微软行为准则不是AI产品发布。',lambda c:c['actor']=='美媒' and '微软' in c['quote'])
    add(1,'governance_policy','微软','publishes_model_use_code',
        '美媒：微软发布临时行为准则，以限制AI模型的使用。',certainty='uncertain',
        scope='媒体报道微软发布限制AI模型使用的临时行为准则')
    discard(1,'研究预测不是货币政策评估，研究院报告不是独立实体。',
            lambda c:c['actor']=='中国电信研究院报告显示')
    c=add(1,'recommendation_publication','中国电信研究院','publishes_compute_demand_forecast',
          '中国电信研究院报告显示：未来2-3年我国算力需求年均增长近10倍。',
          status='planned',assertion='expectation',certainty='possible',stage='market_expectation')
    cat(c,'compute_demand_forecast','未来2-3年我国算力需求年均增长近10倍')

    reset(1093,'B++轮融资不是贷款；半年累计超23亿元不是本轮融资额；已完成融资与未来计划分开。')
    c=add(1093,'equity_issuance','箭元科技','completes_funding_round',stage='implementation',
          scope='箭元科技完成B++轮融资；本轮金额未披露')
    cat(c,'funding_round','B++轮融资')
    # A lower bound must remain distinguishable from an exact observation in
    # the persistent record, whose numeric cell has no bound field.
    cat(c,'six_month_funding_lower_bound','过去半年累计融资总额超23亿元')
    s.GAPS.append(dict(source_index=1093,kind='numeric_bound_fit',metric='six_month_funding_lower_bound',
        numeric_value=2.3e9,currency='CNY',qualifier='strict_lower_bound',
        reason='主记录类别值保留“超”和半年范围，不能把累计融资下界冒作本轮金额。'))
    c=add(1093,'technology_milestone','箭元科技','plans_first_flight_readiness',
          related=('元行者一号',),status='planned',certainty='possible',stage='preannouncement',
          scope='元行者一号2026年底计划具备首飞条件，择机入轨发射并开展一子级回收验证')
    cat(c,'flight_readiness_plan','元行者一号将于2026年底具备首飞条件，择机实施入轨发射，并同步开展一子级回收验证')
    c=add(1093,'production_plan','箭元科技','plans_commercial_launch_services',
          status='planned',certainty='possible',assertion='expectation',stage='corporate_guidance',
          scope='首飞后转入后续批量交付，预计2027年内启动商业化发射服务',condition='首飞后')
    cat(c,'commercialization_schedule','首飞后，公司将转入后续批量交付，预计2027年年内启动商业化发射服务')
    s.REVIEWED_CATALOG['元行者一号']='product'

    reset(1111,'通行船数、前日和十日平均分开；保留应答器关闭造成的统计局限。')
    c=add(1111,'commodity_supply_update','霍尔木兹海峡','discloses_observed_shipping_flow',etype='region',
          scope='初步航运数据统计到的霍尔木兹海峡2026年9月15日船只通行；不等同实际全部流量',
          effects=(s.ef('supply_availability','decrease'),))
    for v,raw,role,label in [(4,'4艘','actual','周二'),(7,'7艘','prior_period','前一天'),
                             (18,'18艘','explicit_other_reference','10日平均')]:
        m(c,'observed_vessel_transits',v,raw,'count',vt='count',comparison=role,label=label)
    m(c,'outbound_vessel_count',2,'2艘驶出','count',vt='count')
    m(c,'inbound_vessel_count',2,'2艘驶入','count',vt='count')
    cat(c,'vessel_type_limitation','通行船舶中不包括超大型原油运输船（VLCC）或液化天然气（LNG）运输船')
    cat(c,'observation_limitation','部分船舶可能在关闭应答器的情况下通过该水道，因此未被计入统计数据')

    reset(1124,'镍矿品位不是跌幅；监管定价变更、当期成本压力和未来HPAL产能分别表示。')
    c=add(1124,'price_measurement','印度尼西亚','reduces_low_grade_nickel_benchmark',etype='region',
          scope='印尼低品位镍矿石最低应付基准价格下降',effects=(s.ef('pricing','decrease'),))
    m(c,'nickel_ore_grade',1.2,'1.2%',vt='share',label='矿石含镍品位，非降价幅度')
    cat(c,'estimated_price_reduction','1.2%镍矿石的成本几乎减半')
    c=add(1124,'rule_adoption','印度尼西亚','revises_mineral_benchmark_formula',etype='region',
          scope='印尼部长级法规修改HPM公式以降低低品位矿石最低应付价；周五生效的具体日期原文未明确')
    cat(c,'source_effective_time','周五生效')
    c=add(1124,'capacity_plan','印度尼西亚','reports_hpal_capacity_pipeline',etype='region',
          status='planned',certainty='possible',assertion='expectation',stage='preannouncement',
          scope='印尼今明两年新HPAL产能拟投产',effects=(s.ef('capacity','increase'),))
    cat(c,'capacity_schedule','今明两年将有大量新HPAL产能投产')
    c=add(1124,'cost_measurement','HPAL','reports_reagent_cost_pressure',etype='technology',
          scope='HPAL加工面临硫磺试剂涨价，部分工厂考虑联合减产',effects=(s.ef('cost','increase'),))
    cat(c,'input_cost_pressure','关键试剂硫磺价格飙升')
    cat(c,'conditional_output_response','迫使一些工厂考虑联合减产')
    s.REVIEWED_CATALOG['HPAL']='technology'
    s.context(1124,'周三跌至年内最低的镍价','market_context','价格市场背景；未来产能可能施压属于条件展望。')
