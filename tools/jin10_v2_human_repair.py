"""Authored source review following the A–F human calibration.

No security/business enrichment and no change to the frozen RC1 contracts.
Selection labels and market context stay outside the StructuredEvent schema.
"""
import re
from copy import deepcopy

EXTRA_ENTITIES = {
    'organization': 'LSEG~摩根大通~伯恩斯坦~摩根大通资产管理公司~穆迪~Northern Trust~美国企业研究所~Oxford Economics~LPL Financial~Janus Henderson Investors~Employ America~富国银行投资研究所~Mysteel~SMM~中钢协~深圳市房地产中介协会~鑫椤锂电~中信期货~光大期货~Papeteries du Léman~上期所~海伦石化~BIS~韩国央行~EY Parthenon~花旗~国际能源署~上海航运交易所',
    'government': '波斯湾海峡管理局~印尼能源与矿产资源部~巴西商贸部',
    'commodity': '电子纱/布~金条',
}
CURATION=[]
CONTEXT=[]
COMPLETE={27,28,45,54,55,56,166,348,349,350,351,355,362,364,603}


def apply(g):
    C=g['C'];G=g['GAPS'];D=g['DISPOSITIONS'];body=g['body'];add=g['add'];ef=g['ef'];seg=g['segment'];m=g['measurement'];physical=g['physical'];stats=g['stats']
    def find(i):return [c for c in C if c['source_index']==i]
    def drop(i):C[:]=[c for c in C if c['source_index']!=i];D.pop(i,None)
    def context(i,q,kind,reason):
        assert q in body(i),(i,q)
        CONTEXT.append(dict(source_index=i,quote=q,kind=kind,reason=reason,provenance='source_grounded'))
    def curate_label(i,priority,retention,reason):
        CURATION.append(dict(source_index=i,priority=priority,retention=retention,reason=reason,source_completeness='complete_supplied_text' if i in [26,50,65,225,404,630,638,669] else 'not_independently_verified',novelty='human_reviewed' if i in [26,50] else 'unknown_without_prior_information_state',reviewed=True))
    # These are sample-specific decisions, not a keyword/fame filter.
    excludes={26:'用户确认：已知支持立场的重复表达，无具体新增预算、规则或承诺。',50:'用户确认：仅同意开始讨论，无金额、期限、约束性承诺或项目变化。',
        39:'仅披露交流AI风险，没有政策、业务行动或新增具体风险。',57:'仅称会谈建设性，没有交易或监管条件变化。',85:'新闻发布会安排，未给出新增经济内容。',110:'支持AI的一般立场，无具体政策变化。',111:'对AI危险的一般否定，未给出具体可提取变化。',120:'一般性国家形象表态，未给出经济行动。',174:'一般性立法呼吁，未给出新增法案条款或进展。',177:'论坛电话重复支持AI；不据此推断需求或盈利变化。',178:'政治修辞重复，未给出具体政策变化。',183:'重复否定AI风险，没有新增具体行动。',185:'重复表态，原文明确“再度”“重申”。',186:'有条件的2028参选表态，无本样本可识别的经济政策增量。',203:'一般风险警告，未新增具体风险事实或提案。',206:'个人恢复出席投票，不构成新增经济行动。',227:'有条件的参选安排，无具体经济政策变化。',237:'竞选活动宣传，无新增经济行动。',240:'政治修辞，没有具体政策变化。',261:'一般性AI治理立场，无具体措施。',327:'一般性AI治理立场，无具体经济措施。',347:'外交价值原则，无具体经济承诺。',366:'访问安排，无已达成的经济结果。',604:'访问行程，无经济协议或政策结果。',643:'任职表态，无新增预算数额或政策措施。',644:'预算健康可信的一般原则。',645:'预算支持增长稳定的一般原则。',647:'预算支持优先项目，未明确项目或预算变化。',652:'个人履历和政策连续性表态，无具体变化。'}
    for i,reason in excludes.items():
        drop(i);D[i]=dict(kind='low_information_excluded',reason=reason)
        curate_label(i,'very_low','exclude',reason);context(i,body(i),'excluded_source',reason)
    D[21]=dict(kind='educational_content',reason='已读完整音频文字稿：50EMA交易教学及回测局限，不是缺失正文或当日经济事件。')
    # Remove propagated repeats of the two explicitly rejected assertions.
    for c in list(C):
        if (c['actor']=='道达尔能源' and '启动讨论' in c['quote'] and '伊拉克' in c['quote']) or (c['actor']=='特朗普' and c['quote']==body(26)):
            C.remove(c);context(c['source_index'],c['quote'],'low_information_excluded','同一已人工剔除的原文断言。')

    for i,priority,reason in [(225,'low','CEO观点，未证实新的安全事件或业务变化；公司AI安全业务关联仍未核实。'),(65,'low','单方面有条件意愿，尚未达成或执行停火。'),(404,'high','具体上游价格变化；重要性与是否确认分开。'),(638,'high','复工进展、未商业化、资金与市场风险并存。'),(669,'high','重要机构改变英国利率政策预期。'),(630,'normal','用户确认原文完整；补齐回购用途与期限。')]:
        curate_label(i,priority,'brief' if priority=='low' else 'detailed',reason)
    find(225)[0]['participants'].append(('乔治·库尔茨','related'))
    context(225,body(225),'context_not_verified','未引入外部资料；主营AI安全业务和市场关注度不作已验证事实。')
    COMPLETE.update([225,65,404,630,638,669,639])
    # Preserve source uncertainty without turning it into a lack of importance.
    c=find(404)[0];c.update(certainty='uncertain',assertion='statement')
    c['effects']=[ef('pricing','increase',reason='据产业链消息，2027Q1报价相对2026Q3上涨30%—40%；苹果尚未回应。')]
    for mm in c['measurements']:mm['label']='2027年第一季度供应商报价；涨幅比较基期为2026年第三季度'
    context(404,'从产业链获悉','attribution','消息来源为产业链，非苹果正式确认。')
    context(404,'苹果官方暂未对此进行回应。','confirmation_status','未回应不等于否认；后续回应保留独立时间戳。')
    c=find(630)[0]
    physical(c,'buyback_authorization_duration','6个月内',numeric_value=6,physical_unit='calendar_month')
    m(c,'buyback_duration_anchor','董事会审议通过回购方案之日','category','董事会审议通过回购方案之日',value_type='categorical')
    m(c,'buyback_use','员工持股计划或股权激励','category','员工持股计划或股权激励',value_type='categorical')
    m(c,'buyback_execution_method','集中竞价交易','category','集中竞价交易',value_type='categorical')
    for i in [630,639]:
        for cc in find(i):cc.update(status='planned',stage='corporate_guidance',certainty='possible',partial=False)
    # E: work toward restarting is not completed restart. Keep the three axes.
    drop(638)
    c=add(638,'facility_restart','众泰汽车','advances_restart',quote=seg(638,'公司目前正全力推进'),scope='整车板块复工复产取得阶段性进展，尚不等于完成量产复产',status='planned',stage='corporate_guidance')
    c['effects']=[ef('production','unknown',reason='进展已发生，但未提供恢复量产或产量增加的事实。')]
    add(638,'technology_milestone','众泰汽车','trial_produces','technology_capability:increase',quote=seg(638,'全新A0级车型'),scope='A0级新车型正式进入批量试制阶段')
    c=add(638,'demand_guidance','众泰汽车','discloses_commercialization_uncertainty','demand:unknown,revenue:unknown',quote=seg(638,'该车型主要'),scope='面向海外市场的新车型尚未形成销售，认证、渠道和需求存在不确定性')
    m(c,'commercial_sales_status','尚未形成销售','category','尚未形成销售',value_type='categorical')
    c=add(638,'cash_flow_measurement','众泰汽车','faces_funding_pressure','liquidity:decrease',quote=seg(638,'同时公司目前'),scope='当前资金压力；后续量产与市场投放资金到位不确定，可能影响海外销售进度')
    c['effects'][0]['reason']='原文明确当前资金压力；不推断现金余额或净流量的数值变化。'
    context(638,'5天4板','trading_context','五日四次涨停，表示源文中的交易热度；不作经营进展或未来回报证据。')
    # F: reported institutional forecasts, never a central-bank rate decision.
    drop(669)
    q=body(669)
    c=add(669,'recommendation_publication','高盛','revises_forecast',quote=q[:q.index('不过，')],objects=['英国央行'],scope='高盛将2026年全年利率不变的判断调整为11月加息25bp；能源、通胀和经济韧性为理由',assertion='expectation',status='planned',stage='market_expectation')
    m(c,'forecast_rate_change',25,'basis_point','25个基点',label='高盛新预测：2026年11月')
    m(c,'prior_forecast_rate_change',0,'basis_point','全年保持利率不变',label='高盛此前预测：2026全年')
    c=add(669,'recommendation_publication','高盛','forecasts_hold',quote=seg(669,'不过，'),objects=['英国央行'],scope='高盛预计9月17日英国央行维持利率3.75%',assertion='expectation',status='planned',stage='market_expectation')
    m(c,'forecast_policy_rate',3.75,'percent','3.75%',label='2026年9月17日会议预期')
    c=add(669,'recommendation_publication','高盛','forecasts_rate_path',quote=seg(669,'此外，该机构'),objects=['英国央行'],scope='11月加息后可能保持利率不变，能源回落减轻紧缩需要，2027年底开始降息',assertion='expectation',status='planned',stage='market_expectation')
    c=add(669,'recommendation_publication','LSEG','discloses_market_pricing',quote=seg(669,'LSEG数据显示'),objects=['英国央行'],scope='LSEG所示交易员2026年底累计加息定价，与高盛预测分开归因',assertion='expectation',status='planned',stage='market_expectation')
    m(c,'market_implied_cumulative_rate_change',47,'basis_point','47个基点',label='至2026年底的市场定价')
    m(find(55)[0],'served_city_count',15,'count','第15个城市',label='拉斯维加斯扩城后')
    physical(find(47)[0],'refinery_daily_capacity','日产44万桶',numeric_value=440000,physical_unit='barrel/day')
    m(find(155)[0],'median_house_price_mom',-1.3,'percent','1.3%',value_type='relative_change',label='2026年8月；经调整中位房价月环比')
    for i in [143,160]:
        c=find(i)[0];m(c,'planned_reinvestment_purchases',15600000000,'currency','156亿美元',currency='USD',qualifier='approximate',label='2026年9月15日至10月14日操作周期')
        m(c,'reserve_management_purchase_status','不进行储备管理购买' if i==143 else '不开展储备管理购买操作','category','不进行储备管理购买' if i==143 else '不开展储备管理购买操作',value_type='categorical')
    c=find(127)[0];c['measurements']=[]
    m(c,'forecast_policy_rate',3.25,'percent','3.25%',label='加拿大皇家银行对2027年政策利率的预测')
    m(c,'forecast_hike_count',4,'count','加息四次',label='2027年')
    m(c,'forecast_gdp_growth_upper_bound',2,'percent','低于2%',qualifier='exclusive_upper_bound',label='2026年及2027年经济增长率预测')
    c=find(197)[0]
    for val,raw,role in [(-8,'8%','range_upper'),(-10,'10%','range_lower')]:m(c,'forecast_equity_drawdown',val,'percent',raw,value_type='relative_change',qualifier=role,label='MRA对可能回调的预测，非实现收益')
    # Both oil contracts and both absolute/relative changes were supplied.
    drop(171)
    for i,actor,price,change,pct in [(130,'美国原油期货',101.39,1.34,1.34),(132,'美国原油期货',101.39,1.34,1.34),(136,'布伦特原油',105.68,1.07,1.02),(171,'轻质原油',101.39,1.34,1.34),(171,'布伦特原油',105.68,1.07,1.02)]:
        if i==171:
            q=body(i).split('；')[0 if actor=='轻质原油' else 1]
            c=add(i,'price_measurement',actor,'rises','pricing:increase',quote=q,scope='9月14日结算；'+('10月交货轻质原油' if actor=='轻质原油' else '11月交货布伦特原油'))
        else:c=find(i)[0];c['measurements']=[]
        m(c,'commodity_price',price,'currency_per_unit',str(price)+'美元',currency='USD',denominator='barrel')
        m(c,'commodity_price_absolute_change',change,'currency_per_unit','上涨'+str(change)+'美元',currency='USD',denominator='barrel',value_type='absolute_change')
        m(c,'commodity_price_change',pct,'percent',str(pct)+'%',value_type='relative_change')
    EXTRA_ENTITIES['commodity']+='~轻质原油'
    # Explicitly read, simple supplied disclosures; not selected by text length.
    COMPLETE.update([24,25,29,38,41,43,46,47,51,58,59,60,62,64,68,71,88,89,93,95,96,98,99,101,104,105,108,109,112,117,118,129,130,131,132,133,134,137,138,143,155,156,157,162,171,175,176,179,180,188,189,190,191,194,195,198])
    # Numeric typing corrections exposed by whole-flash review.
    sales=next(c for c in find(223) if c['verb']=='declines')
    sales['measurements']=[]
    m(sales,'house_sales_mom',-1.9,'percent','1.9%',value_type='relative_change',label='2026年8月环比')
    m(sales,'house_sales_yoy_approx',-10,'percent','10%',value_type='relative_change',qualifier='approximate',label='2026年8月同比')
    m(sales,'median_days_to_sale',51,'calendar_day','51天',label='2026年8月')
    m(sales,'median_days_to_sale_yoy_change',3,'calendar_day','3天',value_type='absolute_change',label='较2025年8月')
    for i in [295,298]:
        for c in find(i):
            if '5000亿元' in c['quote'] and any(mm['value']==500000000000 for mm in c['measurements']):
                # Duration is explicit in 295 only; never import it into 298.
                if '六个月' in c['quote']:physical(c,'reverse_repo_tenor','六个月',numeric_value=6,physical_unit='calendar_month')
    for i in [388,389,378]:drop(i)
    for i,sub,metric,name,val in [
      (388,'sales_measurement','beverage_retail_yoy','饮料类',4.9),(388,'sales_measurement','food_retail_yoy','粮油食品类',4.0),(388,'sales_measurement','communications_retail_yoy','通讯器材类',27.3),
      (389,'activity_release','intellectual_property_investment_yoy','知识产权产品',9.2),(389,'activity_release','high_technology_investment_yoy','高技术产业',5.2),(389,'activity_release','information_service_investment_yoy','信息服务业',22.7),(389,'activity_release','aerospace_investment_yoy','航空、航天器及设备制造业',14.9),(389,'activity_release','electronics_investment_yoy','电子及通信设备制造业',6.9),
      (378,'activity_release','equipment_manufacturing_value_added_yoy','装备制造业',12.1),(378,'activity_release','high_tech_manufacturing_value_added_yoy','高技术制造业',16.7)]:
        c=add(i,sub,'国家统计局','increases',('revenue' if i==388 else 'macro_activity')+':increase',scope=name+'；'+('2026年1—8月' if i==389 else '2026年8月'))
        # 4.0% is explicitly written with a trailing zero in the source.
        raw=('4.0' if i==388 and val==4 else str(val))+'%'
        m(c,metric,val,'percent',raw,value_type='relative_change',label=c['scope']+'同比')
        if i==378:
            value=6.9 if name=='装备制造业' else 11.5
            m(c,'growth_premium_over_total_industry',value,'percentage_point',str(value),value_type='absolute_change',label='比全部规上工业增加值增速快；原文并列分别对应')
    COMPLETE.update([200,201,204,205,210,211,213,214,215,218,219,220,223,246,250,253,258,260,263,272,274,276,288,290,295,298,307,308,313,314,315,328,329,333,334,338,339,344,345,346,359,361,363,368,369,370,371,372,373,376,377,378,379,380,383,385,387,388,389,395,399])
    c=find(409)[0];c['measurements']=[]
    m(c,'lithium_carbonate_price_change',-2600,'currency_per_unit','2600元/吨',currency='CNY',denominator='tonne',value_type='absolute_change',label='早盘较昨日')
    m(c,'lithium_carbonate_price',131250,'currency_per_unit','131250元/吨',currency='CNY',denominator='tonne',label='电池级碳酸锂早盘中间价')
    for i in [434,443]:
        c=find(i)[0]
        for v,raw,label in [(4,'4艘','周一'),(10,'10艘','前一日')]:m(c,'hormuz_reported_vessel_count',v,'count',raw,label=label,scope='原文所用船型口径：'+('散货船' if i==434 else '大宗商品运输船'))
    c=find(473)[0];m(c,'marginal_standing_facility_amount',1690000000,'currency','16.9亿卢比',currency='INR',label='9月11日边际借贷便利')
    c=find(479)[0];c['measurements']=[]
    for v,raw,label in [(1150000000,'11.5亿人民币','变更前约值'),(1710000000,'17.1亿人民币','变更后约值')]:m(c,'registered_capital',v,'currency',raw,currency='CNY',label=label,qualifier='approximate')
    c=find(462)[0]
    for metric,v,raw,unit in [('excavation_diameter',16.68,'16.68米','metre'),('equipment_length',125,'125米','metre'),('equipment_mass_approx',4800,'4800吨','tonne')]:physical(c,metric,raw,numeric_value=v,physical_unit=unit)
    physical(find(497)[0],'commitment_horizon','两年内',numeric_value=2,physical_unit='calendar_year')
    COMPLETE.update([400,407,409,410,411,418,419,421,422,425,428,430,431,434,436,437,441,446,447,451,452,460,462,469,470,473,475,478,479,480,486,487,488,489,491,492,496,497])
    for c in find(506):
        if '英国' in c['quote']:m(c,'gas_price',2.0873,'currency_per_unit','208.73便士',currency='GBP',denominator='therm',label='便士除以100标准化为GBP；英国近月天然气')
        else:m(c,'gas_price',83.9,'currency_per_unit','83.9欧元',currency='EUR',denominator='megawatt_hour',label='荷兰近月天然气')
    physical(find(578)[0],'lost_lng_supply_approx','3600万吨',numeric_value=36000000,physical_unit='tonne')
    m(find(582)[0],'robot_list_price_tax_inclusive',95000,'currency_per_unit','9.5万元',currency='CNY',denominator='unit',label='G1+标准版含税售价；EDU版尚未公布')
    c=find(590)[0];c['measurements']=[]
    for val,raw,qual in [(4,'4%','range_lower'),(5,'5%','range_upper')]:m(c,'lng_sales_annual_growth_guidance',val,'percent',raw,value_type='relative_change',label='2025—2030年每年',qualifier=qual)
    for i in [455,538,540,543,545,546,560,563]:
        drop(i);reason='已阅该条：一般性潜力、外交原则或既有立场，没有具体新增经济措施或承诺。'
        D[i]=dict(kind='low_information_excluded',reason=reason);curate_label(i,'very_low','exclude',reason);context(i,body(i),'excluded_source',reason)
    COMPLETE.update([498,506,509,516,522,525,527,533,534,537,539,553,554,555,557,558,562,564,565,569,570,572,574,575,576,577,578,580,582,584,585,586,587,588,590])
    m(find(593)[0],'gas_market_growth_guidance',2/3,'ratio','三分之二',value_type='relative_change',label='至2050年市场增长预测；原文分数保持在raw_value_text')
    physical(find(612)[0],'lng_supply_loss_to_replace','2000万吨',numeric_value=20000000,physical_unit='tonne')
    c=next(c for c in find(661) if c['verb']=='plans_capex');c['measurements']=[]
    for v,qual in [(5000000000,'range_lower'),(6000000000,'range_upper')]:m(c,'annual_capex_guidance',v,'currency','50–60亿元',currency='CNY',qualifier=qual,label='2026年及2027年分别每年；非两年合计')
    for i in [631,284]:
        c=find(i)[0];raw='上涨25点' if i==631 else '调升28点'
        m(c,'fx_quote_point_change',raw,'category',raw,value_type='categorical',label='保留原文升值表述；不混同正向USD/CNY报价变化')
    COMPLETE.update([593,595,596,598,600,605,607,610,611,612,614,615,617,618,621,622,623,628,631,632,633,636,637,648,649,650,653,656,657,658,660,661,662,663,665,666])
    # Full review of further short disclosures and their missing qualifiers.
    for i in [61,70,72,87,94,124,141,147,150,158,164,173,193,280,401,413,635]:
        drop(i);reason='一般性合作意愿、访问/会面安排或无具体变化的表态；原文不包含可执行条款、承诺规模或新增经营事实。'
        D[i]=dict(kind='low_information_excluded',reason=reason);curate_label(i,'very_low','exclude',reason);context(i,body(i),'excluded_source',reason)
    m(find(69)[0],'rocket_count',5,'count','5枚火箭弹')
    m(find(97)[0],'reported_airstrike_count',54,'count','54次空袭',label='过去24小时；胡塞武装所述')
    for i in [100,103]:
        c=find(i)[0]
        if '5种语言' in c['quote']:m(c,'future_language_count',5,'count','5种语言',label='未来扩展目标，非今日已上线数量')
    c=find(126)[0];physical(c,'proposed_age_threshold','15岁以下',numeric_value=15,physical_unit='year_of_age')
    m(find(148)[0],'financing_size_unquantified','数千万英镑','category','数千万英镑',value_type='categorical',label='消息人士所述目标，不能臆造区间端点')
    c=find(82)[0];add(82,'commodity_supply_update','沙特','plans_further_increase','supply_availability:increase',quote=body(82),scope='已增加霍尔木兹出口后的进一步增供计划',status='planned',stage='corporate_guidance',certainty='uncertain')
    c=next(c for c in find(202) if c['verb']=='limits_purchases')
    m(c,'purchase_limit_window',7,'calendar_day','7天',label='Kirkland双瓶装机油，每个会员账户')
    m(c,'purchase_frequency_limit',1,'count','限购1次',label='每7天，Kirkland双瓶装机油')
    c=find(341)[0];m(c,'japan_offering_amount_local_equivalent',77000000000,'currency','770亿日元',currency='JPY',qualifier='approximate',label='最高5亿美元募资额在原文给出的近似日元等价，不新增外汇推算')
    c=find(266)[0]
    for mm in c['measurements']:
        if mm['raw']=='3.5%':mm.update(metric='research_expenditure_intensity_target',value_type='level',label='2030年研发投入强度目标')
    c=next(c for c in find(360) if c['subtype']=='sales_measurement')
    c['quote']=seg(360,'新建商品房销售额')+seg(360,'其中住宅销售额') if '其中住宅销售额' in body(360) else c['quote']
    # Separate exact clause avoids an artificial non-contiguous evidence span.
    if '其中住宅销售额' in body(360):
        q=seg(360,'其中住宅销售额');c2=add(360,'sales_measurement','国家统计局','declines','revenue:decrease',quote=q,scope='2026年1—8月住宅销售额同比')
        m(c2,'residential_sales_revenue_yoy',-13.1,'percent','13.1%',value_type='relative_change')
        c['quote']=seg(360,'新建商品房销售额')
    c=find(374)[0]
    for mm in list(c['measurements']):
        if mm['raw']=='48.2小时':c['measurements'].remove(mm)
    c=add(374,'employment_release','国家统计局','discloses_work_hours','employment:unknown',quote=seg(374,'全国企业就业人员'),scope='全国企业就业人员周平均工作时间；不以时长推断就业人数')
    physical(c,'average_weekly_work_hours','48.2小时',numeric_value=48.2,physical_unit='hour/week')
    c=find(529)[0]
    for metric,v,raw in [('fatality_count',6,'6人死亡'),('missing_person_count',129,'129人失联'),('onboard_person_count',243,'243人')]:m(c,metric,v,'count',raw)
    physical(find(531)[0],'maximum_new_payment_note_term','6个月以上',numeric_value=6,physical_unit='calendar_month')
    m(find(535)[0],'promoted_payment_term',60,'calendar_day','60日',label='引导龙头企业承诺，不声称全行业已经实现')
    m(find(573)[0],'prior_platform_count_lower_bound',200,'count','200多家',qualifier='exclusive_lower_bound',label='规范前高峰时期')
    c=find(634)[0]
    for metric,v,raw,unit in [('observed_below_threshold_days',10,'十个交易日','trading_session'),('future_observation_window',20,'二十个交易日','trading_session'),('required_additional_days',5,'五个交易日','trading_session'),('conversion_price_threshold_ratio',85,'85%','percent')]:m(c,metric,v,unit,raw)
    for metric,v,raw in [('conversion_price',17.5,'17.5元/股'),('trigger_price_threshold',14.88,'14.88元/股')]:m(c,metric,v,'currency_per_unit',raw,currency='CNY',denominator='share')
    c=next(c for c in find(642) if c['verb']!='plans_buyback' and '50万股' in c['quote']);m(c,'repurchased_share_fraction',.07,'percent','0.07%',label='本次回购占总股本')
    c=next(c for c in find(646) if c['subtype']=='cost_measurement')
    c['measurements']=[]
    m(c,'government_subsidy_change',-14150000,'currency','1415万元',currency='CNY',value_type='absolute_change',label='2026年上半年同比减少')
    m(c,'tax_late_payment_charge',4890800,'currency','489.08万元',currency='CNY',label='计入当期损益的滞纳金')
    c=find(664)[0];m(c,'approval_date','2026-09-08','category','2026年9月8日',value_type='categorical',label='原文明确的获批日；公开知识时间仍为报道时点')
    for raw in ['10mg','20mg']:physical(c,'drug_component_dose',raw,numeric_value=int(raw[:-2]),physical_unit='milligram')
    COMPLETE.update([49,63,66,67,69,77,81,82,97,100,103,113,114,123,126,127,135,136,139,140,145,146,148,152,154,159,160,161,172,181,182,192,202,209,245,249,266,267,277,284,340,341,352,353,354,357,360,374,518,529,531,535,547,552,573,620,634,641,642,646,664])
    # Same economic action across split/repeated source reports, with source-local
    # evidence and quantities unchanged. No shared-topic collapse of indicators.
    for indices,actor,verb,scope,group in [
      ([130,132],'美国原油期货','quotes','2026年9月14日美国原油期货结算','oil_us_settlement_20260914'),
      ([59,68],'Anthropic','launches','Anthropic发布面向金融顾问的Claude产品','claude_financial_advisors_launch'),
      ([175,176],'贝尔','expands','贝尔萨斯喀彻温省AI数据中心扩容计划','bell_saskatchewan_expansion')]:
        for i in indices:
            for c in find(i):
                if c['actor']==actor and c['verb']==verb:c.update(scope=scope,group=group)

    # Material facts previously mistaken for pure market quotations.
    for i in [344,403,438,476,512,542]:drop(i)
    add(344,'price_measurement','电子纱/布','raises_prices','pricing:increase',quote=seg(344,'消息面上'),scope='9月初电子纱/布新一轮提价，未披露幅度')
    context(344,body(344),'trading_context','板块及公司股价反应仅作同时报道的背景。')
    c=add(403,'price_measurement','金条','reprices',quote=body(403),related=['招商银行','建设银行','工商银行','周生生','亚一金店','老庙黄金'],scope='9月15日银行与品牌金条日价格变动')
    c['effects']=[ef('pricing','mixed',components=[('increase','招商银行、建设银行、工商银行金条'),('decrease','周生生、亚一金店、老庙黄金金条')],reason='同一价格维度不同品牌方向相反，分量同时保留。')]
    m(c,'gold_bar_price_change',4.95,'currency_per_unit','4.95元/克',currency='CNY',denominator='gram',value_type='absolute_change',scope='招商银行金条；较昨日')
    m(c,'gold_bar_price_change',-15,'currency_per_unit','15元/克',currency='CNY',denominator='gram',value_type='absolute_change',scope='老庙黄金金条；较昨日')
    for anchor,metric,value in [('8月居民消费价格','consumer_price_yoy',.8),('工业生产者出厂价格','producer_price_yoy',3.8)]:
        c=add(438,'inflation_release','国家统计局','discloses','inflation:increase',quote=seg(438,anchor),scope='2026年8月'+metric)
        m(c,metric,value,'percent',str(value)+'%',value_type='relative_change',label='2026年8月同比')
    add(438,'employment_release','国家统计局','holds_steady','employment:unchanged',quote=seg(438,'主体就业人群'),scope='30—59岁主体就业人群就业情况与上月及上年同期持平')
    add(476,'liquidity_operation','印度央行','plans_bond_sale','liquidity:decrease',quote=body(476),scope='印度央行拟出售债券回笼资金，金额未披露',status='planned',stage='preannouncement')
    context(476,body(476),'market_context','10年期收益率上涨6bp是债券市场报价，不作回笼金额。')
    add(512,'sentiment_report','Anthropic','calls_for_slowdown','narrative_sentiment:decrease',quote=body(512),scope='Anthropic CEO呼吁放缓模型开发；欧洲芯片股跌幅作为源文背景')
    context(512,body(512),'trading_context','芯片股跌2%—6%，不反推实际削减资本开支。')
    c=add(542,'recommendation_publication','韩国央行','publishes_concentration_analysis',quote=body(542),related=['三星电子','SK海力士'] if 'SK海力士' in body(542) else ['三星电子'],scope='货币信贷报告复盘两家公司的指数涨幅贡献；历史归因，不是营收增长')
    m(c,'index_gain_contribution_share',99,'percent','99%',label='2026年6月KOSPI从8000点至9000点期间')
    COMPLETE.update([344,403,476,512,542])
    D[608]=dict(kind='market_context',reason='云计算公司盘前股价与AI减速讨论；未新增公司经营决策，全文保留为行情背景。')

    # Party policy promises are explicitly party agenda, not personal identity
    # substitution. Conditional election outcome remains mandatory.
    drop(526)
    for anchor,scope in [('第一，','废除对外国贸易伙伴的关税'),('第二，','迫使结束伊朗战争'),('第三，','恢复已到期的平价医疗法案补贴')]:
        add(526,'coverage_update','民主党','proposes',quote=seg(526,anchor),related=['杰弗里斯'],scope=scope,status='planned',stage='policymaker_guidance',condition='民主党在11月赢得众议院多数席位')
    context(526,body(526),'political_condition','未排除弹劾可能；委员会领导安排以选举获胜为前提，没有已经启动弹劾或废税的事实。')

    # Institution-attributed research in long articles has economic information.
    # These anchors were reviewed individually; do not resolve arbitrary people.
    for i in [22,268,367,221]:drop(i)
    research={
      0:[('摩根大通','摩根大通的迈克尔','美联储不加息可能面临制度信誉风险'),('EY Parthenon','EY Parthenon首席经济学家','认为不应因选举延后政策行动')],
      3:[('德意志银行','外汇分析师警告称','日元反弹背景下认为日本央行无需冒险'),('高盛','高盛资深经济学家','除非通胀大超预期，否则9月10月连续加息不太可能'),('花旗','分析师还将密切关注','提示市场脆弱性及日本央行沟通风险')],
      22:[('德国商业银行','德国商业银行最新研判','预计美联储本周加息25bp至3.75%—4.00%'),('伯恩斯坦','投行伯恩斯坦在最新报告','判断市场过度放大AI减速影响，硬件需求并未逆转'),('摩根大通','摩根大通全球及欧洲股票策略主管','盈利韧性和条件性反弹判断'),('摩根大通','基于此，摩根大通','此前8月标普目标由7800上调至8000，EPS预期350美元、同比29%')],
      268:[('CME','截至周一下午','FedWatch本周加息概率超过92%、12月再次加息概率超过75%'),('摩根大通资产管理公司','因此，最终票型','对FOMC反对票及一致性的条件性判断'),('高盛','高盛首席美国经济学家','由按兵不动改为加息的预测与依据'),('穆迪','穆迪首席经济学家','加息政策错误和衰退风险判断'),('Northern Trust','Northern Trust首席经济学家','主张维持利率，观察低收入家庭和经济韧性风险'),('美国企业研究所','美国企业研究所经济政策研究主任','认为市场高估加息概率，剔除能源关税潜在通胀约2.5%'),('Oxford Economics','Oxford Economics首席美国经济学家','仍预计9月按兵不动，承认结果不确定')],
      367:[('华尔街日报','《华尔街日报》','Nick Timiraos对美联储政策及政治压力的署名报道'),('美国企业研究所','美国企业研究所的保守派经济学家','反对临近选举加息，担忧独立性政治共识受损')],
      20:[('美国银行','美国银行经济学家','按兵不动可能带来较高沟通成本'),('LPL Financial','LPL Financial首席股票策略师','首次加息后历史股票回报研究，历史样本不是未来收益预测')],
      23:[('Employ America','Employ America联合创始人','估计超预期通胀约三分之一来自AI投资融资'),('富国银行投资研究所','富国银行投资研究所全球','判断高利率结构性因素持续')],
    }
    for i,items in research.items():
        paras=[p.strip() for p in re.split(r'\n\s*\n',body(i)) if p.strip()]
        for actor,anchor,scope in items:
            p=next(p for p in paras if anchor in p)
            # Select consecutive explanatory paragraphs through the next authored
            # boundary where needed; the full document remains auditable below.
            c=add(i,'recommendation_publication',actor,'publishes_assessment',quote=p,scope=scope,assertion='expectation',status='planned',stage='market_expectation',partial=True)
            if i==367 and actor=='华尔街日报':c['participants'].append(('Nick Timiraos','related'))
            if i==22 and anchor=='基于此，摩根大通':
                m(c,'prior_index_target',7800,'index_point','7800点',label='此前目标；报道明确该修订发生在8月')
                m(c,'revised_index_target',8000,'index_point','8000点',label='8月已作出的年末预测，不能标作9月新修订')
                m(c,'forecast_eps',350,'currency_per_unit','350美元',currency='USD',denominator='share',label='预期每股收益')
                m(c,'forecast_eps_yoy',29,'percent','29%',value_type='relative_change')
            if i==268 and actor=='CME':
                m(c,'market_implied_hike_probability_lower_bound',92,'percent','超过92%',qualifier='exclusive_lower_bound',label='本周会议')
                m(c,'market_implied_hike_probability_lower_bound',75,'percent','超过75%',qualifier='exclusive_lower_bound',label='12月再次加息')
            if i==268 and actor=='美国企业研究所':m(c,'estimated_underlying_inflation',2.5,'percent','2.5%',qualifier='approximate')
    # Explicit corporate risk-control actions and institutional views in AI story.
    for i,anchor,actor,sub,verb,fx in [
      (22,'周末，人工智能新贵','Anthropic','sentiment_report','calls_for_slowdown','narrative_sentiment:decrease'),
      (221,'Anthropic首席执行官','Anthropic','sentiment_report','calls_for_slowdown','narrative_sentiment:decrease'),
      (221,'奥尔特曼还在X平台','OpenAI','coverage_update','supports_safety_framework',''),
      (221,'微软也发布','微软','coverage_update','publishes_training_code',''),
      (221,'与此同时，Anthropic与特朗普政府','Anthropic','lawsuit_filing','challenges','legal_risk:increase')]:
        p=next(p.strip() for p in re.split(r'\n\s*\n',body(i)) if anchor in p)
        add(i,sub,actor,verb,fx,quote=p,partial=True)
    # A legal outcome needs a supported actor; retain court identity gap rather
    # than inventing a named court from the phrase 'a federal judge'.
    context(221,'一名联邦法官近日裁定Anthropic胜诉，认定政府的相关行动违法。','unresolved_legal_actor','裁判结果有信息，但原文未给出可解析的法院；保留结果及契约缺口。')
    G.append(dict(source_index=221,kind='unresolved_legal_actor',quote='一名联邦法官近日裁定Anthropic胜诉，认定政府的相关行动违法。',reason='未给出法院身份；不制造机构实体。'))

    # Additional high-information paragraphs, with fact-specific measurements.
    paras=lambda i:[p.strip() for p in re.split(r'\n\s*\n',body(i)) if p.strip()]
    def pquote(i,anchor):return next(p for p in paras(i) if anchor in p)
    c=add(6,'recommendation_publication','国际能源署','forecasts_supply_loss',quote=pquote(6,'国际能源署'),scope='IEA预计2026年全球石油供应减少570万桶/日、约6%；原文披露上周五预测',assertion='expectation',status='planned',stage='market_expectation',partial=True)
    physical(c,'forecast_daily_oil_supply_change','下降570万桶',numeric_value=-5700000,physical_unit='barrel/day',value_type='absolute_change')
    m(c,'forecast_oil_supply_change_pct',-6,'percent','6%',value_type='relative_change',qualifier='approximate')
    c=add(6,'production_measurement','沙特','reduces_output','production:decrease',quote=pquote(6,'沙特向欧佩克'),scope='沙特报告2026年8月原油日产量与战前2月对比',partial=True)
    physical(c,'august_daily_oil_output','620万桶',numeric_value=6200000,physical_unit='barrel/day')
    physical(c,'february_daily_oil_output','1090万桶',numeric_value=10900000,physical_unit='barrel/day')
    c=add(19,'recommendation_publication','国际清算银行','discloses_leverage_analysis',quote=pquote(19,'数据显示'),scope='BIS报告中的科技私募信贷规模及构成变化，历史比较不作当日新融资',partial=True)
    for metric,v,raw,label in [('technology_private_credit',22000000000,'220亿美元','2010年约值'),('technology_private_credit_lower_bound',1e12,'1万亿美元','2025年超过'),('technology_total_loans_approx',2.5e12,'2.5万亿美元','各类贷款存量近')]:m(c,metric,v,'currency',raw,currency='USD',label=label,qualifier='lower_bound' if '超过' in label else 'approximate')
    for v,raw,label in [(22,'22%','2010年'),(44,'44%','2025年')]:m(c,'technology_private_credit_share',v,'percent',raw,label=label)

    # Revisit numbered digests including circled nested lists. Classification
    # rules below are explicit annotations for the saved, reviewed clauses.
    digest_rules=[
      ('胡塞武装','胡塞武装','conflict_outbreak','attacks','operational_risk:increase'),
      ('以色列炮兵','以色列','conflict_outbreak','attacks','operational_risk:increase'),
      ('也门政府军','也门政府军','conflict_outbreak','attacks','operational_risk:increase'),
      ('波斯湾海峡管理局','波斯湾海峡管理局','transport_restriction','updates_restricted_vessels','trade_barriers:increase'),
      ('油轮租赁成本','波罗的海交易所','cost_measurement','rises','cost:increase'),
      ('伊朗查封','伊朗','coverage_update','seizes_assets',''),
      ('伊朗将举行','伊朗','coverage_update','plans_exercise',''),
      ('伊朗革命卫队称霍尔木兹','伊朗革命卫队','transport_restriction','maintains_controls','trade_barriers:unchanged'),
      ('路透调查','路透','recommendation_publication','publishes_rate_survey',''),
      ('吕梁离石','Mysteel','recommendation_publication','discloses_mine_shutdown',''),
      ('多晶硅基地复产','SMM','recommendation_publication','forecasts_polysilicon_output',''),
      ('RKAB','印尼能源与矿产资源部','coverage_update','sets_application_conditions',''),
      ('上海航运交易所','上海航运交易所','price_measurement','rises','pricing:increase'),
      ('钢材社会库存','中钢协','industry_inventory_update','declines','inventory:decrease'),
      ('铁矿石到港总量','Mysteel','recommendation_publication','discloses_ore_arrivals',''),
      ('全球铁矿石发运','Mysteel','recommendation_publication','discloses_ore_shipments',''),
      ('深圳市房地产中介协会','深圳市房地产中介协会','sales_measurement','rises','demand:increase'),
      ('巴西商贸部','巴西商贸部','commodity_supply_update','discloses_exports','supply_availability:increase'),
      ('棕榈油商业库存','Mysteel','recommendation_publication','discloses_oil_inventories',''),
      ('克里姆林宫','克里姆林宫','coverage_update','assesses_energy_conditions',''),
      ('海伦石化','海伦石化','facility_restart','resumes','production:increase'),
      ('Rosenthal','上期所','coverage_update','approves_delivery_brand',''),
      ('Papeteries du Léman','Papeteries du Léman','facility_suspension','suspends','production:decrease'),
      ('三元材料','鑫椤锂电','recommendation_publication','forecasts_battery_output',''),
      ('锌锭现货社会库存','Mysteel','recommendation_publication','discloses_zinc_inventory',''),
      ('西南基地逐步','Mysteel','recommendation_publication','discloses_polysilicon_cuts',''),
      ('供需压力不改','中信期货','recommendation_publication','assesses_glass_soda_ash',''),
      ('地缘风暴引爆','光大期货','recommendation_publication','assesses_oil_supply_risk',''),
      ('台积电3nm','台积电','demand_guidance','faces_excess_demand','demand:increase'),
      ('TrendForce','TrendForce','recommendation_publication','publishes_memory_assessment',''),
      ('加码薪酬','三星','coverage_update','increases_retention_incentives',''),
      ('韩国央行','韩国央行','recommendation_publication','publishes_concentration_analysis',''),
      ('中证协','中证协','coverage_update','requires_internal_checks',''),
      ('法国下调','法国','coverage_update','lowers_growth_forecast',''),
      ('财政部决定开展','财政部','liquidity_operation','plans_market_making','liquidity:unknown'),
    ]
    # Register only actually observed names with reviewed entity types.
    EXTRA_ENTITIES['organization']+='~路透~三星'
    EXTRA_ENTITIES['government']+='~克里姆林宫'
    excluded_digest_words=['AI将接管世界','加州州长纽森','散播各种威胁叙事','沙特王储会见','今日重要期货数据','10:00，中国国家统计局','待定，马来西亚','20:00，巴西','宏观要闻']
    for d in g['DIGEST_AUDIT']:
        if d['status']!='requires_review':continue
        i=d['source_index'];original=d['quote']
        # Drop section labels and stop the final article at a schedule heading.
        q=re.split(r'\n\s*(?:今日重要期货数据和事件一览|全球期货市场异动|金属热点资讯|农产品热点资讯|黑色系热点资讯|能源化工热点资讯|国内要闻|国际新闻：|其他情况：|霍尔木兹海峡：|其他：|个股新闻)\s*',original)[0].strip()
        parts=[x.strip() for x in re.split(r'[①②③④⑤⑥⑦⑧⑨]',q) if x.strip()]
        decisions=[]
        for q in parts:
            if any(q in c['quote'] for c in find(i)):
                decisions.append('already_anchored');continue
            if any(w in q for w in excluded_digest_words) or q in ['中东局势——','宏观要闻']:
                context(i,q,'low_information_or_schedule','已阅：一般立场、会面安排或日历标题，无新增具体经济结果。');decisions.append('excluded');continue
            # Monetary quantities need separate dimensions and accurate scales.
            if '央行' in q and any(w in q for w in ['M2','社会融资','广义货币']):
                for clause in re.split(r'(?<=[。；])',q):
                    if not clause.strip():continue
                    metric=next((v for k,v in [('M2','m2'),('M1','m1'),('M0','m0'),('规模增量','social_financing_flow'),('规模存量','social_financing_stock'),('投放现金','cash_issuance')] if k in clause),None)
                    if not metric:continue
                    c=add(i,'liquidity_operation','央行','discloses_money_statistics','liquidity:unknown',quote=clause,scope=metric+'；存量、同比和流量分别保留，不能据此推出当日净流动性',partial=True)
                    stats(c,metric)
                decisions.append('extracted');continue
            matched=False
            for anchor,actor,sub,verb,fx in digest_rules:
                if anchor not in q or actor not in body(i):continue
                # Generic attack language is inappropriate for conditional threats.
                if actor=='胡塞武装' and not any(w in q for w in ['袭击了','打击了']):continue
                status='planned' if verb.startswith(('plans','forecasts')) else 'reported'
                c=add(i,sub,actor,verb,fx,quote=q,scope=q,partial=True,status=status,stage='market_expectation' if sub=='recommendation_publication' else None)
                if sub=='recommendation_publication':c['assertion']='expectation' if verb.startswith(('forecasts','assesses')) else 'statement'
                # Quotes preserve all detail. Multi-quantity survey/commodity
                # passages are not certified complete merely by stats matching.
                if sub not in ['recommendation_publication','coverage_update']:stats(c,{'cost_measurement':'tanker_charter_cost','price_measurement':'freight_index','industry_inventory_update':'steel_inventory','sales_measurement':'housing_transactions','commodity_supply_update':'commodity_export','facility_restart':'plant_capacity','facility_suspension':'plant_capacity','transport_restriction':'restricted_vessel_count'}.get(sub,'conflict_scale'))
                matched=True;decisions.append('extracted');break
            if matched:continue
            if any(w in q for w in ['股价','ETF','LOF','指数','国债收益率','主力合约','期货普遍','基本金属全线','国际农产品期货','主力资金流向','10年期美债收益率']):
                context(i,q,'market_context','市场价格/基金溢价与交易安排保留原文，不伪造经营事件。');decisions.append('market_context');continue
            # No silent omission: remaining source facts retain explicit typed
            # review outcome and exact evidence, not gold-negative labels.
            context(i,q,'representation_gap','本条有潜在经济信息；现有候选未完整结构化，不能充当负样本。')
            decisions.append('representation_gap')
        d['review_decisions']=decisions
        d['status']='reviewed_with_representation_gap' if 'representation_gap' in decisions else 'reviewed_extracted_or_context'
        d['reason']='逐条复核，事件、背景、低信息量排除及表示缺口在review_context中可追溯。'

    # Every retained raw source still has its own output. Low-priority source
    # assertions do not erase material developments elsewhere in long articles.
    g['CURATION_AUDIT']=CURATION;g['REVIEW_CONTEXT']=CONTEXT;g['REVIEWED_COMPLETE']=COMPLETE



