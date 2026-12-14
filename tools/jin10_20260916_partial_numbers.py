"""Reviewed quantity roles for the r3 partial cohort; no numeric bag-of-words."""
import re

STATS={
101:('英国','employment_release','ilo_unemployment_rate','percent','level'),
103:('英国','employment_release','total_pay_yoy','percent','relative_change'),
104:('英国','employment_release','ilo_employment_change','count','absolute_change'),
105:('英国','employment_release','regular_pay_yoy','percent','relative_change'),
107:('英国','employment_release','claimant_unemployment_rate','percent','level'),
158:('法国','inflation_release','hicp_yoy','percent','relative_change'),
159:('法国','inflation_release','hicp_mom','percent','relative_change'),
161:('法国','inflation_release','cpi_yoy','percent','relative_change'),
162:('法国','inflation_release','cpi_mom','percent','relative_change'),
173:('西班牙','inflation_release','hicp_mom','percent','relative_change'),
174:('西班牙','inflation_release','hicp_yoy','percent','relative_change'),
181:('西班牙','inflation_release','cpi_yoy','percent','relative_change'),
182:('西班牙','inflation_release','cpi_mom','percent','relative_change'),
345:('欧元区','activity_release','unadjusted_trade_balance','EUR','level'),
351:('欧元区','activity_release','adjusted_trade_balance','EUR','level'),
354:('加拿大','activity_release','existing_home_sales_mom','percent','relative_change'),
512:('美国','employment_release','adp_weekly_employment_change','count','absolute_change'),
541:('加拿大','activity_release','wholesale_inventory_mom','percent','relative_change'),
542:('加拿大','activity_release','wholesale_inventory_yoy','percent','relative_change'),
566:('美国','activity_release','redbook_retail_sales_yoy','percent','relative_change'),
954:('新西兰','activity_release','current_account_gdp_ratio','percent','share'),
972:('日本','activity_release','goods_exports_yoy','percent','relative_change'),
973:('日本','activity_release','goods_imports_yoy','percent','relative_change'),
974:('日本','activity_release','unadjusted_trade_balance','JPY','level'),
977:('日本','activity_release','adjusted_trade_balance','JPY','level')}

TARGET_PRICES={88:('巴克莱','埃尼集团','EUR'),142:('汇丰','SpaceX','USD'),
360:('Telsey Advisory Group','耐克','USD'),412:('伯恩斯坦','波士顿科学','USD'),413:('瑞穗银行','康宁','USD')}

# Each listed source was read individually; these quotations contain the
# listed price/change pairs, with any bounds retained as categorical evidence.
QUOTES={
62:[('WTI原油','99.25','1%',1),('布伦特原油','104.17','1%',1)],
266:[('现货黄金','4270','0.68%',-1),('现货白银','62.58','1%',-1)],
279:[('WTI原油期货','103.89','1.96%',1)],565:[('现货白银','63.86','1.00%',1),('纽约期银','64.39','1.00%',1)],
630:[('美国柴油期货','5.23',None,1)],689:[('WTI原油','99.97','2.00%',1),('布伦特原油','104.68','1.5%',1)],
693:[('WTI原油','100','2.04%',1)],711:[('布伦特原油','105.21','2.00%',1)],737:[('WTI原油期货','104.95','3.00%',1)],
802:[('WTI原油','100.95','3.00%',1)],820:[('WTI原油期货','105.97','4.00%',1)],836:[('WTI原油','101.92','4.00%',1)],
871:[('布伦特原油期货','108.75','2.9%',1)],
894:[('轻质原油期货','105.83','4.38%',1),('布伦特原油期货','108.75','2.9%',1)],
993:[('WTI原油','100','0.93%',-1),('布伦特原油','104','0.92%',-1)],
1045:[('碳酸锂主力合约','124320','4.00%',-1)],1072:[('现货白银','64.32','1.00%',1)],1075:[('纽约期银','64.84','1.00%',1)],
1081:[('WTI原油','99.92','1.00%',-1),('布伦特原油','104.1','0.84%',-1)],
1097:[('现货黄金','4320','0.62%',1),('现货白银','64.67','1.58%',1)],
1112:[('布伦特原油','103.90','1.00%',-1),('WTI原油','99.68','1.2%',-1)],
1113:[('WTI原油期货','104.42','1.00%',-1)],1114:[('纽约期金','4376.80','1.00%',1)],1116:[('现货黄金','4336.34','1.00%',1)],
1123:[('现货黄金','4340','1.11%',1),('现货白银','64.77','1.7%',1)]}

