"""Reviewed recall repairs for the frozen Jin10 sample; no external enrichment.

Rows are source-specific annotations, not entity-guessing regular expressions.
Long articles remain partial unless all material clauses were annotated.
"""
import re
from copy import deepcopy

# index | exact entity mention | registered subtype | verb | mode | scope
# P planned; V attributed expectation; D denial; R reported; O ongoing.
ROWS = '''
7|欧洲央行员工委员会|coverage_update|requests_leadership_clarification|R|员工要求澄清高层去留；不是行长离任
11|Metlen|coverage_update|warns_supply_diversion_risk|V|新增镓供应可能流向海外的风险判断
13|欧洲央行|coverage_update|warns_valuation_correction_risk|V|副行长对AI估值回调的风险提示
18|亚航|credit_facility|seeks_loan_amendment|P|申请修改既有贷款和质押收入分配，仍需债权人批准
22|富时罗素|coverage_update|reports_client_index_weight_queries|R|客户询问AI气候足迹与指数权重；未决定调权
23|欧洲央行|coverage_update|warns_valuation_correction_risk|V|副行长警告AI估值敞口和重新定价风险
40|三星电子|production_plan|plans_dual_process_production|P|据报道拟同时采用内部代工和台积电工艺生产HBM基础芯片
43|菲律宾|debt_issuance|issues_bonds_and_rejects_other_bids|R|2036续发债发行与2030债拒标，分别保存金额及利率
44|日本|spending_program|considers_defence_budget_increase|P|市场消息称考虑提高国防开支占GDP比率
51|丹麦军方|conflict_outbreak|reports_near_miss_incident|R|丹麦军方声称俄舰照明弹险些击中直升机；拟召见大使另为外交回应
52|埃克森美孚|coverage_update|forecasts_supply_disruption_duration|V|高管判断中东LNG中断是短期现象
60|阿曼液化天然气公司|coverage_update|forecasts_crisis_resolution|V|高管预测霍尔木兹危机很快结束，未当成已恢复供应
66|英国央行|asset_runoff_program|plans_bond_sale_reform|P|媒体称拟停止出售20年和30年期国债；非已结束全部缩表
68|上海并购基金三期|investment_program|starts_fund_operations|R|基金备案并开始运作，首关规模与累计投资分开
80|金十数据|coverage_update|reports_rate_pricing_and_yields|R|国债收益率及市场加息概率；不是央行决定
83|阿曼液化天然气公司|coverage_update|assesses_supply_demand_counterfactual|V|未分配供应与需求降幅的条件判断
94|日本|coverage_update|rejects_deficit_bond_tax_cut_financing|D|财务大臣否认用赤字融资债券支持减税
95|日本|coverage_update|plans_budget_review|P|财务大臣提出审查支出和收入以保持市场信誉
97|日本|coverage_update|plans_non_tax_revenue_increase|P|财务大臣提出增加非税收入以筹资
98|日本|coverage_update|forecasts_tax_revenue_upside|V|财务大臣预计税收显著超预期，无金额
108|欧洲投资银行|investment_program|invests|R|投资芬兰Steady Energy Oy；准股权结构可转换为股份
112|乌克兰|technology_failure|reports_interceptor_test_failure|R|匿名消息称无人机试验控制困难和坠毁，不认证所有型号失效
116|乌克兰|conflict_outbreak|reports_port_attack|R|州长称敖德萨港口设施遭夜袭
117|Kistos Holdings|production_plan|reaffirms_production_guidance|V|全年产量指引维持可实现
118|日本|coverage_update|plans_budget_request_review|P|财务大臣将审查下一财政年度预算申请
121|路透|recommendation_publication|publishes_mortgage_rate_survey|V|调查的2026至2028抵押贷款利率预测及旧预测
127|苏美达|order_measurement|discloses_order_backlog|R|船舶在手订单、交付排期及新签船型订单
137|比亚迪|capacity_measurement|discloses_installed_fleet|R|辅助驾驶车型保有量是存量，不是当期销量
150|正弘置业|acquisition|acquires_land|R|竞得郑州住宅用地，成交额与楼面价独立
171|法国电力公司|labour_dispute|withdraws_from_power_auction_due_to_strike|R|罢工导致不参加当日电力拍卖
187|韩国央行|policy_assessment|assesses_fx_financial_conditions|V|委员认为韩元走强减少宽松程度，不是加息决定
193|韩国央行|forward_guidance|conditions_future_hikes_on_borrowing_costs|V|匿名委员要求评估企业借贷成本后再决定加息
203|NLNG|supply_disruption|reports_continuing_force_majeure|O|2022年以来不可抗力状态持续
206|自然资源部|rule_adoption|publishes_land_use_guidance|R|三部门允许探索组合供地管理，保留条件限制
208|自然资源部|rule_adoption|adopts_transitional_land_use_support|R|旅游存量用地过渡期政策及审批条件
215|NLNG|capacity_plan|plans_production_line_start|P|目标2027年底前启动第7条液化天然气生产线
218|科威特|price_contract|raises_official_oil_price|R|10月对亚洲官方原油售价上调
223|农业农村部|production_plan|publishes_crop_production_plan|P|2030种植业生产能力和供给规划，非产能已经提升
227|科威特|price_contract|sets_official_oil_prices|R|10月亚洲原油官方价相对阿曼迪拜基准贴水，不是绝对价格
229|摩根士丹利|recommendation_publication|revises_rate_forecast|V|预测美联储9月和12月各加息25bp，非政策已实施
233|沙特|commodity_supply_update|reports_uranium_ore_discovery|R|含铀矿石资源发现不等于纯铀量或当前供应增加
236|夏普|order_contract|opens_server_orders|R|接受鸿海生产AI服务器的日本国内订单，不是已完成交付
240|俄罗斯|coverage_update|relocates_meeting_for_security|R|消息称因无人机风险迁移外交政策会议地点
244|日本|diplomatic_agreement|signs_currency_swap_agreement|R|财务大臣称与马来西亚达成货币互换协议
245|日本|tax_base_revision|plans_time_limited_food_tax_relief|P|拟立法将食品销售税减免限定两年
247|日本|coverage_update|targets_debt_ratio_reduction|P|预算过程中审查收入支出并争取降低债务GDP比率
249|日本|coverage_update|plans_debt_issuance_control|P|通过初步及补充预算控制新债发行
250|日本|coverage_update|declines_to_confirm_budget_report|D|财务大臣称不了解3.5%国防预算报道
253|日本|coverage_update|plans_debt_issuance_control|P|控制政府新债发行并考虑市场信誉
255|日本|coverage_update|plans_tax_cut_funding_arrangements|P|将说明消费税下调的资金弥补安排
261|市场监管总局|rule_adoption|issues_platform_compliance_directions|R|两部门行政指导酒店平台竞争合规，非违法判决
265|工业和信息化部|rule_adoption|consults_on_battery_recycling_standards|P|征求意见稿拟2030年标准体系，非已施行
270|吉利|unit_reorganization|reorganizes_battery_businesses|O|内部整理电池企业；未来注入上市公司以盈利为条件
284|印尼商品交易监管机构|market_entry|plans_exchange_trading_start|P|拟1月4日首个交易日，首批锡镍铁，不猜年份
305|穆迪分析|recommendation_publication|warns_rate_hike_policy_error|V|经济学家对加息错误及就业反馈风险的有归因意见
308|乌克兰|conflict_outbreak|reports_infrastructure_attacks|R|总统声称俄罗斯继续攻击能源物流基础设施
309|乌克兰|conflict_outbreak|claims_attacks_on_russian_facilities|R|总统声称炼油厂无人机设施等遭打击，战果未独立认证
310|江南新材|technology_milestone|deploys_thermal_management_products|R|散热片已用于AI服务器液冷等领域
311|英伟达|product_launch|plans_product_launch|P|据称2027上半年推出RTX60，需求和零售价为预测
312|常山药业|permit_grant|obtains_drug_registration|R|肝素钠注射液取得摩尔多瓦注册，非新增销售收入
315|利比亚|production_plan|plans_gas_production_increase|P|未来3至5年天然气日产量目标
318|印度警方|enforcement_investigation|investigates|R|将谷歌列入虚假Gmail炸弹威胁案件调查
320|国铁青藏集团公司|activity_release|reports_rail_passenger_and_freight_volumes|R|累计客货量及今年暑运同比需分开
323|中欧陆家嘴国际金融研究院|recommendation_publication|publishes_financial_centre_ranking|R|发布评价指数，排名和得分不是资本流量
324|乌克兰|ceasefire_agreement|proposes_energy_ceasefire|P|单方面愿意达成能源停火；无双方协议或停火事实
328|世卫组织|public_health_emergency|assesses_epidemic_extent|R|专家判断疫情严重并分布广泛
330|垣信卫星|technology_milestone|launches_satellites|R|10颗组网卫星入轨，总数增至248颗
334|利比亚|production_plan|plans_gas_production_increase|P|未来3至5年目标，针对已发现资源
337|欧洲央行|policy_assessment|assesses_bond_supply_and_inflation|V|委员解释长端收益率上涨原因
341|迪拜航空|product_launch|plans_cabin_upgrade|P|9月推出商务舱和行李空间改进计划
342|世卫组织|public_health_emergency|assesses_epidemic_peak_uncertainty|V|专家称不能确认已过疫情高峰
346|欧洲央行|forward_guidance|signals_rate_hike_support|V|管委认为通胀前景支持加息，非正式利率决定
350|国家标准委|rule_adoption|reports_standard_development|R|牵头制定标准与新提案、技术职务分开
355|欧洲央行|coverage_update|assesses_french_funding_conditions|V|委员称法国债务发行筹资无困难，不认证拍卖数字
356|印度|activity_release|reports_exports|R|4至8月对美出口及目的地排名
361|印度消费者监管机构|enforcement_investigation|investigates_warranty_terms|R|据文件调查苹果软件保修收费
362|苹果|coverage_update|defends_warranty_terms|R|公司称无保修软件条款属行业惯例
368|中源协和|enforcement_investigation|receives_regulatory_warning|R|公司和人员收到警示函；合同解除退款为另项进展
371|ZEW|activity_release|publishes_sentiment_survey|R|投资者信心与现况指数、预期和前值分开
374|纳指ETF广发|trading_halt|schedules_trading_halt|P|次日开市停牌至10:30，赎回不暂停
381|英国|permit_grant|recognizes_carbon_credit_scheme|R|贸易官员称承认印度碳信用交易计划
383|中国人民银行上海总部|activity_release|publishes_regional_credit_data|R|上海贷款存款增量、同比多增少增和部门分项
387|乌克兰议会|executive_departure|approves_prosecutor_dismissal|R|批准解除总检察长职务
388|中国南方航空|capacity_measurement|reports_passenger_capacity|R|客运运力同比总量及国内国际地区分项，内部方向相反
393|Electroflow Technologies|equity_issuance|plans_fundraising|P|A轮拟融资和扩大LFP正极材料产量；非已融资
394|中证指数有限公司|product_launch|launches_equity_index|R|三家机构联合发布A股绿色收入指数
400|印度|trade_agreement|forecasts_trade_agreement|P|贸易秘书预计年底前与欧盟签协议
401|印度|trade_agreement|forecasts_trade_agreement_effectiveness|P|与新西兰贸易协议预计十月生效
405|荷兰合作银行|recommendation_publication|publishes_carry_trade_view|V|瑞郎取代日元融资货币的条件观点，非实际汇率变化
410|阿曼|logistics_disruption|reports_tanker_evacuation|R|23名船员撤离仍2人失踪
411|印度|trade_agreement|targets_trade_agreement|P|希望年底与加拿大达成协议
423|华为|partnership_agreement|revises_partnership|R|官方公布问界合作调整，知情人士说明资源安排
428|金十数据|price_measurement|reports_memory_price_changes|R|资源与成品价格、需求缩量和传导差异分别保留
434|财通福鑫定开混合|trading_halt|schedules_trading_halt|P|次日开盘停牌至10:30
435|纳指ETF国泰|trading_halt|schedules_trading_halt|P|次日开市停牌至10:30
436|荷兰|logistics_disruption|warns_possible_road_closure|V|火灾可能导致高速公路关闭
447|Waystar|divestiture|explores_sale|P|报道公司探索包括出售在内选项；股价涨幅只作背景
452|乌克兰|logistics_disruption|reports_locomotive_losses|R|外长称超500台机车毁损并求援
455|波兰政府|tax_rate_setting|proposes_windfall_tax|P|重提超额利润税需议会总统程序，未施行
457|美国运通|coverage_update|discloses_credit_quality|R|八月坏账率和逾期率是不同质量指标
458|凯雷集团|recommendation_publication|publishes_rate_outlook|V|CEO不认为接近加息，是机构管理层观点
462|德国|coverage_update|plans_fuel_price_proposal|P|燃料价格提案拟很快出台，未给措施细节
471|英国|rule_adoption|plans_donor_residency_rules|P|拟加强政治捐赠者居留条件
472|风华高科|coverage_update|responds_to_product_relabelling_rumour|R|公司回应MLCC贴牌传闻并说明自产研发能力
477|维多能源集团|coverage_update|reports_payment_to_convicted_trader|R|消息称向已定罪交易员支付款项，不推断行贿或会计性质
479|乌克兰|performance_demonstration|tests_interceptor|R|总统称成功击中无人机，控制细节仍待完善
486|美的集团|coverage_update|plans_business_expansion_and_localization|P|管理层表示下半年布局机器人新能源及本地运营
488|Blykalla|partnership_agreement|partners|R|与微软合作AI驱动核许可流程
493|Salesforce|partnership_agreement|integrates_partner_models|P|与英伟达将模型和计算技术引入Missionforce
494|Salesforce|product_launch|plans_customer_release|P|2026年10月向部分客户提供模型
506|以色列军方|conflict_outbreak|claims_rocket_site_destruction|R|声称摧毁黎巴嫩火箭井及32枚火箭，战果归因
507|美团|remediation_program|commits_to_platform_compliance|P|回应行政指导承诺守法，不视作已经完成整改
509|裕信银行|coverage_update|seeks_counterparty_leadership_changes|P|匿名消息称希望德商高层离任及监事席位调整，非已离任
514|ADP|employment_release|publishes_employment_data|R|截至8月29日四周平均每周新增私人岗位
520|富国银行|coverage_update|reports_stable_default_trend|R|CFO未见违约趋势变化，不推断实际违约率为零
529|富国银行|earnings_guidance|raises_loan_growth_outlook|V|CFO预计年度贷款增长优于此前指引，非已实现
535|ADNOC|supply_contract|agrees_oil_purchase|R|匿名人士称同意采购折价伊拉克原油，非全部装运
545|华瓷股份|coverage_update|clarifies_validation_and_supply_status|R|粉体小量验证未批量供货，业务收入占比和其它传闻分开
546|美联储|technology_failure|reports_monitoring_database_outage|R|报道8月监测数据库故障超24小时及议员担忧
548|瑞尔特|sales_measurement|reports_sales_decline|R|公司称主业受房地产影响销量减少；股价表现单列背景
549|富国银行|cost_guidance|reaffirms_expense_guidance|V|2026财年支出指引不变
556|VIX|volatility_measurement|decreases|R|波动率指数当期回落，非股价单次涨跌
557|意大利|transport_restriction|extends_border_restriction|R|与西班牙申根自由边境措施再暂停15天
558|刚果民主共和国|coverage_update|forms_minerals_agreement_team|R|成立推进对美矿产协议团队，非协议已执行
563|四川省人民政府|partnership_agreement|signs_agreement|R|与中国移动签署AI等领域战略合作协议
569|甲骨文|supply_contract|plans_power_supply|P|项目将向为阿比林设施供电的ERCOT电网送电；项目指代有限
583|凯雷集团|recommendation_publication|assesses_rate_hike_pressure|V|Jason Thomas称美联储加息25bp承受压力，非决定
586|英国政府|diplomatic_agreement|upgrades_diplomatic_relations|R|与委内瑞拉提升外交关系
589|联邦快递|supply_contract|contracts_sustainable_fuel|R|与五个美国机场达成可持续燃油交易，非已消耗
594|凯雷集团|recommendation_publication|forecasts_ai_slowdown|V|Jason Thomas判断AI放缓更可能
601|Origin Bancorp|listing|plans_listing_transfer|P|股票拟转移至得州证券交易所
607|哈萨克斯坦|facility_suspension|schedules_field_maintenance|P|油气田9月7日至10月1日维修及预期减产，报道晚于起始日
608|联邦快递|sustainability_commitment|sets_alternative_fuel_target|P|2030年前替代燃油占比目标，非当前用量
614|加拿大|tax_base_revision|expands_deduction_eligibility|R|总理说明约三分之二资产符合优惠资格
617|华为|coverage_update|states_continued_control_responsibility|V|预计继续领导引望，不等于新增收购或减持
621|美光科技|performance_demonstration|demonstrates_memory_module|R|股票开盘摘要内512GB DDR5 RDIMM演示及未来量产
622|台州海事局|transport_restriction|imposes_navigation_exclusion|P|9月16日0至8时火箭残骸海域禁航
625|沙特|supply_disruption|cancels_oil_cargoes|R|三名贸易人士称9月部分欧洲客户货物取消，非全部出口停止
631|印度|price_contract|sets_merchant_payment_fees|R|UPI个人转账免费，超门槛商户费率和上限分开
632|印度|price_contract|sets_merchant_payment_fees|R|数字商户超门槛交易费用，非所有UPI交易收费
634|加拿大|tax_base_revision|estimates_tax_relief_cost|P|五年企业减税财政成本，非企业实际支出
638|OpenAI|coverage_update|endorses_safety_assessment_proposal|R|明确支持众议院安全评估提案，非规则已通过
640|OpenAI|coverage_update|endorses_external_safety_assessment|R|支持两党外部模型评估提案，企业表态与拟监管分开
641|富国银行|earnings_guidance|signals_loan_growth_outlook|V|股价报道中CFO贷款增长展望，价格非原因认证
649|基辅|conflict_outbreak|reports_attack_casualties|R|市长通报伤亡，保留来源归因
651|基辅|conflict_outbreak|reports_facility_damage|R|官员称24小时7处设施损坏
653|Meta Platforms|cost_guidance|forecasts_chip_cost_savings|V|自研芯片相对英伟达方案预期节省成本和能源，非已实现
662|阿根廷司法部门|lawsuit_filing|files_charges|R|对福克兰群岛石油公司高管指控，非已定罪
663|美国食品药品监督管理局|rule_adoption|launches_accelerated_application_pilot|R|加速IND试点开始受理申请，非具体药物获批
669|阿联酋航空公司|coverage_update|discloses_fuel_hedges|R|披露航空燃油和裂解价差套保
671|阿联酋航空公司|coverage_update|discloses_hedge_mix_and_fare_constraints|R|一半头寸保护一半开放，控制票价上涨及成本判断
673|阿联酋航空公司|pricing_review|assesses_fare_constraints|V|不能上调票价的客流顾虑，不认定已降价
680|美国参议院|coverage_update|explores_diesel_export_ban|P|领袖愿意探讨出口禁令；保留更正措辞，非已禁运
682|甲骨文|product_launch|launches|R|发布Java27并加强后量子密码学支持
683|思科|partnership_agreement|expands_agreement|R|与英伟达扩大Splunk智能体AI合作
688|美国|coverage_update|states_ai_model_review_position|R|财长称政府处于AI模型审查前沿并强调企业可自停
691|美国|coverage_update|reports_ai_cybersecurity_coordination|R|财长称AI和网络安全协调已持续六个月
696|美国|coverage_update|sets_deficit_ratio_objective|P|财长强调3%财政赤字目标，不是实际赤字率
697|美国|coverage_update|conditions_debt_repayment|V|达到3%赤字GDP比率才可开始还债的条件判断
698|美国|coverage_update|assesses_tariff_refund_fiscal_effect|V|财长反事实判断关税退款与财政紧缩，非已收紧
699|美国联邦航空管理局|investment_program|revises_modernization_cost_estimate|P|第一阶段空管现代化成本估计高于此前
700|欧洲央行|coverage_update|reports_market_hike_probability|V|市场下调10月加息概率至50%，央行为涉及机构不是发布者
702|俄罗斯|fx_measurement|discloses_real_effective_fx_change|R|卢布8月实际有效汇率环比下降
704|美国|coverage_update|claims_auction_success|R|财长自评两次债券拍卖成功，不认证需求强弱
706|美国|coverage_update|signals_fiscal_consolidation|V|财长称财政整固即将到来，未给新预算措施
710|沙特|logistics_disruption|suspends_oil_loading|R|航运人士称延布装船暂停，不能扩为所有沙特港口
713|美国众议院|coverage_update|signals_payment_timing_constraints|V|议长称5000美元支票发放需要时间，非批准或支付
725|Meta Platforms|price_contract|maintains_free_core_services|R|应用与MetaAI核心体验继续免费，非全部服务免费
728|Meta Platforms|product_launch|plans_expanded_subscription_features|P|Meta One更高使用额度及表达功能
733|汇丰银行|coverage_update|reassesses_loss_provision_release|R|释放中东损失准备金更谨慎，非已经转回
734|英国|rule_adoption|plans_flexible_work_rights|P|拟加强灵活工作权利
739|美国司法部长|coverage_update|signals_restrained_ai_enforcement|V|据报道倾向克制执法反对以起诉监管AI，非全面豁免
742|美国|spending_program|reviews_payment_proposal|P|财政部审查5000美元支票提案，非已通过
759|美国|coverage_update|claims_buyback_success|R|财长自评债券回购成功，非客观交易结果
769|美国|spending_program|develops_payment_funding_offsets|P|财长称支票资金抵消方案推进中
771|嘉能可|coverage_update|alleges_forged_documents|R|公司指控Radiant World发票合同伪造，未认证法律判决
776|美国|fx_policy_action|reports_fx_intervention|R|财长称日元干预使用名义金额并获收益，未填绝对规模
783|美国|fx_policy_action|reports_policy_support_intervention|R|财长称财政部以名义金额支持日本政策
785|波音|order_contract|negotiates_aircraft_order|P|接近敲定150架订单，非已签署或交付
786|美国|control_rights_change|reports_asset_takeover|R|财长称接管委内瑞拉资产，未给范围数值
801|美国众议员|coverage_update|files_impeachment_resolution|R|提出弹劾国防部长决议，非已罢免或定罪
804|法国|coverage_update|considers_ecb_leadership_bargain|P|匿名消息称考虑支持诺特换取首席经济学家职位，未任命
812|波兰财政部|activity_release|estimates_budget_deficit|V|8月底财政赤字估计不是新发债金额
816|伊朗|conflict_outbreak|claims_military_damage|R|外长声称摧毁美军基地飞机，战果未验证
817|通用汽车|demand_guidance|forecasts_ev_market_stability|V|CFO预计2027电动车市场相对平稳，非公司收入指引
821|美国共和党|coverage_update|files_impeachment_resolution|R|提出弹劾国防部长，指控与程序不等于裁决
823|SpaceX|technology_milestone|prepares_launch|P|猎鹰9号已竖立准备任务，未宣称发射成功
831|亚马逊|product_launch|bundles_streaming_services|R|Prime Video五服务组合，保留所有平台参与者
834|特朗普政府|order_contract|plans_arms_sale|P|匿名官员称拟对以28亿美元军售，未批准交付
837|美联储|liquidity_operation|conducts_reverse_repo|R|固定利率逆回购金额和对手方数量，非政策利率变动
841|美国参议员|coverage_update|advocates_binding_ai_rules|V|桑德斯主张约束性规则替代自愿标准，非已立法
847|乌克兰|executive_departure|dismisses_prosecutor|R|总统签署解除总检察长职务法令
851|美国国会预算办公室|cost_measurement|estimates_war_cost|R|战争前五个月损失估计，非未来军费预算
863|英伟达|coverage_update|opposes_new_ai_safety_rules|V|CEO主张不需新法律监管，不是撤销规则
872|塞内加尔|credit_facility|seeks_aid_program|P|与IMF重申推进新援助计划，尚未达成
877|星链V3|capacity_plan|plans_constellation_deployment|P|本月开始部署及最终带宽目标，不将最终100倍当已实现
878|肯尼迪中心|facility_suspension|approves_building_closure|R|董事会同意安全停用，翻新依赖法院裁决
881|德国|order_contract|negotiates_missile_procurement|P|战斧采购细节仍需敲定
889|美国政府|spending_program|redirects_military_aid|R|从欧洲中东调整援助至中南美洲，非援助总额等量增加
893|美军中央司令部|transport_restriction|redirects_merchant_ships|R|截至9月15日迫使103艘商船改道，来源为军方
891|沙特民防部门|coverage_update|lifts_local_danger_warning|R|海米斯穆谢特危险警告解除，不等于区域冲突结束
898|OpenAI|coverage_update|conditions_ai_development_slowdown|V|CFO表示必要时会放慢前沿AI发展
901|美国|coverage_update|forecasts_war_resolution|V|副总统同意中选后结束战争的观点，非停战事实
903|美国|coverage_update|assesses_shipping_and_war_outlook|V|副总统给出航运恢复评估和战争预期，维持归因
904|英伟达|coverage_update|opposes_new_ai_safety_rules|V|CEO反对新增AI安全法律并主张安全速度可兼得
905|特朗普政府|lawsuit_filing|appeals_ruling|R|就加州汽车排放规则裁决上诉，非已胜诉
907|OpenAI|coverage_update|endorses_biodata_bills|R|支持三项生物数据法案，非已立法
916|美国|coverage_update|criticizes_prospective_rate_hike|V|总统经济顾问称加息将是错误，非美联储决定
918|美国|rule_adoption|announces_visa_restrictions|R|国务卿宣布南非签证限制新政策
928|美国众议院|coverage_update|rejects_impeachment_motion|R|否决弹劾动议，非新司法判决
941|委内瑞拉|diplomatic_agreement|upgrades_diplomatic_relations|R|与英国一致提升至大使级
948|Meta Platforms|product_launch|plans_smart_glasses_release|P|据报道今年秋季拟发布无摄像头Luna眼镜
957|东方空间（山东）科技有限公司|technology_milestone|launches_satellites|R|8颗组网加1颗试验卫星成功入轨及载荷纪录
963|美国众议院|coverage_update|rejects_impeachment_motion|R|232对147否决弹劾动议，非认定指控真假
1002|国家医保局|rule_adoption|publishes_reimbursement_catalogue_plan|R|制定统一医保目录工作方案已印发，目录实施仍为未来
1005|联合国|coverage_update|reports_humanitarian_recovery_obstacles|R|官员估计遗体掩埋和发掘阻碍，保留不精确人数和时限，非独立核实
1013|Meta|product_launch|introduces_parental_supervision|R|亚太THREADS新增青少年家长监督功能
1015|央行|policy_assessment|assesses_financing_conditions|V|行长署名文章评估融资由供给转需求约束及杠杆风险
1031|国家能源局|partnership_agreement|signs_cooperation_plan|R|与IEA签署三年合作计划，非只是例行会见
1039|Instinct|equity_issuance|negotiates_fundraising|P|融资目标与拟估值分开，交易未定
1040|日本|executive_replacement|plans_cabinet_reshuffle|P|首相宣布周四改组，非已完成
1041|睿碳号|research_facility_creation|starts_demonstration_project|P|今天上午拟开工，2027投产是计划
1043|科技部|research_program|proposes_research_infrastructure_support|P|部长提出AI科研、经费和基础设施支持，未给已拨款金额
1044|Instinct|equity_issuance|negotiates_fundraising|P|新轮拟融资估值、既往融资与用户数分别列示
1053|禾丰股份|production_plan|forecasts_livestock_target_outperformance|V|全年出栏目标预计超额，上半年实绩分开
1054|特朗普政府|order_contract|plans_arms_sale|P|拟军售上限金额和不精确炸弹数，尚未交付
1062|去哪儿旅行|order_measurement|reports_holiday_bookings|R|搜索环比和预订环比是不同指标，不等于收入
1064|天眼查|activity_release|reports_company_registrations|R|工业大模型企业存量及年内新增，非上市公司数
1068|平陆运河|factory_opening|opens_navigation|R|运河正式通航；用设施启用最接近表示，非工厂生产
1083|新奥聚变|research_facility_creation|starts_research_facility_construction|R|项目开工与2027调试2030目标分开
1094|香港|coverage_update|publishes_five_year_plan|R|首个五年规划及施政报告发布，不把目标当事实
1108|霍尔木兹海峡|activity_release|reports_shipping_count|R|航运数据商品船通行量仍为个位数，无精确数
1118|香港|coverage_update|sets_five_year_plan_objectives|P|六大规划目标不是已实现成果
1120|香港|research_program|plans_aircraft_research_participation|P|将参与国产飞机研究检验，不要求立即交易意义
1134|理想汽车|partnership_agreement|changes_battery_supply_and_investment|R|股价文章内增资欣旺达、自研电池和小米换供应商，需多动作拆分
1139|印度央行|fx_policy_action|reportedly_sells_dollars|R|交易员推测干预，非已确认央行操作
1141|香港|research_program|plans_ai_infrastructure_development|P|规划沙岭数据园区及AI法律配套，非已经建成
1154|香港迪士尼乐园|capacity_plan|plans_park_expansion|P|漫威园区及皮克斯体验规划，非已开业
'''

