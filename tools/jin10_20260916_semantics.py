"""Source-grounded extraction decisions for the fixed 20260916 Jin10 window.

The rules below are bounded to the frozen manifest. They intentionally favor
literal subjects, explicit actions and lossless values over inferred entities.
"""
from collections import defaultdict
import hashlib,json,re
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'data/structured_events/jin10/20260916'
from jin10_20260916_store import read_json
ROWS=read_json('input_manifest.json')
C=[];GAPS=[];CONTEXT=[];DISPOSITIONS={};REVIEWED_COMPLETE=set();ENTITY_TYPES={}

def body(i):
    r=ROWS[i]['raw'];return r.get('body') or r['headline']
def ef(channel,direction,scope=None,subject=None,state=None,reason=None,components=None):
    return {'channel':channel,'direction':direction,'scope':scope,'subject':subject,
            'state':state,'reason':reason,'components':components or []}
def add(i,sub,actor,verb,quote,*,scope=None,status='reported',stage='formal_announcement',assertion='statement',certainty='confirmed',condition=None,effects=(),related=(),etype=None,group=None):
    assert quote in body(i),(i,quote[:80]);assert actor in quote,(i,actor,quote[:80])
    ps=[(actor,'subject')]+[(x,'related') for x in related if x in quote]
    c={'source_index':i,'subtype':sub,'actor':actor,'verb':verb,'quote':quote,'scope':scope or quote,
       'status':status,'stage':stage,'assertion':assertion,'certainty':certainty,'condition':condition,
       'effects':list(effects),'related':[x for x in related if x in quote],'participants':ps,
       'measurements':[],'group':group,'gap':None,'partial':False}
    C.append(c)
    if etype:ENTITY_TYPES[actor]=etype
    return c
def measure(c,metric,value,code,raw,*,currency=None,denominator=None,value_type='level',label=None,qualifier=None):
    assert raw in c['quote'],(c['source_index'],raw,c['quote'][:100])
    unit={'code':code}
    if currency:unit['currency']=currency
    if denominator:unit['denominator']=denominator
    c['measurements'].append({'metric':metric,'value':value,'unit':unit,'value_type':value_type,
                              'raw':raw,'label':label or '原文所述口径','scope':c['scope'],
                              'comparison':None,'qualifier':qualifier})
def physical(c,metric,raw,numeric,unit,*,value_type='level',qualifier=None,label=None):
    measure(c,metric,raw,'category',raw,value_type='categorical',label=label,qualifier=qualifier)
    GAPS.append({'source_index':c['source_index'],'kind':'unsupported_physical_unit','metric':metric,'raw_value_text':raw,'numeric_value':numeric,'physical_unit':unit,'intended_value_type':value_type,'qualifier':qualifier,'reason':'RC1未登记该实物单位；事件保留原文类别值，sidecar保留数值与单位。'})
def context(i,q,kind,reason):
    assert q in body(i);CONTEXT.append({'source_index':i,'quote':q,'kind':kind,'reason':reason})

MARKET=re.compile(r'(指数|期货|现货|股票|股价|涨停|跌停|收益率|汇率|美元兑|资金净|主力合约|收盘|开盘|午评|午盘|Hibor|shibor|拆息|ETF)')
PROMO=re.compile(r'(点击查看|点击了解|点击阅读|金十图示|盯盘神器|今日重点关注|预告：|下载mp3|行情一览|市值排名|富豪榜)')
LOW=re.compile(r'(会见|举行会谈|通电话|对此不予置评|没有更多内容|密切关注|原则立场|谴责|欢迎.*言论)')
ORG_HINT=re.compile(r'(公司|集团|银行|央行|联储|委员会|政府|部门|部$|局$|署$|法院|交易所|协会|大学|研究所|基金|证券|保险|能源|科技|股份|控股|组织|机构|议会|国会|军方|军队|海关|统计局|管理局|委员会)')
REGIONS={'中国','美国','英国','德国','法国','日本','韩国','俄罗斯','乌克兰','伊朗','伊拉克','沙特','阿曼','印度','印尼','印度尼西亚','澳大利亚','加拿大','欧盟','欧洲','欧元区','香港','北京','上海','深圳','土耳其','越南','菲律宾','巴西','丹麦','以色列','也门','波兰','泰国','马来西亚','新西兰','瑞士','挪威','芬兰','立陶宛','委内瑞拉','朝鲜','利比亚','塞内加尔','墨西哥','西班牙','意大利','匈牙利','阿根廷','阿塞拜疆','白俄罗斯','新加坡','尼日利亚','科威特','霍尔木兹海峡'}
PERSON_HINT=re.compile(r'(总统|主席|部长|行长|首相|总理|CEO|CFO|高管|分析师|策略师|发言人|议员|委员|司令|董事长|研究员)$')

def clean_actor(s):
    s=re.sub(r'^据(?:悉|路透|彭博|外媒|媒体|市场消息)[：:， ]*','',s.strip())
    s=re.sub(r'^(?:消息人士|知情人士|分析师|交易员)(?:称|表示)?[：:， ]*','',s)
    s=re.sub(r'^(【|\d+[.、]\s*)','',s).strip('【】 ：:，,。')
    s=re.sub(r'(?:周[一二三四五六日天]|当地时间|本周).*$','',s).strip()
    return s[:60]
def valid_actor(a):
    if not a or len(a)>28:return False
    if re.search(r'(如果|若|当.*时|据悉|已经|已接受|仍然|继续|此前|问题上|一份信|告诉|是否相信|正值|结束后|宣布.*——)',a):return False
    if re.search(r'(部长|主席|主任|行长|首相|总理|CEO|CFO|总裁|顾问|高管|分析师|策略师|发言人|议员).{0,10}$',a):return False
    return a not in {'市场','员工代表','消息人士','知情人士','分析师','交易员'}
