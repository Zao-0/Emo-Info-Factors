"""Human review of six partial examples: coverage is independent of importance."""

CALIBRATION = [
    dict(source_index=48, case='partial_A', priority='retain',
         retention_decision='complete_price_revision', user_judgment='一句话的目标价调整事实清楚，重要性可能高于长篇解释。',
         source_boundary='下调目标价已发生；目标股价不是已实现市价，也不是将来才调整评级。'),
    dict(source_index=33, case='partial_B', priority='retain',
         retention_decision='complete_price_and_rating_revision', user_judgment='目标价及投资倾向变化应完整提取。',
         source_boundary='评级从持有到买入和目标价1220到1400美元是两种变化；不推断股价反应。'),
    dict(source_index=99, case='partial_C', priority='retain',
         retention_decision='complete_statistical_release', user_judgment='原文给出的简明事实足以构成完整信息。',
         source_boundary='本例实际是英国失业金申请数据，并非目标价；保留本期、原前值、修订前值，负前值不能当人数存量。'),
    dict(source_index=63, case='partial_D', priority='low',
         retention_decision='complete_routine_risk_notice', user_judgment='常规风险通报，信息量较小，但原文事实完整。',
         source_boundary='完整提取地震、致命事故、受影响地区暂停工作及等待调查；未报时长、损失不构成抽取遗漏。'),
    dict(source_index=1046, case='partial_E', priority='retain',
         retention_decision='complete_after_market_pricing_extraction', user_judgment='认可原评估：尚未结构化的加息概率等信息需要补齐。',
         source_boundary='92%为联邦基金期货隐含概率，25bp为预期幅度，均不是美联储已作出的决定。'),
    dict(source_index=1087, case='partial_F', priority='retain',
         retention_decision='retain_view_with_unresolved_original_speaker',
         user_judgment='传声筒、内部人士、匿名官员等昵称不决定观点是否可提取；保留内部观点及可能影响市场情绪的沟通意义。',
         reviewer_hypotheses=['市场已经事实上提前加息，联储动作只是追认',
                              '联储的利率动作无法解决美国通胀问题',
                              '表态可能意在影响市场情绪'],
         source_boundary='该句只明确9月加息预期及据称内部认为单次25bp不足；没有市场提前定价证据，不等于所有加息均无效，也不能验证匿名者身份、内部代表性或沟通意图。')
]