ROWS += '''
239|俄对外情报局|coverage_update|denies_airport_incident_involvement_evidence|D|俄方转述北约情报评估无俄参与证据；不认证调查结论
267|美元兑日元|fx_measurement|increases|R|USD/JPY突破155且日内上涨0.44%，是报价轴变化
418|丹麦|conflict_outbreak|reports_near_miss_and_diplomatic_protest|R|丹麦称俄舰照明弹危险接近直升机并召见大使，不等于宣战
765|爱沙尼亚|executive_appointment|appoints_defence_minister|R|任命新防长及前任辞职背景，不是公司人事
929|联合国安理会|coverage_update|reports_escalation_and_shipping_risk|R|联合国通报曼德海峡战事升级及条件性全球影响
1110|现货黄金|commodity_price_measurement|increases|R|触及4330美元每盎司，日内上涨0.86%
1148|SPDR Gold Trust|coverage_update|reports_fund_holdings|R|基金黄金持仓存量与日变动，非金价或企业库存
92|欧洲央行员工委员会|coverage_update|requests_leadership_clarification|R|员工对高层去留及改革连续性的要求，非行长离任
168|基辅|conflict_outbreak|reports_attack_injuries|R|市长通报七人受伤两人重伤，不是泛泛口头表态
189|沙特民防部门|coverage_update|issues_local_danger_warning|R|海米斯穆谢特和艾卜哈危险预警
198|沙特民防部门|coverage_update|lifts_local_danger_warning|R|两地区预警解除，不推断战争结束
216|台积电|coverage_update|states_conservative_ai_development_strategy|R|技术开发中AI使用的公司策略，不推断停止研发
300|国家外汇管理局|activity_release|publishes_cross_border_flow_assessment|R|外汇收支统计解读，不是纯汇率行情
370|沙特民防部门|coverage_update|activates_early_warning|R|塔伊夫麦加吉达启动预警
377|欧洲央行|policy_assessment|assesses_bond_supply_and_inflation|V|穆兰关于长债收益率归因与法国发债无困难的观点
380|沙特民防部门|coverage_update|lifts_local_danger_warning|R|麦加塔伊夫吉达危险解除
399|塞内加尔|partnership_agreement|signs_exploration_memorandum|R|与埃尼签备忘录评估五个海上区块，非已开发产油
438|波兰|coverage_update|strengthens_border_protection|R|消息称加强对乌克兰边境口岸保护，非关闭口岸
491|上合组织|coverage_update|publishes_digital_cooperation_intentions|R|形成2026至2027合作事项意向清单，非项目全部落实
505|美国白宫国家经济委员会|coverage_update|assesses_ai_antitrust_implications|V|主任认为企业互相警告不构成反垄断问题，非司法豁免
517|富国银行|coverage_update|assesses_economic_activity|V|CFO认为美国经济活动强劲
522|富国银行|coverage_update|assesses_client_caution|V|CFO认为中型市场客户谨慎
523|富国银行|coverage_update|assesses_client_condition|V|CFO评价商业客户基础健康
528|富国银行|coverage_update|forecasts_business_condition|V|CFO预计今年和明年初健康；原文未明确具体指标
582|美国|conflict_outbreak|reports_attack_on_iranian_boats|R|美方称打击军事威胁，伊方称渔船遭袭，归因分开不调和冲突
670|美国|coverage_update|claims_real_wage_and_jobs_growth|R|财长声称实际工资和就业增长，无统计期间幅度
703|美国|coverage_update|assesses_dollar_role_and_volume|R|财长声称美元交易量上升，储备地位评价与汇率涨跌分开
743|摩根士丹利|coverage_update|assesses_capital_market_cycle|V|联席总裁认为并购资本市场周期处于相对早期
745|摩根士丹利|coverage_update|assesses_ai_financing_cycle|V|联席总裁认为AI融资处于早中期
747|摩根士丹利|demand_guidance|assesses_investment_banking_pipeline|V|投行业务项目储备强劲，不等于已实现收入
774|美国|coverage_update|reports_argentina_aid_profit|R|财长称过去援助阿根廷赚数千万美元，不填精确数
792|美国|coverage_update|denies_yield_price_target|D|财长表示不为收益率水平设均衡价格
803|美国|price_measurement|compares_gasoline_prices|R|财长称汽油价格比拜登时期低，非同口径统计认证
822|基辅|coverage_update|issues_air_raid_alert|R|导弹威胁触发空袭警报，非已命中
850|Anthropic|coverage_update|estimates_ai_utilization|V|CEO称全球仅利用5至10%AI，为宣传性估计非客观统计
884|沙特民防部门|coverage_update|issues_local_danger_warning|R|吉赞发布早期预警
885|沙特民防部门|coverage_update|issues_local_danger_warning|R|艾卜哈发布早期预警
886|沙特民防部门|coverage_update|issues_local_danger_warning|R|海米斯穆谢特发布早期预警
888|沙特民防部门|coverage_update|lifts_local_danger_warning|R|吉赞危险已解除
890|沙特民防部门|coverage_update|lifts_local_danger_warning|R|艾卜哈危险已解除
926|美国|production_measurement|publishes_refinery_throughput_change|R|API投产原油量为日流量变化，不是库存存量
986|澳大利亚矿业与能源工会|labour_dispute|plans_worker_rally|P|矿工因岗位薪资问题计划集会，不推断已经停产
990|SK海力士|labour_dispute|approves_wage_agreement|R|工会重新投票通过协议，不推断工资增幅
999|波音|order_contract|confirms_aircraft_order|R|与大韩航空确认103架宽体及单通道订单，非已交付
'''