def catalog_actor(a):
    """True only for a defensible source-local non-person entity name."""
    if a in REGIONS:return True
    if not valid_actor(a) or a.startswith(('市场','金十数据','再提','不过','两者','传统模型','政策层面','今年以来','并将','在美联储')):return False
    if re.search(r'(回应|显示|断言|预计|公布|报告|会议纪要|传声筒|负责人|理事长|局长|管委|财长|总统|外长|国务卿|大臣|官员|专家|议长|部长|秘书|CEO|CFO|特朗普|贝森特|泽连斯基|黄仁勋|潘功胜|鲁比奥|郭平)',a):return False
    if a in {'AI','美德','华为正式','A股绿色收入指数','乌克兰预算草案','阿根廷预算草案','阿根廷政府2027年预算草案','媒体','英媒','美媒','伊媒','社','该公司','数据显示','据政府','机构','分析师','交易员','消息人士','知情人士','市场消息'}:return False
    if re.search(r'[？！：；，。]$',a) or '——' in a:return False
    if re.fullmatch(r'[^，。；：]{1,24}\([A-Z0-9.]+\)',a):return True
    if re.search(r'[A-Za-z]{2,}',a) and len(a)<=28:return True
    if ORG_HINT.search(a):return True
    return len(a)<=10
def actor_type(a):
    if a in REGIONS:return 'region'
    if any(x in a for x in ['火箭','模型','系统','平台','卫星']) and len(a)<30:return 'product'
    if any(x in a for x in ['央行','联储','人民银行']):return 'central_bank'
    if ORG_HINT.search(a) or re.search(r'[A-Z]{2,}',a):return 'organization'
    if any(x in a for x in ['原油','黄金','白银','天然气','镍','铜','铝','锌','碳酸锂','大豆','玉米','小麦','柴油']) and len(a)<20:return 'commodity'
    if any(x in a for x in ['政府','财政部','国防部','外交部','司法部','商务部','发改委','统计局','海关','证监会','监管局','国会','议会','军方','军队','法院','管理局','委员会']):return 'government'
    return 'organization'
def resolve_actor(q):
    # Strongest: explicit source/speaker before a colon.
    s=q.strip()
    if s.startswith('【') and '：' in s[:80] and not s.startswith('【据'):
        a=clean_actor(s[1:s.index('：')])
        a=re.sub(r'^(?:机构|市场消息|消息人士|知情人士)$','',a)
        if valid_actor(a) and not PERSON_HINT.search(a) and len(a)<=35:return a
    m=re.match(r'(?:\d+[.、]\s*)?([^。；\n：:]{2,35})[：:]',s)
    if m:
        a=clean_actor(m.group(1))
        if valid_actor(a) and not a.startswith('据') and not PERSON_HINT.search(a):return a
    # Named institution immediately before an action verb.
    org=r'[\u4e00-\u9fffA-Za-z·（）()]{1,24}?(?:公司|集团|银行|央行|联储|委员会|政府|部门|法院|交易所|协会|大学|研究所|基金|证券|保险|能源|科技|股份|控股|组织|机构|军方|军队|海关|统计局|管理局)'
    m=re.search(r'([A-Za-z][A-Za-z .&-]{1,35}|'+org+r')(?:(?:\d{1,2}月)?\d{1,2}日)?(?:公告|公布|数据显示|宣布|发布|推出|领投|投资|安排|裁减|裁员|表示|称|决定|预计|警告|完成|签署|获批|披露|报告|上调|下调|维持)',s)
    if m:
        a=clean_actor(m.group(1));a=re.sub(r'^.*?[，。；]','',a)
        if valid_actor(a) and not PERSON_HINT.search(a) and (ORG_HINT.search(a) or a in REGIONS or re.search(r'[A-Z]{2,}',a)):return a
    # Country/region releases and policy actions often start with the literal
    # jurisdiction rather than a named ministry.
    for region in sorted(REGIONS,key=len,reverse=True):
        if re.match(r'^【?'+re.escape(region),s):return region
    # Headline subject before a concrete action, including listed-company style.
    ticker=re.match(r'^【?([^：:，,。；]{1,24}\([A-Z0-9.]+\))',s)
    if ticker:return clean_actor(ticker.group(1))
    m=re.match(r'^【?([A-Za-z][A-Za-z0-9 .&()_-]{1,30}|[\u4e00-\u9fffA-Za-z·（）()]{2,18}?)(?=拟|将|完成|发布|推出|领投|投资|安排|签署|上调|下调|维持|获批|判决|裁定|恢复|暂停|回购)',s)
    if m:
        a=clean_actor(m.group(1))
        if valid_actor(a) and not PERSON_HINT.search(a):return a
    return None

def split_source(i):
    t=body(i)
    # Preserve complete ordinary flashes; split numbered digest entries.
    if len(t)<500 and not re.search(r'(?:^|\n)\s*\d+[.、]',t):return [t]
    parts=[]
    for p in re.split(r'(?m)(?=^\s*(?:\d+[.、]|[①②③④⑤⑥⑦⑧⑨⑩]))',t):
        p=p.strip()
        if re.match(r'^(?:\d+[.、]|[①②③④⑤⑥⑦⑧⑨⑩])',p):
            p=re.sub(r'^(?:\d+[.、]|[①②③④⑤⑥⑦⑧⑨⑩])\s*','',p).strip()
            if p:parts.append(p)
    if parts:return parts
    # Long articles: paragraphs are safer than assigning all background to title actor.
    return [p.strip() for p in re.split(r'\n\s*\n',t) if len(p.strip())>20]

def direction(q):
    if re.search(r'(同比|环比|较|日内|累计)?(?:增长|上涨|上升|增加|扩大|提高|升至|创.*高|改善)',q):return 'increase'
    if re.search(r'(同比|环比|较|日内|累计)?(?:下降|下跌|减少|收窄|降低|跌至|创.*低|恶化)',q):return 'decrease'
    if re.search(r'(持平|维持不变|保持不变)',q):return 'unchanged'
    return 'unknown'
def lifecycle(q,verb):
    if re.search(r'(拟|计划|预计|将于|寻求|考虑|可能|有望|目标|提议|草案|征求意见)',q):return 'planned','possible','expectation','corporate_guidance'
    if verb in ['approves','adopts','rules','grants','imposes','sets_rate']:return 'reported','confirmed','statement','official_decision'
    if verb in ['launches','completes','produces','signs','acquires','issues','repurchases','resumes','suspends','attacks']:return 'reported','confirmed','statement','implementation'
    return 'reported','confirmed','statement','formal_announcement'

