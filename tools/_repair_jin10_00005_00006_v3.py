"""Explicit semantic v3 repairs for the hand-reviewed Jin10 jobs 00005/00006."""
import json
from pathlib import Path

from _author_jin10_00005_00006 import WORK, RAW, BYID, p, effect, measure, event, span


def load(job):
    path = WORK / 'candidates' / f'{job}.jsonl'
    return path, [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]


def rewrite_information(row, raw, speakers):
    attrs = [span(raw, 'publisher', raw['publisher'], mention=raw['publisher'], role='publisher')]
    seen = {(raw['publisher'], 'publisher')}
    for mention in speakers:
        key = (mention, 'speaker')
        if key not in seen:
            attrs.append(span(raw, 'body', mention, mention=mention, role='speaker'))
            seen.add(key)
    for ev in row['events']:
        for part in ev['participants']:
            mention = part['mention']
            key = (mention, 'described_subject')
            if part.get('evidence_field') == 'publisher' or mention not in raw['body'] or key in seen:
                continue
            attrs.append(span(raw, 'body', mention, mention=mention, role='described_subject'))
            seen.add(key)
    row['information_review']['attributions'] = attrs


def setrow(rows, index, events, reason, functions, speakers=(), **gaps):
    row = rows[index]
    raw = BYID[row['source_record_id']]
    row['events'] = events
    row['decision'] = 'retain' if events else 'exclude'
    row['reason'] = reason
    row['information_review']['communication_functions'] = functions
    for key in ['unit_gaps', 'taxonomy_fit_gap', 'source_content_gap', 'extraction_gap', 'unresolved_candidates']:
        row.pop(key, None)
    row.update(gaps)
    rewrite_information(row, raw, speakers)