def apply(s):
    reset, discard, add, m, cat, exclude = s.REPAIR_HELPERS
    s.REVIEWED_CATALOG.update({'杰富瑞':'organization','贝伦贝格':'organization',
        '麦当劳':'organization','礼来':'organization','和谐黄金':'organization',
        '英国':'region','金十数据':'organization','美联储':'central_bank',
        '联邦基金期货':'product'})

    for i,bank,company,old,new,oldraw,newraw,direction in [
        (48,'杰富瑞','麦当劳',350,325,'350美元','325美元','decrease'),
        (33,'贝伦贝格','礼来',1220,1400,'1,220美元','1,400美元','increase')]:
        reset(i,'用户partial校准：短讯事实可完整；补齐目标价旧值、新值和研究对象，调整本身已发生。')
        c=add(i,'target_price_revision',bank,'revises_target_price',related=(company,),
              scope=f'{bank}已调整{company}股票目标价；分析师估值目标，不是市价变化',
              effects=(s.ef('valuation',direction,subject=company,
                    reason='方向仅针对该机构对所述股票的目标估值调整，不代表成交价格。'),))
        c['participants']=[(bank,'subject'),(company,'object')]
        for value,raw,comparison,label in [
            (new,newraw,'actual','本次调整后的目标价'),
            (old,oldraw,'explicit_other_reference','本次调整前的目标价')]:
            m(c,'target_price',value,raw,'currency_per_unit',currency='USD',denominator='share',
              label=label,comparison=comparison)
        if i==33:
            c=add(i,'rating_upgrade',bank,'upgrades_equity_rating',related=(company,),
                  scope='贝伦贝格已将礼来股票投资评级从持有上调至买入',
                  effects=(s.ef('research_rating','increase',subject=company,
                               reason='原文明示评级上调；仅表示该机构投资倾向。'),))
            c['participants']=[(bank,'subject'),(company,'object')]
            cat(c,'previous_equity_rating','持有')
            cat(c,'new_equity_rating','买入')

    reset(99,'用户partial校准：统计快讯无需额外解释即能完整；本期、修订前值和原前值分开。')
    c=add(99,'employment_release','英国','releases_claimant_count_change',etype='region',
          scope='英国2026年8月失业金申请人数变动及前值修订；原文负前值表明非人数存量')
    m(c,'claimant_count_change',27800,'2.78万人','count',vt='absolute_change',
      label='2026年8月本期人数变动',comparison='actual')
    m(c,'claimant_count_change',-11800,'-1.18万人','count',vt='absolute_change',
      label='前期人数变动，修订后',comparison='prior_period')
    m(c,'original_prior_claimant_count_change',-11000,'-1.1万人','count',vt='absolute_change',
      label='前期人数变动，修订前旧值；不代替修订后比较基准')

    reset(63,'用户partial校准：常规低信息风险通报可完整；不得把未披露损失/持续时间当抽取遗漏。')
    c=add(63,'facility_suspension','和谐黄金','suspends_work_in_affected_mine_area',
          status='ongoing',stage='implementation',
          scope='和谐黄金旗下姆波宁矿受地震影响发生致命事故；仅受影响地区暂停工作、等待调查结果',
          effects=(s.ef('operational_risk','increase',reason='已发生致命事故并暂停受影响区域工作；不外推全矿停产或损失金额。'),))
    cat(c,'incident_cause','受地震影响')
    cat(c,'fatal_incident','旗下姆波宁矿发生一起致命事故')
    cat(c,'work_suspension_scope','受影响地区的工作已暂停')
    cat(c,'investigation_status','等待调查结果')

    def report_view(i,quote,anchor,mention,scope,related=()):
        # The publishing organization reports a view. It is not substituted for
        # the anonymous original speaker or for the policy decision-maker.
        c=add(i,'coverage_update',mention,'reports_attributed_market_view',s.body(i),
              scope=scope,assertion='expectation',certainty='possible',stage='market_expectation')
        c['quote']=quote
        c['actor']='金十数据'
        c['participants']=[(mention,'subject')]+[(n,'related') for n in related]
        c['reporting_anchor']=anchor
        c['publisher_mention']=mention
        return c

    # Preserve the three already reviewed FX clauses, adding the omitted
    # market-pricing dimension without attributing it to LSEG or the Fed.
    s.REPAIR_AUDIT.append(dict(source_index=1046,decision='add_missing_market_pricing',
        reason='用户认可partial原因；补齐25bp/约92%，非实际政策行动。'))
    q='联邦基金期货定价显示，市场预计美联储加息25个基点的概率约为92%'
    c=report_view(1046,q,'金十数据9月16日讯','金十数据',
          '金十数据报道联邦基金期货隐含的美联储加息预期：25bp、概率约92%；原始交易所/数据商未给出',
          related=('联邦基金期货','美联储'))
    m(c,'expected_hike_size',25,'25个基点','basis_point',vt='absolute_change',label='本次决议的市场预期幅度')
    m(c,'market_implied_hike_probability',92,'约为92%','percent',vt='share',qualifier='approximately',
      label='联邦基金期货隐含加息25bp概率，非已宣布结果')
    cat(c,'pricing_basis','联邦基金期货定价显示')
    s.CONTEXT[:]=[x for x in s.CONTEXT if x['source_index']!=1046]
    s.context(1046,'亚洲早盘交易中，亚洲货币兑美元普遍走弱，市场等待美联储晚些时候公布政策决定。',
              'market_summary','总体方向由三个已结构化的币对支持；政策决定尚未发布。')
    s.context(1046,'这将是2023年以来首次加息，投资者还将关注美联储主席沃什的新闻发布会以及最新经济预测。',
              'conditional_historical_and_calendar_context','若预期实现的历史比较，以及后续关注事项，不是已发生加息。')
    s.REVIEWED_SOURCES.add(1046);s.REVIEWED_COMPLETE.add(1046)

    old=discard(1087,'用户partial校准：保留已归因观点；原发言者昵称不解析，媒体仅作为报道行为主体。',
                lambda c:c['actor']=='“美联储传声筒”')
    assert len(old)==1
    c=report_view(1087,old[0]['quote'],s.body(1087).splitlines()[0],'金十',
          '金十整理转述未解析来源“美联储传声筒”的观点：9月势将加息；据称内部几乎没人认为单次25bp足以压低通胀。不是联储正式立场，未验证内部代表性',
          related=('“美联储传声筒”','美联储'))
    cat(c,'attributed_hike_expectation','美联储9月势将加息')
    cat(c,'attributed_single_hike_insufficiency','美联储内部几乎没人认为单次加息25个基点足以压低通胀')
    m(c,'assessed_single_hike_size',25,'25个基点','basis_point',vt='absolute_change',
      label='观点所评估的单次幅度；不能当作实际决定或整个政策路径')
    s.REVIEWED_SOURCES.add(1087);s.REVIEWED_COMPLETE.add(1087)