def classify(q,actor):
    d=direction(q);planned=bool(re.search(r'(拟|计划|预计|将于|考虑|寻求|可能|有望|目标)',q))
    inst_forecast=bool(re.search(r'(预计|预测|研判|看好|有望|建议|呼吁|上调.*预期|下调.*预期|目标价|评级)',q)) and actor and not any(x in actor for x in ['政府','央行','联储']) and not re.search(r'(融资|收购|回购|投产|发射|交付|获批|签署)',q)
    if re.search(r'(目标价|评级.*(?:上调|下调)|上调.*评级|下调.*评级)',q):
        return ('target_price_revision' if '目标价' in q else 'rating_upgrade' if '上调' in q else 'rating_downgrade','revises_target' if '目标价' in q else 'revises_rating',())
    if inst_forecast:return ('recommendation_publication','publishes_forecast',())
    if re.search(r'(维持.*利率|加息|降息|基准利率|政策利率|利率目标区间)',q) and actor and any(x in actor for x in ['央行','联储']):return ('policy_rate_setting','sets_rate',(ef('policy_rate',d if d!='unknown' else 'unchanged'),))
    if actor and any(x in actor for x in ['央行','联储']) and re.search(r'(预计|预测|通胀|经济增长|政策立场|利率路径)',q):return ('policy_assessment','publishes_assessment',())
    if re.search(r'(逆回购|流动性操作|MLF|买断式|公开市场操作)',q):return ('liquidity_operation','conducts_operation',())
    if re.search(r'(CPI|PPI|通胀率|消费者价格|生产者价格)',q) and re.search(r'(同比|环比|上涨|下降|为)',q):return ('inflation_release','discloses_inflation',())
    if re.search(r'(失业率|失业金申请|就业人数|非农|职位空缺|薪资|工资)',q) and re.search(r'(同比|环比|增加|减少|为|前值|预期)',q):return ('employment_release','discloses_employment',())
    if re.search(r'(GDP|工业增加值|工业产出|零售销售|固定资产投资|房屋销售|成屋销售|进出口|出口|进口|贸易顺差|贸易逆差|贸易帐|贸易账|活动指数|景气指数|发电量|吞吐量|装车量|贫困率|旅客|客运量|货运量|票房)',q) and re.search(r'(同比|环比|增长|下降|为|达到|突破|升至|降至|前值|预期)',q):return ('activity_release','discloses_activity',())
    if re.search(r'(回购)',q) and re.search(r'(股份|股票|万股|亿股)',q):return ('share_buyback','plans_buyback' if planned else 'repurchases',(ef('capital_distribution','increase'),))
    if re.search(r'(收购|购买.*股权|并购)',q):return ('acquisition','plans_acquisition' if planned else 'acquires',())
    if re.search(r'(发行.*债|债券发行|票据发行|融资券)',q):return ('debt_issuance','plans_debt_issuance' if planned else 'issues_debt',())
    if re.search(r'(融资|授信|贷款)',q) and re.search(r'(完成|获得|新增|申请|寻求|签署|谈判|筹集)',q):return ('credit_facility','seeks_financing' if planned or re.search(r'(谈判|计划|筹集)',q) else 'obtains_financing',())
    if re.search(r'(增发|定增|配股|发行.*股|IPO|上市申请|赴.*上市)',q):return ('equity_issuance' if '上市' not in q else 'listing','plans_equity_issuance' if '上市' not in q else 'plans_listing',())
    if re.search(r'(股息|分红|派息)',q):return ('dividend','declares_dividend',(ef('capital_distribution','increase'),))
    if re.search(r'(合作协议|合作备忘录|谅解备忘录|达成合作|签署协议|战略合作)',q):return ('partnership_agreement','signs_partnership',())
    if re.search(r'(合作模式|合作关系)',q) and re.search(r'(调整|变化|转为|主导)',q):return ('partnership_agreement','revises_partnership',())
    if re.search(r'(扩大|推进|开展|建立).{0,30}(合作|集成|整合)',q) or re.search(r'与.{1,30}合作',q):return ('partnership_agreement','expands_partnership',())
    if re.search(r'(订单|中标|合同)',q) and re.search(r'(获得|斩获|签署|新增|金额|规模)',q):return ('order_contract','wins_order',(ef('demand','increase'),))
    if re.search(r'(推出|发布|上线|正式发售|首发|联合推出).{0,60}(产品|车型|芯片|模型|系统|服务|药品|平台|数据中心|插件|接口层)',q):return ('product_launch','launches',())
    if re.search(r'(研发成功|试生产|测试成功|首飞|发射成功|技术突破|完成测试|顺利送入预定轨道)',q):return ('technology_milestone','achieves_milestone',(ef('technology_capability','increase'),))
    if re.search(r'(测试失败|试验失败|失去通信|失联|故障)',q):return ('technology_failure','reports_failure',(ef('technology_capability','decrease'),))
    if re.search(r'(复产|恢复生产|恢复运行|重启)',q):return ('facility_restart','resumes',(ef('production','increase'),))
    if re.search(r'(新建|新增|新).{0,25}(工厂|基地|产能).{0,20}(投产|运行)',q):return ('factory_opening','opens_facility',(ef('production','increase'),))
    if re.search(r'(停产|暂停生产|暂停运营|停运|关闭.*工厂|停工)',q):return ('facility_suspension','suspends',(ef('production','decrease'),))
    if re.search(r'(产能|生产能力)',q) and re.search(r'(新增|扩大|提高|削减|下降|达到|建成)',q):return ('capacity_measurement' if not planned else 'capacity_plan','discloses_capacity' if not planned else 'plans_capacity',(ef('capacity',d),))
    if re.search(r'(机队规模|利用率)',q) and re.search(r'(达到|超过|为|预计)',q):return ('utilization_measurement','discloses_utilization',(ef('capacity_utilization',d),)) if '利用率' in q else ('capacity_measurement','discloses_capacity',(ef('capacity',d),))
    if re.search(r'(产量|销量|销售量|出口量|出货量|客运量|货运量|载运人次|装车量)',q) and re.search(r'(同比|环比|增长|下降|达到|为|预计|有望|指引)',q):return ('production_measurement' if not planned else 'production_plan','discloses_output' if not planned else 'forecasts_output',(ef('production',d),))
    if re.search(r'(保有量|在运数量|运营数量)',q) and re.search(r'(达到|超过|增至|为)',q):return ('capacity_measurement','discloses_installed_base',(ef('capacity',d),))
    if re.search(r'(合同销售|销售金额|销售额)',q) and re.search(r'(同比|环比|增长|下降|实现|达到)',q):return ('sales_measurement','discloses_sales',(ef('revenue',d),))
    if re.search(r'(库存|储备)',q) and re.search(r'(增加|减少|下降|升至|降至|为|释放|补充|前值|预期)',q):return ('commodity_inventory_update' if re.search(r'(原油|石油|天然气|汽油|精炼油|取暖油|大豆|玉米|金属|黄金|白银)',q) else 'inventory_measurement','discloses_inventory',(ef('inventory',d),))
    if re.search(r'(供应|出口|运输|通行量|流量|装船|管道)',q) and re.search(r'(中断|恢复|增加|减少|下降|受阻|短缺|限制|暂停|取消|正常)',q):return ('commodity_supply_update' if re.search(r'(油|气|煤|金属|粮食|大豆|玉米)',q) else 'supply_disruption','updates_supply',(ef('supply_availability',d),))
    if re.search(r'(价格|均价|报价|售价|租金|运价|基准价)',q) and re.search(r'(上涨|下跌|上调|下调|升至|降至|为|接受|修改)',q):return ('price_measurement','discloses_price',(ef('pricing',d),))
    if re.search(r'(营收|收入|营业收入)',q) and re.search(r'(同比|增长|下降|预计|为)',q):return ('earnings_guidance' if planned else 'revenue_measurement','forecasts_revenue' if planned else 'discloses_revenue',(ef('revenue',d),))
    if re.search(r'(净利润|利润|亏损|毛利率|净利率)',q) and re.search(r'(同比|增长|下降|预计|为|达到)',q):return ('earnings_guidance' if planned else 'profit_measurement','forecasts_profit' if planned else 'discloses_profit',(ef('profitability',d),))
    if re.search(r'(成本|费用)',q) and re.search(r'(增加|减少|下降|上升|达到|为)',q):return ('cost_guidance' if planned else 'cost_measurement','forecasts_cost' if planned else 'discloses_cost',(ef('cost',d),))
    if re.search(r'(合同额|订单额|新签合同)',q) and re.search(r'(亿元|亿美元|增长|下降)',q):return ('order_measurement','discloses_orders',(ef('demand',d),))
    if re.search(r'(裁员|削减.*岗位|裁减.*职位)',q):return ('layoffs','announces_layoffs',(ef('cost','decrease'),))
    if re.search(r'(任命|辞职|离职|卸任|接任)',q):return ('executive_appointment' if '任命' in q or '接任' in q else 'executive_departure','announces_management_change',())
    if re.search(r'(法院|法官|裁定|判决)',q) and re.search(r'(裁定|判决|驳回|禁止|赔偿)',q):return ('legal_judgment','rules',())
    if re.search(r'(起诉|诉讼|立案侦查|提起诉讼)',q):return ('lawsuit_filing','files_or_investigates',())
    if re.search(r'(罚款|处罚|调查)',q) and re.search(r'(监管|委员会|部门|当局|局)',q):return ('enforcement_investigation','investigates_or_penalizes',())
    if re.search(r'(网络攻击|涉嫌|伪造)',q) and re.search(r'(调查|委员会|司法部|警方|海岸警卫队)',q):return ('enforcement_investigation','investigates',())
    if re.search(r'(制裁|禁运|资产冻结)',q):return ('sanction_imposition','imposes_sanctions',(ef('trade_barriers','increase'),))
    if re.search(r'(暴利税|税率|征收.{0,12}税|减税|增税)',q):return ('tax_rate_setting','sets_tax',())
    if re.search(r'(关税)',q) and re.search(r'(提高|加征|下调|取消|设定|实施)',q):return ('tariff_setting','sets_tariff',(ef('trade_barriers',d),))
    if re.search(r'(发布|印发|通过|批准|实施|生效|出台|修订).{0,40}(条例|办法|规则|规定|标准|政策|法案|规划|方案)',q):return ('rule_adoption','adopts',())
    if re.search(r'(收紧|放宽|公开征求意见|征求意见稿).{0,45}(规则|规定|标准|指南|监管)',q) or re.search(r'(规则|规定|标准|指南|监管).{0,25}(收紧|放宽|公开征求意见)',q):return ('rule_adoption','proposes_or_revises_rule',())
    if re.search(r'(获批|批准|核准|许可|牌照|认证)',q):return ('permit_grant','grants_permit',())
    if re.search(r'(正式承认|认可).{0,35}(计划|机制|资格|标准)',q):return ('permit_grant','recognizes_permit',())
    if re.search(r'(预算草案|预算案)',q) and re.search(r'(批准|通过|采纳)',q):return ('budget_adoption','adopts_budget',())
    if re.search(r'(预算|拨款|中央预算内投资)',q) and re.search(r'(批准|通过|拟|将|计划|投入|安排)',q):return ('spending_program','plans_spending',(ef('fiscal_spending','increase'),))
    if re.search(r'(投资|基金)',q) and re.search(r'(拟|将|计划|投入|投建|设立|超过)',q):return ('investment_program','plans_investment',())
    if re.search(r'(燃料协议|供应协议|供货协议)',q):return ('supply_contract','signs_supply_contract',())
    if re.search(r'(袭击|打击|击中|开火|炮击|摧毁|爆炸|坠毁|遇袭|击落|空袭|伤亡|死亡)',q):return ('conflict_outbreak','reports_conflict',(ef('operational_risk','increase'),))
    if re.search(r'(停火|休战)',q):return ('ceasefire_agreement','discusses_ceasefire',(ef('operational_risk','decrease'),))
    if re.search(r'(外交协议|联合声明|和平协议|贸易协议)',q):return ('diplomatic_agreement','announces_agreement',())
    if re.search(r'(寻求|准备|磋商|谈判|构建).{0,35}(协议|联盟)',q):return ('trade_agreement' if re.search(r'(贸易|汽车|经济)',q) else 'diplomatic_agreement','negotiates_agreement',())
    if re.search(r'(封锁|禁航|关闭.*口岸|限制通行|暂停通行)',q):return ('transport_restriction','restricts_transport',(ef('supply_availability','decrease'),))
    if re.search(r'(地震|台风|洪水|火灾|事故|坠机)',q):return ('natural_disaster','reports_disaster',(ef('operational_risk','increase'),))
    if re.search(r'(疫情|传染病)',q) and re.search(r'(暴发|爆发|蔓延|控制|应急)',q):return ('public_health_emergency','reports_health_emergency',(ef('operational_risk','increase'),))
    if re.search(r'(持股|股权|控制权).{0,30}(转让|变更|出售)',q):return ('control_rights_change','transfers_control',())
    if re.search(r'(注册资本)',q) and re.search(r'(增加|增至|变更)',q):return ('equity_issuance','increases_registered_capital',())
    if re.search(r'(项目|平台|装置).{0,30}(开工|建设)',q):return ('research_facility_creation' if re.search(r'(实验|研发|科技重大专项)',q) else 'factory_opening','starts_construction',())
    if re.search(r'(风险警示|ST|摘帽)',q):return ('risk_warning_designation' if '摘帽' not in q else 'risk_warning_removal','changes_market_status',())
    if re.search(r'(停牌|暂停交易)',q):return ('trading_halt','halts_trading',())
    if re.search(r'(复牌|恢复交易|恢复买卖)',q):return ('trading_resumption','resumes_trading',())
    if re.search(r'(认罪|判处|裁判结果)',q) and re.search(r'(法院|司法部|罪)',q):return ('legal_judgment','reports_judgment',())
    if actor and re.search(r'(研报|研究报告|看好|投资机会|建议配置|呼吁)',q):return ('recommendation_publication','publishes_recommendation',())
    if actor and (re.search(r'(上调|下调|维持).{0,25}(展望|前景)',q) or re.search(r'(展望|前景).{0,25}(上调|下调|维持)',q)):return ('industry_outlook_revision','revises_outlook',())
    if re.search(r'(客户总资产|净新增资产|资产管理规模)',q) and re.search(r'(同比|增长|下降|达到|为)',q):return ('periodic_results','reports_results',())
    if actor and re.search(r'(央行|联储|财长|财政部|政府|总理|部长|总统|统计局|研究院|智库|IMF|世界银行)',q[:100]) and re.search(r'(认为|表示|称|预计|预测|警告|需要|支持|反对|风险|通胀|增长|利率|汇率|债券|财政|经济|贸易|投资|能源|供应|监管|人工智能|市场)',q):return ('policy_assessment','publishes_assessment',())
    return None