# Literal, reviewed annotations: metric / normalized value / exact span / unit /
# period-role label. Unsupported physical units remain lossless + gap metadata.
DATA={
27:[('annual_box_office',29000000000,'突破290亿','CNY','年度含预售，币种源文未明示，见边界')],
39:[('vessel_count',2,'两艘','count','俄方称击中')],45:[('cargo_ship_count',1,'一艘货船','count','货船'),('ferry_count',1,'一艘载有军用物资的渡轮','count','渡轮')],
75:[('safety_recommendation_count',33,'33项','count','委员会提出'),('unacceptable_response_count',11,'11项','count','回应不可接受子集')],
76:[('treasury_10y_yield',5.025,'5.025%','percent','盘中'),('treasury_yield_change',6,'逾6个基点','basis_point','日内上升下界'),('expected_hike_size',25,'25个基点','basis_point','市场预期'),('hike_probability',92,'超过92%','percent','CME本次会议加息概率下界'),('inflation_target',2,'2%','percent','政策目标非实际CPI')],
111:[('september_hike_forecast',25,'25个基点','basis_point','2026年9月'),('december_hike_forecast',25,'25个基点','basis_point','2026年12月')],
122:[('house_price_growth_2026',1.5,'1.5%','percent','2026新预测'),('house_price_growth_2027',2.3,'2.3%','percent','2027新预测'),('old_house_price_growth_2026',1.2,'1.2%','percent','第二季度调查2026预测'),('old_house_price_growth_2027',2,'2.0%','percent','第二季度调查2027预测')],
123:[('december_2026_rate_change',25,'25个基点','basis_point','2026年12月预测')],124:[('december_2027_rate_change',-25,'25个基点','basis_point','2027年12月降息预测')],
128:[('august_visitor_count',5460000,'546万人次','count','2026年8月初步'),('august_visitors_yoy',6,'6%','percent','8月同比'),('ytd_visitor_count',36670000,'约3667万','count','前8个月约数'),('ytd_visitors_yoy',11,'11%','percent','前8个月同比')],
133:[('hike_count_2026',1,'一次','count','2026年再加息次数预测'),('cut_count_2027_2028',4,'四次','count','2027至2028年降息次数预测')],
140:[('inflation_forecast_2026_december',4,'约4%','percent','2026年12月约数'),('inflation_forecast_2027_june',4.3,'4.3%','percent','2027年6月可能值')],
144:[('jgb_10y_yield',3.030,'3.030%','percent','日本10年国债'),('jgb_10y_yield_change',4.5,'4.5个基点','basis_point','国债变动非政策加息')],
145:[('vessel_count',2,'两艘','count','俄方称打击船只')],147:[('industrial_output_yoy',4.7,'4.7%','percent','7月未调整终值与初值持平')],
153:[('missing_aircraft_count',1,'一架','count','失联无人机')],155:[('washer_capacity_limit',13,'不超过13千克','kg','适用产品干衣容量上界')],
157:[('power_supply_change',-5,'减少5吉瓦','GW','因抗议供应减少')],
163:[('hicp_final_yoy',2.6,'2.6%','percent','8月终值'),('hicp_preliminary_yoy',2.7,'2.7%','percent','8月初值'),('hicp_july_yoy',2.4,'2.4%','percent','7月同比')],
166:[('loan_agreement_amount',1e9,'10亿美元','USD','签约额非提款额')],188:[('satellite_count',10,'10颗','count','本次成功入轨')],
200:[('utilization_lower',82,'82%','percent','当前利用率区间下端'),('utilization_upper',83,'83%','percent','当前利用率区间上端')],
205:[('utilization_condition',95,'95%','percent','解除不可抗力条件阈值')],
207:[('chip_performance_change',14,'14%','percent','相对前代'),('chip_power_consumption_change',-23,'23%','percent','相对前代功耗下降')],
209:[('historical_policy_rate_change',25,'25个基点','basis_point','8月27日历史决定'),('historical_policy_rate',3,'3.00%','percent','8月27日决定后')],
217:[('total_border_trips',3388000,'约338.8万人次','count','政策实施一周年'),('total_border_trips_yoy',29.3,'29.3%','percent','总出入境同比'),('russian_inbound_trips',617000,'约61.7万人次','count','俄籍入境子集'),('russian_inbound_trips_yoy',76.9,'76.9%','percent','俄籍入境同比')],
230:[('drone_count',1,'一架','count','声称击落')],232:[('palm_oil_exports',496160,'496,160吨','tonne','9月1至15日'),('palm_oil_exports_mom',-26,'26%','percent','环比')],
235:[('august_passengers',3362800,'336.28万人次','count','8月'),('august_passengers_yoy',5.15,'5.15%','percent','8月同比'),('passenger_load_factor',94.79,'94.79%','percent','8月'),('passenger_load_factor_yoy',0.92,'0.92%','percent','原文写同比百分比，不替换为百分点'),('overall_load_factor',79.01,'79.01%','percent','8月'),('overall_load_factor_yoy',0.80,'0.80%','percent','原文同比'),('ytd_passengers',23962800,'2396.28万人次','count','年累计'),('ytd_passengers_yoy',11.53,'11.53%','percent','年累计同比'),('new_aircraft',2,'2架','count','本月新增'),('fleet_count',140,'140架','count','8月末')],
241:[('terminated_disposal_stake',2.5,'2.50%','percent','终止方案，仍持有')],
242:[('haitou_transfer_stake',96.28,'96.28%','percent','海投公司拟转让'),('duty_free_transfer_stake',23,'23%','percent','免税集团拟转让'),('prospective_indirect_stake',44.95,'44.95%','percent','格力预计间接持珠免'),('paid_consideration',1.655e9,'16.55亿元','CNY','投捷已支付'),('released_guarantee',1.381e9,'13.81亿元','CNY','已解除担保'),('pending_guarantee',263e6,'2.63亿元','CNY','未完成解除变更登记')],
256:[('zinc_inventory_change',1675,'1675吨','tonne','增加'),('copper_inventory_change',6325,'6325吨','tonne','增加'),('tin_inventory_change',-230,'230吨','tonne','减少'),('aluminium_inventory_change',-250,'250吨','tonne','减少'),('nickel_inventory_change',4248,'4248吨','tonne','增加'),('lead_inventory_change',1325,'1325吨','tonne','增加')],
277:[('passenger_capacity_yoy',5.17,'5.17%','percent','8月可用座公里'),('passenger_turnover_yoy',6.69,'6.69%','percent','8月客运人公里'),('passenger_load_factor',89.61,'89.61%','percent','8月'),('load_factor_change',1.27,'1.27个百分点','percentage_point','同比'),('cargo_turnover_yoy',3.61,'3.61%','percent','8月货邮载运吨公里')],
287:[('model_count',5,'五款','count','本次系列产品')],
291:[('passenger_capacity_yoy',5.17,'5.17%','percent','8月'),('passenger_turnover_yoy',6.69,'6.69%','percent','8月'),('passenger_load_factor',89.61,'89.61%','percent','8月'),('load_factor_change',1.27,'1.27个百分点','percentage_point','同比'),('cargo_turnover_yoy',3.61,'3.61%','percent','8月'),('added_aircraft',2,'引进2架','count','本月'),('retired_aircraft',2,'退出2架','count','本月'),('fleet_count',833,'833架','count','8月末')],
295:[('credit_commitment_limit',54e6,'不超过5400万元','CNY','承诺上限'),('loan_term_limit',36,'不超过36个月','month','期限上限'),('buyback_budget_lower',30e6,'不低于3000万元','CNY','原回购方案下限'),('buyback_budget_upper',60e6,'不超过6000万元','CNY','原回购方案上限'),('buyback_price_limit',16,'不超过16元/股','CNY/share','回购最高价')],
299:[('solar_new_installations',72.07,'72.07GW','GW','2026H1行业'),('solar_installations_yoy',-66.04,'66.04%','percent','2026H1同比')],301:[('disaster_recovery_budget',30e6,'3000万元','CNY','安排中央预算内投资')],
304:[('trading_halt_limit',3,'不超过3个交易日','trading_session','9月16日起续停上限')],
307:[('abnormal_trading_window',3,'3个交易日','trading_session','连续窗口'),('downward_deviation_threshold',20,'超过20%','percent','收盘跌幅偏离值累计阈值')],
313:[('goods_exports',43.81e9,'438.1亿美元','USD','8月')],316:[('goods_imports',70.67e9,'706.7亿美元','USD','8月')],
317:[('goods_trade_deficit',26.86e9,'268.6亿美元','USD','8月逆差正量'),('consensus_trade_deficit',32e9,'320亿美元','USD','市场预期逆差正量')],
314:[('executed_buyback_shares',1152500,'115.25万股','count','截至9月15日累计'),('executed_buyback_share_ratio',1.007,'1.007%','percent','总股本占比'),('executed_buyback_price_lower',24.56,'24.56元/股','CNY/share','已成交区间下端'),('executed_buyback_price_upper',27.96,'27.96元/股','CNY/share','已成交区间上端'),('executed_buyback_amount',31593800,'3159.38万元','CNY','累计已支付'),('plan_budget_lower',30e6,'不低于人民币3000万元','CNY','原方案下限'),('plan_budget_upper',50e6,'不超过人民币5000万元','CNY','原方案上限'),('plan_price_limit',39.41,'不超过人民币39.41元/股','CNY/share','原方案上限')],
319:[('stock_price_daily_limit',10,'10%','percent','观察股价涨停非融资金额')],
327:[('agent_matrix_count',6,'6大','count','累计矩阵'),('core_scenario_lower',170,'170余个','count','累计核心场景'),('agent_count_lower',500,'500余个','count','累计上线'),('skill_count_lower',10000,'1万余项','count','累计技能'),('content_component_lower',16000,'1.6万余个','count','累计内容组件')],
333:[('contract_sales_amount',18.5e9,'约人民币185.0亿元','CNY','8月约数'),('contract_sales_area',481000,'约48.1万平方米','square_metre','8月约数'),('contract_sales_yoy',40.2,'40.2%','percent','金额同比'),('contract_sales_area_yoy',-10.8,'10.8%','percent','面积同比')],
338:[('planned_aircraft_deliveries',11,'11架','count','2026年计划额外接收'),('prospective_fleet_lower',100,'超过100架','count','接收后机队严格下界')],
358:[('planned_project_investment',250e6,'2.5亿元','CNY','拟投资'),('construction_period',28,'28个月','month','建设期'),('projected_annual_net_profit',51650000,'5165万元','CNY','改造后年平均预测'),('project_return',20.66,'20.66%','percent','项目预估收益率')],
369:[('august_coal_output',44100000,'4410万吨','tonne','8月'),('coal_output_yoy',0.7,'0.7%','percent','产量同比'),('august_coal_sales',55900000,'5590万吨','tonne','8月'),('coal_sales_yoy',0.7,'0.7%','percent','煤销量同比'),('august_oil_sales',108000,'10.8万吨','tonne','8月'),('oil_sales_yoy',272.4,'272.4%','percent','8月同比'),('ytd_oil_sales',699000,'69.9万吨','tonne','累计'),('ytd_oil_sales_yoy',353.9,'353.9%','percent','累计同比')],
372:[('indicative_transfer_price',57.3,'57.3元/股','CNY/share','初步转让价'),('reference_close',63.75,'63.75元/股','CNY/share','9月15日收盘'),('price_to_close_ratio',89.88,'89.88%','percent','转让价为收盘价比例'),('quoting_institution_count',28,'28家','count','报价机构'),('lockup_period',6,'6个月','month','受让后不得转让')],
379:[('annual_agricultural_orders',13.5e9,'135亿单','count','过去一年'),('three_year_sales_growth_lower',90,'超90%','percent','近三年累计增长'),('annual_video_count',493e6,'4.93亿条','count','过去一年'),('livestream_hours',53310000,'5331万小时','hour','过去一年')],
382:[('inflation_contribution_lower',0.7,'0.7-0.8个百分点','percentage_point','燃料冲击贡献范围下端'),('inflation_contribution_upper',0.8,'0.7-0.8个百分点','percentage_point','燃料冲击贡献范围上端')],
396:[('buyback_amount',100600000,'1.006亿港元','HKD','9月15日'),('buyback_shares',229000,'22.9万股','count','9月15日')],
407:[('fragmentation_gdp_scenario',-6.9,'6.9%','percent','碎片化为自由贸易区的情景')],408:[('geopolitical_bloc_gdp_scenario',-5.1,'5.1%','percent','地缘集团情景'),('reform_gdp_scenario',2.9,'2.9%','percent','改革扩展情景')],
419:[('ytd_new_contracts',478.79e9,'4,787.9亿元','CNY','1至8月总额'),('ytd_overseas_contracts',41.02e9,'410.2亿元','CNY','其中海外子集')],430:[('auction_proceeds',34e12,'34万亿印尼盾','IDR','已筹集')],
431:[('fraud_exposure',26950000,'2695万元','CNY','涉案付款额，非已确认净损失')],
432:[('x86_shipments',286000,'28.6万台','count','2026Q2'),('x86_shipments_yoy',45.6,'45.6%','percent','Q2出货同比'),('x86_revenue',8.26e9,'82.6亿美元','USD','Q2'),('x86_revenue_yoy',96,'96%','percent','Q2收入同比')],
441:[('gas_exports',1.64e9,'16.4亿立方米','cubic_metre','1至8月原文值'),('gas_exports_yoy',-0.5,'0.5%','percent','同比下降')],454:[('oil_exports',14.7e6,'1470万吨','tonne','1至8月'),('oil_exports_yoy',-8,'8%','percent','同比下降')],
474:[('approved_airport_investment',13e9,'130亿欧元','EUR','已批准计划')],
510:[('fund_commitment',1.12e9,'11.2亿元','CNY','拟认缴'),('fund_commitment_share',19.4175,'19.4175%','percent','基金认缴比例'),('parent_shareholder_shares',1.02e9,'10.2亿股','count','瑞庭持宁德A股'),('parent_shareholder_ratio',22.04,'22.04%','percent','宁德总股本占比')],
527:[('court_ordered_return_stake',15,'15%','percent','判决待执行')],553:[('client_assets',13.41e12,'13.41万亿美元','USD','8月末客户总资产'),('client_assets_yoy',19,'19%','percent','同比'),('core_net_new_assets',64.8e9,'648亿美元','USD','8月流量非总资产'),('core_net_new_assets_yoy',46,'46%','percent','同比')],
559:[('schneider_target_price',350,'350欧元','EUR/share','施耐德目标'),('vertiv_target_price',368,'368美元','USD/share','维谛目标'),('eaton_target_price',534,'534美元','USD/share','伊顿目标')],
567:[('wind_capacity_lower',1.7,'超过1.7吉瓦','GW','风能规模非投资额')],572:[('fx_reserves',350e9,'3500亿欧元','EUR','储备存量'),('fx_reserves_change',-100e6,'1亿欧元','EUR','减少')],
570:[('destroyed_small_vessels',2,'两艘','count','美国官员称被摧毁')],
578:[('airport_count',4,'四大机场','count','计划覆盖')],602:[('planned_job_cuts',200,'200个职位','count','咨询业务再裁')],604:[('planned_job_cut_share',4,'约占咨询业务员工总数的4%','percent','拟议约数')],
609:[('airport_count',5,'五座','count','供货覆盖'),('fuel_blend_lower',30,'30%-50%','percent','混合比例下端'),('fuel_blend_upper',50,'30%-50%','percent','混合比例上端')],
610:[('stopped_field_count',3,'三个油田','count','按本来源口径，不回填两油田一泵站')],627:[('oil_short_term_price_change',0.7,'0.7美元','USD/barrel','两油短线变动，不当作日内百分比')],
646:[('cpi_yoy',15.39,'15.39%','percent','8月实际'),('consensus_cpi_yoy',15.7,'15.7%','percent','市场预期')],658:[('official_poverty_rate',10.2,'10.2%','percent','2025年官方口径')],660:[('supplemental_poverty_rate',13.1,'13.1%','percent','2025年补充口径')],
664:[('policy_rate',14.75,'14.75%','percent','决定后'),('policy_rate_change',-100,'100个基点','basis_point','下调')],685:[('oil_and_products_imports',16.69e9,'166.9亿美元','USD','8月')],687:[('total_funding_envelope',4e9,'40亿美元','USD','总资金'),('atc_funding_subset',1.5e9,'15亿美元','USD','将拨付子集')],
701:[('investment_commitments',500e9,'五千亿','unknown_currency','货币未报告，资本承诺非实际到账')],
722:[('disputed_stake',15,'15%','percent','拟上诉判决所涉股份')],
724:[('single_plan_monthly_price',2.99,'2.99美元','USD/month','单项套餐起价'),('personal_bundle_monthly_price',7.99,'7.99美元','USD/month','个人组合'),('creator_business_bundle_monthly_price',14.99,'14.99美元','USD/month','创作者企业组合')],
738:[('planned_investment_growth_lower',30,'30%-40%','percent','计划增幅范围下端'),('planned_investment_growth_upper',40,'30%-40%','percent','计划增幅范围上端')],
751:[('cpi_yoy',1.5,'1.5%','percent','8月实际'),('consensus_cpi_yoy',1.6,'1.6%','percent','同比预期'),('cpi_mom',0.7,'0.7%','percent','8月实际'),('consensus_cpi_mom',0.8,'0.8%','percent','环比预期')],
779:[('delivered_crude_premium',8,'每桶8美元','USD/barrel','印度到港相对布伦特溢价')],
784:[('h1_copper_exports',1720000,'172万吨','tonne','2026H1'),('copper_exports_growth',4.5,'4.5%','percent','H1增长，原文未明示比较期间')],
796:[('current_delivered_premium',8,'约为8美元','USD/barrel','相对布伦特当前约数'),('august_delivered_premium',1,'约1美元','USD/barrel','8月约数')],
798:[('energy_fund_size',10e6,'1000万美元','USD','新设立基金')],806:[('gdp_growth_forecast_2026',0.4,'0.4%','percent','2026预测')],807:[('gdp_growth_forecast_q3',0.1,'0.1%','percent','第三季度预测')],
818:[('hicp_forecast_2026',2.3,'2.3%','percent','2026新版'),('old_hicp_forecast_2026',2.5,'2.5%','percent','6月预测2026'),('hicp_forecast_2027',1.9,'1.9%','percent','2027新版'),('old_hicp_forecast_2027',1.7,'1.7%','percent','2027旧版'),('hicp_forecast_2028',1.6,'1.6%','percent','2028新版'),('old_hicp_forecast_2028',1.7,'1.7%','percent','2028旧版')],
819:[('gdp_forecast_2027',0.9,'0.9%','percent','2027维持'),('gdp_forecast_2028',1.2,'1.2%','percent','2028维持')],
829:[('bundle_service_count',5,'五项','count','拟推出')],838:[('project_review_target',12,'12个月','month','审查目标期限')],840:[('orbital_mission_sequence_start',14,'第14次','count','任务序号，非14次均执行轨道任务')],
845:[('reported_airstrike_count',52,'52次','count','胡塞称过去24小时')],849:[('pce_forecast_revision',0.5,'0.5个百分点','percentage_point','2027Q1预测上修幅度')],
854:[('proposed_sale_value',2.8e9,'28亿美元','USD','未批准军售'),('mk84_count',20000,'2万枚MK-84','count','拟售MK84'),('blu117_count',20000,'2万枚BLU-117','count','拟售BLU117'),('bomb_weight_pounds',2000,'2000磅','pound','单枚炸弹级别非总重'),('bomb_weight_kg',907,'907公斤','kg','单枚约合')],
858:[('reported_airstrike_count',52,'52次','count','胡塞称过去24小时')],
874:[('soybean_export_forecast',8320000,'832万吨','tonne','9月新版预测'),('prior_soybean_export_forecast',7740000,'774万吨','tonne','上周预测')],
902:[('priced_bond_amount',5e9,'50亿美元','USD','定价规模'),('bond_term',5,'5年','year','期限'),('bond_coupon',4.875,'4.875%','percent','票面利率')],
935:[('gdp_forecast',2.7,'2.7%','percent','2026新版'),('old_gdp_forecast',2.5,'2.5%','percent','2026旧版')],
943:[('quarterly_dividend_per_share',0.98,'98美分','USD/share','新版季度股息'),('previous_quarterly_dividend',0.91,'91美分','USD/share','旧版季度股息')],
944:[('september_hold_probability',7.6,'7.6%','percent','9月累计不变'),('september_25bp_probability',92.4,'92.4%','percent','9月累计25bp'),('october_hold_probability',4,'4%','percent','10月累计不变'),('october_25bp_probability',52,'52%','percent','10月累计25bp'),('october_50bp_probability',44,'44%','percent','10月累计50bp')],
952:[('satellite_count',9,'9颗','count','本次'),('launch_sequence',4,'第4次','count','火箭飞行次数')],
960:[('gdp_forecast_2026',-1.4,'下降1.4%','percent','2026新版'),('old_gdp_forecast_2026',-2.7,'下降2.7%','percent','6月版本'),('gdp_forecast_2027',4.3,'增长4.3%','percent','2027新版'),('old_gdp_forecast_2027',6.5,'增长6.5%','percent','2027旧版'),('gdp_forecast_2028',4.3,'增长4.3%','percent','2028预测')],
979:[('crude_imports_yoy',3.6,'3.6%','percent','8月量同比'),('thermal_coal_imports_yoy',-13.6,'13.6%','percent','8月同比'),('thermal_coal_imports',9092000,'909.2万吨','tonne','8月'),('lng_imports_yoy',-6.8,'6.8%','percent','8月同比'),('lng_imports',4990000,'499万吨','tonne','8月')],
981:[('exports_china_yoy',20.6,'20.6%','percent','8月对华'),('exports_asia_yoy',21.4,'21.4%','percent','8月对亚洲'),('exports_us_yoy',24.9,'24.9%','percent','8月对美国'),('exports_eu_yoy',11,'11%','percent','8月对欧盟')],
1010:[('implemented_us_tariff_rate',50,'50%','percent','美国对百余类加拿大商品已生效，非加方税率')],1024:[('impeachment_review_deadline',2,'两个立法工作日','legislative_workday','程序审议期限')],
1028:[('planned_investment',900e6,'约9亿欧元','EUR','计划约数')],
1032:[('registered_capital_new',404e6,'4.04亿元','CNY','工商注册资本新版'),('registered_capital_old',364e6,'3.64亿元','CNY','旧版非现金到账')],
1036:[('total_new_home_sales_area',6688000,'668.8万平方米','square_metre','1至8月'),('total_area_yoy',1.6,'1.6%','percent','同比'),('residential_area',4895000,'489.5万平方米','square_metre','住宅子集'),('residential_yoy',12.5,'12.5%','percent','同比'),('office_area',323000,'32.3万平方米','square_metre','办公子集'),('office_yoy',-26.3,'26.3%','percent','同比'),('commercial_area',432000,'43.2万平方米','square_metre','商业子集'),('commercial_yoy',18.4,'18.4%','percent','同比')],
1059:[('august_trade_deficit',1.1056e12,'1.1056万亿日元','JPY','8月历史逆差正量')],
1086:[('overseas_sales_guidance_2026',1800000,'180万辆','count','比亚迪管理层2026指引'),('overseas_sales_guidance_2027',2500000,'250万辆','count','比亚迪管理层2027指引'),('overseas_unit_profit_guidance',20000,'约2万元人民币','CNY/vehicle','管理层2026每车平均纯利目标')],
1095:[('august_nev_exports',526000,'52.6万辆','count','8月'),('nev_exports_mom',-5,'5%','percent','8月环比'),('nev_exports_yoy',130,'1.3倍','percent','同比增长1.3倍等于130%'),('ytd_nev_exports',3435000,'343.5万辆','count','1至8月'),('ytd_nev_exports_yoy',120,'1.2倍','percent','累计同比增长120%')],
1102:[('lithium_spot_midpoint',128600,'128600元/吨','CNY/tonne','MMLC电池级早盘'),('lithium_spot_price_change',-2750,'下跌2750元/吨','CNY/tonne','较昨日')],
1105:[('rail_fixed_asset_investment',511.8e9,'5118亿元','CNY','1至8月已完成'),('rail_investment_yoy',1.5,'1.5%','percent','同比')],
1137:[('reported_deaths',3,'三人死亡','count','截至消息发布')],1138:[('funding_amount',100e6,'约1亿美元','USD','本轮融资约数'),('post_money_valuation',3e9,'接近30亿美元','USD','投后估值近值非精确金额')],
1153:[('court_ordered_compensation',44.6e9,'约446亿韩元','KRW','判赔非已收回')],1156:[('missing_crew_count',2,'2人失踪','count','仍失踪')]
}