STATISTICS = {
20:('日本','activity_release','services_activity_growth','percent'),
100:('德国','inflation_release','wholesale_price_growth','percent'),
102:('德国','inflation_release','wholesale_price_growth','percent'),
258:('意大利','activity_release','trade_balance','EUR'),
259:('意大利','activity_release','trade_balance','EUR'),
343:('德国','activity_release','economic_conditions_index','index_point'),
344:('德国','activity_release','economic_sentiment_index','index_point'),
352:('欧元区','activity_release','economic_sentiment_index','index_point'),
359:('欧元区','activity_release','economic_conditions_index','index_point'),
536:('美国','activity_release','manufacturing_index','index_point'),
537:('加拿大','activity_release','wholesale_sales_growth','percent'),
538:('美国','activity_release','manufacturing_new_orders_index','index_point'),
539:('美国','employment_release','manufacturing_employment_index','index_point'),
540:('美国','inflation_release','manufacturing_prices_received_index','index_point'),
754:('美国','debt_issuance','auction_yield','percent'),
755:('美国','debt_issuance','bid_to_cover_ratio','ratio'),
756:('美国','debt_issuance','auction_allocation_share','percent'),
764:('新西兰','commodity_price_measurement','commodity_price_change','percent'),
826:('美国','debt_issuance','auction_allocation_share','percent'),
827:('美国','debt_issuance','auction_yield','percent'),
828:('美国','debt_issuance','bid_to_cover_ratio','ratio'),
955:('新西兰','activity_release','current_account_balance','NZD'),
975:('日本','activity_release','core_machinery_orders_growth','percent'),
976:('日本','activity_release','core_machinery_orders_growth','percent'),
1000:('澳大利亚','activity_release','leading_index_growth','percent'),
}