CURRENCIES={'美元':'USD','人民币':'CNY','元':'CNY','港元':'HKD','欧元':'EUR','英镑':'GBP','日元':'JPY','韩元':'KRW','卢比':'INR','比索':'PHP','澳元':'AUD','加元':'CAD'}
def parse_number(s):
    x=float(s.replace(',',''));return int(x) if x.is_integer() else x
def add_measurements(c):
    q=c['quote'];seen=set();n=0
    patterns=[
      (r'(?P<num>-?[\d,]+(?:\.\d+)?)\s*(?P<scale>万亿|亿|万)?(?P<cur>美元|人民币|港元|欧元|英镑|日元|韩元|卢比|比索|澳元|加元|元)(?:/(?P<den>桶|吨|股|盎司|克|人|辆|台))?', 'currency'),
      (r'(?P<num>-?[\d,]+(?:\.\d+)?)\s*(?P<unit>%|个百分点|个基点|BP|bp)', 'rate'),
      (r'(?P<num>[\d,]+(?:\.\d+)?)\s*(?P<unit>万吨|万桶/日|桶/日|万桶|吨|桶|万辆|万台|万平方米|平方米|兆瓦时|吉瓦|兆瓦|公里|公斤|磅)', 'physical'),
      (r'(?P<num>[\d,]+(?:\.\d+)?)\s*(?P<unit>人|名|家|个|艘|架|枚|座|项|起|次|票|股|套|辆|台)', 'count'),
    ]
    for pat,kind in patterns:
      for x in re.finditer(pat,q,re.I):
        raw=x.group(0);span=x.span()
        if any(span[0] < old[1] and old[0] < span[1] for old in seen):continue
        # Avoid calendar years/dates and clock time.
        if kind=='count' and x.group('unit')=='日':continue
        val=parse_number(x.group('num'));near=q[max(0,x.start()-24):min(len(q),x.end()+20)]
        if kind=='currency':
            scale={'万亿':1e12,'亿':1e8,'万':1e4}.get(x.group('scale'),1);val*=scale
            cur=CURRENCIES[x.group('cur')];den=x.group('den')
            code='currency_per_unit' if den else 'currency'
            metric=('forecast_' if c['status']=='planned' else '')+('price' if den or '价格' in near or '目标价' in near else 'amount')+'_'+str(n)
            measure(c,metric,val,code,raw,currency=cur,denominator={'桶':'barrel','吨':'tonne','股':'share','盎司':'ounce','克':'gram','人':'person','辆':'vehicle','台':'unit'}.get(den),label=near)
        elif kind=='rate':
            u=x.group('unit');code='percent' if u=='%' else 'percentage_point' if u=='个百分点' else 'basis_point'
            if re.search(r'(下降|下跌|减少|降低|收窄|跌幅|亏损)',near) and val>0:val=-val
            metric=('forecast_' if c['status']=='planned' else '')+('rate_change' if code!='percent' else 'percentage')+'_'+str(n)
            measure(c,metric,val,code,raw,value_type='absolute_change' if code!='percent' or re.search(r'(同比|环比|较|变化|涨|跌|增|减)',near) else 'level',label=near)
        elif kind=='physical':
            scale=10000 if x.group('unit').startswith('万') else 1
            unit=x.group('unit').replace('万','')
            if re.search(r'(下降|减少|降低|损失)',near) and val>0:val=-val
            physical(c,'physical_quantity_'+str(n),raw,val*scale,unit,label=near,value_type='absolute_change' if val<0 else 'level')
        else:
            if not float(val).is_integer():continue
            scale=10000 if raw.endswith(('万台','万辆')) else 1
            measure(c,'count_'+str(n),val*scale,'count',raw,label=near,value_type='count')
        seen.add(span);n+=1