def apply(s):
    reset,discard,add,m,cat,exclude=s.REPAIR_HELPERS
    event,_,_=s.SWEEP_HELPERS

    def number(c,metric,value,raw,unit,label,comparison=None):
        # Bounds and unspecified currencies cannot be silently exact numbers.
        bound=bool(re.search(r'突破|不超过|不低于|超过|超\d|逾|余|接近|上方|升破|以上',raw))
        supported=unit in ('percent','percentage_point','basis_point','count','ratio','index_point','calendar_day') or len(unit)==3 and unit.isupper() or '/' in unit and len(unit.split('/')[0])==3
        if bound or not supported or unit=='unknown_currency':
            cat(c,metric,raw,label)
            s.GAPS.append(dict(source_index=c['source_index'],kind='reviewed_quantity_representation',metric=metric,
                raw_value_text=raw,numeric_value=value,actual_unit=unit,period_or_role=label,
                qualifier='source_bound_or_approximation' if bound else None,
                reason='原文边界/实物单位/期间完整保留，不伪装为精确数值或另一种计量单位。'))
            return
        kwargs={}
        if len(unit)==3 and unit.isupper():code='currency';kwargs['currency']=unit
        elif '/' in unit:code='currency_per_unit';kwargs['currency'],kwargs['denominator']=unit.split('/',1)
        else:code=unit
        vt='count' if code=='count' and value>=0 else 'absolute_change' if code in ('basis_point','percentage_point') or value<0 or 'change' in metric else 'relative_change' if metric.endswith(('_yoy','_mom')) else 'share' if any(x in metric for x in ['share','probability','ratio','load_factor','utilization']) else 'level'
        m(c,metric,value,raw,code,label=label,vt=vt,comparison=comparison,
          qualifier='approximately' if '约' in raw or raw.startswith('近') else None,**kwargs)

    s.SWEEP_NUMBER=number

    for i,(actor,sub,metric,unit,vt) in STATS.items():
        reset(i,'全量partial复核：统计快讯本期、预期、前值和修订前值按角色提取。')
        q=s.body(i);c=event(i,actor,sub,'R',q)
        # These reviewed sources use a space before the first statistical value.
        head,values=q.split(' ',1)
        hits=list(re.finditer(r'-?[\d,.]+(?:万|亿)?(?:%|人|欧元|日元)',values))
        assert hits,(i,q)
        actual=hits[0]
        for j,h in enumerate(hits):
            raw=h.group();val=float(re.match(r'-?[\d,.]+',raw).group().replace(',',''))*(1e8 if '亿' in raw else 1e4 if '万' in raw else 1)
            prefix=values[:h.start()]
            old_revision='前值由' in prefix and j<len(hits)-1 and '修正为' not in prefix
            if j==0:role='actual';label=head+'；本期'
            elif old_revision:role=None;label=head+'；前值原公布，已被修订'
            elif '修正为' in prefix:role='prior_period';label=head+'；修订后前值'
            elif '前值' in prefix:role='explicit_other_reference' if '终值' in head else 'prior_period';label=head+'；原文前值'+('（终值快讯，初值/前期未明示）' if '终值' in head else '')
            else:role='consensus';label=head+'；预期'
            number(c,'original_prior_'+metric if old_revision else metric,val,raw,unit,label,role)
            c['measurements'][-1]['value_type']=vt
        s.PARTIAL_SWEEP_AUDIT.append(dict(source_index=i,decision='typed_statistical_release',review_note='全文短讯已核对；保留实际/预期/前值/原前值角色，终值的未明示前值不冒充前月。'))

    for i,(bank,company,currency) in TARGET_PRICES.items():
        reset(i,'全量partial复核：目标价调整已发生，前后价格与研究对象明确。')
        c=event(i,bank,'target_price_revision','R',f'{bank}调整{company}股票目标价；不是实际市价或拟议调整')
        s.REVIEWED_CATALOG[company]='organization';c['participants'].append((company,'object'))
        values=re.findall(r'[\d,.]+(?:美元|欧元)',s.body(i));assert len(values)==2
        for raw,role,label in [(values[0],'explicit_other_reference','调整前'),(values[1],'actual','调整后')]:
            number(c,'target_price',float(re.match(r'[\d,.]+',raw).group().replace(',','')),raw,currency+'/share',label,role)
        direction='increase' if float(re.match(r'[\d,.]+',values[1]).group())>float(re.match(r'[\d,.]+',values[0]).group()) else 'decrease'
        c['effects']=[s.ef('valuation',direction,subject=company,reason='只表示该机构目标估值的调整方向。')]
        s.PARTIAL_SWEEP_AUDIT.append(dict(source_index=i,decision='target_price_revision_complete',review_note=c['scope']))

    for i,items in QUOTES.items():
        reset(i,'全量partial复核：每种商品独立报价，严格区分阈值、日内百分比和绝对金额。')
        q=s.body(i)
        for actor,price,change,sign in items:
            c=event(i,actor,'commodity_price_measurement','R',actor+'；'+q)
            s.REVIEWED_CATALOG[actor]='product'
            unit='CNY/tonne' if i==1045 else 'USD/gallon' if i==630 else 'USD/troy_ounce' if any(x in actor for x in ['金','银']) else 'USD/barrel'
            bound=i in [693,993,1123] or i==266 and '黄金' in actor
            if bound:
                hit=re.search(r'(?:失守|站上|跌破|突破)'+re.escape(price)+r'美元/[^，；。]+',q)
                cat(c,'price_threshold',hit.group() if hit else price,'穿越阈值，非精确报价')
            else:number(c,'commodity_price',float(price),price,unit,'源文当前/收盘报价')
            if change:
                bounded=i==62 or (i in [266,1072,1081] and ((i==266 and '白银' in actor) or i==1072 or (i==1081 and actor=='WTI原油')))
                if bounded:cat(c,'commodity_price_change_bound',('均涨超' if i==62 else '跌超' if sign<0 else '涨超')+change,'日内变动严格界限')
                else:number(c,'commodity_price_change',sign*float(change[:-1]),change,'percent','日内/结算相对变化')
            c['effects']=[s.ef('commodity_pricing','increase' if sign>0 else 'decrease',reason='直接对应所述商品的报价变化，非其他资产回报。')]
        if i in {279,871,894,1097,1123}:
            changes={279:[(0,2,'2.00美元','日内')],871:[(0,3.07,'3.07美元','结算')],894:[(0,4.44,'4.44美元','10月轻质原油结算'),(1,3.07,'3.07美元','11月布伦特结算')],1097:[(1,1,'1.00美元','白银日内')],1123:[(0,50,'超50美元','一个半小时内严格下界')]}
            for k,v,raw,label in changes[i]:number(s.SWEEP_EVENTS[i][k],'absolute_quote_change',v,raw,'USD/troy_ounce' if i in (1097,1123) else 'USD/barrel',label)
        s.PARTIAL_SWEEP_AUDIT.append(dict(source_index=i,decision='separate_commodity_quotes',review_note='逐品种核验价位、方向、变化窗口及阈值；未将历史日期或品种代码当测量。'))

    for i in [224,496,861,1008,862]:
        reset(i,'全量partial复核：贵金属与原油各合约分开，早晚盘/收盘时点分别保留。')
        q=s.body(i)
        pattern=r'(上海黄金交易所黄金T\+D|上海黄金交易所白银T\+D|沪金主力合约|沪银主力合约|SC原油主力合约)(.*?)(?=上海黄金交易所|沪银主力合约|SC原油主力合约|$)'
        for h in re.finditer(pattern,q,re.S):
            actor,segment=h.group(1),h.group();c=event(i,actor,'commodity_price_measurement','R',segment,q=segment);s.REVIEWED_CATALOG[actor]='product'
            price=re.search(r'报([\d.]+)元/(克|千克|桶)',segment);change=re.search(r'(下跌|上涨|收涨)([\d.]+)%',segment)
            assert price and change,(i,segment)
            number(c,'commodity_price',float(price[1]),price.group()[1:],'CNY/'+{'克':'gram','千克':'kg','桶':'barrel'}[price[2]],'源文盘次和时点')
            number(c,'commodity_price_change',float(change[2])*(-1 if change[1]=='下跌' else 1),change[2]+'%','percent','源文相对变化')
            c['effects']=[s.ef('commodity_pricing','decrease' if change[1]=='下跌' else 'increase')]
        s.PARTIAL_SWEEP_AUDIT.append(dict(source_index=i,decision='separate_session_quotes',review_note='贵金属及原油并列值独立，盘次保持来源时间。'))

    for i in [175,571,1006,1133]:
        reset(i,'全量partial复核：行情分组逐品种保留，涨超/跌近不冒充精确百分比。')
        q=s.body(i);groups=list(re.finditer(r'([^，。；：]+?)(跌近|跌超|涨近|涨超)(\d+)%',q))
        for h in groups:
            names=h[1].replace('涨幅方面，','').replace('跌幅方面，','')
            for actor in names.split('、'):
                if actor.startswith(('夜盘','早盘','午盘')):continue
                c=event(i,actor,'commodity_price_measurement','R',actor+'主力合约'+h[2]+h[3]+'%；非精确收益率',q=h.group())
                s.REVIEWED_CATALOG[actor]='product';cat(c,'price_change_bound',h[2]+h[3]+'%','主力合约，超为严格界限、近为近似')
                c['effects']=[s.ef('commodity_pricing','decrease' if '跌' in h[2] else 'increase')]
        s.PARTIAL_SWEEP_AUDIT.append(dict(source_index=i,decision='grouped_quotes_reviewed',review_note='每组并列品种逐项分开，保留幅度限定词。'))

    for i,metric in [(920,'crude_inventory_change'),(921,'gasoline_inventory_change'),(922,'distillate_inventory_change'),(923,'heating_oil_inventory_change'),(924,'crude_import_change'),(925,'product_import_rate_change'),(927,'cushing_inventory_change')]:
        reset(i,'全量partial复核：API周度变化有正负，本期/预期/前值分离，实物单位不伪装计数。')
        q=s.body(i);c=event(i,'API','commodity_supply_update' if i in (924,925) else 'commodity_inventory_update','R',q+'；数值为周度变化，不是库存或进口存量')
        spans=list(re.finditer(r'-?[\d.]+万桶(?:/日)?',q))
        for j,h in enumerate(spans):
            role='actual' if j==0 else 'prior_period' if '前值' in q[:h.start()] else 'consensus'
            number(c,metric+'_'+role,float(re.match(r'-?[\d.]+',h.group()).group())*1e4,h.group(),'barrel_per_day' if '/日' in h.group() else 'barrel','截至9月11日当周；'+role)
        s.PARTIAL_SWEEP_AUDIT.append(dict(source_index=i,decision='api_signed_changes',review_note=c['scope']))

    for i,entries in DATA.items():
        if i not in s.SWEEP_EVENTS:continue
        for metric,value,raw,unit,label in entries:
            # This flash omits the box-office currency; do not infer CNY.
            if i==27:unit='unknown_currency'
            number(s.SWEEP_EVENTS[i][0],metric,value,raw,unit,label)

    # Literal specifications, timing, denials and genuine ambiguity are not
    # missing measurements; retain their categorical meaning explicitly.
    for i,metric,raw,label in [
        (111,'previous_forecast','此前的预测为今年不会政策变动','此前预测'),
        (207,'process_comparison','2nm制程打造的移动SoC，对比前代3nm方案','制程技术规格'),
        (241,'termination_status','交易方案相应终止','实际终止'),
        (291,'capacity_unit_unspecified','客运运力投入313.1亿','原文未给计量单位'),
        (291,'turnover_unit_unspecified','旅客周转量280.59亿','原文未给计量单位'),
        (291,'cargo_unit_unspecified','货邮周转量3.74亿','原文未给计量单位'),
        (577,'product_specification','512GB DDR5','产品规格'),
        (577,'mass_production_plan','预计512GB RDIMM将在2027年下半年进入大规模量产','未来量产'),
        (784,'market_mix_change','铜销售占比较2025年水平翻倍','销售占比不是出口量'),
        (879,'ambiguous_growth_guidance','增长15%至10%左右','端点倒置按原文，禁止自动修正'),
        (1086,'investment_rating','“买入”评级','大和评级，不冒作公司评级'),
        (1153,'reference_exchange_rate','1美元约合1371韩元','仅赔偿币种换算背景')]:
        if i in s.SWEEP_EVENTS:cat(s.SWEEP_EVENTS[i][0],metric,raw,label)

    # A complete quotation can still lack a critical contextual referent.
    s.SWEEP_PENDING[588]='原文“这一做法”所指行动缺失；保留未改变选举立场的否认，不猜测外交承认行动。'
    s.REVIEWED_COMPLETE.discard(588)
