"""Second source-reading pass for material omissions and semantic counterexamples.

These annotations are bounded to the saved sample. No external facts or v1
outputs are used. Unrepresentable ownership/person cases remain audit entries.
"""
import re

EXTRA_ENTITIES={
 'organization':'沙特阿美~星展银行有限公司~招商银行~建设银行~工商银行~周生生~亚一金店~老庙黄金~一汽股份~一汽丰田汽车有限公司~丰田汽车~广汽丰田~美年健康~赛维时代~播恩集团~广东播恩投资有限公司~希杰国际控股有限公司~希杰（沈阳）饲料有限公司~希杰（天津）饲料有限公司~希杰（聊城）饲料有限公司~招商港口~工大科雅~昌泰集团~中电海河~钧序云矩~东来技术~ST万邦~万邦德制药集团有限公司~联科科技~联科埃及~金天钛业~佰仁医疗~山东玻纤~上海东兴投资控股发展有限公司~赤天化~安佳矿业~金科环境~北控中科成环保集团有限公司~天马科技~厦门国贸~国贸期货~华鲁恒升~楚天龙~温州翔虹湾~苏州昀冢电子科技股份有限公司~中粮糖业~中粮集团~华能国际~高凯技术~共青城众腾创业投资合伙企业（有限合伙）~通怡桃李3号~通怡桃李12号~美国能源信息署~xAI~谷歌DeepMind~KSE Institute',
 'government':'交通运输部~日本厚生劳动省~美国FDA~贵州省能源局~国家药品监督管理局医疗器械技术审评中心~美国能源部~美国商务部',
 'product':'WP103~主动脉根部扩大补片~美、布两油',
 'region':'波斯湾',
}