def substantive(q):
    if len(q)<18:return False
    if PROMO.search(q):return False
    if MARKET.search(q) and not re.search(r'(公司|政府|央行|联储|机构|法院|发布|宣布|决定|预计|调查|库存|产量|销量|供应|制裁|袭击|停火|融资|收购|订单|政策|规划|规则|协议|数据显示|均价|价格)',q):return False
    return True

FALLBACK_NAMES={27:'灯塔专业版',188:'朱雀二号改进型遥七运载火箭',952:'引力一号遥三运载火箭'}
def fallback_actor(i,q,sub):
    if i in FALLBACK_NAMES and FALLBACK_NAMES[i] in q:return FALLBACK_NAMES[i]
    # Prefer a jurisdiction immediately tied to the relevant action.
    verbs=r'(袭击|攻击|击中|摧毁|击落|空袭|发布|公布|批准|出口|进口|增长|下降|投资|供应|停火)'
    for region in sorted(REGIONS,key=len,reverse=True):
        if re.search(re.escape(region)+r'.{0,18}'+verbs,q):return region
    # Otherwise a literal jurisdiction near the start is a conservative
    # source-local subject for macro releases and public actions.
    for region in sorted(REGIONS,key=len,reverse=True):
        if region in q[:80]:return region
    m=re.search(r'([\u4e00-\u9fffA-Za-z·（）()]{2,24}(?:公司|集团|银行|央行|联储|委员会|法院|交易所|协会|研究院|研究所|发展局|管理局|国防部|外交部|财政部|商务部|发改委|工信部|海关|司法部))',q)
    if m:
        a=clean_actor(m.group(1));
        if catalog_actor(a):return a
    return None