REGIONS=set('日本 菲律宾 乌克兰 科威特 沙特 印度 利比亚 英国 阿曼 荷兰 意大利 加拿大 美国 法国 哈萨克斯坦 俄罗斯 塞内加尔 伊朗 委内瑞拉 香港 欧元区 德国 新西兰 刚果民主共和国 基辅 霍尔木兹海峡'.split())
GOVERNMENTS=set('丹麦军方 印度警方 自然资源部 农业农村部 市场监管总局 工业和信息化部 印尼商品交易监管机构 国家标准委 印度消费者监管机构 乌克兰议会 以色列军方 四川省人民政府 台州海事局 阿根廷司法部门 美国食品药品监督管理局 美国联邦航空管理局 美国司法部长 美国众议院 波兰财政部 美国国会预算办公室 美国政府 特朗普政府 美军中央司令部 国家医保局 国家能源局 科技部 波兰政府 德国政府 英国政府'.split())
CENTRAL=set('欧洲央行 英国央行 韩国央行 中国人民银行上海总部 美联储 央行 印度央行'.split())

def apply(s):
    reset,discard,add,m,cat,exclude=s.REPAIR_HELPERS
    s.V3_REVIEW={};s.V3_NEW=[]
    def new(i,actor,sub,verb,mode,note,q=None,complete=False):
        if i not in s.V3_REVIEW:
            reset(i,'v3 event-gate recall review: '+note,complete=False)
            s.REVIEWED_COMPLETE.discard(i)
            s.V3_REVIEW[i]={'reason':note,'review_extent':'selected_material_facts','complete':False}
        typ='region' if actor in REGIONS else 'government' if actor in GOVERNMENTS else 'central_bank' if actor in CENTRAL else s.REVIEWED_CATALOG.get(actor,'organization')
        if actor in ['美国众议员','美国参议员']:
            # Institution, not an invented resolved identity for the legislator.
            actor='众议院' if actor=='美国众议员' else '美国';typ='government' if actor=='众议院' else 'region'
        s.REVIEWED_CATALOG[actor]=typ
        c=add(i,sub,actor,verb,q or s.body(i),scope=note,etype=typ,
            status={'P':'planned','O':'ongoing'}.get(mode,'reported'),
            certainty='possible' if mode in ['P','V'] else 'uncertain' if re.search('消息|据报道|据外媒|声称|据路透',q or s.body(i)) else 'confirmed',
            assertion='expectation' if mode=='V' else 'denial' if mode=='D' else 'statement',
            stage='market_expectation' if mode=='V' else 'preannouncement' if mode=='P' else 'formal_announcement')
        if actor=='金十数据':
            c['reporting_anchor']=re.search(r'金十数据\d+月\d+日讯',s.body(i)).group();c['publisher_mention']=actor
        # Preserve source speaker strings without fabricating a person entity.
        lead=re.search(r'([^。\n]{2,42})：',c['quote'])
        if lead and not lead.group(1).startswith('【') and re.search('部长|财长|大臣|委员|参议员|CEO|CFO|总统|高管',lead.group(1)):
            c['participants'].append((lead.group(1),'related'))
        if complete:s.REVIEWED_COMPLETE.add(i);s.V3_REVIEW[i]['complete']=True;s.V3_REVIEW[i]['review_extent']='all_material_facts'
        s.V3_NEW.append(c)
        return c
    s.V3_HELPER=new
    for line in ROWS.strip().splitlines():
        if not line.strip():continue
        i,actor,sub,verb,mode,note=line.split('|',5);i=int(i)
        new(i,actor,sub,verb,mode,note)
    for i,(actor,sub,metric,code) in STATISTICS.items():
        q=s.body(i)
        c=new(i,actor,sub,'publishes_measurement','R',q,complete=True)
        pattern=r'(?<![A-Za-z\d])([-+]?\d+(?:\.\d+)?)(亿(?:欧元|纽元)|%|，|。|$)'
        values=list(re.finditer(pattern,q[q.find(' ')+1:]))
        assert values,(i,q)
        for j,z in enumerate(values):
            # Role comes from the immediately preceding label, never position alone.
            raw=z.group(1)+(z.group(2) if z.group(2).startswith(('亿','%')) else '')
            pos=q.find(raw);prefix=q[max(0,pos-5):pos]
            role='consensus' if '预期' in prefix else 'prior_period' if '前值' in prefix else 'actual'
            value=float(z.group(1))*(1e8 if z.group(2).startswith('亿') else 1)
            m(c,metric,value,raw,'currency' if code in ['EUR','NZD'] else code,currency=code if code in ['EUR','NZD'] else None,
              comparison=role,label=q.split(' ')[0]+'；'+role,vt='relative_change' if metric.endswith('_growth') or i==764 else 'level')
        if i in [100,102]:c['scope']+='；'+('同比' if i==100 else '环比')
    from jin10_20260916_v3_cases import apply as details
    details(s)