def repair5(rows):
    r = [BYID[x['source_record_id']] for x in rows]
    # Policy speeches and attributed BRICS statements: the speaker's government is the actor.
    rewrite_information(rows[0], r[0], ['习近平'])
    rewrite_information(rows[1], r[1], ['习近平'])
    for i in range(4, 8):
        e = rows[i]['events'][0]
        brics = '金砖+' if i == 4 else '金砖国家'
        e['participants'] = [p('俄罗斯', 'government'), p(brics, 'organization', 'object')]
        rewrite_information(rows[i], r[i], ['普京'])

    b = r[3]['body']
    setrow(rows, 3, [event(
        'logistics_disruption', 'strikes_ukrainian_military_logistics_center',
        '俄罗斯方面称打击了用于军事运输的乌克兰物流中心；原文未确认交付或产量已经下降。', b,
        [p('俄罗斯', 'government'), p('乌克兰物流中心', 'organization', 'object')],
        {'supply_availability': effect('unknown', '乌克兰物流中心', 'actual', '物流中心遭打击涉及供应可用性，但原文未确认运输或交付实际减少。')},
        functions=['fact_update'], assertion='allegation', certainty='uncertain')],
        '保留俄方单方归因的物流节点打击；供给方向保持未知，不把设施遭击自动写成交付下降。',
        ['fact_update'], ['俄罗斯方面'])

    b = r[8]['body']
    setrow(rows, 8, [event(
        'sentiment_report', 'publishes_chancellor_suitability_poll',
        'INSA受托民调显示78%受访德国人认为默茨不适合担任总理，14%认为适合，8%未回答。', b,
        [p('INSA', 'organization'), p('德国', 'region', 'object'), p('默茨', role='object')],
        {'narrative_sentiment': effect('unknown', '德国', 'actual', '当前适任性问题与历史工作认可度不是同一问题，不能据此计算情绪变化方向。')},
        [measure('unsuitable_response_share', '78%', 78, {'code': 'percent'}, 'share', '认为不适合比例'),
         measure('suitable_response_share', '14%', 14, {'code': 'percent'}, 'share', '认为适合比例'),
         measure('nonresponse_share', '8%', 8, {'code': 'percent'}, 'share', '未回答比例'),
         measure('historical_work_approval_strict_lower_bound', '超过30%', '超过30%', {'code': 'category'}, 'categorical', '2025年年中工作表现认可率严格下界；与当前适任性题目不可比')],
        ['fact_update', 'historical_context'])],
        '保留全部民调比例与历史工作认可率背景；不同问题之间不推断下降。',
        ['fact_update', 'historical_context'], ['《图片报》', 'INSA'],
        unit_gaps=['“超过30%”是严格下界且对应不同调查问题，以类别原文保留。'])

    b = r[9]['body']
    setrow(rows, 9, [
        event('coverage_update', 'proposes_ukraine_solution', '克里姆林宫称印度总理莫迪积极提出为乌克兰问题提供解决方案。', b,
              [p('印度', 'government'), p('乌克兰', 'government', 'object')], functions=['public_statement']),
        event('coverage_update', 'welcomes_modi_initiative', '克里姆林宫称俄罗斯总统普京欢迎莫迪提出解决方案的积极态度。', b,
              [p('俄罗斯', 'government'), p('印度', 'government', 'object')], functions=['public_statement'])],
        '拆分印度方面提出方案与俄罗斯方面表示欢迎；不写成双方已达成协议。',
        ['public_statement'], ['克里姆林宫'], taxonomy_fit_gap=['调停方案提议及欢迎回应无精确RC1外交子类。'])

    b = r[11]['body']
    setrow(rows, 11, [event(
        'facility_suspension', 'stops_hospital_generators',
        '加沙卫生部称油料、燃料和备件短缺导致医院内多台发电机停止运转。', b,
        [p('医院', 'organization')],
        {'production': effect('decrease', '医院', 'actual', '多台发电机停止运转直接减少医院现场发电。'),
         'operational_risk': effect('increase', '医院', 'actual', '燃料与备件短缺导致关键发电设备停运。')},
        [measure('stopped_generator_count', '多台', '多台', {'code': 'category'}, 'categorical', '停止运转的发电机数量')],
        ['fact_update'])],
        '保留医院发电机停运及原因；生产下降针对现场发电，未把存量能力写成下降。',
        ['fact_update'], ['加沙卫生部'], unit_gaps=['“多台”没有精确数量，以类别原文保留。'])

    b = r[12]['body']
    setrow(rows, 12, [event(
        'conflict_outbreak', 'attacks_nuclear_plant_fuel_trucks',
        '俄罗斯核能负责人称乌克兰袭击燃料卡车并危及扎波罗热核电站。', b,
        [p('乌克兰', 'government'), p('扎波罗热核电站', 'organization', 'object')],
        {'operational_risk': effect('increase', '扎波罗热核电站', 'actual', '所述袭击直接增加核电站燃料运输与运行风险。'),
         'supply_availability': effect('unknown', '扎波罗热核电站', 'actual', '袭击目标是燃料卡车，但原文未确认柴油交付量实际减少。')},
        functions=['fact_update'], assertion='allegation', certainty='uncertain')],
        '保留俄方归因的袭击与核电站风险；不把袭击者作为风险承受对象，也不虚构燃料短缺。',
        ['fact_update'], ['俄罗斯核能负责人'])

    rewrite_information(rows[13], r[13], ['俄罗斯总统助理'])
    b = r[14]['body']
    setrow(rows, 14, [event(
        'conflict_outbreak', 'reports_two_airstrikes_on_nabatieh',
        '沙特阿拉比亚电视台报道称黎巴嫩南部纳巴蒂耶遭到两次空袭，施袭方未披露。', b,
        [p('纳巴蒂耶', 'region')],
        {'operational_risk': effect('increase', '纳巴蒂耶', 'actual', '两次空袭直接提高受袭地区安全与运营风险。')},
        [measure('reported_airstrike_count', '两次', 2, {'code': 'count'}, 'count', '报道空袭次数')],
        ['fact_update'], assertion='allegation', certainty='uncertain')],
        '保留受袭地区和两次空袭；袭击者未披露，不以媒体或地点冒充施袭者。',
        ['fact_update'], ['沙特阿拉比亚电视台'],
        unresolved_candidates=[{'quote': b, 'reason': '施袭方未披露；事件以明确受影响地区建模。'}])

    b = r[16]['body']
    common_scope = {'description': '曼德海峡过去48小时通航状态及仍对沙特船只生效的海上禁运。'}
    setrow(rows, 16, [
        event('supply_restoration', 'reports_near_normal_non_saudi_transit',
              '也门方面称过去48小时73艘船只通过曼德海峡，除沙特船只外的国际通航基本接近正常。', b,
              [p('曼德海峡', 'region'), p('胡塞武装', 'organization', 'object')],
              {'supply_availability': effect('increase', '曼德海峡', 'actual', '非沙特国际船只通航相对海上禁运前基准达到98.6%，原文称基本接近正常。')},
              [measure('vessel_transit_count', '73艘', 73, {'code': 'count'}, 'count', '过去48小时过境船只', period={'kind': 'unspecified', 'label': '过去48小时'}),
               measure('transit_share_of_pre_embargo_daily_level', '98.6%', 98.6, {'code': 'percent'}, 'share', '相对7月20日海上禁运前日均通航量的比例', period={'kind': 'comparison', 'comparison': 'baseline', 'label': '今年7月20日海上禁运前日均通航量'})],
              ['fact_update'], scope=common_scope),
        event('transport_restriction', 'continues_saudi_vessel_embargo',
              '胡塞武装对沙特船只的海上禁运仍在实施，沙特船只不允许通过曼德海峡。', b,
              [p('胡塞武装', 'organization'), p('曼德海峡', 'region', 'object'), p('沙特船只', role='object')],
              {'trade_barriers': effect('unchanged', '曼德海峡', 'actual', '原文明示沙特船只仍不允许通行，现有限制继续。'),
               'supply_availability': effect('unchanged', '曼德海峡', 'actual', '对沙特船只的通航限制继续，并未随其他国际船只恢复而取消。')},
              functions=['fact_update'], status='ongoing', scope=common_scope)],
        '拆分非沙特国际通航恢复与沙特船只禁运继续，保留48小时数量和相对基准比例。',
        ['fact_update'], ['胡塞武装', '也门方面'])

    b = r[17]['body']
    setrow(rows, 17, [
        event('coverage_update', 'denies_nuclear_nonperformance_or_deviation', '伊朗外交部发言人否认伊朗不履约，并称国际原子能机构未发现核计划偏离和平用途的证据。', b,
              [p('伊朗', 'government'), p('国际原子能机构', 'organization', 'object')], functions=['denial_clarification', 'public_statement'], assertion='denial'),
        event('coverage_update', 'accuses_west_of_pressuring_iaea', '伊朗外交部发言人称国际原子能机构决议被政治化，并指责欧洲三国和美国施压该机构。', b,
              [p('伊朗', 'government'), p('国际原子能机构', 'organization', 'object'), p('美国', 'government', 'object')], functions=['public_statement'], assertion='allegation', certainty='uncertain'),
        event('coverage_update', 'claims_continuing_us_aggression_and_self_defense_right', '伊朗外交部发言人称美国的军事侵略和经济战仍在继续，并主张依据《联合国宪章》第51条自卫。', b,
              [p('伊朗', 'government'), p('美国', 'government', 'object'), p('联合国', 'organization', 'object')], functions=['public_statement'], assertion='allegation', certainty='uncertain'),
        event('coverage_update', 'calls_for_regional_security_mechanism', '伊朗外交部发言人主张地区安全由地区国家保障，并呼吁建立没有外部干涉的地区安全机制。', b,
              [p('伊朗', 'government')], functions=['public_statement', 'expectation_guidance'])],
        '拆分核问题否认、对欧美施压的指控、持续冲突与自卫权主张、地区安全机制倡议。',
        ['denial_clarification', 'public_statement', 'expectation_guidance'], ['巴加埃'],
        taxonomy_fit_gap=['政治化指控、自卫权主张及地区安全机制倡议无精确RC1动作子类；第51条是法律条款标识，不作为数量。'])

    rewrite_information(rows[18], r[18], ['普京'])
    group = 'jin10-20260913-citic-a-share-counterattack-outlook'
    group_reason = '两条均为中信建投同一加息落地后A股反攻判断与相同配置建议；分别保留来源断言。'
    scope = {'description': '中信建投关于未来美联储加息落地后A股反攻可能性及行业配置的同一研报判断。'}
    for i in [19, 23]:
        b = r[i]['body']
        setrow(rows, i, [event(
            'recommendation_publication', 'publishes_conditional_a_share_counterattack_outlook',
            '中信建投认为若未来美联储加息落地，A股或迎来变盘和反攻，并建议均衡配置、灵活调整。', b,
            [p('中信建投', 'organization'), p('A股', 'product', 'object')],
            {'narrative_sentiment': effect('increase', 'A股', 'conditional', '研报对A股后续行情给出有条件的积极判断。')},
            functions=['expectation_guidance', 'promotion_positioning'], assertion='expectation', status='planned', certainty='possible', stage='market_expectation',
            conditions=['未来美联储加息“靴子”落地'], scope=scope, same_action_group=group, same_action_reason=group_reason)],
            '保留有条件的A股展望及通信、电子，银行、保险，油气、煤化工、煤炭、油服和航运港口配置建议。',
            ['expectation_guidance', 'promotion_positioning'], ['中信建投'])

    rewrite_information(rows[20], r[20], ['克里姆林宫发言人'])
    b = r[21]['body']
    setrow(rows, 21, [
        event('share_buyback', 'announces_prior_buyback_plan',
              '三一重工此前计划以4亿元至8亿元回购股份，回购价不超过27.96元/股，用于员工持股计划或股权激励。', b,
              [p('三一重工', 'listed_company')],
              {'liquidity': effect('decrease', '三一重工', 'planned', '若计划继续实施，回购将使用公司现金；原文给出计划区间。')},
              [measure('planned_buyback_amount_lower_bound', '4亿元', 400000000, {'code': 'currency', 'currency': 'CNY'}, 'level', '此前回购计划金额下限'),
               measure('planned_buyback_amount_upper_bound', '8亿元', 800000000, {'code': 'currency', 'currency': 'CNY'}, 'level', '此前回购计划金额上限'),
               measure('planned_buyback_price_inclusive_upper_bound', '不超过27.96元/股', 27.96, {'code': 'currency_per_unit', 'currency': 'CNY', 'denominator': 'share'}, 'level', '此前回购计划单价上限')],
              ['historical_context', 'expectation_guidance'], status='planned', stage='preannouncement', scope={'description': '三一重工此前披露的股份回购计划。'}),
        event('share_buyback', 'executes_first_buyback',
              '三一重工于2026年9月11日首次回购62.39万股，占总股本0.0068%，成交总额1230.87万元。', b,
              [p('三一重工', 'listed_company')],
              {'liquidity': effect('decrease', '三一重工', 'actual', '首次回购实际支付1230.87万元，减少公司现金。')},
              [measure('repurchased_share_count', '62.39万股', 623900, {'code': 'count'}, 'count', '首次实际回购股数'),
               measure('repurchased_share_ratio', '0.0068%', 0.0068, {'code': 'percent'}, 'share', '首次实际回购占总股本比例'),
               measure('execution_price_high', '19.78元/股', 19.78, {'code': 'currency_per_unit', 'currency': 'CNY', 'denominator': 'share'}, 'level', '首次回购最高成交价'),
               measure('execution_price_low', '19.65元/股', 19.65, {'code': 'currency_per_unit', 'currency': 'CNY', 'denominator': 'share'}, 'level', '首次回购最低成交价'),
               measure('actual_transaction_amount', '1230.87万元', 12308700, {'code': 'currency', 'currency': 'CNY'}, 'level', '首次回购交易总金额；不含交易费用')],
              ['fact_update'], status='completed', stage='implementation', valid_from={'precision': 'date', 'value': '2026-09-11'}, scope={'description': '三一重工2026年9月11日首次实施股份回购。'})],
        '拆分历史回购计划与9月11日首次实际执行，防止把计划上下限写成已实现数值。',
        ['fact_update', 'historical_context', 'expectation_guidance'], ['三一重工'])

    b = r[22]['body']
    setrow(rows, 22, [
        event('coverage_update', 'reports_abnormal_share_price_move', '超声电子公告称公司股票连续2个交易日累计涨幅偏离值超过20%，属于异常波动。', b,
              [p('超声电子', 'listed_company')], measurements=[
                  measure('abnormal_move_session_count', '2个交易日', 2, {'code': 'trading_session'}, 'level', '异常波动统计期'),
                  measure('cumulative_price_deviation_strict_lower_bound', '超过20%', '超过20%', {'code': 'category'}, 'categorical', '累计涨幅偏离值严格下界')], functions=['fact_update']),
        event('coverage_update', 'denies_nvidia_certification_supply_and_revenue', '超声电子否认高频板通过英伟达认证，并称目前没有产品供货给英伟达、未产生相应营收。', b,
              [p('超声电子', 'listed_company'), p('英伟达', 'organization', 'object')], functions=['denial_clarification', 'fact_update'], assertion='denial'),
        event('research_program', 'develops_optical_module_pcbs', '超声电子称800G、1.6T光模块配套PCB处于研发跟进阶段，存在不确定性，尚未规模供货。', b,
              [p('超声电子', 'listed_company'), p('800G、1.6T光模块配套PCB', 'product', 'object')],
              {'research_resources': effect('unknown', '超声电子', 'actual', '原文确认研发跟进，但没有研发资源方向比较。')},
              [measure('product_rate_labels', '800G、1.6T', '800G、1.6T', {'code': 'category'}, 'categorical', '产品规格标识，不作为可加总数量')],
              ['fact_update'], status='ongoing', certainty='uncertain'),
        event('coverage_update', 'warns_of_trading_overheating_risk', '超声电子提示近期股价短期涨幅较大、换手率显著高于日常水平，存在交易过热风险。', b,
              [p('超声电子', 'listed_company')], functions=['public_statement', 'expectation_guidance'])],
        '拆分异常价格背景、认证供货与营收否认、产品研发状态及交易过热警示。',
        ['fact_update', 'denial_clarification', 'public_statement', 'expectation_guidance'], ['超声电子'],
        unit_gaps=['“超过20%”是严格下界，以类别原文保留；800G/1.6T是产品速率标签而非数量。'],
        taxonomy_fit_gap=['股票异常波动和交易过热警示无精确RC1动作子类。'])

    b = r[24]['body']
    setrow(rows, 24, [event(
        'coverage_update', 'announces_planned_treasury_share_sale',
        '尚品宅配公告拟于2026年10月14日至2027年4月13日出售不超过449.03万股已回购股份，占总股本不超过2%，按二级市场定价并将所得补充流动资金。', b,
        [p('尚品宅配', 'listed_company')],
        measurements=[measure('planned_treasury_share_sale_inclusive_upper_bound', '不超过449.03万股', 4490300, {'code': 'count'}, 'count', '拟出售股数上限'),
                      measure('planned_treasury_share_ratio_inclusive_upper_bound', '不超过2%', 2, {'code': 'percent'}, 'share', '拟出售占总股本比例上限'),
                      measure('sale_pricing_basis', '二级市场价格', '二级市场价格', {'code': 'category'}, 'categorical', '出售定价依据'),
                      measure('proceeds_use', '补充流动资金', '补充流动资金', {'code': 'category'}, 'categorical', '拟出售所得资金用途')],
        functions=['fact_update', 'expectation_guidance'], status='planned', stage='formal_announcement',
        valid_from={'precision': 'date', 'value': '2026-10-14'}, valid_to={'precision': 'date', 'value': '2027-04-14'})],
        '保留计划出售的上限、半开区间有效期、二级市场定价和资金用途；不声称股份已经出售。',
        ['fact_update', 'expectation_guidance'], ['尚品宅配'], taxonomy_fit_gap=['计划出售库存股无精确RC1动作子类。'])