for i,row in enumerate(ROWS):
    t=body(i);made=0;parts=split_source(i)
    for q in parts:
        if not substantive(q):continue
        actor=resolve_actor(q)
        result=classify(q,actor)
        if not result:continue
        if not actor and len(t)<=500:actor=fallback_actor(i,q,result[0])
        sub,verb,effects=result
        if not actor:
            # Preserve a material candidate with literal unresolved subject.
            actor=next((x for x in ['消息人士','知情人士','分析师','交易员','机构','市场'] if x in q),'未具名主体')
            if actor=='未具名主体':
                context(i,q,'representation_gap','文本含物质性动作，但本段没有可按RC1解析的行为主体。');continue
        status,certainty,assertion,stage=lifecycle(q,verb)
        condition=q if re.search(r'(如果|若|除非|条件是|取决于)',q) else None
        c=add(i,sub,actor,verb,q,scope=q,status=status,certainty=certainty,assertion=assertion,stage=stage,condition=condition,effects=effects,etype=actor_type(actor))
        add_measurements(c);made+=1
    if made:
        # Completion is assigned by the source audit below, after every candidate
        # and representation gap for the source has been inspected.
        pass
    else:
        if PROMO.search(t):DISPOSITIONS[i]={'kind':'non_event_or_missing_content','reason':'日程、图示、音频或推广入口；未把不可见内容当事件。'}
        elif MARKET.search(t):DISPOSITIONS[i]={'kind':'market_context','reason':'市场报价/盘面变化保留为原始上下文，未制造发行人或宏观动作。'}
        elif LOW.search(t):DISPOSITIONS[i]={'kind':'low_information_excluded','reason':'会见、原则或重复口头表态未给出新措施、数值或结果。'}
        else:DISPOSITIONS[i]={'kind':'unrepresented_material_candidate','reason':'未能从本源确定符合RC1的物质性动作；保留供复核，不作为gold负例。'}

# Multi-fact flash pass. Jin10 often places financing, launch/production plans,
# investment and measurements in one flash. Each fact remains a separate event,
# while all evidence stays pinned to that flash. This pass is limited to short
# sources whose literal subject can be resolved; long articles stay in review.
def has(i,sub):return any(c['source_index']==i and c['subtype']==sub for c in C)
EXTRA_RULES=[
 ('credit_facility','obtains_financing',r'(完成|获得|获).{0,18}(融资|贷款|授信)|融资.{0,18}(完成|到账)'),
 ('investment_program','plans_investment',r'(拟|将|计划|设立|投入|投资).{0,35}(亿元|亿美元|基金|基地|项目|基础设施)'),
 ('production_plan','plans_production',r'(预计|计划|将于).{0,45}(量产|交付|发射|产量|生产|商业化服务)'),
 ('partnership_agreement','signs_partnership',r'(签署|达成|建立).{0,25}(合作|协议|备忘录|伙伴关系)'),
 ('product_launch','launches',r'(推出|发布|上线|首发|联合推出).{0,60}(产品|车型|芯片|模型|系统|服务|平台|数据中心|插件|接口层)'),
 ('share_buyback','repurchases',r'回购.{0,30}(股份|股票|万股|亿股)'),
 ('acquisition','acquires',r'(完成|拟|计划|将).{0,25}(收购|并购|购买.{0,8}股权)'),
 ('order_contract','wins_order',r'(获得|签署|新增|确认).{0,25}(订单|合同|采购)'),
 ('activity_release','discloses_activity',r'(GDP|工业产出|零售销售|固定资产投资|进出口|出口|进口|贸易帐|贸易账|装车量|客运量|货运量).{0,80}(同比|环比|增长|下降|前值|预期)'),
 ('inflation_release','discloses_inflation',r'(CPI|PPI|通胀率|消费者价格|生产者价格).{0,60}(同比|环比|前值|预期|上涨|下降)'),
 ('employment_release','discloses_employment',r'(失业率|就业人数|职位空缺|薪资|工资).{0,60}(同比|环比|前值|预期|增加|减少)'),
 ('price_measurement','discloses_price',r'(价格|均价|报价|售价|租金|运价|基准价).{0,50}(上涨|下跌|上调|下调|升至|降至|修改)'),
 ('commodity_inventory_update','discloses_inventory',r'(原油|石油|天然气|大豆|玉米|金属).{0,30}库存.{0,40}(增加|减少|上升|下降|前值|预期)'),
 ('legal_judgment','rules',r'(法院|法官).{0,35}(判决|裁定|驳回|禁止|赔偿)'),
 ('rule_adoption','adopts',r'(发布|印发|通过|批准|实施|生效|出台|修订).{0,45}(条例|办法|规则|规定|标准|政策|法案|规划|方案)'),
]
for i,row in enumerate(ROWS):
    q=body(i)
    if len(q)>500 or not substantive(q):continue
    actor=resolve_actor(q)
    if not actor and '全国铁路' in q:actor='全国铁路'
    if not actor:continue
    for sub,verb,pat in EXTRA_RULES:
        if has(i,sub) or not re.search(pat,q):continue
        st,ce,ass,stage=lifecycle(q,verb)
        c=add(i,sub,actor,verb,q,status=st,certainty=ce,assertion=ass,stage=stage,etype=actor_type(actor))
        add_measurements(c)
        DISPOSITIONS.pop(i,None)

