"""Second A--F human calibration. Reviewer hypotheses are never source facts."""

CALIBRATION = [
    dict(source_index=892, case='A', priority='low', retention_decision='brief_promotional_view',
         user_judgment='宣传性观点。',
         source_boundary='5%—10%是达里奥在商业活动中的估计，非已验证行业统计；判断仅针对该表态。'),
    dict(source_index=194, case='B', priority='low', retention_decision='weak_conditional_rate_guidance',
         user_judgment='具有比较弱的加息预期管理：未来可能加息，只是不是现在。',
         source_boundary='原文支持一位委员讨论未来加息条件；没有给出本次维持利率的决定或承诺。'),
    dict(source_index=19, case='C', priority='context_required', retention_decision='retain_and_flag_macro_context',
         user_judgment='多年后主动考虑美元主权债，需要综合考虑提高负债率、吸引美元、外汇储备及资金用途。',
         source_boundary='上述是待核查动机/后果，不是源文已披露事实；正在考虑不代表已发行。',
         follow_up_context=['发行用途及财政融资缺口','新增融资还是旧债再融资','金额期限利率及偿债安排',
                            '债务余额/GDP和币种结构','外汇资金归属、用途及官方储备变化']),
    dict(source_index=143, case='D', priority='low', retention_decision='brief_planned_project_aggregate',
         user_judgment='参考价值相对有限。',
         source_boundary='拟签约项目汇总，不是已签约/已交付订单；合同投资及合同额的混合口径不可重复计为两笔。'),
    dict(source_index=787, case='E', priority='retain', retention_decision='separate_policy_claim_and_market_observation',
         user_judgment='实际表现比声明更有说服力；政策沟通与自我辩护兼具，表态突出政策决心。',
         reviewer_hypotheses=['财长可能意在提高继续做空美债的风险、表明作为对手盘的决心',
                              '用户倾向于不能称本次回购非常成功，并怀疑投资者仍在抛售/减持'],
         source_boundary='收益率继续上涨不能单独证明净卖出量或做空仓位增加，也不能证明没有回购时的反事实效果。'),
    dict(source_index=1117, case='F', priority='high', retention_decision='detailed_financial_risk',
         user_judgment='涉案金额接近全年利润，属于相当大的风险提示；优先关注股价/分红，再看内控与追责。',
         reviewer_hypotheses=['若无法全部追回，可能损失相当部分利润','市场和分红预期可能先于内控追责结果反应'],
         source_boundary='2695万元是涉案金额，不是已确认净损失；标题只给相对规模，不得反推去年利润精确值；未披露分红削减。')
]


