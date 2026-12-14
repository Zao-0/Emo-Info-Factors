"""Explicit full-text review of the fixed smoke-test long-form sources."""
EXTRA_ENTITIES={
    'organization':'苏格兰民族党~新芬党~威尔士格莱德·西姆鲁党~世界经济论坛~Janus Henderson Investors~道明证券~华侨银行~荷兰国际银行~BMO Capital Markets~BMO资本市场~俄罗斯国家原子能公司~彭博社~ACLED~Horizon~美国银行证券公司~Canaccord Genuity~Macro Risk Advisors LLC~B. Riley Wealth~Pickering Energy Partners~上海有色网',
    'government':'俄罗斯国防部~沙特外交部',
    'region':'苏格兰~北爱尔兰~Ain Sukhna港~Sidi Kerir港~下卡姆斯克市',
}

def apply(g):
    C=g['C'];body=g['body'];add=g['add'];m=g['measurement'];p=g['physical'];seg=g['segment']
    complete=g['REVIEWED_COMPLETE'];ctx=g['REVIEW_CONTEXT']
    def cs(i):return [c for c in C if c['source_index']==i]
    def ev(i,sub,actor,verb,scope,anchor=None,**kw):
        return add(i,sub,actor,verb,quote=seg(i,anchor) if anchor else body(i),scope=scope,**kw)
    def research(i,actor,scope,anchor=None):
        return ev(i,'recommendation_publication',actor,'publishes_assessment',scope,anchor,status='planned',assertion='expectation',stage='market_expectation')
    def note(i,reason):
        ctx.append(dict(source_index=i,quote=body(i),kind='reviewed_article_context',reason=reason,provenance='source_grounded'))
    def num(c,metric,v,raw,unit='percent',**kw):return m(c,metric,v,unit,raw,**kw)

    c=cs(0)[0];num(c,'forecast_rate_change',25,'25个基点','basis_point',label='高盛将9月预测由不变改为加息')
    c=cs(0)[1];c['measurements']=[]
    num(c,'september_hike_probability',87,'87%',label='CME当前9月25bp加息概率')
    num(c,'prior_september_hike_probability_approx',70,'70%',qualifier='approximate',label='上周五最新数据公布前')
    num(c,'priced_september_rate_change',25,'25个基点','basis_point')
    for c in cs(0):
        if c['actor']=='EY Parthenon':c.update(quote=body(0),scope='达科预计多数委员将支持加息，并认为不应为回避中期选举推迟行动')
    note(0,'全文已阅。能源价格、过去讲话和特朗普一贯降息诉求是机构判断背景；12月再次加息仅定性市场预期，不制造概率。前官员个人观点保留在背景，非新增央行决定。')
    complete.add(0)

    # The meeting is organized by parties, not by entire regions acting as states.
    c=cs(1)[0];c.update(actor='威尔士格莱德·西姆鲁党',quote=body(1),scope='三地独立政党计划周一在卡迪夫峰会签署推动宪制变化的谅解备忘录；不是已经独立或举行公投',status='planned',certainty='possible')
    c['participants']=[('威尔士格莱德·西姆鲁党','subject'),('苏格兰民族党','related'),('新芬党','related'),('英国政府','related')]
    ev(1,'coverage_update','英国政府','reaffirms_referendum_conditions','北爱尔兰公投仍须明确公众共识，未同意新公投','他上周致信')
    note(1,'民调47%/36%/32%及苏格兰长期45%–50%说明政治背景；无具名调查机构或样本口径，不作新经济统计。特朗普口头支持与1998年协议背景保留，不推导汇率反应。')
    complete.add(1)

    for c in cs(2):c.update(status='planned',certainty='uncertain',assertion='expectation')
    cs(2)[1]['verb']='faces_possible_president_departure'
    cs(2)[1]['scope']='报道称拉加德可能2027年初离任；莱恩和施纳贝尔任期2027年届满，非三人已辞职'
    c=ev(2,'coverage_update','世界经济论坛','discusses_chair_appointment','据两名知情人士，董事会最早10月或11月考虑拉加德任命；尚未投票','与此同时，拉加德已经',status='planned',certainty='uncertain')
    note(2,'职位磋商和候选人名单均是未定方案。正式任期2027年10月、德法组合博弈和2019年提名是背景；不把热门人选变成正式任命。')
    complete.add(2)

    c=cs(4)[0];c['quote']=body(4)
    num(c,'cancelled_sale_share_cap',50000000,'5000万股','count',label='已取消计划上限；非已售数量')
    num(c,'cancelled_sale_current_value_approx',7500000000,'75亿美元','currency',currency='USD',qualifier='approximate',label='按上周五收盘价估值，非成交金额')
    num(c,'cancelled_sale_adoption_value_approx',8750000000,'87.5亿美元','currency',currency='USD',qualifier='approximate',label='6月22日采用计划时估值')
    num(c,'shares_sold_under_cancelled_plan',0,'没有任何股票被出售','count',label='公司明确说明零执行')
    for c in cs(4):
        if c['verb']=='reduces_workforce':
            c['measurements']=[];num(c,'layoff_scale','数千名员工','数千名员工','category',value_type='categorical')
        if c['verb']=='raises_cost_estimate':
            c['measurements']=[];num(c,'restructuring_cost_forecast',2800000000,'28亿美元','currency',currency='USD')
            num(c,'restructuring_cost_forecast_increase',700000000,'7亿美元','currency',currency='USD',value_type='absolute_change',label='较此前预测增加')
    note(4,'持股>38%与约40%是不同媒体口径，不强行合并；股价跌幅和1100亿美元媒体收购为背景。原文明确无法建立取消减持与媒体收购的关联。')
    complete.add(4)

    c=cs(6)[0];c['quote']=body(6)
    p(c,'pre_outage_pipeline_daily_flow','400万桶',numeric_value=4000000,physical_unit='barrel/day')
    num(c,'conditional_global_supply_loss_upper',4,'4%',qualifier='upper_bound',label='设施数日不重启时的风险上限，非已实现损失')
    c=cs(6)[1];c['quote']=body(6)
    for v,q in [(5,'range_lower'),(7,'range_upper')]:num(c,'inventory_days_of_cover',v,'五至七天','calendar_day',qualifier=q)
    c=cs(6)[2];c['measurements']=[];c['quote']=body(6)
    for metric,raw,v in [('yanbu_storage_capacity','3500万桶',35000000),('ain_sukhna_storage_capacity','1800万桶',18000000),('sidi_kerir_storage_capacity','2000万桶',20000000)]:p(c,metric,raw,numeric_value=v,physical_unit='barrel')
    c['scope']='三个港口的满载库容，并非当期库存；报道明确均未满载'
    c=ev(6,'supply_disruption','沙特','faces_uncertain_repair_duration','来源估计全面维修5–6周，另有更快及维修期间部分恢复的判断',status='planned',certainty='uncertain')
    p(c,'estimated_full_repair_duration','五至六周',physical_unit='calendar_week_range')
    note(6,'历史中东2200万桶/日及当期海峡600–900万桶/日是区域背景，不能当作同口径沙特产量；岛屿战况仅概述，无岛名或新增量。未来风险、库存、库容和实际产量分开。')
    complete.add(6)

    # Refiner constraints are separate from crude production availability.
    c=ev(9,'price_measurement','柴油','quotes_diesel_prices','美国柴油零售价与批发价，零售另有1月基准')
    for metric,v,raw,qual in [('diesel_retail_price_lower',6,'6美元','exclusive_lower_bound'),('diesel_january_retail_price',3.5,'3.50美元',None),('diesel_wholesale_price_lower',5,'5美元','exclusive_lower_bound')]:
        num(c,metric,v,raw,'currency_per_unit',currency='USD',denominator='gallon',qualifier=qual)
    c=ev(9,'commodity_supply_update','Kpler','discloses_diesel_export_contraction','俄罗斯和海湾国家柴油出口由此前约220万桶/日降至8月52万桶/日；非原油出口',effects='supply_availability:decrease')
    for metric,v,raw in [('prior_diesel_daily_exports',2200000,'220万桶'),('august_diesel_daily_exports',520000,'52万桶')]:p(c,metric,raw,numeric_value=v,physical_unit='barrel/day')
    c=ev(9,'recommendation_publication','Vortexa','warns_refinery_constraints','亚洲炼厂原料不足使开工、产出和出口下降；释放原油储备不能直接解决成品油炼能瓶颈')
    note(9,'裂解价差、1985–2021及2004–08历史比较、柴油/航煤消费结构与2–3个百分点炼厂调整空间属于解释供应瓶颈的背景，不作为新增可交付产能。天气和需求破坏均为条件性推演。')
    complete.add(9)

    ev(10,'transport_restriction','波兰','suspends_border_crossing','卡车遭袭后Dorohusk-Yahodyn口岸临时停止通行，未声明永久关闭')
    # Institution names vary in translations; only approve a literal occurrence.
    if '俄罗斯国家原子能公司' in body(10):
        ev(10,'conflict_outbreak','俄罗斯国家原子能公司','reports_fuel_truck_attack','俄方指控扎波罗热核电站附近燃料车夜间遭袭，乌方尚未回应',certainty='uncertain',effects='operational_risk:increase')
    else:
        ctx.append(dict(source_index=10,quote=seg(10,'Rosatom') if 'Rosatom' in body(10) else body(10),kind='representation_gap',reason='核电站附近油罐车袭击的具体俄方机构名称仍需解析；不能由其他报道补全。',provenance='source_grounded'))
    ev(10,'conflict_outbreak','乌克兰','reports_refinery_strike','乌方确认袭击克拉斯诺达尔炼油设施，与铁路和边境卡车袭击分开',certainty='uncertain',effects='operational_risk:increase')
    note(10,'铁路外交列车因调整行程避险、乘客疏散与无人受伤保留在源文；俄方称打击军用运输属于相冲突归因。2022年占领核电站是历史背景。')
    # No coverage certification while a separate reported strike remains unresolved.

    c=ev(11,'supply_disruption','沙特','discloses_pipeline_closure','沙特东西输油管道遭袭关闭；责任尚未确认',effects='supply_availability:decrease',certainty='uncertain')
    p(c,'pre_closure_pipeline_flow_approx','500万桶',numeric_value=5000000,physical_unit='barrel/day')
    c=ev(11,'commodity_supply_update','Kpler','discloses_asia_export_path','沙特对亚洲日均原油出口6月、8月与9月不同期间',effects='supply_availability:unknown')
    for metric,v,raw in [('june_asia_daily_exports',3400000,'340万桶'),('august_asia_daily_exports',128000,'12.8万桶'),('september_asia_daily_exports_approx',700000,'70万桶')]:p(c,metric,raw,numeric_value=v,physical_unit='barrel/day')
    ev(11,'coverage_update','美国','provides_adviser_support','CNN消息人士称拒绝沙特两次直接打击请求，但提供约100名顾问和情报；非美方已经参战',certainty='uncertain')
    research(11,'ACLED','警告胡塞军备能力提高而沙特拦截弹资源吃紧，使冲突风险上升')
    note(11,'占领穆哈/丕林岛、沙特保留行动权与其报复可能性分开；2014/2015/2022战争史及死亡总数是背景。尚无已实施大规模沙特报复的证据。')
    complete.add(11)

    for actor,scope in [('道明证券','认为加元作为融资货币的吸引力增加，加拿大关税风险可能压低加元'),('华侨银行','认为存在融资货币轮动，但日元融资仍便宜，尚不能认定已被加元替代'),('荷兰国际银行','预计日本央行加息25bp，存在50bp尾部风险；若未满足鹰派预期，日元可能下跌')]:
        if actor in body(12):research(12,actor,scope)
    note(12,'CFTC净头寸由上周超9.2万净空转为约1.08万净多、日元约6%涨幅与各央行利率是套利定价背景；GPIF配置变化只是推测，不当成已公告调仓。')
    complete.add(12)

    ev(13,'coverage_update','阿曼','proposes_limited_shipping_route','与伊朗提出临时航运方案，由伊朗选择商船并收费；未生效，也不等于海峡全面开放',status='planned',certainty='uncertain',related=['伊朗'])
    ev(13,'supply_disruption','沙特','confirms_pipeline_closure','沙特政府确认上周东西输油管道关闭',effects='supply_availability:decrease')
    ev(13,'conflict_outbreak','胡塞武装','claims_airbase_attack','声称导弹无人机攻击沙特海米斯穆谢特基地；损害未确认',certainty='uncertain',effects='operational_risk:increase')
    note(13,'会议延期原因是伊朗与阿曼说法，沙特未回应。巴林此前拒绝出席、周六商船袭击和部长油流评估是会议背景；不把临时通航提议当成达成协议。')
    complete.add(13)

    c=cs(15)[0];c['quote']=body(15);c['measurements']=[]
    for metric,v,raw,u in [('poll_respondents',101,'101','count'),('poll_september_hike_respondents',86,'86','count'),('poll_september_hike_share',85,'85%','percent'),('forecast_september_hike',25,'25个基点','basis_point')]:num(c,metric,v,raw,u,label='路透本轮经济学家调查')
    for v,raw,q in [(3.75,'3.75','range_lower'),(4,'4.00','range_upper')]:num(c,'forecast_target_rate_range',v,raw,qualifier=q,label='预期加息后目标区间')
    c=ev(15,'recommendation_publication','路透社','publishes_followup_rate_poll','70位长期路径受访者中37位预计至2027年3月仍至少再加息一次；与101人本周预测样本分开',status='planned',assertion='expectation',stage='market_expectation')
    for metric,v,raw,u in [('later_path_sample_size',70,'70','count'),('further_hike_respondents',37,'37','count'),('further_hike_share_approx',53,'53%','percent')]:num(c,metric,v,raw,u)
    if '美国银行' in body(15):research(15,'美国银行','维持6月以来今年加息三次的判断，强数据下不行动难以解释')
    if 'BMO' in body(15):
        actor='BMO Capital Markets' if 'BMO Capital Markets' in body(15) else 'BMO资本市场'
        research(15,actor,'若不采取行动，信誉和收益率曲线陡峭化风险增加')
    note(15,'此前调查逾2/3按兵不动、长期56%持平与本次调查分开。匿名期货90%/明年7月约4次加息是市场定价背景，不归给路透受访者。财政部60亿美元回购非央行宽松决定。')
    complete.add(15)

    c=cs(16)[0];c.update(quote=body(16),scope='东方汇理逐步买入2年期美债、平掉短端空头，并拉长成熟市场核心债券组合久期，以对冲高油价带来的增长风险')
    num(c,'two_year_yield_entry_threshold',4.5,'4.50%',label='经理解释的建仓吸引力门槛')
    num(c,'manager_assets_under_management',2800000000000,'2.8万亿美元','currency',currency='USD',label='管理人资产总额背景；不是本次买入额')
    note(16,'2年期与10年期市场收益率、10年期上周+19bp及4.96%是调仓背景，未披露交易规模。不把拐点判断当作央行已经转向。')
    complete.add(16)

    c=cs(17)[0];c['quote']=body(17)
    num(c,'statutory_debt_ceiling',41100000000000,'41.1万亿美元','currency',currency='USD',label='预计2027年触及法定上限，非已经违约')
    num(c,'current_national_debt_lower_bound',40000000000000,'40万亿美元','currency',currency='USD',qualifier='exclusive_lower_bound')
    c=ev(17,'coverage_update','特朗普','proposes_conditional_dividend','若共和党11月选举获胜，每人5000美元提议；不是国会已批准预算',status='planned',condition='共和党中期选举获胜')
    num(c,'proposed_per_person_payment',5000,'5000美元','currency_per_unit',currency='USD',denominator='person')
    ev(17,'coverage_update','共和党','discusses_debt_ceiling_vote','部分议员考虑跛脚鸭会期提前处理上限，财政保守派要求削支，尚无党内共识',status='planned',certainty='uncertain')
    note(17,'三票容错与60票门槛属于投票约束背景；2023年惠誉降级是历史事件。个人红利提议仍隔离，不伪装美国政府正式决定。')

    c=ev(19,'recommendation_publication','国际清算银行','warns_communication_complexity','同期研究24个经济体过去20年的央行声明，认为多变核心通胀口径增加沟通困难')
    num(c,'reviewed_economy_count',24,'24个','count',label='研究样本范围')
    note(19,'Situational Awareness基金7月被追保后向Citadel转仓是BIS引用的历史风险案例，非当日新增清盘。信用份额22%/44%和科技贷款规模已有独立测量。')
    complete.add(19)

    c=next(c for c in cs(20) if c['actor']=='LPL Financial');c['quote']=body(20)
    num(c,'historical_tightening_cycle_sample_count',6,'六轮','count',label='1994年以来样本')
    num(c,'historical_12month_return_mean',6.7,'6.7%',label='首次加息后12个月历史均值，非预测')
    num(c,'historical_12month_return_median',10.7,'10.7%',label='相同历史样本中位数，非预测')
    research(20,'Janus Henderson Investors','商品通胀改善过少过迟，未能消除本次加息可能')
    note(20,'1997年42%、2022年-25%与过去5.25pp累计加息均是历史比较。保留原文均值低于中位数却称极值抬高均值的文字，不擅自修正数据，也不预测复制42%回报。')
    complete.add(20)

    c=next(c for c in cs(22) if c['actor']=='德国商业银行');c['quote']=body(22)
    num(c,'forecast_rate_change',25,'25个基点','basis_point',label='本周三预期')
    for v,raw,q in [(3.75,'3.75%','range_lower'),(4,'4.00%','range_upper')]:num(c,'forecast_policy_rate',v,raw,qualifier=q)
    for actor in ['英伟达','Palantir']:
        ev(22,'coverage_update',actor,'restricts_external_models','据报因担忧商业机密外泄限制调用外部先进模型；不是已撤销硬件预算',certainty='uncertain')
    note(22,'全文已阅，AI安全倡议、企业模型限制及机构分歧均保留。股指/个股行情、油价、核心通胀和匿名期货62%→88%为市场背景；未将文章作者的因果归因为已验证因果。')
    complete.add(22)

    c=cs(23)[0];c['quote']=body(23)
    num(c,'ten_year_treasury_yield',5,'5%',label='周一触及')
    for metric,v,raw in [('two_ten_year_spread',31,'31个基点'),('two_thirty_year_spread',71,'71个基点')]:num(c,metric,v,raw,'basis_point',label='上周曲线利差，不是央行加息幅度')
    c=ev(23,'coverage_update','美国','discloses_mortgage_cost','美国平均房贷利率重回7%以上，较年初6.15%走高；不是美联储目标利率')
    num(c,'mortgage_rate_lower_bound',7,'7%',qualifier='exclusive_lower_bound');num(c,'year_start_mortgage_rate',6.15,'6.15%',label='年初')
    c=next(c for c in cs(23) if c['actor']=='Employ America');c['quote']=body(23)
    num(c,'estimated_ai_share_of_inflation_surprise',1/3,'三分之一','ratio',label='分析者归因估计，并非统计机构确认贡献率')
    note(23,'结构份额、历史油价/债市规模及年初收益率是背景。5000美元财政承诺是此前提出，未获批准；未重复生成当日预算动作。')
    complete.add(23)

    c=cs(282)[0];c['measurements']=[]
    num(c,'september_hike_probability',90,'90%',label='CME当前概率')
    num(c,'current_policy_rate_upper_bound',3.75,'3.75%',label='加息前上限')
    num(c,'expected_policy_rate_upper_bound',4,'4%',label='本周预期上限')
    research(282,'Horizon','认为加息若压低长端收益率，可通过信誉信号支持股票，而非机械利空')
    c=research(282,'美国银行证券公司','鹰派情景：2年期收益率升5–10bp，30年期下降同幅；非实际市场变化')
    c['condition']='沃什重申强硬抗通胀立场'
    for term,sign in [('two_year',1),('thirty_year',-1)]:
        for v,q in [(5,'range_endpoint_5bp'),(10,'range_endpoint_10bp')]:num(c,term+'_hawkish_scenario_yield_change',sign*v,'5至10个基点','basis_point',value_type='absolute_change',qualifier=q)
    c=research(282,'美国银行证券公司','鸽派情景：2年期-5bp，30年期+5bp；不加息可能引发长端无序波动')
    c['condition']='沃什暗示仅有限加息，市场将其理解为鸽派'
    for term,v in [('two_year',-5),('thirty_year',5)]:num(c,term+'_dovish_scenario_yield_change',v,'5个基点','basis_point',value_type='absolute_change')
    c=ev(282,'recommendation_publication','Canaccord Genuity','publishes_historical_study','六轮紧缩周期首次加息后一个月标普平均-3.4%；历史样本非本次预测')
    num(c,'historical_cycle_sample_size',6,'六轮','count');num(c,'historical_one_month_return_mean',-3.4,'3.4%',value_type='relative_change')
    research(282,'摩根大通','认为期限溢价正常化大部完成，长端收益率边际上行压力或减弱')
    c=research(282,'Macro Risk Advisors LLC','预计标普回调8%–10%，12月可能第二波下跌，建议防御；2018年仅历史类比')
    for v,q in [(-10,'range_lower'),(-8,'range_upper')]:num(c,'forecast_equity_drawdown',v,'8%至10%',value_type='relative_change',qualifier=q)
    note(282,'机构相反情景和预期并存，不合成单一市场方向。当前收益率、9月行情与2018年历史回撤是背景。')
    complete.add(282)

    research(453,'Reflexivity','认为技术竞争将维持AI投入，回调可能是机会；未给出目标价格')
    research(453,'高盛','指出AI交易由追逐供应瓶颈转向评估传统计算，未断言真实硬件需求崩溃')
    research(453,'B. Riley Wealth','认为芯片抛售可为获利了结，安全转折或带来波动，开发者未必放弃投入')
    note(453,'全文已阅，安全倡议与平台入侵已经分别保留；各股票涨跌和利率期货>90%属于背景。特朗普反复口头支持没有新措施，不另造利好事件。')
    complete.add(453)

    # The daily lost supply is NOT a strategic-reserve stock observation.
    for c in cs(461):
        if c['actor']=='美国战略石油储备':
            c['measurements']=[];c['scope']='报道认为战略储备继续释放余地有限，未给出本条SPR库存数值'
    c=ev(461,'supply_disruption','沙特','discloses_pipeline_supply_loss','沙特管道遭袭停运使全球每日供应至少减少250万桶，非SPR库存减少',effects='supply_availability:decrease')
    p(c,'daily_supply_loss_lower_bound','至少减少250万桶',numeric_value=-2500000,physical_unit='barrel/day',value_type='absolute_change')
    c=next(c for c in cs(461) if c['actor']=='柴油');c['quote']=body(461);c['measurements']=[]
    num(c,'us_diesel_retail_price',6.23,'6.23美元','currency_per_unit',currency='USD',denominator='gallon')
    c=ev(461,'price_measurement','美国','discloses_gasoline_price','美国汽油零售价由夏季一度低于4美元/加仑反弹到4.32美元/加仑')
    num(c,'gasoline_retail_price',4.32,'4.32美元','currency_per_unit',currency='USD',denominator='gallon')
    research(461,'Pickering Energy Partners','炼厂停运和冲突限制柴油供应，收割季又增加需求，短期无简单解决办法')
    ev(461,'coverage_update','美国政府','discusses_supply_expansion','与委内瑞拉讨论增产及与炼厂讨论扩产，官员称有进展；尚无明确新增产量',status='planned',certainty='uncertain')
    ev(461,'coverage_update','美国','denies_export_ban_consideration','内政部长否认白宫正认真考虑暂时禁止成品油出口，非已经解除现有禁令')
    ev(461,'coverage_update','美国政府','requests_energy_strike_halt','要求乌克兰停止可能威胁全球柴油供应的对俄能源设施袭击；未确认乌方接受',status='planned',certainty='uncertain',related=['乌克兰'])
    note(461,'3月行业警告、8月3日总统施压与油价三周涨幅是背景；政府对中断持续时间的乐观表态与行业担忧并列保留。')
    complete.add(461)

    c=next(c for c in cs(484) if c['verb']=='sets_quota');c['quote']=body(484);c['measurements']=[]
    for metric,v,raw in [('nickel_quota_2026_lower',260000000,'2.6亿'),('nickel_quota_2026_upper',270000000,'2.7亿吨'),('prior_year_nickel_quota',379000000,'3.79亿吨')]:p(c,metric,raw,numeric_value=v,physical_unit='tonne')
    c=next(c for c in cs(484) if c['verb']=='furloughs');c['quote']=body(484)
    num(c,'planned_furloughed_employees_approx',570,'570名','count',qualifier='approximate',label='临时停工计划，非永久裁员');c.update(status='planned',certainty='possible')
    ev(484,'coverage_update','IMIP','denies_full_shutdown_and_layoffs','管理层认为影响可控，不会全面停产或裁员；与产出降30%–40%的说法并存')
    ev(484,'recommendation_publication','上海有色网','assesses_regional_constraints','卢武水电不足已干扰冶炼；IMIP干旱可能持续，韦达湾尚未受影响',certainty='uncertain')
    note(484,'4毫米与历史222毫米降雨、印尼60%全球份额是风险背景；其他Nickel Industries工厂未受影响。30%设计产能利用率与下降30%–40%不同，不混为一项。')
    complete.add(484)

    c=cs(153)[0];c.update(verb='supports_ai_slowdown',scope='奥尔特曼公开支持放慢前沿AI，不以竞争压力为冒险理由；私人会面未公布具体政策成果',quote=body(153))
    note(153,'以CEO明确AI安全立场为简要事件。会议本身没有可提取措施，特朗普一贯反监管表态作为背景。')
    complete.add(153)
    c=next(c for c in cs(221) if c['actor']=='Anthropic' and c['verb']=='calls_for_slowdown');c['quote']=body(221)
    c['scope']='CEO建议放慢前沿AI，为对齐研究争取一两年，提出民主国家协调及嵌入第三方安全评估员；尚非已生效统一监管'
    p(c,'proposed_alignment_research_time','一两年',physical_unit='calendar_year_range')
    ev(221,'legal_judgment','联邦法官','rules_against_risk_designation','近日法官裁定政府针对Anthropic的行动违法；未具名法院，保留未解析主体','一名联邦法官近日')
    ev(221,'coverage_update','约翰·图恩','discusses_bipartisan_ai_bill','与克洛布查尔讨论拟提出两党AI法案以防核灾难与生物武器风险；未通过',status='planned',certainty='possible',related=['艾米·克洛布查尔'])
    note(221,'总统重复AI支持、个人攻击与历史民调是背景；具体安全方案、公司准则、法院结果与法案提案已分别保留，后两者因主体契约限制隔离。')
    c=next(c for c in cs(231) if c['actor']=='星展银行有限公司');c['quote']=body(231);c['measurements']=[]
    for v,q in [(5,'range_lower'),(7,'range_upper')]:num(c,'inventory_days_of_cover',v,'5到7天','calendar_day',qualifier=q)
    num(c,'conditional_oil_price_outlook',120,'120美元','currency_per_unit',currency='USD',denominator='barrel',label='修复明确前测试的价格预测，非现价')
    c['condition']='管道修复前景尚不明确'
    c=next(c for c in cs(231) if c['verb']=='discloses_capacity');c['quote']=body(231)
    p(c,'pipeline_export_allocation','每日500万桶',numeric_value=5000000,physical_unit='barrel/day')
    note(231,'全文已阅：9月前10天量、后续增量计划、管道停运、运费、8月比较、产能和机构120美元预测分开。数周/很快修复属于相冲突预测；4月袭击为历史，未回填本次损毁。')
    complete.add(231)
    note(254,'已阅全部：特朗普已达协议说法与乌方条件性意愿、俄方未回应分开；出口损失是KSE三至八月统计，非当日。自然人说法保留隔离，未伪装正式能源停火。')
    complete.add(254)  # Assembly still keeps partial when any candidate is quarantined.
    c=next(c for c in cs(268) if c['actor']=='CME');c['quote']=body(268)
    num(c,'priced_september_hike',25,'25个基点','basis_point',label='本周市场预期，非已经决定')
    c=next(c for c in cs(268) if c['actor']=='高盛');c['quote']=body(268)
    c['scope']='由按兵不动改为本周加息；10比8只是18名参会者的假设分歧，不能当12名投票委员实际票型'
    note(268,'全部机构分歧已保留。7月9比3与官员此前个人立场是会议前背景，非本次投票；匿名G10分析者没有给出机构或新数值，仅背景。2029点阵图尚未公布，不抽取任何预期点值。')
    complete.add(268)
    note(367,'全文是Nick Timiraos政策政治分析和AEI反对意见，已分别保留。过去选举年加息、前任争议、库克在审案件和官员此前讲话均为论证背景；没有新的已执行央行决定。匿名约90%为市场背景。')
    complete.add(367)
    c=ev(412,'sentiment_report','路透社','publishes_election_poll','路透/益普索最新选举与经济治理调查，非选举实际结果',related=['益普索'])
    for metric,v,raw in [('democratic_vote_intention',44,'44%'),('republican_vote_intention',37,'37%'),('democratic_economic_management_preference',38,'38%'),('republican_economic_management_preference',37,'37%'),('presidential_approval_current',35,'35%'),('presidential_approval_late_august',33,'33%'),('dividend_plan_disapproval',63,'63%')]:num(c,metric,v,raw)
    num(c,'republican_dividend_plan_disapproval_approx',40,'四成',qualifier='approximate')
    note(412,'两层具名法院裁决与最新调查分开。地区法官9月4日临时禁令、新规具体名单/条形码条款和其他周日判决为本次最高法院程序背景，未把临时阻止变成终局废止。')
    complete.add(412)
    c=ev(10,'conflict_outbreak','下卡姆斯克市','suffers_reported_strike','市长报告民用与工业目标遭空袭至少2死；未确认被击中的就是当地炼油厂',certainty='uncertain',effects='operational_risk:increase')
    num(c,'reported_deaths_lower_bound',2,'至少2死','count',qualifier='inclusive_lower_bound')
    note(10,'下卡姆斯克袭击与乌方确认的另一炼厂、铁路、口岸停运和核电站附近油车指控分别保留。具体设施未公开时不以城市存在炼厂代替命中证据。')
    complete.update([3,10,17,221])
    note(3,'机构对日央行路径的条件判断和当前核心通胀已保留；市场共识加息候选未具名来源，继续隔离。官员既往讲话、干预史和汇率为政策背景。')