def manual(i,sub,actor,verb,*,assertion='statement',status='reported',stage='formal_announcement',effects=(),allow_repeat=False):
    if has(i,sub) and not allow_repeat and not (i==476 and sub=='coverage_update'):return None
    q=body(i);c=add(i,sub,actor,verb,q,assertion=assertion,status=status,stage=stage,
                    certainty='possible' if status=='planned' else 'confirmed',effects=effects,etype=actor_type(actor))
    add_measurements(c);DISPOSITIONS.pop(i,None);return c

# Source-specific decisions for material facts that deliberately do not fit a
# generic headline rule.
if '联合国' in body(364):manual(364,'public_health_emergency','联合国','reports_health_emergency',effects=(ef('operational_risk','increase'),))
if '中国汽车动力电池产业创新联盟' in body(294):manual(294,'activity_release','中国汽车动力电池产业创新联盟','discloses_activity')
if 'ZEW' in body(371):manual(371,'activity_release','ZEW','discloses_activity')
for name in ['支付宝','美团金融','抖音月付','京东白条']:
    if name in body(476):manual(476,'coverage_update',name,'denies_exit',assertion='denial')
if '霍尔木兹海峡' in body(1111):manual(1111,'commodity_supply_update','霍尔木兹海峡','reports_shipping_flow',effects=(ef('supply_availability','decrease'),))
if 'SpaceX' in body(840):manual(840,'production_plan','SpaceX','plans_deployment',status='planned',stage='corporate_guidance',effects=(ef('production','increase'),))
if '毕马威' in body(602):manual(602,'layoffs','毕马威','announces_layoffs',effects=(ef('cost','decrease'),))
if '印度尼西亚' in body(1124):manual(1124,'capacity_plan','印度尼西亚','reports_capacity_pipeline',status='planned',stage='corporate_guidance',effects=(ef('capacity','increase'),))

# High-value long-form decisions, calibrated to the 20260915 review standard:
# named institutional forecasts, policy changes and upstream/capacity signals are
# retained even when the surrounding article contains substantial background.
if '伦敦标准银行' in body(15):manual(15,'recommendation_publication','伦敦标准银行','publishes_forecast')
if '五角大楼' in body(50):manual(50,'cost_measurement','五角大楼','discloses_war_cost',effects=(ef('cost','increase'),))
if '欧洲央行员工委员会' in body(92):manual(92,'policy_assessment','欧洲央行员工委员会','requests_governance_clarity')
if '英国央行' in body(169):manual(169,'asset_runoff_program','英国央行','plans_runoff_change',status='planned',stage='corporate_guidance')
if '日本央行' in body(268):manual(268,'policy_assessment','日本央行','assesses_rate_path')
if 'Yardeni Research' in body(297):manual(297,'recommendation_publication','Yardeni Research','publishes_market_assessment',allow_repeat=True)
if 'Sri-Kumar Global Strategies' in body(297):manual(297,'recommendation_publication','Sri-Kumar Global Strategies','publishes_market_assessment',allow_repeat=True)
if 'Anthropic' in body(302):manual(302,'recommendation_publication','Anthropic','calls_for_ai_safety_slowdown',allow_repeat=True)
if 'Evercore ISI' in body(302):manual(302,'recommendation_publication','Evercore ISI','publishes_sector_assessment',allow_repeat=True)
if '英国皇家国际事务研究所' in body(365):manual(365,'recommendation_publication','英国皇家国际事务研究所','publishes_geopolitical_assessment',allow_repeat=True)
if '摩根士丹利' in body(391):manual(391,'recommendation_publication','摩根士丹利','revises_rate_forecast',allow_repeat=True)
if 'Zaye Capital Markets' in body(1027):manual(1027,'recommendation_publication','Zaye Capital Markets','publishes_gold_assessment',allow_repeat=True)
if '联想集团' in body(1106):manual(1106,'earnings_guidance','联想集团','guides_long_term_margin',status='planned',stage='corporate_guidance')
if '日本正考虑将中期防务支出目标' in body(49):manual(49,'spending_program','日本','plans_defence_spending',status='planned',stage='corporate_guidance',effects=(ef('fiscal_spending','increase'),))

# Final source-specific subject corrections. They replace headline shorthand or
# attribution speakers with the literal economic actor named in the same text.
def set_actor(i,sub,actor):
    for c in C:
        if c['source_index']==i and c['subtype']==sub:
            c['actor']=actor;c['participants']=[(actor,'subject')]+[(n,r) for n,r in c['participants'] if r!='subject']
            ENTITY_TYPES[actor]=actor_type(actor)
def drop(i,sub,actor=None):
    C[:]=[c for c in C if not (c['source_index']==i and c['subtype']==sub and (actor is None or c['actor']==actor))]

