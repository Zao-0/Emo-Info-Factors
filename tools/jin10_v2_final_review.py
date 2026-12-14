"""Remaining fixed-day source reviews; each rule is tied to saved evidence."""
import re
EXTRA_ENTITIES={'product':'新加坡元','region':'基辅','organization':'维尔纽斯机场'}

def apply(g):
    C=g['C'];body=g['body'];add=g['add'];m=g['measurement'];physical=g['physical'];seg=g['segment'];stats=g['stats'];ef=g['ef']
    complete=g['REVIEWED_COMPLETE'];context=g['REVIEW_CONTEXT'];curation=g['CURATION_AUDIT'];D=g['DISPOSITIONS']
    def find(i):return [c for c in C if c['source_index']==i]
    def drop(i):C[:]=[c for c in C if c['source_index']!=i];D.pop(i,None)
    def note(i,q,kind,reason):
        assert q in body(i)
        context.append(dict(source_index=i,quote=q,kind=kind,reason=reason,provenance='source_grounded'))
    def exclude(i,reason):
        drop(i);D[i]=dict(kind='low_information_excluded',reason=reason)
        curation.append(dict(source_index=i,priority='very_low',retention='exclude',reason=reason,reviewed=True,novelty='not_established',source_completeness='supplied_text_reviewed'))
        note(i,body(i),'excluded_source',reason)
    # Scheduled speech length is not an enacted policy. Diplomatic commentary
    # contains no new terms in these explicitly reviewed samples.
    for i in [125,381,544,571,594,626,659]:exclude(i,'已阅：发布安排或原则/谴责表态；没有具体新增经济措施、金额或实施结果。')
    c=find(270)[0]
    m(c,'reported_reorganization_investment',3000000000,'currency','30亿元',currency='CNY',label='所澄清媒体报道的太乙圣莲拟出资额，非山子高科投资')
    note(270,'公司控股股东拟通过其控制主体参与哪吒汽车破产重整投资仍处于意向阶段，能否完成相关程序和通过审批存在较大不确定性。','conditional_controller_plan','公司否认自身及控制主体参与，不等于否认控股股东另行考虑投资；关系方向与审批条件保留。')
    for raw,num,metric in [('6英寸及以上',6,'compound_semiconductor_platform_minimum'),('8英寸及以上光微机电系统',8,'optical_mems_platform_minimum'),('12英寸及以上',12,'micro_nano_optics_platform_minimum'),('8英寸及以上硅基光电子',8,'silicon_photonics_platform_minimum'),('12英寸先进制程',12,'heterogeneous_integration_process')]:physical(find(273)[0],metric,raw,numeric_value=num,physical_unit='inch')
    # Explicit plans remain one policy program with detailed source scope, not
    # falsely completed technical breakthroughs.
    for i in [273,275,278,281,285,291,294]:
        for c in find(i):c.update(status='planned',stage='policymaker_guidance',certainty='possible')
    m(find(281)[0],'planned_cluster_scale','数十万卡级','category','数十万卡级',value_type='categorical',label='规划支持规模；不制造精确数量')
    physical(find(287)[0],'service_hotline_availability','24小时',numeric_value=24,physical_unit='hour/day')
    # Original line matcher omitted every second FX pair on a physical line.
    drop(283)
    currencies={'美元':'USD','人民币':'CNY','欧元':'EUR','港元':'HKD','英镑':'GBP','澳元':'AUD','加元':'CAD','100日元':'100 JPY','俄罗斯卢布':'RUB','新西兰元':'NZD','林吉特':'MYR','瑞士法郎':'CHF','新加坡元':'SGD'}
    for base,quote,level,direction,points in re.findall(r'(美元|人民币|欧元|港元|英镑|澳元|加元|100日元|新西兰元|瑞士法郎|新加坡元)/(人民币|俄罗斯卢布|林吉特)报([\d.]+)，(下调|上调)(?:（人民币升值）)?([\d.]+)点',body(283)):
        raw=f'{base}/{quote}报{level}，{direction}'
        q=seg(283,raw)
        actor='日元' if base=='100日元' else base
        c=add(283,'fx_measurement',actor,'quotes','fx_rate:'+('decrease' if direction=='下调' else 'increase'),quote=q,scope=f'2026年9月15日中间价；{currencies[base]}以{currencies[quote]}报价')
        m(c,'fx_quote',float(level),'currency_per_unit',level,currency=currencies[quote],denominator=currencies[base])
        m(c,'fx_quote_point_change',direction+points+'点','category',points+'点',value_type='categorical')
    assert len(find(283))==12
    for i in [305,319]:
        for c in find(i):
            # Label parallel city lists explicitly rather than a shared generic
            # scope for all amounts; the source signs are assigned by the list.
            if i==319 and '二手住宅' in c['scope']:
                for mm in c['measurements']:
                    if mm['raw']=='2.7%' and mm['unit']['code']=='percent':mm['value']=-2.7
    c=find(305)[0]
    m(c,'new_home_non_declining_city_count',21,'count','21个',label='70城中环比上涨或持平城市')
    m(c,'new_home_non_declining_city_count_change',-2,'count','减少2个',value_type='absolute_change',label='较上月')
    c=find(305)[1];m(c,'existing_home_non_declining_city_count',8,'count','8个',label='70城中环比上涨或持平城市，与上月相同')
    c=find(343)[0];m(c,'japan_offering_amount_local_equivalent',77000000000,'currency','770亿日元',currency='JPY',qualifier='approximate',label='最高5亿美元的原文近似日元等价')
    c=find(356)[0]
    for mm in c['measurements']:
        if mm['raw']=='3.9个百分点':mm['value']=-3.9;mm['label']='水电同比增速较上月放缓3.9个百分点'
    # With these repairs the supplied atomic values and their periods are covered.
    complete.update([270,273,275,278,281,283,285,287,291,294,296,304,305,310,319,322,342,343,356,358,365,375,391])

    # Early-day company/macro flashes reviewed in full, including outlooks.
    m(find(224)[0],'reported_civilian_injury_count',13,'count','13名',label='沙特主导联军的报告')
    find(230)[0]['quote']=body(230)
    m(find(230)[0],'investment_banking_revenue_decline_lower_bound',-10,'percent','至少10%',value_type='relative_change',qualifier='decline_at_least',label='第三季同比至少下降10%')
    for c in find(561):
        val=99.33 if 'WTI' in c['quote'] else 104.72
        m(c,'commodity_price',val,'currency_per_unit',str(val)+'美元',currency='USD',denominator='barrel')
    for c in find(530):
        c['measurements']=[]
        m(c,'year_to_date_agricultural_exports_lower_bound',1e10,'currency','100亿美元',currency='USD',qualifier='exclusive_lower_bound',label='2026年累计首次突破，不是全年最终值')
        m(c,'days_to_export_threshold',253,'calendar_day','253天',label='今年达到门槛用时')
        m(c,'days_to_export_threshold_change',-19,'calendar_day','提前19天',value_type='absolute_change',label='较去年')
    complete.update([75,78,113,114,119,127,187,197,224,230,530,561])

    exclude(402,'会议强调公平竞争和改革落实的一般方向，未披露具体新规则、处罚或执行结果。')
    c=add(406,'recommendation_publication','德国商业银行','assesses_yield_risk',quote=body(406),scope='高油价、通胀、政府和AI融资推高美债收益率；持续超过5%将收紧金融环境',status='planned',assertion='expectation',stage='market_expectation')
    m(c,'yield_tightening_threshold',5,'percent','5%',label='机构提出的情景门槛，非货币政策利率')
    c=add(414,'commodity_inventory_update','澳大利亚','discloses_fuel_stock','inventory:unknown',quote=body(414),scope='澳大利亚当前汽油储备可支持41天')
    m(c,'gasoline_days_of_cover',41,'calendar_day','41天')
    add(414,'coverage_update','澳大利亚','rules_out_tax_cut',quote=body(414),scope='能源部长排除再次削减燃油税的可能；3月减半三个月是历史背景')
    physical(find(415)[0],'planned_land_quota','1万亩',numeric_value=10000,physical_unit='mu')
    c=find(420)[0]
    m(c,'fiscal_2027_new_bond_issuance_commitment',40000000000000,'currency','40万亿日元',currency='JPY',qualifier='approximate',label='2027财年新债发行承诺；非已经批准预算')
    m(c,'bond_commitment_usd_equivalent',258700000000,'currency','2587亿美元',currency='USD',label='原文附列折算值，不重新计算汇率')
    c=find(424)[0];m(c,'computing_network_channel_count_lower_bound',70,'count','70余条',qualifier='exclusive_lower_bound',label='截至2026年6月末已建成')
    c=find(443)[0]
    m(c,'outbound_dry_bulk_vessels',2,'count','两艘干散货船',label='周一离开，一满载一空载')
    m(c,'inbound_empty_tankers',2,'count','两艘油轮',label='周一进入，均空载；未含关闭AIS船舶')
    c=find(459)[0]
    c['measurements']=[mm for mm in c['measurements'] if mm['raw']!='5.3%']
    m(c,'boi_project_share_of_total_investment',30,'percent','三成',label='BOI支持项目占泰国总投资，非增长率')
    note(459,'泰铢今年下跌5.3%','market_context','汇率表现与投资流入增长是不同维度。')
    c=find(464)[0];m(c,'expected_policy_rate_change',25,'basis_point','25个基点',label='本周日本央行会议市场预期')
    m(c,'underlying_inflation_approx',2,'percent','2%',qualifier='approximate',label='知情人士所述，非央行正式测量发布')
    m(find(468)[0],'reported_gas_station_attack_count_approx',300,'count','300处',qualifier='approximate',label='俄罗斯近几个月袭击乌克兰加油站，非当天数量')
    for c in find(490):
        for mm in c['measurements']:
            if mm['raw']=='8%':mm.update(value=-8,metric='baht_depreciation_since_january',value_type='relative_change',qualifier='approximate')
    c=find(493)[0];c['measurements']=[]
    m(c,'manufacturing_investment_commitment',450000000,'currency','4.5亿美元',currency='USD',label='美国战争部对The Elmet Group制造能力的投资承诺')
    note(493,body(493),'market_context','原文同时包含涨停封单、股价涨幅、钨价历史涨幅与产业份额；这些不是本投资承诺的金额或直接effect magnitude。')
    c=add(519,'capacity_plan','现代汽车','plans_robot_factory','capacity:increase',quote=body(519),related=['Atlas','波士顿动力'],scope='此前规划2028年机器人年产3万台工厂及佐治亚州部署，非当前产能',status='planned',stage='corporate_guidance')
    m(c,'planned_annual_robot_capacity',30000,'count','3万台',label='2028年目标年产量')
    m(find(551)[0],'disclosing_company_count_lower_bound',100,'count','超过100家',qualifier='exclusive_lower_bound',label='截至2026年4月底披露平等对待中小企业情况')
    c=find(616)[0];c['measurements']=[]
    m(c,'payment_voucher_term_yoy_change',-92,'calendar_day','92天',value_type='absolute_change',label='截至7月末平均期限同比缩短')
    # Certification rules, granted certificates and withdrawn qualifications are
    # three concrete actions, not just a policy announcement.
    c=find(654)[0]
    m(c,'product_specific_rule_count',17,'count','17项',label='发布产品认证专用规则')
    m(c,'selected_certification_body_count',26,'count','26家',label='遴选参加试点')
    c=add(654,'permit_grant','市场监管总局','certifies',quote=seg(654,'目前，已有'),scope='首批6家企业取得产品碳足迹标识认证')
    m(c,'certified_company_count',6,'count','6家')
    c=add(654,'coverage_update','市场监管总局','revokes_pilot_qualification',quote=seg(654,'同时，为保证'),scope='能力核查后依法取消10家认证机构试点资格')
    m(c,'revoked_body_count',10,'count','10家')
    for mm in find(667)[0]['measurements']:
        if mm['raw']=='23%':mm.update(value=-23,metric='passenger_car_retail_yoy')
        if mm['raw']=='5%':mm.update(metric='passenger_car_wholesale_yoy')
    add(667,'sentiment_report','乘联分会','warns_dealer_risk','narrative_sentiment:decrease',quote=seg(667,'渠道端压力'),scope='经销商普遍亏损、被动去库存与经营风险上升；与出口及高端车型增长并存')
    complete.update([406,414,415,420,423,424,426,429,432,435,438,439,440,443,454,456,457,458,459,464,466,468,485,490,493,519,541,551,559,566,567,616,640,654,667])

    c=find(83)[0];c['quote']=body(83)
    for metric,raw,v in [('current_total_oil_exports_approx','400万桶/日',4000000),('current_hormuz_oil_exports_approx','100万桶/日',1000000),('prior_august_oil_exports_approx','300万桶/日',3000000)]:physical(c,metric,raw,numeric_value=v,physical_unit='barrel/day')
    add(83,'commodity_supply_update','沙特','plans_further_exports','supply_availability:increase',quote=body(83),scope='进一步扩大霍尔木兹出口的计划，受油轮短缺限制，尚无速度或规模承诺',status='planned',certainty='uncertain')
    add(83,'supply_disruption','沙特','discloses_pipeline_outage','supply_availability:decrease',quote=seg(83,'两名地区官员称'),scope='两名地区官员预计管道停运数周；与美国能源部长很快恢复的判断冲突',certainty='uncertain')
    note(83,seg(83,'与此同时'),'conflicting_forecast','美国能源部长预计很快恢复，与数周停运说法并存；未给出准确日期。')
    add(91,'coverage_update','英国','dispatches_advisers',quote=seg(91,'伯纳姆已同意'),scope='已同意派遣军事顾问；其他支持请求尚未决定',certainty='uncertain')
    physical(find(91)[0],'pipeline_recovery_duration_upper','6周',numeric_value=6,physical_unit='calendar_week')
    physical(find(232)[0],'estimated_replenishment_duration','三年',numeric_value=3,physical_unit='calendar_year')
    add(236,'transport_restriction','维尔纽斯机场','suffers_temporary_restriction','operational_risk:increase',quote=seg(236,'维尔纽斯机场运行'),scope='击落无人机期间机场运行及空域一度受限，报道时警报已解除')
    c=add(548,'coverage_update','国际原子能机构','observes_construction',quote=body(548),scope='遥感图像发现镐山施工动向，尚未检查隧道内部，不能认定已确认核活动')
    add(556,'coverage_update','伊朗外交部','discloses_meeting_cancellation',quote=body(556),scope='因也门局势取消当日马斯喀特地区会议；与共同管理海峡的决定分开')
    add(568,'coverage_update','工信部','offers_sme_financing_support',quote=seg(568,'对中小微企业'),scope='联合财政部及央行提供贷款贴息和科技创新、技术改造再贷款',status='planned',stage='policymaker_guidance')
    add(568,'coverage_update','工信部','plans_joint_enforcement',quote=seg(568,'工业和信息化部副部长'),scope='故意拖延账期且拒用融资支持时联合约谈，拒不整改时执法惩戒',status='planned',stage='policymaker_guidance',condition='故意拉长账期、不用融资支持且拒不整改')
    c=add(655,'supply_disruption','沙特','faces_export_constraint','supply_availability:decrease',quote=body(655),scope='东西输油管道中断导致延布库存只能支持短期出口的风险',condition='交通中断持续',certainty='uncertain')
    for v,qual in [(5,'range_lower'),(7,'range_upper')]:m(c,'export_inventory_days_of_cover',v,'calendar_day','五到七天',qualifier=qual,label='消息人士条件预测')
    complete.update([83,91,116,232,236,526,548,556,568,589,655])

    # Close the explicitly enumerated digest omissions. Ambiguous speakers stay
    # actual quarantined candidates; source-local clauses are never filled from
    # richer later articles.
    for x in list(context):
        if x['kind']!='representation_gap':continue
        i=x['source_index'];q=x['quote'];made=[]
        def emit(sub,actor,verb,fx='',**kw):
            c=add(i,sub,actor,verb,fx,quote=q,**kw);made.append(c);return c
        if any(w in q for w in ['自决权','不会成为对邻国','最高领袖身体','石油运输的7天']):
            if '7天' not in q:
                x.update(kind='low_information_excluded',reason='已阅：一般政治原则或人物健康传言澄清，没有新增可执行经济措施。');continue
        if '输油管道' in q or '沙特石油管道' in q:
            emit('supply_disruption','沙特','discloses_outage','supply_availability:decrease',certainty='uncertain',scope='官员称遇袭管道维修期间停运数周')
        if '沙特' in q and any(w in q for w in ['增加通过霍尔木兹','增加霍尔木兹','计划进一步提升']):
            c=emit('commodity_supply_update','沙特','plans_more_exports','supply_availability:increase',status='planned',certainty='uncertain',scope='进一步增加霍尔木兹原油出口的计划')
            if '400万桶/日' in q:physical(c,'current_total_oil_exports_approx','400万桶/日',numeric_value=4000000,physical_unit='barrel/day')
            if '100万桶/日' in q:physical(c,'current_hormuz_exports_approx','100万桶/日',numeric_value=1000000,physical_unit='barrel/day')
        elif '重新填充战略石油储备' in q:
            emit('commodity_inventory_update','美国','plans_replenishment','inventory:increase',status='planned',scope='美国能源部长宣布未来几个月开始补充SPR，非已经补库')
        elif '两艘伊朗渔船' in q:
            c=emit('conflict_outbreak','伊朗','suffers_attack','operational_risk:increase',certainty='uncertain');m(c,'vessel_count',2,'count','两艘')
        elif '三个伊朗库尔德' in q:
            c=emit('conflict_outbreak','伊拉克','suffers_attack','operational_risk:increase',certainty='uncertain');m(c,'target_camp_count',3,'count','三个')
        elif '胡塞武装外交机构' in q:
            emit('coverage_update','胡塞武装','threatens',scope='声称航运安全并向沙特发出条件性威胁，不能当作已确认海运恢复')
        elif '海峡将开放' in q or '海峡将会开放' in q:
            emit('coverage_update','阿曼','forecasts_reopening',status='planned',assertion='expectation',stage='policymaker_guidance')
        elif '昨晚通过海峡' in q or '石油运输的7天' in q:
            c=emit('commodity_supply_update','霍尔木兹海峡','discloses_flow','supply_availability:increase',certainty='uncertain',scope='美国能源部长所述航运流量与预期')
            if '1200万桶' in q:physical(c,'overnight_oil_flow_lower_bound','1200万桶',numeric_value=12000000,physical_unit='barrel')
            if '1000万桶' in q:physical(c,'average_daily_oil_flow','1000万桶',numeric_value=10000000,physical_unit='barrel/day')
        elif '超级油轮' in q:
            emit('conflict_outbreak','伊朗革命卫队','claims_mine_explosion','operational_risk:increase',certainty='uncertain',scope='伊朗所称油轮触雷，与美方否认分开')
            emit('coverage_update','美军','denies_mine_explosion',certainty='uncertain',scope='美军否认触雷说法；未识别具体机构，保留未解析主体')
        elif '马士基' in q:
            c=emit('transport_restriction','马士基','plans_route_restoration','supply_availability:increase',status='planned',related=['赫伯罗特'],scope='拟恢复四项苏伊士服务');m(c,'service_count',4,'count','四项')
        elif '进口大豆港口库存' in q:
            c=emit('industry_inventory_update','全国','discloses_soybean_inventory','inventory:increase',scope='全国进口大豆港口库存；全国不是经过解析的库存主体')
            for raw,val,metric in [('933.39万吨',9333900,'soybean_inventory'),('925.33万吨',9253300,'prior_week_soybean_inventory'),('8.06万吨',80600,'soybean_inventory_change')]:physical(c,metric,raw,numeric_value=val,physical_unit='tonne')
        elif '不再限制燃煤' in q:
            emit('coverage_update','特朗普政府','plans_emission_rule_repeal',status='planned',certainty='uncertain')
        elif 'Palantir' in q:
            for actor in ['Palantir','英伟达','Booz Allen Hamilton']:
                emit('coverage_update',actor,'restricts_external_model_use',related=['Anthropic'],scope=actor+'因隐私问题限制Anthropic模型使用')
        elif 'Anthropic的IPO' in q:
            emit('coverage_update','Anthropic','expects_ipo_to_proceed',status='planned',certainty='uncertain',assertion='expectation')
        elif '工业经济运行座谈会' in q:
            x.update(kind='low_information_excluded',reason='会议研究工作思路，未给出新政策条款、预算或执行结果。');continue
        else:
            # Exact unresolved mention, not an invented government/person alias.
            actor=next((a for a in ['特朗普','万斯','雷扎伊','美国参议员','两部门','机构','分析师'] if a in q),None)
            if actor:
                c=emit('recommendation_publication' if actor in ['机构','分析师'] else 'coverage_update',actor,'states',certainty='uncertain')
                if '4250亿美元' in q:
                    m(c,'global_semiconductor_revenue',425000000000,'currency','4250亿美元',currency='USD',label='2026Q2')
                    m(c,'global_semiconductor_revenue_qoq',31.4,'percent','31.4%',value_type='relative_change')
            elif any(w in q for w in ['债券','可转债']):
                x.update(kind='market_context',reason='匿名市场活动或概括性定价观点，无可核实具体发行/机构预测变更。');continue
        if made:
            x.update(kind='candidate_repaired',reason='已补入源文候选；解析成功时进入事件，否则保留在隔离审计。')
        else:
            x['reason']='复核后仍缺少可辨识的行为主体或精确规则内容；仅原标题不足以恢复，保留表示缺口。'

    seen=set();unique=[]
    for c in C:
        key=(c['source_index'],c['subtype'],c['actor'],c['verb'],c['scope'],c['quote'])
        if key not in seen:unique.append(c);seen.add(key)
    C[:]=unique
