"""Atomic recall cases, literal quantities and explicit participant annotations."""
import re

def apply(s):
    new=s.V3_HELPER
    reset,discard,add,m,cat,exclude=s.REPAIR_HELPERS
    def cs(i):return [c for c in s.C if c['source_index']==i]
    def num(i,metric,value,raw,code='percent',**kwargs):m(cs(i)[0],metric,value,raw,code,**kwargs)
    def text(i,metric,raw):cat(cs(i)[0],metric,raw)
    # Source 661: separate deployment, test, future design, cost and performance.
    q=s.body(661)
    c=new(661,'Meta Platforms','product_launch','plans_chip_deployment','P','Meta ARKE/MTIA450 数据中心部署，2027上半年；公司预计降本但尚未实现',q=q)
    cat(c,'deployment_timing','明年上半年');cat(c,'product_identifier','MTIA 450，或称Arke')
    c=new(661,'Meta','technology_milestone','tests_chip','O','第三代自研芯片测试进行中，非性能已独立验证',q=q)
    cat(c,'product_identifier','MTIA 450，或称Arke')
    c=new(661,'Meta','product_launch','plans_next_generation_deployment','P','Astrid设计约一月后完成，2027年底投入数据中心',q=q)
    cat(c,'design_timing','约一个月内完成设计工作');cat(c,'deployment_timing','2027年底投入数据中心使用')
    c=new(661,'Meta Platforms','cost_guidance','forecasts_chip_cost_savings','V','公司预期运行AI模型节约成本及能源，无幅度；不是英伟达收益预测',q=q)
    c['effects']=[s.ef('cost','decrease',state='expected',reason='公司明确表示芯片将节省模型运行成本；不视为已实现，也不复制性能为成本幅度。')]
    c=new(661,'Meta','performance_demonstration','claims_chip_efficiency_improvement','V','Jiun Song的芯片效率比较和技术风险判断；未独立测试证明',q=q)
    c['participants'] += [('Jiun Song','related'),('英伟达','related')]
    c['effects']=[s.ef('technology_capability','increase',state='expected',reason='仅记录管理层声称的性能提升和相对竞品效率；仍是来源预期。')]
    cat(c,'performance_claim','这些芯片的性能将比“英伟达目前推出的任何产品”都更高效')
    cat(c,'development_risk','每一代芯片在技术上都承担着更高的风险')
    s.REVIEWED_COMPLETE.add(661);s.V3_REVIEW[661].update(complete=True,review_extent='all_material_facts')

    # Same-window long macro source: actual series and expert commentary are separate.
    q=s.body(568);fact=q[:q.index('上海易居房地产研究院')]
    for period,vals in [('环比',[('上海',.4,'0.4%'),('广州',.1,'0.1%'),('深圳',.2,'0.2%'),('北京',-.2,'0.2%')]),
                        ('同比',[('北京',-2.3,'2.3%'),('广州',-1.9,'1.9%'),('深圳',-2.3,'2.3%'),('上海',3,'3%')])]:
        for region,value,raw in vals:
            c=new(568,'国家统计局','price_measurement','publishes_house_price_change','R',f'{region}新建商品住宅价格{period}，统计局解读',q=fact)
            # Repeated 0.2% / 2.3% tokens need the relevant clause, not .index()
            # of the first coincidentally equal number elsewhere in the article.
            proof=('北京下降0.2%' if period=='环比' and region=='北京' else
                   '同比来看，北京、广州和深圳分别下降2.3%、1.9%和2.3%' if period=='同比' and region!='上海' else
                   '上海上涨3%' if period=='同比' else raw)
            m(c,'house_price_change',value,proof,vt='relative_change',label='原文最新发布；'+period)
            c['effects']=[s.ef('pricing','increase' if value>0 else 'decrease',subject=region,reason=f'同城市住宅价格{period}变化；统计局只是发布者。')]
    c=new(568,'国家统计局','price_measurement','publishes_house_price_change','R','二三线城市新房同比及降幅收窄',q=fact)
    m(c,'house_price_change',-2.7,'2.7%',vt='relative_change',label='二线城市同比')
    m(c,'house_price_change',-4.1,'4.1%',vt='relative_change',label='三线城市同比')
    cat(c,'change_narrowing','降幅均收窄0.1%') # source says %, do not silently repair to pp
    c['blocked_channels']={'pricing':'二三线城市房价下降维度明确，但该聚合区域未解析成RC1所需effect实体；不能把价格变化挂到统计发布机构。'}
    c=new(568,'上海易居房地产研究院','recommendation_publication','publishes_housing_market_assessment','V','严跃进判断基本触底；不是官方确认，部分项目涨价不外推全国',q=q[q.index('上海易居房地产研究院'):])
    cat(c,'selected_project_price_change','1%—3%的价格上涨')
    s.REVIEWED_COMPLETE.add(568)

    # SAFE: four flows, two periods, two currency presentations; no false FX quotes.
    q=s.body(296)
    data=[('结汇',17090,143111,2518,20834),('售汇',13800,119848,2033,17455),
          ('代客涉外收入',52718,435846,7768,63480),('对外付款',48486,410480,7144,59786)]
    metrics=['fx_settlement_amount','fx_sale_amount','cross_border_receipts','cross_border_payments']
    for (name,*values),metric in zip(data,metrics):
        c=new(296,'国家外汇管理局','activity_release','publishes_cross_border_flow','R',name+'；币值是同一流量的不同表示，不加总',q=q)
        c['blocked_channels']={'macro_activity':'统计发布者不等于被测量经济主体；原文经济总体尚无已解析entity pin，保留测量及实体表示缺口，不把外汇局自身活动当被测指标。'}
        for value,currency,period in zip(values,['CNY','CNY','USD','USD'],['2026年8月','2026年1至8月','2026年8月','2026年1至8月']):
            m(c,metric,value*1e8,str(value)+'亿','currency',currency=currency,label=period)
    s.REVIEWED_COMPLETE.add(296)

    # Do not call a non-executive researcher an executive departure.
    q=s.body(91);paragraphs=[x.strip() for x in q.split('\n\n') if x.strip()]
    c=new(91,'谷歌DeepMind','headcount_measurement','reports_researcher_departure','R','研究员比拉尔·丘格泰已辞职，非公司裁员或高管变动',q=paragraphs[0])
    c['participants'].append(('Bilal Chughtai','related'))
    c['effects']=[s.ef('workforce','decrease',reason='明确的一名研究员离职，只针对这一离职动作，不推断公司净总人数。')]
    nextp=next(x for x in paragraphs if '目前已加入非营利机构BlueDot Impact' in x)
    c=new(91,'BlueDot Impact','hiring','hires_researcher','R','来源称丘格泰已加入BlueDot Impact，未来关注AI安全培训',q=nextp)
    c['effects']=[s.ef('workforce','increase',reason='来源明确研究员加入机构。')]
    c=new(91,'谷歌DeepMind','coverage_update','reports_researcher_safety_warning','V','原研究员的失控风险警告及降低竞赛、增加透明度建议，机构为涉及主题非正式立场',q=q)
    cat(c,'attributed_safety_view','AI有可能杀死我们所有人，而我们或许正在失去避免这一结局的时间')
    s.V3_REVIEW[91]['remaining_reason']='长文其他发言人、历史事件和主张仍需逐项拆解；未将研究员观点认证为机构集体意见。'
    # Residual no-event sample: two explicitly quoted petroleum prices, not equity colour.
    s.REVIEWED_CATALOG['美、布两油']='commodity'
    for product,value,raw in [('美国原油',99.74,'99.74'),('布伦特原油',104.88,'104.88')]:
        c=new(375,'美、布两油','commodity_price_measurement','increases','R',product+'；按原文“分别”绑定两油报价，不建立外部合约映射')
        m(c,'commodity_price',value,raw,'currency_per_unit',currency='USD',denominator='barrel')
        m(c,'commodity_price_change',.5,'0.5美元','currency_per_unit',currency='USD',denominator='barrel',vt='absolute_change')
        c['effects']=[s.ef('commodity_pricing','increase',reason='原文两油短线上涨0.5美元，同一报价单位。')]
    num(267,'fx_quote_change',.44,'0.44%',vt='relative_change');text(267,'fx_quote_threshold','突破155关口')
    cs(267)[0]['effects']=[s.ef('fx_rate','increase',reason='美元兑日元的USD/JPY报价上涨0.44%。')]
    num(1110,'commodity_price',4330,'4330美元/盎司','currency_per_unit',currency='USD',denominator='ounce')
    num(1110,'commodity_price_change',.86,'0.86%',vt='relative_change')
    text(1148,'fund_holdings_change','增加2.852吨');text(1148,'fund_holdings','1050.277吨')

    # Short-source recurring rules need no guessed numbers.
    literal={
      18:[('loan_amount',2e8,'2亿美元','USD','既有贷款本金，非新增融资')],
      68:[('fund_size',9e8,'9亿元','CNY','首关规模')],
      108:[('investment_amount',4e7,'4000万欧元','EUR','EIB准股权投资')],
      150:[('acquisition_amount',1.218e9,'12.18亿元','CNY','成交总价')],
      477:[('payment_amount',7.5e7,'7500万美元','USD','报道支付金额')],
      634:[('tax_relief_cost',3.6e10,'360亿加元','CAD','五年财政成本')],
      699:[('project_cost_estimate',1.6e10,'160亿美元','USD','第一阶段成本估计')],
      733:[('provision_amount',3e8,'3亿美元','USD','考虑释放的准备金，未转回')],
      837:[('operation_amount',7e8,'7亿美元','USD','固定利率逆回购')],
      851:[('war_cost',3.8e10,'380亿美元','USD','战争前五个月损失估计')],
      1039:[('funding_amount',1e9,'10亿美元','USD','拟融资'),('valuation',1e10,'100亿美元','USD','拟估值')],
      1044:[('funding_amount',1e9,'10亿美元','USD','本轮拟融资'),('valuation',1e10,'100亿美元','USD','本轮拟估值'),
            ('valuation',2.25e9,'22.5亿美元','USD','上一轮投前估值'),('funding_amount',2.5e8,'2.5亿美元','USD','上一轮融资'),('funding_amount',3.5e8,'3.5亿美元','USD','迄今累计融资')],
    }
    for i,rows in literal.items():
        for metric,value,raw,currency,label in rows:num(i,metric,value,raw,'currency',currency=currency,label=label)
    for i,metric,value,raw in [(44,'spending_gdp_share',3.5,'3.5%'),(455,'tax_rate',60,'60%'),(457,'charge_off_rate',1.7,'1.7%'),(457,'delinquency_rate',1.18,'1.18%'),(608,'alternative_fuel_share',30,'30%'),(631,'merchant_fee_rate',.4,'0.4%'),(632,'merchant_fee_rate',.4,'0.4%'),(702,'real_effective_fx_change',-7.1,'7.1%')]:
        num(i,metric,value,raw,vt='relative_change' if i==702 else 'level')
    for i,metric,value,raw,label in [(127,'order_volume',105,'105艘','截至6月底在手船数'),(127,'order_volume',6,'6艘','上半年新签65KMPP船数'),(330,'satellite_count',248,'248颗','发射后星座数'),(330,'satellite_count',10,'10颗','本次发射'),(514,'employment_change',16250,'16250个','四周平均每周'),(837,'counterparty_count',2,'2个','本次操作'),(893,'ship_count',103,'103艘','截至9月15日累计'),(957,'satellite_count',8,'8颗','组网卫星'),(957,'satellite_count',1,'1颗','通信试验卫星'),(963,'vote_count',232,'232票','否决动议赞成票'),(963,'vote_count',147,'147票','反对票'),(1002,'category_count',13,'13个','首批目录覆盖')]:
        num(i,metric,value,raw,'count',vt='absolute_change' if i==514 else 'count',label=label)
    for i,metric,raw in [(66,'bond_tenors','20年和30年期国债'),(117,'production_guidance','19,000至21,000桶油当量/日'),(127,'delivery_horizon','2030年'),(137,'fleet_size','超372万辆'),(215,'commissioning_target','2027年底前'),(227,'benchmark_discount','每桶贴水2.75美元'),(233,'ore_resource','1.1亿吨含铀矿石'),(315,'production_target','每天40亿标准立方英尺'),(334,'production_target','每日40亿标准立方英尺'),(535,'contract_volume','7200万桶'),(546,'outage_duration','超过24小时'),(589,'contract_volume','超过2000万加仑'),(607,'production_loss','40万至45万吨'),(621,'module_capacity','512GB'),(621,'production_timing','2027年下半年'),(877,'bandwidth_target','100倍以上'),(877,'installed_satellite_count','11,000颗'),(957,'payload_mass','超3吨'),(957,'orbital_altitude','约800公里'),(1044,'user_count','超过10万'),(1053,'production_target','250万—270万头'),(1064,'company_count','超过6.2万家'),(1064,'new_registration_count','约2.23万家')]:text(i,metric,raw)
    num(455,'tax_revenue_estimate',4e9,'40亿兹罗提','currency',currency='PLN',label='年度预计税收')
    for i in [1039,1044]:
        cs(i)[0]['certainty']='uncertain'
    num(999,'order_volume',103,'103架','count',vt='count',label='已确认订单，尚非交付')
    cs(999)[0]['participants'].append(('大韩航空','object'))
    text(926,'production_change','-11.5万桶/日');text(926,'production_change_prior','-19.6万桶/日')
    cs(851)[0]['participants'].append(('美国','object'))
    cs(851)[0]['effects']=[s.ef('cost','unknown',subject='美国',reason='CBO是估算发布者，美国为被描述的战争成本承担方；原文给损失量但没有可比变化。')]
    # Shared material names remain unresolved when no reviewed catalogue match.
    names={18:['Ares Management','Indies Capital Partners'],40:['台积电'],68:['国泰海通'],108:['Steady Energy Oy'],261:['文化和旅游部','美团','抖音','京东','携程','同程','飞猪'],488:['微软'],493:['英伟达'],563:['中国移动通信集团有限公司'],567:['Engie','RWE','Clearway','ERCOT'],683:['英伟达'],771:['Radiant World'],785:['土耳其航空'],831:['AMC院线+','BritBox','MGM+','PBS Masterpiece','Starz'],1044:['Spear Street Technology','红杉资本','Benchmark']}
    for i,ns in names.items():
        for c in cs(i):
            for n in ns:
                if n in c['quote'] and n not in [p[0] for p in c['participants']]:c['participants'].append((n,'related'))
    # A newly approved longer institutional name must not silently remove the
    # previously retained source mention via the assembler's substring filter.
    for c in cs(391):
        if '穆迪' in c['quote'] and '穆迪' not in [p[0] for p in c['participants']]:
            c['participants'].append(('穆迪','related'))
    # Internal opposing capacity components remain mixed, even with rising aggregate.
    c=cs(388)[0]
    for value,raw,label in [(3.61,'3.61%','整体'),(1.77,'1.77%','国内'),(9.57,'9.57%','国际'),(-3.67,'3.67%','地区')]:
        m(c,'capacity_change',value,raw,vt='relative_change',label='2026年8月同比；'+label)
    c['effects']=[s.ef('capacity','mixed',components=[('increase','国内客运运力+1.77%，国际+9.57%'),('decrease','地区客运运力-3.67%')],reason='重要地区运力与国内国际方向相反；总量+3.61%另存，不覆盖内部结构。')]
    s.REVIEWED_COMPLETE.add(388)
    for i in [296,568,388]:s.V3_REVIEW[i].update(complete=True,review_extent='all_material_facts')

    # Digest recovery: each line is its own economic assertion, not a report verb.
    specs=[('SK海力士','labour_dispute','approves_wage_agreement','R'),('中国','coverage_update','forecasts_lithography_capability','V'),
      ('三星电子','production_plan','plans_hbm_sourcing_strategy','P'),('美光','performance_demonstration','demonstrates_memory_module','R'),
      ('DDR5','price_measurement','raises_memory_prices','R'),('LPDDR','price_measurement','reports_memory_price_and_transmission','R'),
      ('三星','investment_program','invests','R'),('亚马逊','technology_failure','reports_data_recovery_impediment','R'),
      ('联发科','product_launch','launches','R'),('摩根大通','recommendation_publication','forecasts_production','V'),
      ('十铨','coverage_update','forecasts_memory_shortage','V')]
    for line,(actor,sub,verb,mode) in zip(s.body(1115).splitlines(),specs):
        c=new(1115,actor,sub,verb,mode,line,q=line)
        cat(c,'source_assertion',line)
        if actor=='三星':m(c,'investment_amount',2.31e8,'2.31亿美元','currency',currency='USD');c['participants'].append(('Euclyd','object'))
        if actor=='联发科':c['participants'].append(('台积电','related'))
    # Source 1134 has a real investment and sourcing shift inside quote commentary.
    discard(1134,'Split corporate actions out of stock-price commentary.')
    q=s.body(1134)
    c=new(1134,'理想汽车','investment_program','invests_in_battery_supplier','R','理想增资欣旺达动力；没有公布金额',q=q[q.index('理想汽车增资'):]);c['participants'].append(('欣旺达动力','object'))
    c=new(1134,'理想汽车','product_launch','plans_in_house_battery_deployment','P','宣布自研电池将搭载全系车型',q=q[q.index('理想汽车增资'):])
    c=new(1134,'小米','supplier_onboarding','changes_battery_suppliers','R','部分车型转向中创新航欣旺达，非全部替换',q=q[q.index('小米部分'):]);c['participants'] += [('宁德时代','related'),('中创新航','related'),('欣旺达','related')]
    # Explicit whole-source judgments, not a text-length/no-number heuristic.
    # These supplied texts have clear, fully retained assertions. Remaining
    # long/multi-quantity sources keep partial with the review extent disclosed.
    complete={11,13,40,44,52,60,66,83,94,95,97,98,117,118,137,171,187,193,198,203,215,216,218,
      236,239,240,244,245,247,249,250,253,255,267,308,309,310,315,318,324,328,334,337,341,342,346,355,
      361,362,370,374,380,381,387,399,400,401,410,411,434,435,436,438,458,462,471,479,488,493,494,
      505,514,517,520,522,523,528,529,535,549,556,557,558,563,583,586,589,594,601,608,614,625,
      638,641,649,651,653,663,669,670,673,680,682,683,688,691,696,697,698,699,700,702,703,704,
      706,710,713,725,728,733,734,739,742,743,745,747,759,769,771,774,776,783,785,786,792,801,
      803,804,816,817,823,831,834,837,841,847,850,851,863,872,877,881,884,885,886,888,890,891,
      893,898,901,905,907,916,918,928,941,948,963,986,990,999,1013,1031,1039,1040,1108,1110,1120,1139,1148}
    for i in complete:
        assert i in s.V3_REVIEW,i
        s.REVIEWED_COMPLETE.add(i)
        s.V3_REVIEW[i].update(complete=True,review_extent='all_material_facts',coverage_reason='逐条全文判断：所供动作/观点/状态及其限定已覆盖；未因短句、无数值、未给解释或匿名发言者降为partial。')