manual(0,'partnership_agreement','德国','plans_licensed_production',status='planned',stage='corporate_guidance',allow_repeat=True)
manual(0,'production_plan','德国','plans_weapons_production',status='planned',stage='corporate_guidance',allow_repeat=True)
drop(49,'activity_release')
drop(126,'profit_measurement','即使剔除因')
drop(169,'investment_program','在停止直接向')
set_actor(750,'product_launch','华为')
set_actor(936,'facility_restart','沙特')
set_actor(1138,'credit_facility','上海国投先导')
set_actor(1153,'legal_judgment','韩国首尔中央地方法院')
set_actor(1156,'conflict_outbreak','伊朗伊斯兰革命卫队')
for c in C:
    if c['subtype']=='price_measurement' and re.search(r'(上涨|上调|升至)',c['quote']) and re.search(r'(下跌|下调|降至)',c['quote']):
        c['effects']=[ef('pricing','mixed',reason='同一来源同时披露上涨与下跌分项。',components=[('increase','原文上涨分项'),('decrease','原文下跌分项')])]

# Direct market observations use dedicated RC1 measurement subtypes. Equity
# index/individual-stock ticks remain context; FX and commodity quotations are
# retained because their quote unit and direction are explicit in the source.
FX_NAMES=['美元指数','欧元兑美元','英镑兑美元','澳元兑美元','纽元兑美元','美元兑日元','美元兑韩元','美元兑人民币','韩元兑美元','新台币兑美元','日元兑美元','欧元','英镑','澳元','日元','韩元','新台币']
COMMODITIES=['WTI原油','布伦特原油','现货黄金','现货白银','纽约期金','纽约期银','SC原油','美国柴油期货','碳酸锂','铜','镍','黄金','白银']
for i in range(len(ROWS)):
    q=body(i);d=direction(q)
    if re.search(r'(上涨|下跌|升至|跌至|涨幅|跌幅|站上|跌破|报)',q):
        fx=next((n for n in FX_NAMES if n in q),None)
        if fx and not has(i,'fx_measurement'):
            c=add(i,'fx_measurement',fx,'reports_fx_quote',q,effects=(ef('fx_rate',d),),etype='product');add_measurements(c);DISPOSITIONS.pop(i,None)
        commodity=next((n for n in COMMODITIES if n in q),None) if re.search(r'(价格|报价|期货|现货|原油|美元/|元/|报\s*\d)',q) else None
        if commodity and not has(i,'commodity_price_measurement'):
            c=add(i,'commodity_price_measurement',commodity,'reports_commodity_price',q,effects=(ef('commodity_pricing',d),),etype='commodity');add_measurements(c);DISPOSITIONS.pop(i,None)
for c in C:
    if c['subtype'] in {'fx_measurement','commodity_price_measurement'} and re.search(r'(上涨|上升|升至)',c['quote']) and re.search(r'(下跌|下降|跌至)',c['quote']):
        ch='fx_rate' if c['subtype']=='fx_measurement' else 'commodity_pricing'
        c['effects']=[ef(ch,'mixed',reason='同一来源同时披露上涨与下跌分项。',components=[('increase','原文上涨分项'),('decrease','原文下跌分项')])]

# Close reviewed non-events explicitly. Short unscheduled remarks without a
# measure, decision, implementation, transaction or conflict action are kept as
# low-information context; imminent-release notices remain missing-content
# prompts rather than fabricated observations.
MATERIAL_VERB=re.compile(r'(发布|宣布|决定|批准|通过|实施|生效|调查|起诉|判决|签署|融资|收购|回购|投产|停产|袭击|击中|爆炸|制裁|关税|价格|产量|销量|库存|出口|进口|加息|降息)')
for i,dsp in list(DISPOSITIONS.items()):
    if dsp['kind']!='unrepresented_material_candidate':continue
    q=body(i)
    if re.search(r'(十分钟后|将于.{0,20}公布|即将公布|正在直播)',q):
        DISPOSITIONS[i]={'kind':'non_event_or_missing_content','reason':'预告尚未公布的数值或直播入口；不把未来内容当已知事件。'}
    elif len(q)<180 and not re.search(r'\d',q) and not MATERIAL_VERB.search(q):
        DISPOSITIONS[i]={'kind':'low_information_excluded','reason':'短口头表态未给出新增措施、数量、明确进展或可执行决定。'}

# Explicit action linkage for identical/near-identical reports. It does not merge
# evidence or copy richer details into an earlier flash.
by=defaultdict(list)
for c in C:
    norm=re.sub(r'[\s【】\[\]，。；：:（）()“”"\'、]','',c['quote'])
    key=(c['actor'],c['subtype'],re.sub(r'\d+(?:\.\d+)?','{n}',norm)[:80])
    by[key].append(c)
for key,items in by.items():
    docs={c['source_index'] for c in items}
    if len(docs)>1:
        digest=hashlib.sha256(repr(key).encode('utf-8')).hexdigest()[:16]
        group='same_action_'+digest
        for c in items:c['group']=group

# Manual high-value corrections for reviewed long-form and digest sources.
LONG={i for i,r in enumerate(ROWS) if len(body(i))>500}
for i in LONG:
    context(i,body(i),'full_text_review_required','长文/汇总已逐段进入候选扫描；背景、重复摘要和未具名观点仍需结合事件与缺口审计阅读。')

# Low-information political activity and pure scheduled coverage remain explicit.
for i in [32,34,424]:
    if i < len(ROWS) and not [c for c in C if c['source_index']==i]:
        DISPOSITIONS[i]={'kind':'low_information_excluded','reason':'会议/行程/人物活动本身没有新增可执行经济措施。'}

# Source-specific completion audit. A source is complete only when the review
# found at least one event and no unrepresented material clause. Long-form and
# digest items stay partial because their background is intentionally not
# promoted into unsupported standalone events.
gapped_sources={g['source_index'] for g in CONTEXT if g['kind']=='representation_gap'}
event_sources={c['source_index'] for c in C}
for i in event_sources:
    if i not in gapped_sources and i not in LONG:
        REVIEWED_COMPLETE.add(i)
