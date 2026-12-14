"""Source-local digest completion; never inherit facts absent from the digest."""
from copy import deepcopy
import re
EXTRA_ENTITIES={'product':'纳指科技ETF景顺~纳指ETF国泰'}

def apply(g):
    C=g['C'];body=g['body'];add=g['add'];m=g['measurement'];p=g['physical'];seg=g['segment']
    ctx=g['REVIEW_CONTEXT'];complete=g['REVIEWED_COMPLETE'];gaps=g['GAPS']
    def cs(i):return [c for c in C if c['source_index']==i]
    def para(i,start):return next(x.strip() for x in body(i).splitlines() if x.strip().startswith(start))
    def pick(actor):return next(c for c in cs(18) if c['actor']==actor)
    def num(c,metric,v,raw,unit='percent',**kw):return m(c,metric,v,unit,raw,**kw)
    def context(i,q,kind,reason):
        assert q in body(i)
        ctx.append(dict(source_index=i,quote=q,kind=kind,reason=reason,provenance='source_grounded'))
    # Airports are distinct measured entities, and header figures must not be
    # counted again as a second observation.
    C[:]=[c for c in C if c['source_index']!=657]
    for airport,pax,pr,cargo,cr in [('浦东国际机场',8313700,4.61,397100,13.48),('虹桥国际机场',4445600,-.13,35500,-4.75)]:
        for kind,value,growth in [('passenger',pax,pr),('cargo',cargo,cr)]:
            c=add(657,'production_measurement',airport,'discloses_throughput','production:'+('increase' if growth>0 else 'decrease'),scope='2026年8月'+airport+kind+'吞吐量及同比',related=['上海机场'])
            raw=('831.37万人次' if airport=='浦东国际机场' else '444.56万人次') if kind=='passenger' else ('39.71万吨' if airport=='浦东国际机场' else '3.55万吨')
            if kind=='passenger':num(c,'passenger_throughput',value,raw,'count',label='2026年8月人次')
            else:p(c,'cargo_throughput',raw,numeric_value=value,physical_unit='tonne')
            num(c,kind+'_throughput_yoy',growth,str(abs(growth))+'%',value_type='relative_change',label='2026年8月同比')
    # Full paragraphs of these announcements carry the same facts as separately
    # reviewed flashes. Require all literal quantities and subject mentions before
    # reusing their annotations; bind fresh evidence to THIS document.
    for source,start,actors in [
        (638,'众泰汽车发布',{'众泰汽车'}),(630,'德马科技公告',{'德马科技'}),
        (639,'艾芬达公告',{'艾芬达'}),(663,'嘉化能源公告',{'嘉化能源'}),
        (666,'君正集团公告',{'君正集团'}),(657,'上海机场公告',{'上海机场','浦东国际机场','虹桥国际机场'}),
        (633,'吉祥航空公告',{'吉祥航空'}),(653,'城地香江公告',{'香江科技（集团）股份有限公司'}),
        (646,'寿仙谷公告',{'寿仙谷'}),
    ]:
        q=para(18,start)
        C[:]=[c for c in C if not(c['source_index']==18 and c['actor'] in actors)]
        for original in list(cs(source)):
            assert original['actor'] in q
            assert all(mm['raw'] in q for mm in original['measurements']),(source,q)
            group='reviewed_20260914_announcement_'+str(source)+'_'+original['verb']+'_'+str([mm['metric'] for mm in original['measurements']])
            original['group']=group
            if original['scope']==original['quote']:original['scope']=original['actor']+'：'+original['verb']+'；20260914公告'
            c=deepcopy(original);c.update(source_index=18,quote=q)
            c['participants']=[(n,r) for n,r in c['participants'] if n in q]
            C.append(c)
            for gap in list(gaps):
                if gap['source_index']==source and gap.get('metric') in {mm['metric'] for mm in c['measurements']}:
                    x=deepcopy(gap);x['source_index']=18;gaps.append(x)
        context(18,q,'reviewed_repeated_announcement','与独立快讯逐字段核对；仅复用本段已经出现的事实，单独绑定本稿证据和时点。')
    # A shorter digest only says restart PROGRESS; no trial/sales fields copied.
    for c in cs(269):
        if c['actor']=='众泰汽车':c.update(verb='advances_restart',status='planned',certainty='possible',scope='推进复工复产并面临资金压力；本摘要未提供独立快讯全部细节')
    c=pick('香山股份');c['measurements']=[]
    num(c,'proposed_target_equity_share',100,'100%',label='收购武珞智慧全部股权，非增长率')
    num(c,'tentative_transaction_consideration',800000000,'8亿元','currency',currency='CNY')
    num(c,'target_cumulative_adjusted_profit_commitment',400000000,'4亿元','currency',currency='CNY',qualifier='inclusive_lower_bound',label='2027–2029年累计扣非净利承诺，非年度利润')
    c=pick('闽东电力');c['measurements']=[]
    num(c,'project_revenue_expectation_2026',0,'不会产生收入','currency',currency='CNY',label='未开工/未投产参股海上风电项目；非集团全年零收入')
    c['scope']='未开展算电协同、绿电直连及数据中心合作；参股海风项目2026年预计无收入利润'
    for actor in ['苏州昀冢电子科技股份有限公司','中粮糖业']:
        c=pick(actor);c['measurements']=[]
        context(18,c['quote'],'market_context','异动幅度为股价背景，不能当作经营增长率。业务澄清仍保留。')
    c=pick('广东播恩投资有限公司');c['measurements']=[]
    num(c,'aggregate_equity_consideration',112000000,'1.12亿元','currency',currency='CNY',label='正文款项；标题1.13亿元与正文冲突，不暗中择一掩盖')
    num(c,'each_target_acquired_equity_share',100,'100%',label='三家标的各100%股权')
    context(18,seg(18,'播恩集团：拟1.13亿元'),'source_conflict','标题1.13亿元、正文1.12亿元冲突；采用正文量并显式保留冲突。')
    c=pick('联科科技');c['measurements']=[]
    num(c,'planned_project_investment',1000000000,'10亿元','currency',currency='CNY',qualifier='approximate')
    for product in ['silica','carbon_black']:p(c,'planned_'+product+'_annual_capacity','10万吨/年',numeric_value=100000,physical_unit='tonne/year')
    c=pick('金天钛业');c['measurements']=[]
    for metric,v,raw in [('planned_equity_proceeds_cap',300000000,'3亿元'),('project_total_investment',376000000,'3.76亿元')]:num(c,metric,v,raw,'currency',currency='CNY')
    num(c,'subscriber_count_cap',35,'35名','count',qualifier='upper_bound')
    num(c,'issue_price_reference_ratio_floor',80,'80%',qualifier='lower_bound',label='定价基准日前20个交易日均价')
    num(c,'new_shares_preissue_capital_ratio_cap',30,'30%',qualifier='upper_bound')
    p(c,'issue_lockup_period','6个月',numeric_value=6,physical_unit='calendar_month')
    c=pick('贵州省能源局');p(c,'approval_validity','两年内',numeric_value=2,physical_unit='calendar_year')
    c=pick('佰仁医疗');p(c,'indicated_annulus_diameter_upper','≤23mm',numeric_value=23,physical_unit='millimetre')
    c=pick('厦门国贸')
    for mm in c['measurements']:
        if mm['raw']=='49%':mm.update(metric='equity_subscription_ownership_share',value_type='level')
    add(18,'coverage_update','厦门国贸','approves_qualification_application',quote=c['quote'],scope='董事会同意申请菜粕期货交割厂库资质；非已获交易所批准',status='planned',related=['郑州商品交易所'])
    c=pick('华能国际');c['measurements']=[]
    num(c,'commercial_paper_issued_principal',2500000000,'25亿元','currency',currency='CNY')
    num(c,'commercial_paper_tenor',68,'68天','calendar_day')
    num(c,'commercial_paper_unit_face_value',100,'100元','currency',currency='CNY')
    num(c,'commercial_paper_coupon_rate',1.32,'1.32%')
    # Explicit periods/product scope for parallel operating statistics.
    for c in cs(18):
        if c['actor']=='招商港口':
            cargo='container' if 'container' in c['scope'] else 'bulk_cargo'
            for j,mm in enumerate(c['measurements']):
                period='2026年8月' if j<2 else '2026年1至8月累计'
                mm.update(metric=cargo+('_throughput' if j%2==0 else '_throughput_yoy'),label=period,scope=period+' '+cargo)
            c['scope']='2026年8月及1至8月累计 '+cargo+' 吞吐量；各期同比方向独立'
            c['effects']=[] # Monthly decrease and cumulative change differ.
        if c['actor']=='天马科技' and c['verb']=='discloses_output':
            c['measurements']=[mm for mm in c['measurements'] if mm['unit']['code']!='currency_per_unit']
            labels=['2026年8月总出池','2026年8月外销','2026年8月自用','2026年1至8月总出池','2026年1至8月外销','2026年1至8月自用']
            for mm,label in zip(c['measurements'],labels):mm.update(label=label,scope=label,metric='eel_harvest_'+('ytd_' if '1至8月' in label else 'august_')+('total' if '总出池' in label else 'external_sales' if '外销' in label else 'internal_use'))
    # Share-transfer notices disclose sellers' secondary trades; none creates or
    # cancels issuer shares. All role/term distinctions are retained in the quote.
    for c in cs(18):
        if c['verb']!='discloses_share_transfer':continue
        c['effects']=[]
        for mm in c['measurements']:
            if mm['unit']['code']=='percent':mm['value_type']='level';mm['metric']='disclosed_shareholding_or_transfer_ratio'
        if c['actor']=='美年健康':
            p(c,'notice_waiting_period','15个交易日',numeric_value=15,physical_unit='trading_day');p(c,'sale_window','3个月',numeric_value=3,physical_unit='calendar_month')
        if c['actor']=='东来技术':
            p(c,'notice_waiting_period','15个交易日',numeric_value=15,physical_unit='trading_day');p(c,'sale_window','六个月',numeric_value=6,physical_unit='calendar_month')
        if c['actor']=='工大科雅':p(c,'minimum_lockup_period','18个月',numeric_value=18,physical_unit='calendar_month')
        if c['actor']=='楚天龙':
            p(c,'notice_waiting_period','十五个交易日',numeric_value=15,physical_unit='trading_day');p(c,'sale_window','3个月',numeric_value=3,physical_unit='calendar_month')
        if c['actor']=='金科环境':
            num(c,'allocated_investor_count',11,'11家','count');num(c,'bidding_investor_count',19,'19家','count');num(c,'valid_subscription_multiple',2.9,'2.9倍','ratio')
    c=next(c for c in cs(18) if c['actor']=='百傲化学' and c['verb']=='repurchases')
    num(c,'repurchased_share_of_total',.07,'0.07%')
    context(18,para(18,'高凯技术公告'),'market_context','经营无重大变化；1878.28万流通股、18.79%、324.41元、146.49/44.25倍和异动幅度为估值/市场风险背景，保留原文，不伪造业绩事件。')
    context(18,'5天4板','market_context','众泰炒作热度高，须与试制进展和资金风险共同阅读。')
    complete.add(18)

    for i in [279,289,591,624,450,523,549]:
        context(i,body(i),'reviewed_digest_context','逐项复核源文本；市场行情和常规政治原则单列背景，具名经济动作按实际/计划/条件分别保留。')
    c=next(c for c in cs(279) if c['actor']=='远见控股');c['measurements']=[]
    for v,raw,q in [(-440000000,'4.4亿港元','range_lower'),(-437000000,'4.37亿港元','range_upper')]:num(c,'forecast_attributable_net_loss',v,raw,'currency',currency='HKD',qualifier=q)
    add(279,'coverage_update','广汽集团','resumes_trading',quote=seg(279,'广汽集团('),scope='今天上午9时恢复买卖，与拟发股收购分开')
    for actor in ['纳指科技ETF景顺','纳指ETF国泰']:
        add(289,'coverage_update',actor,'temporarily_halts_trading',quote=seg(289,actor),scope='因溢价今日临时停牌至10:30；其他基金仅风险提示')
    for c in cs(591):
        c.update(status='planned',assertion='expectation',stage='market_expectation',certainty='possible')
        if c['actor'] in ['法巴银行','德意志银行']:num(c,'forecast_hike_count',3,'三次' if '三次' in c['quote'] else '3次','count',label='法巴至2027年1月、德银至2027年3月，见本条原文')
        if c['actor']=='高盛' and '4900' in c['quote']:
            c['measurements']=[];num(c,'year_end_gold_price_forecast',4900,'4900美元','currency',currency='USD',label='原文未提供每盎司等分母，不能从常识补入')
        if c['actor']=='小摩':c['scope']='2026年9月和12月各预计加息25bp；两次预测，不是已加50bp'
    for c in cs(624):
        if c['actor']=='智谱':num(c,'next_glm_research_proceeds_allocation',60,'六成',label='募集净额用途比例，非收入增长')
    # These headlines do not name the issuer. Preserve explicit unresolved
    # candidates rather than manufacturing a department from another document.
    for anchor in ['从源头排查','全球首个人工智能']:
        q=seg(523,anchor)
        actor='矿山' if '矿山' in q else '我国'
        add(523,'coverage_update',actor,'publishes_standard',quote=q,scope=q,gap='本摘要未披露标准制定/发布主体；不能借用其他报道填入')
    complete.update([279,289,591,624,450,523,549])

    for i in [48,216,226,228,269]:
        for c in list(cs(i)):
            if c['actor']=='工信部' and ('座谈会' in c['quote'] or '要强化供需平衡' in c['quote']):
                C.remove(c);context(i,c['quote'],'low_information_excluded','工作会议或原则表态，没有具体新增条款。');continue
            if c['actor']=='证监会' and '账期' in c['quote']:
                c.update(subtype='coverage_update',verb='comments_on_payment_terms',effects=[],scope='多部门就账期问题表态；本摘要未给新规则细节')
            if c['actor']=='央行' and c['verb']=='plans_operation' and '6个月' in c['quote']:
                p(c,'planned_operation_tenor','6个月',numeric_value=6,physical_unit='calendar_month')
            if c['actor']=='央行' and 'social_financing_flow_value' in [mm['metric'] for mm in c['measurements']]:
                for mm in c['measurements']:
                    if mm['raw']=='2.64万亿元':mm.update(metric='social_financing_flow_yoy_change',value=-2640000000000,value_type='absolute_change',label='2026年前8个月比上年同期少')
                    else:mm.update(metric='social_financing_flow_ytd',label='2026年前8个月累计增量')
            if c['actor']=='欧盟' and '15岁' in c['quote']:p(c,'proposed_age_threshold','15岁',numeric_value=15,physical_unit='year_of_age')
            if c['actor']=='众泰汽车':
                c['measurements']=[]
                add(i,'cash_flow_measurement','众泰汽车','faces_funding_pressure','liquidity:decrease',quote=c['quote'],scope='公司仍面临资金压力，复工推进不等于正式量产')
                context(i,c['quote'],'market_context','5天4板仅为炒作热度，不是复工所需5天。')
            if c['actor'] in ['香山股份','华之杰']:
                for mm in c['measurements']:
                    if mm['raw']=='100%':mm.update(metric='target_equity_share',value_type='level')
            if c['actor']=='行云科技':p(c,'framework_order_duration','5年期',numeric_value=5,physical_unit='calendar_year')
        if i in [216,226]:
            q=seg(i,'泽连斯基：')
            add(i,'coverage_update','泽连斯基','offers_conditional_energy_truce',quote=q,scope='俄方停止袭击关键基础设施才对等停止；不确认已经达成双边协议',status='planned',condition='俄方停止袭击乌关键基础设施')
            q=seg(i,'伊朗：沙特')
            add(i,'coverage_update','伊朗','reports_meeting_postponement',quote=q,scope='称沙特要求推迟地区会议；伊方归因不作各方共同确认',certainty='uncertain')
    # Scope and reference role are authored per data series, not inferred from
    # whichever percentage happened to occur first in a paragraph.
    for i in [228,239]:
        for c in list(cs(i)):
            if c['actor']=='河南亚新钢铁':
                c['measurements']=[]
                num(c,'furnaces_under_maintenance',2,'2座','count');p(c,'furnace_volume_each','630m³',numeric_value=630,physical_unit='cubic_metre')
                p(c,'daily_hot_metal_loss','0.4万吨',numeric_value=-4000,physical_unit='tonne/day',value_type='absolute_change')
                p(c,'tentative_maintenance_duration','2个月',numeric_value=2,physical_unit='calendar_month')
            if c['actor']=='E3 Lithium':
                c['measurements']=[];p(c,'annual_supply_cap','至多5000吨',numeric_value=5000,physical_unit='tonne/year')
                p(c,'framework_duration','五年内',numeric_value=5,physical_unit='calendar_year')
                c.update(status='planned',certainty='possible',condition='非约束性框架后续落实')
            if c['actor']=='美国农业部' and '收割率' in c['quote']:
                c['measurements']=[]
                for metric,v,raw,label in [('soybean_harvest_progress',6,'6%','截至9月13日当周实际'),('soybean_harvest_consensus',4,'4%','市场预估'),('soybean_good_excellent_condition',58,'58%','当周实际')]:num(c,metric,v,raw,label=label)
                num(c,'soybean_good_excellent_consensus',58,'符合预期',label='原文明示符合58%的预期')
                if '五年均值' in c['quote']:
                    for metric,v,raw,label in [('soybean_harvest_prior_year',5,'5%','去年同期'),('soybean_harvest_five_year_mean',3,'3%','五年均值'),('soybean_condition_prior_week',58,'前一周亦为58%','前一周'),('soybean_condition_prior_year',63,'63%','去年同期')]:num(c,metric,v,raw,label=label)
            if c['actor']=='AgRural':
                c['measurements']=[]
                num(c,'soybean_planting_progress',.4,'0.4%',label='2026/27年度截至上周四')
                num(c,'soybean_planting_prior_week',.05,'0.05%',label='前一周')
                if '玉米' in c['quote']:
                    for metric,v,raw in [('corn_planting_progress',22,'22%'),('corn_planting_prior_week',17,'17%'),('corn_planting_prior_year',17,'17%')]:num(c,metric,v,raw,label='巴西中南部首季玉米')
            if c['actor']=='美国农业部' and '出口检验量' in c['quote']:
                c['measurements']=[]
                for metric,v in [('soybean_export_inspections',672759),('soybean_prior_week_revised',464732),('soybean_prior_week_initial',422016),('corn_export_inspections',1525481),('corn_prior_week_revised',1674776),('corn_prior_week_initial',1662496),('soybean_shipments_to_mainland_china',328245)]:
                    raw=str(v)+'吨'
                    if raw in c['quote']:p(c,metric,raw,numeric_value=v,physical_unit='tonne')
            if c['actor']=='隆众资讯':
                for mm in c['measurements']:
                    if mm['raw'] in ['2.49万吨','1.1万吨']:
                        mm['metric']='inventory_change';mm['label']='较上周四减少，category保留绝对数量，负号数值在单位审计'
                        for gap in gaps:
                            if gap['source_index']==i and gap.get('raw_value_text')==mm['raw']:
                                gap.update(numeric_value=-abs(gap['numeric_value']),intended_value_type='absolute_change')
    # Remove the short recap only when a longer assertion in the SAME document
    # contains every character of it and has the same actor/action/taxonomy.
    remove=[]
    for a in cs(228):
        if any(a is not b and a['actor']==b['actor'] and a['verb']==b['verb'] and a['subtype']==b['subtype'] and len(a['quote'])<len(b['quote']) and a['quote'] in b['quote'] for b in cs(228)):remove.append(a)
    for c in remove:C.remove(c)
    for c in cs(228):
        if c['actor']=='路透':
            for metric,v,raw,u in [('current_poll_sample',101,'101名','count'),('current_hike_respondents',86,'86人','count'),('prior_poll_sample',93,'93名','count'),('prior_hold_respondents',65,'65人','count')]:num(c,metric,v,raw,u)
            num(c,'forecast_rate_lower',3.75,'3.75%');num(c,'forecast_rate_upper',4,'4.00%')
        if c['actor']=='高盛':num(c,'forecast_rate_change',25,'25个基点','basis_point')
        if c['actor']=='波斯湾海峡管理局':num(c,'restricted_vessel_count',77,'77艘','count')
        if c['actor']=='上海航运交易所':num(c,'europe_route_settlement_index','2908.30点','2908.30点','category',value_type='categorical')
        if c['actor']=='Mysteel' and c['verb']=='discloses_mine_shutdown' and '100万吨' in c['quote']:p(c,'approved_mine_capacity','100万吨',numeric_value=1000000,physical_unit='tonne',value_type='level')
        if c['actor']=='Mysteel' and c['verb'] in ['discloses_ore_arrivals','discloses_ore_shipments','discloses_oil_inventories','discloses_zinc_inventory']:
            c['measurements']=[]
            maps={
              'discloses_ore_arrivals':[('ports47_arrivals',28975000,'2897.5万吨'),('ports47_weekly_change',1979000,'197.9万吨'),('ports45_arrivals',27372000,'2737.2万吨'),('ports45_weekly_change',1133000,'113.3万吨'),('north6_arrivals',13500000,'1350.0万吨'),('north6_weekly_change',-2627000,'262.7万吨')],
              'discloses_ore_shipments':[('global_ore_shipments',35171000,'3517.1万吨'),('global_ore_weekly_change',1587000,'158.7万吨'),('australia_brazil_shipments',28422000,'2842.2万吨'),('australia_brazil_weekly_change',1433000,'143.3万吨')],
              'discloses_oil_inventories':[('palm_oil_stock',939700,'93.97万吨'),('palm_oil_stock_change',37600,'3.76万吨'),('soybean_oil_stock',1494400,'149.44万吨'),('soybean_oil_stock_change',34900,'3.49万吨')],
              'discloses_zinc_inventory':[('zinc_stock',199200,'19.92万吨'),('zinc_change_since_sep10',-2600,'0.26万吨'),('zinc_change_since_sep7',-5300,'0.53万吨')],
            }
            for metric,v,raw in maps[c['verb']]:p(c,metric,raw,numeric_value=v,physical_unit='tonne',value_type='absolute_change' if 'change' in metric else 'level')
            if c['verb']=='discloses_oil_inventories':
                num(c,'palm_oil_stock_growth',4.17,'4.17%',value_type='relative_change');num(c,'soybean_oil_stock_growth',2.39,'2.39%',value_type='relative_change')
        if c['actor']=='Mysteel' and c['verb']=='discloses_polysilicon_cuts':p(c,'affected_monthly_production','4000吨',numeric_value=4000,physical_unit='tonne/month')
        if c['actor']=='深圳市房地产中介协会':num(c,'existing_property_transaction_count',1395,'1395套','count');num(c,'existing_residential_transaction_count',1272,'1272套','count')
        if c['actor']=='鑫椤锂电':
            for metric,v,raw in [('ternary_material_mom',-15,'-15%'),('lfp_material_mom',6,'+6%'),('ternary_battery_mom',-7.36,'-7.36%'),('lfp_battery_mom',7.12,'+7.12%'),('total_battery_mom',5.2,'+5.2%'),('storage_battery_mom',4.01,'+4.01%')]:num(c,metric,v,raw,value_type='relative_change',label='9月产量预估环比')
        if c['actor']=='巴西商贸部':
            # Cumulative month-to-date and whole prior September are not aligned;
            # only daily-average growth has an explicit comparable denominator.
            labels=['2026年9月前8个工作日累计','去年9月全月','本期日均','去年9月日均','日均同比']
            for j,mm in enumerate(c['measurements']):mm['label']=labels[j]
            num(c,'elapsed_workdays',8,'8个工作日','count')
        if c['actor']=='中钢协':
            for mm in c['measurements']:
                mm['label']='9月上旬21城5品种钢材；环比、较年初、同比按原文区分'
            num(c,'sample_city_count',21,'21个','count');num(c,'product_category_count',5,'5大品种','count')
    for i in [48,199,216,226,228,229,239,269]:
        context(i,body(i),'reviewed_digest_context','全文逐项复核；相同正文内短摘要被更完整同项涵盖时只保留一份。背景行情、日程和重复政治口号不当新增措施；未具名自然人/发布机构继续隔离。')
    complete.update([48,199,216,226,228,229,239,269])
    for x in ctx:
        if x['kind']=='representation_gap' and x['source_index'] in [216,226,523]:
            if any(c['quote'] in x['quote'] or x['quote'] in c['quote'] for c in cs(x['source_index'])):
                x.update(kind='candidate_repaired',reason='已增加本源候选；具名伊朗会议延期进入事件，未具名标准发布主体仍在隔离审计。')
    # Refresh earlier review labels after the corrective passes; annotation is
    # not the same as successful actor resolution or full semantic accuracy.
    for row in g['DIGEST_AUDIT']:
        decisions=[x['kind'] for x in ctx if x['source_index']==row['source_index'] and x['quote']==row['quote']]
        if row['status'].startswith('reviewed') and decisions:
            row['review_decisions']=sorted(set(decisions))
            row['status']='reviewed_with_representation_gap' if 'representation_gap' in decisions else 'reviewed_candidates_or_context'
            row['reason']='已按修复后的逐项决定更新；candidate_repaired仍须查看quarantined_candidates确认能否落库。'