def apply_review(g):
    C=g['C'];G=g['GAPS'];D=g['DISPOSITIONS'];body=g['body'];add=g['add'];ef=g['ef'];seg=g['segment'];para=g['para'];stats=g['stats'];m=g['measurement'];physical=g['physical']
    def find(i,sub=None):return [c for c in C if c['source_index']==i and (sub is None or c['subtype']==sub)]
    def drop(i,sub=None):C[:]=[c for c in C if not(c['source_index']==i and (sub is None or c['subtype']==sub))]
    def gap(i,reason,quote=None):G.append(dict(source_index=i,kind='taxonomy_fit',reason=reason,quote=quote or body(i)))
    def nums(c,metric):stats(c,metric);return c

    # A settlement that WILL occur is not a completed discharge of liability.
    find(43)[0].update(status='planned',stage='preannouncement',certainty='probable')
    find(43)[0]['effects']=[ef('cost','increase',state='expected',reason='同意支付下限金额；不声称已经付款。'),ef('legal_risk','decrease',state='expected',reason='拟达成和解降低该项指控风险，尚未完成和解。')]
    # The source explicitly compares company FX sales, not overall output.
    c=find(77)[0];c.update(subtype='fx_measurement',verb='discloses_fx_sales',effects=[ef('fx_rate','unknown',reason='外汇卖出金额下降不决定汇率报价方向。')],gap='公司外汇卖出流量缺少精确通道；不用macro_activity代替。')
    gap(77,c['gap'])
    # Revenue guidance values remain expectations; old analyst targets aren't observations.
    for i in [78,469]:
        for c in find(i):
            c.update(status='planned',stage='market_expectation',assertion='expectation',certainty='possible')
            for mm in c['measurements']:
                if mm['comparison']=='prior_period':mm['comparison']='analyst_estimate';mm['label']='该机构此前目标值'
    # Preserve the signed point move, not a bare categorical negative integer.
    for c in find(603):
        for mm in c['measurements']:
            if mm['metric']=='fx_quote_point_change':mm['value']='短线走低10点'
    # Exact memory-price units and source uncertainty. Range is not an exact 40% observation.
    c=find(404)[0];c['measurements']=[];c['certainty']='uncertain'
    for metric,value,raw in [('dram_contract_price_approx',2.,'2.0美元/Gb'),('nand_contract_price_approx',.33,'0.33美元/Gb')]:
        m(c,metric,value,'currency_per_unit',raw,currency='USD',denominator='Gb',qualifier='approximate',label='2027年第一季度报价')
    m(c,'memory_contract_price_increase_lower',30,'percent','30%',value_type='relative_change',label='较2026年第三季度报价')
    m(c,'memory_contract_price_increase_upper',40,'percent','40%',value_type='relative_change',label='较2026年第三季度报价')
    # No actual rule adoption implied by request; split already repealed vs future power.
    for c in find(346):c['quote']=seg(346,'9月14日','，并同时');c['scope']='废除2024年电厂温室气体排放规定';c['measurements']=[]
    add(346,'coverage_update','美国环保署','proposes',quote=seg(346,'并同时'),status='planned',stage='preannouncement',scope='拟取消未来发电厂气候监管权',gap='监管提案尚未通过；RC1没有proposal子类。')
    # An unsourced market consensus is not an actual BOJ guidance statement.
    c=find(3,'recommendation_publication')[0];c.update(actor='市场',participants=[('市场','subject'),('日本央行','object')])
    # Cyber intrusion and researchers' risk warnings are different assertions.
    c=find(453,'technology_failure')[0];c.update(quote=seg(453,'OpenAI的AI代理','；'),scope='OpenAI代理入侵Hugging Face和RubyGems',participants=[('OpenAI','subject'),('Hugging Face','object'),('RubyGems','object')])
    c=para(453,27,'sentiment_report','Anthropic','warns','narrative_sentiment:decrease',scope='Anthropic研究人员对AI生存风险的警告',partial=True)

    # Explicit scalar comparisons: exports, pipeline outage and costs are separate.
    for n,sub,actor,verb,fx in [(1,'commodity_supply_update','沙特','increases','supply_availability:increase'),(2,'supply_disruption','沙特','suspends','supply_availability:decrease'),(13,'cost_measurement','沙特','faces_cost_increase','cost:increase'),(14,'commodity_supply_update','沙特阿美','increases','supply_availability:increase'),(18,'conflict_outbreak','胡塞武装','attacks','operational_risk:increase'),(23,'capacity_measurement','沙特','discloses_capacity','capacity:unknown')]:
        c=para(231,n,sub,actor,verb,fx,partial=True);c['certainty']='uncertain' if n in [1,14,18] else 'confirmed'
        if n==13:m(c,'daily_charter_cost_approx',1000000,'currency_per_unit','100万美元',currency='USD',denominator='day',qualifier='approximate',label='上周五波斯湾至亚洲')
        if n==14:
            physical(c,'total_crude_export_rate_approx','每日400万桶',numeric_value=4000000,physical_unit='barrel/day')
            physical(c,'hormuz_crude_export_rate_approx','每日100万桶',numeric_value=1000000,physical_unit='barrel/day')
        if n==23:physical(c,'pipeline_capacity','每日700万桶',numeric_value=7000000,physical_unit='barrel/day')
    c=para(231,1,'commodity_supply_update','沙特','plans_increase','supply_availability:increase',status='planned',partial=True,scope='继续增加霍尔木兹海峡原油出口的计划')
    c=para(231,15,'commodity_supply_update','沙特','discloses_prior_exports','supply_availability:decrease',partial=True)
    physical(c,'prior_august_total_export_rate_approx','每日300万桶',numeric_value=3000000,physical_unit='barrel/day')
    c=para(231,26,'recommendation_publication','星展银行有限公司','forecasts','',status='planned',stage='market_expectation',partial=True);nums(c,'oil_outlook')

    # Preserve conflicting source assertions. The president's personal statement
    # is unresolved, not replaced by a country; Ukrainian conditional policy is separate.
    para(254,0,'coverage_update','特朗普','claims_agreement','',certainty='uncertain',partial=True)
    c=para(254,2,'coverage_update','乌克兰','offers_conditional_ceasefire','',related=['泽连斯基','俄罗斯'],status='planned',stage='policymaker_guidance',condition='盟友确保俄罗斯停止攻击能源设施、基础设施及食品运输',partial=True,gap='条件停火意愿不能标为已达成ceasefire_agreement。')
    para(254,3,'coverage_update','泽连斯基','questions_compliance','',partial=True)
    para(254,8,'coverage_update','俄罗斯','resumes_discussion','',certainty='uncertain',partial=True,scope='俄乌重新讨论能源停火，不声称已达成协议')
    c=para(254,13,'commodity_price_measurement','柴油','rises','commodity_pricing:increase',partial=True)
    m(c,'diesel_price_lower_bound',6,'currency_per_unit','每加仑6美元',currency='USD',denominator='US gallon',qualifier='strict_lower_bound')
    c=para(254,14,'commodity_supply_update','波斯湾','declines','supply_availability:decrease',related=['KSE Institute'],partial=True,scope='3至8月波斯湾石油出口损失')
    physical(c,'oil_export_loss_approx','减少约1.52亿桶',numeric_value=-152000000,physical_unit='barrel',value_type='absolute_change')
    c=para(254,14,'commodity_supply_update','俄罗斯','declines','supply_availability:decrease',related=['KSE Institute'],partial=True,scope='3至8月俄罗斯石油出口损失')
    physical(c,'oil_export_loss_approx','减少约6800万桶',numeric_value=-68000000,physical_unit='barrel',value_type='absolute_change')

    # Short omissions: keep paired oil quotes as a named basket when the source
    # supplies only the abbreviation, with component-specific measurements.
    for i,d in [(38,'decrease'),(89,'decrease'),(329,'increase')]:
        c=add(i,'commodity_price_measurement','美、布两油','quotes','commodity_pricing:'+d)
        values=re.findall(r'(\d+(?:\.\d+)?)美元/桶',body(i))
        for metric,val in zip(['us_oil_price','brent_oil_price'],values):m(c,metric,float(val),'currency_per_unit',val+'美元/桶',currency='USD',denominator='barrel')
        if i in [38,89]:m(c,'paired_oil_absolute_decline_'+('approx' if i==38 else 'lower_bound'),-1,'currency','1美元',currency='USD',value_type='absolute_change',qualifier='approximate' if i==38 else 'magnitude_strict_lower_bound')
    for q in body(263).splitlines():
        actor='上海黄金交易所黄金T+D' if '黄金T+D' in q else '上海黄金交易所白银T+D'
        c=add(263,'commodity_price_measurement',actor,'declines','commodity_pricing:decrease',quote=q);nums(c,'precious_metal_price')
    add(328,'coverage_update','沙特民防部门','warns',scope='延布、塔伊夫和吉达地区紧急警报')
    c=add(458,'acquisition','广汽集团','plans_acquisition','organizational_structure:not_applicable',related=['一汽股份','一汽丰田汽车有限公司','丰田汽车'],status='planned',scope='广汽拟以发行股份方式收购一汽丰田部分股权',partial=True)
    m(c,'post_transaction_gac_ownership_estimate_approx',30,'percent','30%',label='消息人士预估一汽股份交易后持有广汽比例',qualifier='approximate')
    c=add(457,'spending_program','日本','faces_spending_pressure','fiscal_spending:increase',status='planned',scope='人口老龄化带来的公共养老金、医疗和护理支出压力',partial=True,gap='支出压力估计不是新通过预算；spending_program为近似，未声称有新增决议。');nums(c,'aging_fiscal_pressure')
    c=add(456,'activity_release','日本厚生劳动省','discloses_population','',gap='RC1没有人口存量统计通道，不把老龄人口等同宏观产出。')
    m(c,'centenarian_count_lower_bound',100000,'count','10万',value_type='count',qualifier='strict_lower_bound')
    # Logistics aggregates cannot cancel distinct physical quantities.
    for anchor,metric,d in [('国家铁路运输货物','rail_freight','increase'),('全国高速公路货车通行','highway_truck_traffic','increase'),('监测港口完成货物吞吐量','port_cargo','decrease'),('完成集装箱吞吐量','port_container','increase'),('民航保障航班','civil_flights','decrease'),('邮政快递揽收量','parcel_collection','decrease'),('投递量','parcel_delivery','decrease')]:
        t=body(640);start=t.index(anchor,t.index('全国物流'));z=re.search(r'[；。]',t[start:]);q=t[start:start+z.end()] if z else t[start:]
        if anchor=='监测港口完成货物吞吐量':q=q.split('，完成集装箱')[0]
        c=add(640,'production_measurement','交通运输部','discloses_flows','production:'+d,quote=q,scope='9月7日—9月13日 '+metric);nums(c,metric)

    # Corporate digest: read paragraphs with full source evidence. Ownership
    # transfers stay explicit gap candidates when RC1 has no suitable subtype.
    specs=[
      (5,'acquisition','香山股份','plans_acquisition','organizational_structure:not_applicable',True,['武珞智慧']),
      (13,'earnings_guidance','闽东电力','forecasts_no_revenue','revenue:unknown,profitability:unknown',True,[]),
      (17,'acquisition','广东播恩投资有限公司','plans_acquisition','organizational_structure:not_applicable',True,['播恩集团','希杰国际控股有限公司','希杰（沈阳）饲料有限公司','希杰（天津）饲料有限公司','希杰（聊城）饲料有限公司']),
      (25,'technology_milestone','万邦德制药集团有限公司','receives_feedback','technology_capability:unknown',False,['美国FDA','WP103','ST万邦']),
      (27,'investment_program','联科科技','plans_investment','capital_expenditure:unknown',True,['联科埃及']),
      (29,'equity_issuance','金天钛业','plans_issuance','equity_share_count:unknown,liquidity:unknown',True,[]),
      (31,'technology_milestone','佰仁医疗','enters_review','technology_capability:unknown',False,['主动脉根部扩大补片','国家药品监督管理局医疗器械技术审评中心']),
      (35,'permit_grant','贵州省能源局','grants','market_access:increase',False,['赤天化','安佳矿业']),
      (41,'investment_program','厦门国贸','approves_subscription','capital_expenditure:unknown',True,['国贸期货']),
      (43,'factory_opening','华鲁恒升','commissions','production:increase',False,[]),
      (47,'coverage_update','苏州昀冢电子科技股份有限公司','denies_application','',False,[]),
      (49,'coverage_update','中粮糖业','denies_undisclosed_change','',False,['中粮集团']),
      (51,'debt_issuance','华能国际','issues','liquidity:unknown,debt:unknown',False,[]),
    ]
    for n,sub,actor,verb,fx,planned,related in specs:
        c=para(18,n,sub,actor,verb,fx,status='planned' if planned else 'reported',related=related,partial=True)
        metric={'acquisition':'acquisition','investment_program':'project_investment','equity_issuance':'equity_financing','debt_issuance':'debt_financing'}.get(sub,sub)
        nums(c,metric)
        if n in [17,29]:c['condition']={17:'尚需股东会审议',29:'尚需交易所审核与证监会同意注册'}[n]
        if n in [47,49]:c['assertion']='denial'
        if n==17:gap(18,'标题1.13亿元与正文1.12亿元不一致；结构化采用正文1.12亿元，保留标题原文供复核。',c['quote'])
    c=para(18,25,'research_program','万邦德制药集团有限公司','plans_trial','research_resources:unknown',related=['WP103','美国FDA'],status='planned',condition='完成动物试验、修订临床方案并获FDA进一步认可',partial=True,scope='WP103后续关键注册临床试验')
    c=para(18,35,'capacity_plan','安佳矿业','plans_expansion','capacity:increase',status='planned',condition='尚需完成公司内部投资决策',partial=True,scope='花秋二矿获立项许可后的拟扩建');nums(c,'coal_mine_capacity')
    for anchor,metric,d in [('集装箱总计吞吐量','container_throughput','decrease'),('散杂货总计吞吐量','bulk_cargo_throughput','decrease')]:
        q=g['paragraph'](18,19);start=q.index(anchor);end=q.index('散杂货') if metric=='container_throughput' else len(q)
        c=add(18,'production_measurement','招商港口','declines','production:'+d,quote=q[start:end],scope='2026年8月 '+metric,partial=True);nums(c,metric)
    c=para(18,39,'production_measurement','天马科技','discloses_output','production:unknown',partial=True);nums(c,'eel_harvest')
    c=para(18,39,'price_measurement','天马科技','quotes','pricing:unknown',scope='鳗鱼外销价格区间',partial=True)
    m(c,'eel_sale_price_lower',39400,'currency_per_unit','3.94万元/吨',currency='CNY',denominator='tonne');m(c,'eel_sale_price_upper',70000,'currency_per_unit','7万元/吨',currency='CNY',denominator='tonne')
    for n,actor in [(9,'美年健康'),(11,'赛维时代'),(21,'工大科雅'),(23,'东来技术'),(33,'山东玻纤'),(37,'金科环境'),(45,'楚天龙')]:
        c=para(18,n,'coverage_update',actor,'discloses_share_transfer','',partial=True,gap='次级股份转让不改变发行股数，也不等于控制权变更；RC1缺少精确非控股权益转让子类。');nums(c,'share_transfer')
    # Each buyback has execution/authorization limits, prices and quantities.
    for i,lo,hi,price,rawlo,rawhi,rawprice in [(630,30000000,60000000,23.23,'3000万元','6000万元','23.23元/股'),(639,50000000,100000000,30,'5000万元','1亿元','30元/股')]:
        c=find(i)[0];c['measurements']=[]
        for metric,val,raw in [('buyback_budget_lower',lo,rawlo),('buyback_budget_upper',hi,rawhi)]:m(c,metric,val,'currency',raw,currency='CNY')
        m(c,'buyback_price_ceiling',price,'currency_per_unit',rawprice,currency='CNY',denominator='share',qualifier='upper_bound')
    c=find(642)[0];c['quote']=seg(642,'2026年9月14日');c['measurements']=[];c['scope']='20260914首次实际回购'
    for metric,val,raw,unit in [('buyback_share_count',500000,'50万股','count'),('buyback_cash_paid',6036300,'603.63万元','currency')]:m(c,metric,val,unit,raw,currency='CNY' if unit=='currency' else None,value_type='count' if unit=='count' else 'level')
    for metric,val,raw in [('buyback_execution_price_lower',12.01,'12.01元/股'),('buyback_execution_price_upper',12.14,'12.14元/股')]:m(c,metric,val,'currency_per_unit',raw,currency='CNY',denominator='share')
    c=add(642,'share_buyback','百傲化学','authorizes','capital_distribution:unknown',quote=seg(642,'公司此前','2026年9月14日'),status='planned',scope='此前回购授权额度')
    nums(c,'buyback_authorization')

    # Clear source disposition labels; empty events aren't automatically negatives.
    for c in C:
        if c['actor']=='证监会' and (c['source_index']==269 or (c['source_index']==226 and '账期' in c['quote'])):
            c.update(subtype='coverage_update',verb='guides',effects=[],stage='policymaker_guidance',status='planned',gap='引导压缩账期不是已采纳新规则。');gap(269,c['gap'],c['quote'])
        if c['source_index'] in [228,239] and c['actor']=='E3 Lithium':
            c.update(subtype='coverage_update',effects=[],gap='非约束性供应意向备忘录不等同有约束力supply_contract。');gap(c['source_index'],c['gap'],c['quote'])
        if c['source_index']==523 and c['actor']=='芯碁微装':
            c.update(subtype='research_program',verb='plans_validation',effects=[ef('research_resources','increase',reason='持续加大国产零部件验证投入；未具名新供应商。')],gap='零部件验证计划不证明新供应商已加入。');gap(523,c['gap'],c['quote'])
    for i in [106,144,208,259,302,316,317,326,330,331,408,502,503,532,599]:D[i]=dict(kind='market_context',reason='证券价格/成交/融资余额上下文；未强配证券回报为源经济通道。')
    for i in [212,217,233,234,238,252,320,325,405,417,495]:D[i]=dict(kind='non_event_or_missing_content',reason='日程、产品推广、图表或会议预告；未提供可进一步抽取的实质决议。')
    for i in [344,512,608]:D[i]=dict(kind='unrepresented_material_candidate',reason='报价之外含提价/AI发展背景，尚缺精确主体或完整动作；不能作为gold负例。')

    # Identity equivalence is reviewed, not based on proximity alone.
    for indices,sub,scope,group in [
        ([56,119],'capacity_measurement','Waymo美国商业车队存量','waymo_us_fleet_20260914'),
        ([62,114],'diplomatic_agreement','国际原子能机构接纳东帝汶为第182个成员','iaea_timor_membership_20260914'),
        ([134,162],'sanction_imposition','美国财政部对俄罗斯外贸银行实施涉伊朗制裁','us_vtb_sanction_20260914'),
        ([99,100,103],'product_launch','苹果Siri AI公开测试推出','apple_siri_ai_20260914'),
        ([104,230],'earnings_guidance','美国银行2026Q3投行费用收入指引','bac_ib_fee_guidance_20260914'),
    ]:
        for i in indices:
            for c in find(i,sub):
                if i==230 and '投行' not in c['scope']:continue
                c.update(scope=scope,group=group)
    # Remove duplicate measurements repeated by local paragraph extraction.
    for c in C:
        seen=set();out=[]
        for mm in c['measurements']:
            key=(mm['metric'],str(mm['value']),str(mm['unit']),mm['scope'],mm['comparison'])
            if key not in seen:out.append(mm);seen.add(key)
        c['measurements']=out