def repair6(rows):
    r = [BYID[x['source_record_id']] for x in rows]
    b = r[0]['body']
    setrow(rows, 0, [event(
        'coverage_update', 'announces_shareholder_sale_plan',
        '雷电微力公告披露，持股5%以上股东陈发树拟在等待15个交易日后的3个月内减持，股数不超过741.64万股、占总股本不超过2.9956%。', b,
        [p('雷电微力', 'listed_company'), p('陈发树', role='object')],
        measurements=[measure('shareholder_sale_share_headline_inclusive_upper_bound', '不超3%', 3, {'code': 'percent'}, 'share', '标题概括的减持比例上限'),
                      measure('shareholder_sale_count_inclusive_upper_bound', '不超过741.64万股', 7416400, {'code': 'count'}, 'count', '减持股数上限'),
                      measure('shareholder_sale_ratio_inclusive_upper_bound', '2.9956%', 2.9956, {'code': 'percent'}, 'share', '正文所述总股本比例上限'),
                      measure('shareholder_existing_holding_status', '持股5%以上', '持股5%以上', {'code': 'category'}, 'categorical', '股东原持股资格下界'),
                      measure('notice_waiting_period', '15个交易日', 15, {'code': 'trading_session'}, 'level', '公告后等待期'),
                      measure('planned_sale_window', '3个月', '3个月', {'code': 'category'}, 'categorical', '计划减持窗口')],
        functions=['fact_update', 'expectation_guidance'], status='planned', stage='formal_announcement')],
        '将公司公告行为与陈发树的拟减持区分；全部数量均保留上限或资格限定，未写成实际出售。',
        ['fact_update', 'expectation_guidance'], ['雷电微力'], taxonomy_fit_gap=['自然人股东减持没有RC1 person实体和精确动作子类；陈发树保留为未解析参与者。'])

    b = r[1]['body']
    setrow(rows, 1, [event(
        'coverage_update', 'reports_crew_evacuation_after_strait_attack',
        '英国海事贸易组织称地方当局正在撤离霍尔木兹海峡遇袭船员。', b,
        [p('地方当局', 'government'), p('霍尔木兹海峡', 'region', 'object'), p('船员', role='object')],
        functions=['fact_update'], status='ongoing')],
        '保留地方当局正在实施的撤离救援；原文没有确认货物流或供给中断。',
        ['fact_update'], ['英国海事贸易组织'], taxonomy_fit_gap=['袭击后的船员撤离救援无精确RC1子类。'])

    for i, refinery, region in [(2, '石油精炼厂', '俄罗斯克拉斯诺达尔地区'), (10, '塔内科石油炼油厂', '俄罗斯塔塔尔斯坦')]:
        b = r[i]['body']
        setrow(rows, i, [event(
            'conflict_outbreak', 'strikes_refinery', f'乌克兰军方称袭击并击中{region}的{refinery}。', b,
            [p('乌克兰', 'government'), p(region, 'region', 'object'), p(refinery, 'organization', 'object')],
            {'operational_risk': effect('increase', refinery, 'actual', '所述袭击直接提高受袭炼油设施的运营风险。'),
             'supply_availability': effect('unknown', refinery, 'actual', '炼油设施遭袭涉及供应能力，但原文未报告停产或交付减少。')},
            functions=['fact_update'], assertion='allegation', certainty='uncertain')],
            '保留乌军归因的炼油设施袭击；风险绑定受袭设施，供给方向保持未知。',
            ['fact_update'], ['乌克兰军方'])

    rewrite_information(rows[3], r[3], ['江化微'])
    rewrite_information(rows[4], r[4], ['金安国纪'])
    b = r[6]['body']
    guarantee_specs = [
        ('浙江银轮国际贸易有限公司', '为浙江银轮国际贸易有限公司担保不超1.20亿元', 120000000, '1.20亿元'),
        ('上海银轮热交换系统有限公司', '为上海银轮热交换系统有限公司担保不超7.92亿元', 792000000, '7.92亿元'),
        ('浙江银轮智能装备有限公司', '为浙江银轮智能装备有限公司合计担保不超2000万元', 20000000, '2000万元'),
        ('湖北美标汽车制冷系统有限公司', '为湖北美标汽车制冷系统有限公司合计担保不超1.40亿元', 140000000, '1.40亿元'),
        ('天台银申铝业有限公司', '为天台银申铝业有限公司担保不超2000万元', 20000000, '2000万元')]
    events = []
    for company, clause, value, amount in guarantee_specs:
        events.append(event('coverage_update', 'provides_financing_guarantee_cap', f'银轮股份为{company}融资提供不超过{amount}的担保额度。', clause,
                            [p('银轮股份', 'listed_company'), p(company, 'organization', 'object')],
                            measurements=[measure('subsidiary_guarantee_inclusive_upper_bound', clause, value, {'code': 'currency', 'currency': 'CNY'}, 'level', f'{company}担保额度上限')],
                            functions=['fact_update']))
    totals_quote = '上述担保均在已审议的71.66亿元总担保额度内。截至公告日，公司累计有效担保金额53.51亿元，占2025年度经审计净资产、总资产比例分别为64.44%、24.46%，无逾期及涉诉担保。'
    events.append(event('coverage_update', 'reports_guarantee_portfolio_status', '银轮股份披露担保总额度、公告日有效余额、资产占比，并称无逾期及涉诉担保。', totals_quote,
                        [p('银轮股份', 'listed_company')], measurements=[
                            measure('approved_total_guarantee_cap', '71.66亿元', 7166000000, {'code': 'currency', 'currency': 'CNY'}, 'level', '已审议总担保额度'),
                            measure('effective_guarantee_balance', '53.51亿元', 5351000000, {'code': 'currency', 'currency': 'CNY'}, 'level', '截至公告日累计有效担保余额'),
                            measure('guarantee_share_of_2025_audited_net_assets', '64.44%', 64.44, {'code': 'percent'}, 'share', '占2025年度经审计净资产比例'),
                            measure('guarantee_share_of_total_assets', '24.46%', 24.46, {'code': 'percent'}, 'share', '占总资产比例'),
                            measure('financing_term_approximate', '约1年', '约1年', {'code': 'category'}, 'categorical', '上述各项融资期限均约1年'),
                            measure('overdue_or_litigated_guarantee_status', '无逾期及涉诉担保', '无逾期及涉诉担保', {'code': 'category'}, 'categorical', '公告日逾期及涉诉状态')], functions=['fact_update']))
    setrow(rows, 6, events,
           '逐家保留五家子公司的担保额度上限和专属证据，并单列总额度、公告日余额、资产占比及无逾期涉诉状态；期限均约1年。',
           ['fact_update'], ['银轮股份'], unit_gaps=['各项融资期限“约1年”为近似且RC1无年单位；原文在文档级证据中保留。'],
           taxonomy_fit_gap=['公司为子公司提供融资担保无精确RC1子类。'])

    rewrite_information(rows[7], r[7], ['意大利经济部长'])
    b = r[8]['body']
    setrow(rows, 8, [event(
        'conflict_outbreak', 'attacks_ukraine_poland_border_region',
        '乌克兰外交部长更正称俄罗斯无人机袭击的是乌克兰-波兰边境地区，并非此前所述边境口岸。', b,
        [p('俄罗斯', 'government'), p('乌克兰-波兰边境地区', 'region', 'object')],
        {'operational_risk': effect('increase', '乌克兰-波兰边境地区', 'actual', '所述无人机袭击直接提高受袭边境地区风险。')},
        functions=['fact_update', 'denial_clarification'], assertion='allegation', certainty='uncertain')],
        '保留袭击归因及地点更正；风险绑定受袭边境地区。',
        ['fact_update', 'denial_clarification'], ['乌克兰外交部长'])

    rewrite_information(rows[9], r[9], ['乔治·奥斯本'])
    b = r[11]['body']
    setrow(rows, 11, [event(
        'coverage_update', 'reports_storm_strengthening_and_forecast_dissipation',
        '美国国家飓风中心称诺伯特略有增强，并预计下周中旬在夏威夷东部消散。', b,
        [p('美国国家飓风中心', 'organization'), p('夏威夷', 'region', 'object'), p('诺伯特', role='object')],
        functions=['fact_update', 'expectation_guidance'], assertion='expectation', status='planned', certainty='probable', stage='market_expectation')],
        '保留已观测增强与未来消散预测，预测未写成已发生。',
        ['fact_update', 'expectation_guidance'], ['美国国家飓风中心'], taxonomy_fit_gap=['风暴观测与路径预测缺少可解析自然事件实体类型。'])

    b = r[12]['body']
    setrow(rows, 12, [event(
        'conflict_outbreak', 'attacks_nuclear_plant_fuel_convoy',
        '利哈乔夫称乌军于9月11日14时28分袭击扎波罗热核电站柴油油罐车队，造成2人死亡、多人受伤。', b,
        [p('乌克兰', 'government'), p('扎波罗热核电站', 'organization', 'object')],
        {'operational_risk': effect('increase', '扎波罗热核电站', 'actual', '所述袭击造成伤亡并提高核电站燃料运输风险。'),
         'supply_availability': effect('unknown', '扎波罗热核电站', 'actual', '车队遭袭但原文未确认柴油交付或库存实际减少。')},
        [measure('reported_death_count', '两名', 2, {'code': 'count'}, 'count', '报告死亡人数'),
         measure('reported_injury_count', '多人受伤', '多人受伤', {'code': 'category'}, 'categorical', '报告受伤人数'),
         measure('reported_attack_local_time', '9月11日14时28分', '9月11日14时28分', {'code': 'category'}, 'categorical', '来源所述时间；未给时区，不转换UTC')],
        ['fact_update'], assertion='allegation', certainty='uncertain')],
        '保留俄方归因、原文时间和完整伤亡；风险绑定核电站，柴油供给方向保持未知。',
        ['fact_update'], ['利哈乔夫'], unit_gaps=['9月11日14时28分未给时区，以类别原文保留，不硬转UTC；“多人”无精确数量。'])

    b = r[13]['body']
    rows[13]['events'][0]['channel_decisions'] = event(
        'conflict_outbreak', 'launches_large_scale_attacks_on_ukraine', rows[13]['events'][0]['summary'], b,
        [p('俄罗斯', 'government'), p('乌克兰', 'government', 'object')],
        {'operational_risk': effect('increase', '乌克兰', 'actual', '所述大规模袭击针对乌克兰能源、铁路、商业和住宅。')},
        rows[13]['events'][0]['measurements'], ['fact_update'], assertion='allegation', certainty='uncertain')['channel_decisions']
    rewrite_information(rows[13], r[13], ['泽连斯基'])

    b = r[14]['body']
    setrow(rows, 14, [event(
        'price_contract', 'signs_steel_material_price_lock_agreement',
        '鸿路钢构与福建中闽大秦签订钢结构材料锁价协议，暂定加工量10万吨、含税材料总价3.75亿元，约占2025年度主营收入1.70%。', b,
        [p('鸿路钢构', 'listed_company'), p('福建中闽大秦工程管理有限公司', 'organization', 'object'), p('钢结构材料', 'product', 'object')],
        {'pricing': effect('unknown', '钢结构材料', 'planned', '协议锁定材料价格安排，但原文没有相对此前价格的涨跌方向。')},
        [measure('provisional_tax_inclusive_contract_value', '暂定含税3.75亿元', '暂定含税3.75亿元', {'code': 'category'}, 'categorical', '暂定含税材料总价'),
         measure('provisional_steel_processing_quantity', '暂定钢结构加工量10万吨', '暂定钢结构加工量10万吨', {'code': 'category'}, 'categorical', '暂定加工量'),
         measure('approximate_2025_main_revenue_share', '约占2025年度主营业务收入的1.70%', '约占2025年度主营业务收入的1.70%', {'code': 'category'}, 'categorical', '约占2025年度主营业务收入比例')],
        ['fact_update'], status='completed', stage='implementation')],
        '保留已签署锁价协议及全部暂定、近似限定；买卖方向未披露，不推断鸿路钢构供应增加。',
        ['fact_update'], ['鸿路钢构'], unit_gaps=['暂定金额、暂定吨数与约1.70%均以类别原文保留，避免去掉限定。'])

    rewrite_information(rows[15], r[15], ['Gary Tan'])
    b = r[16]['body']
    setrow(rows, 16, [event(
        'conflict_outbreak', 'reports_attack_on_iranian_container_ship',
        '伊朗媒体援引地方官员称一艘伊朗集装箱货轮在霍尔木兹海峡附近遭不明投射物袭击，造成1死4伤。', b,
        [p('霍尔木兹海峡附近海域', 'region'), p('伊朗集装箱货轮', role='object'), p('不明投射物', role='object')],
        {'operational_risk': effect('increase', '霍尔木兹海峡附近海域', 'actual', '货轮遭袭并造成人员伤亡，直接提高受影响海域航运风险。')},
        [measure('reported_death_count', '1人死亡', 1, {'code': 'count'}, 'count', '报告死亡人数'),
         measure('reported_injury_count', '4人受伤', 4, {'code': 'count'}, 'count', '报告受伤人数'),
         measure('reported_incident_day', '13日', '13日', {'code': 'category'}, 'categorical', '来源所述事发日期')],
        ['fact_update'], assertion='allegation', certainty='uncertain')],
        '保留货轮遇袭、地点和1死4伤；施袭者未知，以明确受影响海域承载事件，不把媒体当攻击者。',
        ['fact_update'], ['伊朗伊斯兰共和国通讯社', '伊朗地方官员'],
        unresolved_candidates=[{'quote': b, 'reason': '袭击者未披露；不与其他伤亡口径自动合并。'}])

    osp_group = 'jin10-20260913-somo-october-basra-medium-osp'
    osp_reason = '三条均为SOMO同一次十月巴士拉中质原油官方售价设置；市场与基准分别保留在测量scope。'
    osp_scope = {'description': 'SOMO设置十月份巴士拉中质原油分市场官方售价。'}
    osp = [(17, '亚洲', '较阿曼/迪拜均价升水0.00美元', '亚洲；阿曼/迪拜均价', 'unchanged', '标题明确十月对亚洲售价保持不变；0.00美元是基准差价文本，不推导现金金额。'),
           (18, '欧洲', '较布伦特原油现货价贴水4.85美元', '欧洲；布伦特原油现货价', 'unknown', '仅披露十月基准差价水平，没有上一期可比值。'),
           (19, '北美和南美', '较阿格斯含硫原油升水4.10美元', '北美和南美；阿格斯含硫原油', 'unknown', '仅披露十月基准差价水平，没有上一期可比值。')] 
    for i, market, raw_diff, measurement_scope, direction, reason in osp:
        b = r[i]['body']
        setrow(rows, i, [event(
            'commodity_price_measurement', 'sets_october_basra_medium_official_price',
            f'SOMO设置十月份巴士拉中质原油对{market}的官方售价基准差价。', b,
            [p('SOMO', 'organization'), p('巴士拉中质原油', 'commodity', 'object')],
            {'commodity_pricing': effect(direction, '巴士拉中质原油', 'actual', reason)},
            [measure('official_price_differential_as_reported', raw_diff, raw_diff, {'code': 'category'}, 'categorical', '原文基准差价；缺少每桶等分母', scope={'description': measurement_scope})],
            ['fact_update'], scope=osp_scope, same_action_group=osp_group, same_action_reason=osp_reason)],
            '保留月份、市场、基准和升贴水原文；来源缺少每桶等分母，不编码成USD现金金额。',
            ['fact_update'], ['SOMO'], unit_gaps=['官方售价差价缺少每桶等分母，以类别原文保留。'])

    b = r[20]['body']
    setrow(rows, 20, [event(
        'investment_program', 'maintains_annual_investment_with_total_cap',
        '韩国工业部长称总投资上限为2000亿美元，年度投资维持此前与美国达成的200亿美元。', b,
        [p('韩国', 'government'), p('美国', 'government', 'object')],
        {'capital_expenditure': effect('unchanged', '韩国', 'planned', '原文明示年度投资维持此前达成的200亿美元安排。')},
        [measure('total_investment_inclusive_upper_bound', '上限为2000亿美元', 200000000000, {'code': 'currency', 'currency': 'USD'}, 'level', '总投资上限；不是已支出'),
         measure('maintained_annual_investment_amount', '维持在与美国之前达成的200亿美元', 20000000000, {'code': 'currency', 'currency': 'USD'}, 'level', '维持的年度投资安排')],
        ['public_statement', 'expectation_guidance'], status='planned', stage='policymaker_guidance')],
        '保留总投资上限与年度安排不变；不写成已实现支出。',
        ['public_statement', 'expectation_guidance'], ['韩国工业部长'])

    b = r[21]['body']
    setrow(rows, 21, [
        event('coverage_update', 'reports_combined_financing_and_use_of_proceeds',
              '智谱公告完成约50亿美元融资，资金主要用于下一代GLM模型、完全自训练体系和相关算力基础设施。', b,
              [p('智谱', 'listed_company'), p('GLM模型', 'product', 'object')],
              measurements=[measure('combined_financing_amount_approximate', '约50亿美元', '约50亿美元', {'code': 'category'}, 'categorical', '约总融资额；不是20亿与30亿的派生加总'),
                            measure('use_of_proceeds', '下一代GLM模型、完全自训练体系及相关算力基础设施', '下一代GLM模型、完全自训练体系及相关算力基础设施', {'code': 'category'}, 'categorical', '融资主要用途')], functions=['fact_update']),
        event('equity_issuance', 'completes_share_placement', '智谱完成约20亿美元股份配售，配售价714港元，较公告前收盘价折让约9.96%。', b,
              [p('智谱', 'listed_company')],
              {'liquidity': effect('increase', '智谱', 'actual', '股份配售完成带来股权融资。'),
               'equity_share_count': effect('increase', '智谱', 'actual', '配售股份约占扩大后股本4.50%。')},
              [measure('equity_placement_amount_approximate', '约20亿美元', '约20亿美元', {'code': 'category'}, 'categorical', '约股份配售金额'),
               measure('placement_price', '每股714港元', 714, {'code': 'currency_per_unit', 'currency': 'HKD', 'denominator': 'share'}, 'level', '配售价'),
               measure('placement_discount_approximate', '约9.96%', -9.96, {'code': 'percent'}, 'relative_change', '较公告前收盘价的约折让，负号表示折价'),
               measure('placement_share_of_enlarged_capital_approximate', '约4.50%', 4.50, {'code': 'percent'}, 'share', '约占扩大后已发行股本')],
              ['fact_update'], status='completed', stage='implementation'),
        event('debt_issuance', 'completes_zero_coupon_convertible_issue', '智谱完成约30亿美元零息可转债发行，发行价为本金100.5%，到期按本金赎回。', b,
              [p('智谱', 'listed_company')],
              {'debt': effect('increase', '智谱', 'actual', '完成可转债发行增加债务融资。'),
               'liquidity': effect('increase', '智谱', 'actual', '可转债发行完成带来融资资金。')},
              [measure('convertible_issue_amount_approximate', '约30亿美元', '约30亿美元', {'code': 'category'}, 'categorical', '约可转债发行金额'),
               measure('coupon_rate', '零息', 0, {'code': 'percent'}, 'level', '票面利率'),
               measure('issue_price_as_principal_ratio', '本金的100.5%', 100.5, {'code': 'percent'}, 'ratio', '发行价占本金比例'),
               measure('redemption_basis', '到期按本金赎回', '到期按本金赎回', {'code': 'category'}, 'categorical', '到期赎回依据'),
               measure('initial_conversion_price', '每股892.50港元', 892.50, {'code': 'currency_per_unit', 'currency': 'HKD', 'denominator': 'share'}, 'level', '初始转股价'),
               measure('conversion_premium_to_placement', '较配售价溢价25%', 25, {'code': 'percent'}, 'relative_change', '较配售价溢价'),
               measure('conversion_premium_to_prior_close_approximate', '约12.55%', 12.55, {'code': 'percent'}, 'relative_change', '较公告前收盘价约溢价')],
              ['fact_update'], status='completed', stage='implementation')],
        '拆分约50亿美元总体融资与约20亿美元配售、约30亿美元可转债；保留用途、负号折让、约数、零息、发行价和本金赎回区别。',
        ['fact_update'], ['智谱', '港交所公告'],
        unit_gaps=['约50亿、约20亿和约30亿美元分别按原文类别保留，不相互派生；约数百分比在指标名和标签中保留近似限定。'],
        taxonomy_fit_gap=['总体融资与资金用途披露使用coverage_update；股权和可转债发行另用精确子类。'])

    b = r[22]['body']
    setrow(rows, 22, [event(
        'transport_restriction', 'closes_vilnius_airport_after_suspected_drone',
        '立陶宛国家危机管理中心称维尔纽斯机场关闭，北约因空域疑似发现无人机召集战机升空。', b,
        [p('立陶宛', 'government'), p('维尔纽斯机场', 'organization', 'object'), p('北约', 'organization', 'object')],
        {'operational_risk': effect('increase', '维尔纽斯机场', 'actual', '疑似无人机事件触发机场关闭和战机升空。'),
         'supply_availability': effect('decrease', '维尔纽斯机场', 'actual', '机场关闭直接降低该航空运输设施可用性。')},
        functions=['fact_update'], certainty='probable')],
        '保留机场关闭、疑似无人机和北约响应；风险与可用性绑定受影响机场。',
        ['fact_update'], ['立陶宛国家危机管理中心'])

    b = r[24]['body']
    setrow(rows, 24, [
        event('diplomatic_agreement', 'reaches_new_strait_channel_agreement', '伊朗外长称伊朗与阿曼已就霍尔木兹海峡新通道达成相关协议。', b,
              [p('伊朗', 'government'), p('阿曼', 'government', 'object'), p('霍尔木兹海峡', 'region', 'object')],
              {'operational_risk': effect('unknown', '霍尔木兹海峡', 'actual', '协议已经达成，但原文未给出其对海峡风险的方向性影响。'),
               'trade_barriers': effect('unknown', '霍尔木兹海峡', 'actual', '协议细节尚未披露，不能判断贸易限制方向。'),
               'supply_availability': effect('unknown', '霍尔木兹海峡', 'actual', '原文明确协议不意味着海峡重新开放。')},
              functions=['fact_update'], status='completed', stage='implementation'),
        event('coverage_update', 'plans_to_present_channel_details_and_route_map', '伊朗外长称14日阿曼会议将讨论新通道，伊朗届时介绍协议细节和路线图。', b,
              [p('伊朗', 'government'), p('阿曼', 'government', 'object'), p('霍尔木兹海峡', 'region', 'object')],
              measurements=[measure('planned_meeting_day', '14日', '14日', {'code': 'category'}, 'categorical', '阿曼会议日期')],
              functions=['fact_update', 'expectation_guidance'], status='planned', stage='preannouncement'),
        event('transport_restriction', 'maintains_conditional_strait_reopening_position', '伊朗外长称协议不意味着霍尔木兹海峡重开，重开以前提条件为美国重新履行谅解备忘录承诺。', b,
              [p('伊朗', 'government'), p('美国', 'government', 'object'), p('霍尔木兹海峡', 'region', 'object')],
              {'trade_barriers': effect('unknown', '霍尔木兹海峡', 'conditional', '原文维持重开条件，但未提供相对前期的限制变化方向。'),
               'supply_availability': effect('unknown', '霍尔木兹海峡', 'conditional', '海峡没有因该协议重开，且原文未提供相对前期可用性变化。')},
              functions=['denial_clarification', 'expectation_guidance'], assertion='statement', status='ongoing', stage='policymaker_guidance',
              conditions=['美国重新履行其在“伊斯兰堡谅解备忘录”中作出的承诺'])],
        '拆分已达成的新通道协议、14日拟介绍细节与路线图、以及海峡仍以美国履约为前提的重开立场；不推断限制或供给相对前期下降。',
        ['fact_update', 'denial_clarification', 'expectation_guidance'], ['阿拉格齐'],
        taxonomy_fit_gap=['会议上拟介绍协议细节与路线图使用coverage_update；协议及通航限制立场分别用精确子类。'])

    # Remaining explicit speakers and company announcements.
    speaker_map = {3: ['江化微'], 4: ['金安国纪'], 5: [], 7: ['意大利经济部长'],
                   9: ['乔治·奥斯本'], 15: ['Gary Tan'], 23: ['伊朗外交部']}
    for i, speakers in speaker_map.items():
        rewrite_information(rows[i], r[i], speakers)


def save(path, rows):
    path.write_text(''.join(json.dumps(x, ensure_ascii=False, separators=(',', ':')) + '\n' for x in rows), encoding='utf-8')


if __name__ == '__main__':
    p5, rows5 = load('jin10_20260914_00005')
    p6, rows6 = load('jin10_20260914_00006')
    repair5(rows5)
    repair6(rows6)
    save(p5, rows5)
    save(p6, rows6)