def apply(s):
    reset, discard, add, m, cat, exclude = s.REPAIR_HELPERS
    s.REVIEWED_CATALOG.update({'韩国央行':'central_bank','越南财政部':'government',
        '越南':'region','美国财政部':'government','Salesforce':'organization','北斗':'technology'})

    reset(892,'用户A校准：AI应用空间表态为宣传性观点，简写；区分历史合作背景和监管意见。')
    c=add(892,'coverage_update','Anthropic','promotes_enterprise_ai_potential',
          related=('达里奥·阿莫代伊','Salesforce'),
          scope='Anthropic CEO达里奥在商业会议谈企业AI潜力；宣传性、低优先级观点')
    cat(c,'speaker_estimate','目前AI技术在经济中的实际价值仅有约5%-10%被利用')
    cat(c,'enterprise_adoption_view','企业对人工智能的应用仍处于早期阶段，需要更多支持才能充分释放AI价值')
    cat(c,'co_speaker_view','贝尼奥夫表示，企业在AI应用过程中存在明显差异，需要进一步帮助客户推进数字化转型')
    c=add(892,'coverage_update','英伟达','expresses_ai_regulation_view',related=('黄仁勋',),
          scope='英伟达CEO黄仁勋主张AI安全由市场力量推动；不是已改变监管政策')
    cat(c,'regulation_view','AI安全应由市场力量推动，不需要新增法律监管')
    cat(c,'risk_management_view','AI企业可以通过控制开发节奏和发布安全模型来管理风险')
    s.context(892,'Salesforce此前已扩大与Anthropic合作，将Claude模型整合进其产品体系。',
              'historical_business_context','原文明示此前合作，不作为本次新签协议。')

    reset(194,'用户B校准：低强度、有条件的未来加息沟通；不是央行利率决定。')
    c=add(194,'forward_guidance','韩国央行','publishes_individual_member_rate_view',etype='central_bank',
          related=('另一位成员',),scope='韩国央行会议纪要披露一位委员对未来加息时机的条件意见；不代表委员会共同承诺',
          status='planned',assertion='expectation',certainty='possible',stage='policymaker_guidance',
          condition='根据通胀和能源供应链的恢复进行调整',
          effects=(s.ef('policy_rate','increase',state='conditional',reason='未来加息仅为委员讨论的条件性可能；无时点或幅度承诺。'),))
    cat(c,'timing_conditions','未来加息的时机需要根据通胀和能源供应链的恢复进行调整')

    reset(19,'用户C校准：保留美元主权债考虑事项，净负债率、储备与用途均待核查。')
    c=add(19,'debt_issuance','越南财政部','considers_dollar_sovereign_issuance',etype='government',
          scope='消息人士称越南财政部考虑自2014年以来首次美元主权债发行',status='planned',
          certainty='uncertain',stage='preannouncement')
    cat(c,'issuance_currency','以美元计价')
    cat(c,'historical_issuance_context','自2014年以来首次')
    # No debt/international-reserve effect: net balances and use of proceeds
    # cannot be inferred from consideration of a gross financing transaction.

    reset(143,'用户D校准：有限参考价值，保留拟签约总量；不伪造峰会为签约企业或已实现订单。')
    c=add(143,'coverage_update','北斗','reports_proposed_project_pipeline',etype='technology',
          scope='北斗规模应用国际峰会披露拟签约项目汇总；仅行业计划信息，无逐项签约/落地确认',
          status='planned',certainty='possible',stage='preannouncement')
    m(c,'proposed_project_count',41,'41个','count',vt='count')
    m(c,'proposed_mixed_contract_and_investment_amount',5.54e9,'55.4亿元','currency',currency='CNY')
    m(c,'proposed_international_project_count',4,'4个','count',vt='count')
    m(c,'proposed_international_mixed_amount',1.45e9,'14.5亿元','currency',currency='CNY')
    cat(c,'aggregate_scope_warning','合同投资及合同额')
    s.context(143,'去年我国北斗时空产业总体产值突破6000亿元、达6290亿元；湖南北斗产业实现产值782亿元，占全国约12%，同比增长28.2%。',
              'historical_industry_context','上年产业规模背景，与本次拟签约金额不相加；低优先级保留原文。')
    s.GAPS.append(dict(source_index=143,kind='taxonomy_fit',reason='未具名签约主体的峰会项目汇总以coverage_update保留，不能将技术主题当投资承诺方。'))

    reset(787,'用户E校准：回购行动、官员成功评价、收益率继续上涨分别保存；不推断做空仓位。')
    c=add(787,'debt_repayment','财政部','recaps_treasury_buyback',etype='government',
          scope='原文回顾美国财政部上周长期国债回购；不推断净债务或净流动性变化',stage='implementation')
    cat(c,'buyback_scale_context','上周进行了一次最大规模的回购')
    c=add(787,'coverage_update','财政部','publishes_attributed_buyback_assessment',etype='government',
          related=('贝森特',),scope='财长在听证会称回购成功；同时保留报道所述回购后收益率上涨，成效未作客观认证')
    cat(c,'official_success_claim','财政部近期对长期美国国债的回购行动取得了成功')
    cat(c,'official_auction_assessment','20年来最成功的两次国债拍卖')
    cat(c,'official_market_performance_claim','一直是发达国家中表现最佳的债券市场')
    m(c,'post_intervention_auction_count',2,'两次拍卖','count',vt='count')
    cat(c,'policy_objective','注入流动性、遏制债券收益率上升')
    cat(c,'reported_market_observation','美国国债收益率仍出现上涨')
    cat(c,'debt_service_pressure','债券收益率上升正推高政府的债务偿还成本')
    s.GAPS.append(dict(source_index=787,kind='taxonomy_fit',reason='非央行的财政部沟通及国债收益率观察不能硬塞入货币政策/成本测量；用归因化类别证据保留，未推断持仓或反事实干预效果。'))

    reset(1117,'用户F校准：重大财务风险；涉案金额、利润规模对比、追偿与追责不确定性分别保留。')
    c=add(1117,'coverage_update','凯撒旅业','discloses_subsidiary_contract_fraud',
          scope='凯撒旅业披露孙公司合同诈骗风险，警方已立案；涉案金额不等于已确认会计净损失')
    m(c,'fraud_case_amount',26950000,'2695万元','currency',currency='CNY')
    cat(c,'headline_profit_scale_comparison','涉案金额接近去年全年利润')
    cat(c,'police_case_status','公安机关已立案侦查')
    c=add(1117,'coverage_update','凯撒旅业','reports_fund_recovery_and_accountability',
          status='ongoing',scope='公司追偿正在进行，能否追回及是否追责第三方尚不确定')
    cat(c,'recovery_progress','公司正在积极追讨相关款项，但目前无法判断款项能否被追回')
    cat(c,'prior_control_process','公司此前也有安排第三方对合作项目方进行背调')
    cat(c,'accountability_condition','后续是否会追责第三方，要看案件进展')
    cat(c,'staff_industry_characterization','合同诈骗案在行业内较为常见')
    s.context(1117,'盘中一度跌超7%，随后跌幅有所收窄，截至9时58分，报3.67元/股，跌幅达3.67%。',
              'observed_trading_context','保持盘中与时点报价区分；没有证据将整段跌幅归因于诈骗事件。')
    s.context(1117,'近期公司股价下跌，或与当前旅游板块整体不景气相关。',
              'source_causal_hypothesis','原文提出的可能原因，不是已证实因果。')
    s.GAPS.append(dict(source_index=1117,kind='taxonomy_fit',reason='RC1缺乏受害方合同诈骗/追偿风险专用子类；coverage_update保留高优先级事实及金额。未借用impairment虚构减值确认，未制造公安机关实体或负面回报通道。'))

    from jin10_20260916_coverage_calibration import apply as apply_coverage
    apply_coverage(s)
    from jin10_20260916_partial_sweep import apply as apply_partial_sweep
    apply_partial_sweep(s)
