"""Hand-reviewed initial CLS examples, not an automatic historical extractor.

All decisions below were made after reading each full source in this session.
This file makes that bounded annotation reproducible; it never labels other rows.
"""
from cls_event_batch import sources,save,BASE

ROWS={r['document_id'].rsplit('_',1)[-1]:r for r in sources('20260101')}
annotations={}

def excluded(doc,reason):
    r=ROWS[str(doc)];annotations[str(doc)]=dict(source_record_id=r['record_id'],content_hash=r['content_hash']['value'],whole_source_read=True,decision='exclude',reason=reason,events=[])

def retain(doc,reason,events,context=None):
    r=ROWS[str(doc)];annotations[str(doc)]=dict(source_record_id=r['record_id'],content_hash=r['content_hash']['value'],whole_source_read=True,decision='retain',reason=reason,events=events,context_review=context or [])

def part(name,typ='organization',role='subject'):return dict(mention=name,entity_type=typ,role=role)
def reject(ch,why):return dict(channel_id=ch,decision='reject',reason=why)
def emit(ch,direction,entity,why,state='actual',quote=None):
    x=dict(channel_id=ch,decision='emit',direction=direction,entity=entity,state=state,reason=why)
    if quote:x['quote']=quote
    return x
def event(subtype,verb,summary,quote,participants,channels,measurements=None,assertion='fact',status='reported',certainty='confirmed',stage='formal_announcement',conditions=None):
    return dict(subtype=subtype,verb=verb,summary=summary,quote=quote,participants=participants,channel_decisions=channels,measurements=measurements or [],assertion=assertion,status=status,certainty=certainty,stage=stage,conditions=conditions or [])
def measure(metric,value,unit,raw,label,value_type='level',**extra):
    return dict(metric=metric,value=value,unit=unit,raw=raw,label=label,value_type=value_type,**extra)

excluded(2245957,'全文为媒体新年祝福、泛化回顾及服务承诺，无新增具体经济行动或可检验信息。')
excluded(2245961,'常规CAC40收盘波动及年度收益回顾，无政策、经营或异常市场状态增量；按当前低信息行情标准忽略。')
excluded(2245960,'全文为AI权利与安全的原则性观点争论，未给出新法规、商业决策或可验证新增风险事件；模型与民调例子是论证背景。按用户对宣传/一般观点的低优先级标准忽略。')
retain(2245959,'伦敦商业发布准备属于具体市场进入计划；原文跨年使用“明年”，不擅自消解为2026或2027年。',[
    event('market_entry','prepares','Waymo称正在为“明年”在伦敦商业发布做准备，尚未宣布正式上线。',ROWS['2245959']['body'],
        [part('Waymo','subsidiary'),part('谷歌','organization','related'),part('伦敦','region','object')],
        [emit('market_access','increase','Waymo','准备进入伦敦市场，只表达计划方向，不视为已获得许可或已上线。','planned'),reject('customer_base','未报告客户数量或已获客户。')],
        assertion='statement',status='planned',stage='corporate_guidance')])
retain(2245962,'已批准降低中小企业保险费率，虽无幅度也构成明确政策动作；不把保险费率推断为税率。',[
    event('rule_adoption','approves','俄罗斯财政部宣布批准降低多个行业中小企业的保险费率。',ROWS['2245962']['body'],
        [part('俄罗斯财政部','government'),part('中小企业',None,'object'),part('俄罗斯','region','related')],
        [emit('regulatory_burden','decrease','俄罗斯','俄罗斯境内原文所指行业中小企业的保险缴费负担下降；不是财政部自身负担下降。'),reject('market_access','无市场准入变化。'),reject('legal_risk','没有诉讼或违法事项。')],stage='official_decision')])
annotations['2245962']['events'][0]['channel_decisions'][0]['scope']={'description':'俄罗斯多个受惠行业中小企业的保险缴费负担，不包含未指明的其他主体'}

retain(2245963,'库存实际变动、市场预期、前值均明确；立方英尺尚无注册单位，原量无损保留为类别并列入单位缺口，不能作为数值因子。',[
    event('commodity_inventory_update','declines','美国截至12月26日当周EIA天然气库存减少380亿立方英尺；预期减少500亿、前值减少1660亿立方英尺。',ROWS['2245963']['body'],
        [part('美国','region'),part('EIA','organization','related'),part('天然气','commodity','object')],
        [reject('commodity_pricing','未报告天然气价格变化；库存少于预期的降幅不等于已发生涨跌价。'),reject('supply_availability','库存提取不自动等于生产或供应能力变化。'),emit('inventory','decrease','天然气','减少380亿立方英尺明确描述库存绝对变化。')],
        [measure('natural_gas_inventory_change','减少380亿立方英尺',{'code':'category'},'减少380亿立方英尺','实际；截至12月26日当周','categorical'),
         measure('natural_gas_inventory_change_consensus','减少500亿立方英尺',{'code':'category'},'预期减少500亿立方英尺','预期；截至12月26日当周','categorical'),
         measure('natural_gas_inventory_change_prior','减少1660亿立方英尺',{'code':'category'},'前值减少1660亿立方英尺','上次发布值，未给对应日期','categorical')])])
annotations['2245963']['unit_gaps']=[dict(unit='亿立方英尺',numeric_candidates=[-380,-500,-1660],roles=['actual','consensus','prior'],numeric_factor_eligible=False)]
retain(2245964,'2号机组正式商业运行是已实现供给能力变化；区分一期两台投产、基地六台规划与预计年发电/减排口径。',[
    event('factory_opening','commissions','漳州核电2号机组于2026年1月1日投入商业运行，一期2台机组全面投产；基地总规划6台。原文预计年供电约200亿度，相当于减排约1600万吨，均非实际年度产出。',ROWS['2245964']['body'],
        [part('漳州核电','organization'),part('华龙一号','technology','related')],
        [emit('capacity','increase','漳州核电','第二台机组商业运行使已投入运行能力增加。'),emit('production','increase','漳州核电','新增机组商业运行，生产启动；不把预计年供电当作已实现产量。'),reject('operational_risk','并未披露故障、风险变化或安全评估。')],
        [measure('operating_reactor_count',2,{'code':'count'},'一期工程2台','一期已投产','count'),measure('planned_reactor_count',6,{'code':'count'},'计划建设6台','整个基地规划','count'),
         measure('annual_electricity_supply_potential','约200亿度',{'code':'category'},'每年可提供约200亿度','预计年发电能力，约数','categorical'),
         measure('annual_avoided_emissions_equivalent','约1600万吨二氧化碳',{'code':'category'},'相当于减少二氧化碳排放约1600万吨','原文等价比较，不是实测减排','categorical')],status='completed',stage='implementation')])
annotations['2245964']['unit_gaps']=[dict(unit='亿千瓦时/年',numeric_candidates=[200],approximate=True,numeric_factor_eligible=False),dict(unit='万吨二氧化碳/年',numeric_candidates=[1600],approximate=True,numeric_factor_eligible=False)]
excluded(2245967,'案件文件审查进度属于司法程序性消息；没有披露本任务可定位的企业、资产、政策或金融风险传导。')
retain(2245968,'免签措施已经发布，包含明确生效日期、适用人群及停留限制；不能直接推断旅游订单或收入增加。',[
    event('rule_adoption','adopts','土耳其宣布自2026年1月2日起对持中国普通护照公民的旅游和过境入境免签；每180天累计停留不超过90天。',ROWS['2245968']['body'],
        [part('土耳其','government'),part('中国','region','related')],
        [emit('regulatory_burden','decrease','土耳其','免除指定旅客签证手续，生效日在公告之后。','planned'),reject('market_access','原文为人员入境规定，无企业商业准入许可。'),reject('legal_risk','未披露违法、争议或诉讼。')],
        [measure('visa_free_stay_upper_bound',90,{'code':'calendar_day'},'不超过90天','每180天累计停留上限'),measure('visa_free_reference_window',180,{'code':'calendar_day'},'每180天','累计停留统计窗口')],stage='official_decision')])
retain(2245969,'核心货币市场工具规模披露有定量信息；只有水平，无前值，不推断净流动性投放或回笼方向。',[
    event('liquidity_operation','reports','美联储2025年12月31日隔夜逆回购协议使用规模为1059.93亿美元。',ROWS['2245969']['body'],
        [part('美联储','central_bank')],
        [reject('monetary_stance','单日工具使用规模不能确立货币政策取向变化。'),emit('liquidity','unknown','美联储','仅有RRP使用规模，缺少可比较基准及净流动性口径。')],
        [measure('overnight_reverse_repo_usage',105993000000,{'code':'currency','currency':'USD'},'1059.93亿美元','2025年12月31日')])])
retain(2245971,'货币基金总资产创历史新高为资金配置状态增量；不把资产规模扩大等同于市场可交易流动性改善。',[
    event('liquidity_measurement','increases','ICI数据显示，截至12月30日当周美国货币市场基金总资产增至7.73万亿美元、创历史新高。',ROWS['2245971']['body'],
        [part('美国投资公司协会','organization'),part('货币市场基金','industry','object')],
        [emit('market_liquidity','unknown','货币市场基金','资产规模上升明确，但不直接测量交易市场流动性的改善或收紧。'),reject('market_volatility','没有波动率或价格波动数据。')],
        [measure('money_market_fund_total_assets',7730000000000,{'code':'currency','currency':'USD'},'7.73万亿美元','截至12月30日当周；历史新高')])])
excluded(2245972,'全文仅重复推进既有解除武装目标及视察活动，没有新增行动规模、交战、停火或执行措施；相邻也门撤军涉及不同冲突，不拼接。')
retain(2245974,'印度下令征收卷烟消费税，税额区间与每千支口径完整；数值上下限分别保留。',[
    event('tax_rate_setting','imposes','印度政府下令对卷烟征收消费税，依卷烟长度每千支税额为2050至8500卢比。',ROWS['2245974']['body'],
        [part('印度政府','government'),part('卷烟','product','object')],
        [emit('tax_burden','increase','印度政府','下令征收消费税，范围为按长度划分的卷烟税。'),reject('cost','没有企业承担、转嫁或成本测量，不重复推定生产成本。')],
        [measure('cigarette_excise_lower_bound',2050,{'code':'currency_per_unit','currency':'INR','denominator':'1000 cigarettes'},'2050至8500卢比','税额区间下限；按长度适用'),measure('cigarette_excise_upper_bound',8500,{'code':'currency_per_unit','currency':'INR','denominator':'1000 cigarettes'},'2050至8500卢比','税额区间上限；按长度适用')],stage='official_decision')])
excluded(2245975,'例行协调通话，未披露协议、承诺、具体下一步措施或谈判实质变化。')
excluded(2245976,'单一基金全年收益回顾，未披露新增持仓、资金流、策略调整；信息增量低。')
excluded(2245977,'保护选举免受外部影响是泛化政治承诺，无新增经济措施。')
retain(2245978,'美国财政部网站披露针对委内瑞拉原油运输船新一轮制裁，属于具体贸易限制；后续2245990补充同次制裁内容。',[
    event('sanction_imposition','sanctions','美国财政部网站披露针对委内瑞拉原油运输船开展新一轮制裁。',ROWS['2245978']['body'],
        [part('美国财政部','government'),part('委内瑞拉','region','related')],
        [emit('trade_barriers','increase','美国财政部','新制裁直接增加涉委原油运输限制。'),emit('market_access','decrease','美国财政部','受制裁运输船的受限交易准入收紧；范围仅为制裁适用交易。'),reject('cost','未披露运费、保险费或经营成本变化。')],stage='official_decision')],
    ['与2245990同为美国财政部于2025年12月31日公布的涉委油运制裁；合并快照不得早于后文04:21:46北京时间。'])
retain(2245980,'运营许可证已经延长；炼厂因此能够复工仍是许可后的可能进展，不写成已经复产。',[
    event('permit_grant','extends','美国财政部外国资产控制办公室将塞尔维亚石油公司运营许可证延长至2026年1月23日。',ROWS['2245980']['body'],
        [part('美国财政部外国资产控制办公室','regulator'),part('塞尔维亚石油公司','organization','object')],
        [emit('regulatory_burden','decrease','塞尔维亚石油公司','延期许可延长合法运营窗口。'),emit('market_access','increase','塞尔维亚石油公司','获准继续运营到指定日期；不推断该日期之后状态。'),reject('legal_risk','没有新增法律争议结论。')],stage='official_decision'),
    event('facility_restart','can_resume','塞尔维亚能源部长表示，许可延期意味着停产数十天的潘切沃炼油厂将能继续运营；原文没有确认已复产。',ROWS['2245980']['body'],
        [part('潘切沃炼油厂','organization'),part('塞尔维亚石油公司','organization','related'),part('汉达诺维奇',None,'related')],
        [reject('capacity','未报告设计或安装产能变化。'),emit('production','increase','潘切沃炼油厂','停产后将能继续运营为恢复生产的条件性表态。','conditional'),reject('operational_risk','许可条件改善不等于操作安全风险评估。')],assertion='statement',status='planned',certainty='possible',stage='preannouncement',conditions=['运营许可证延期使复工成为可能；仍须实际恢复运营。'])])
excluded(2245982,'天然气期货年度涨幅约2%的常规回顾，没有供需、政策或异常冲击增量。')
retain(2245983,'联邦法官叫停终止数万移民保护措施，是有具体适用对象的已发生司法约束。',[
    event('legal_judgment','blocks','美国联邦法官阻止特朗普政府终止来自洪都拉斯、尼泊尔和尼加拉瓜数万移民的驱逐保护措施。',ROWS['2245983']['body'],
        [part('美国','government'),part('联邦法官',None,'related'),part('洪都拉斯','region','related'),part('尼泊尔','region','related'),part('尼加拉瓜','region','related')],
        [emit('legal_risk','increase','美国','政府终止保护的措施已受到法院阻止，作用域为该措施的法律执行障碍。'),reject('cost','未披露财务成本或赔偿。')],stage='official_decision')])
retain(2245984,'纽约白银期货日内跌幅超过10%构成显著市场变动，保留价位和严格下界；不虚构供需原因。',[
    event('commodity_price_measurement','falls','纽约期银失守70美元/盎司，日内跌幅超过10%。',ROWS['2245984']['body'],
        [part('纽约期银','commodity')],
        [emit('commodity_pricing','decrease','纽约期银','原文明确失守价位且日内下跌超过10%。'),reject('supply_availability','无供给信息。'),reject('inventory','无库存信息。')],
        [measure('silver_price_upper_bound',70,{'code':'currency_per_unit','currency':'USD','denominator':'ounce'},'失守70美元/盎司','严格上界，不是成交价格'),measure('silver_intraday_decline_lower_bound',10,{'code':'percent'},'日内跌幅超10%','跌幅绝对值的严格下界','relative_change')])])
excluded(2245985,'棉花年度跌幅6%及四年连跌为常规历史行情回顾，无新的供需或政策事实。')
excluded(2245987,'标普与纳斯达克指数0.5%—0.6%盘中波动属于常规行情，无独立原因或异常市场状态。')
excluded(2245988,'农业期货收盘与年度涨跌回顾，无生产、库存、贸易或政策增量；按常规行情标准忽略。')
retain(2245989,'台积电南京取得年度出口许可证，避免原VEU授权到期导致运营交付中断；不将避免中断写成新增产能。',[
    event('permit_grant','grants','台积电声明，美国商务部在原VEU授权2025年12月31日到期前向台积电南京公司签发美国出口管制物项年度出口许可证，可确保运营和交付不受影响。',ROWS['2245989']['body'],
        [part('美国商务部','government'),part('台积电南京公司','subsidiary','object'),part('台积电','organization','related')],
        [emit('regulatory_burden','decrease','台积电南京公司','新许可解决原授权到期后的合规障碍。'),emit('market_access','unchanged','台积电南京公司','原文明确许可证保障运营和交付不受影响，维持既有准入而非新增市场。'),reject('legal_risk','未报告诉讼、处罚或违法认定。')],assertion='statement',stage='official_decision')])
retain(2245990,'补充同日涉委制裁的4家公司和4艘油轮；既往至少三次拦截为背景，保留口径，不当作当日新增三次行动。',[
    event('sanction_imposition','sanctions','美国财政部OFAC宣布制裁4家在委内瑞拉石油领域运营的公司，并将4艘相关油轮列为被冻结资产。',ROWS['2245990']['body'],
        [part('美国财政部外国资产控制办公室','regulator'),part('委内瑞拉','region','related')],
        [emit('trade_barriers','increase','美国财政部外国资产控制办公室','对涉委石油公司和油轮实施制裁。'),emit('market_access','decrease','美国财政部外国资产控制办公室','资产冻结及制裁限制被列名对象的适用交易。'),reject('cost','没有可观测运费或经营成本数据。')],
        [measure('sanctioned_company_count',4,{'code':'count'},'四家','本次制裁公司数','count'),measure('frozen_tanker_count',4,{'code':'count'},'四艘','本次冻结资产油轮数','count'),measure('prior_tanker_interception_lower_bound',3,{'code':'count'},'至少三次','2025年12月10日以来历史拦截次数下界，不是当日增量','count')],stage='official_decision')],
    ['联合2245978，先前短讯仅给措施方向，此文补足范围；合并时保留两个原始时间。'])

retain(2245965,'对撤军传闻的明确否认及驻防状态有信息；南方过渡委员会与2245973的阿联酋部队不是同一主体，不能互相抵消。',[
    event('coverage_update','denies_withdrawal','也门南方过渡委员会否认撤军，称部队仍在既定位置、高度戒备并继续在哈德拉毛谷地、沙漠地区及马哈拉省驻防和参与“光明未来”行动；关于胡塞威胁为其表态。',ROWS['2245965']['body'],
        [part('也门南方过渡委员会','organization'),part('阿卜杜拉·谢赫',None,'related'),part('穆罕默德·纳吉卜',None,'related'),part('胡塞武装','organization','related')],
        [reject('narrative_intensity','单条否认和战备状态没有注意力强度的可比变化；不因发声就赋予上升方向。')],assertion='denial',status='ongoing')],
    ['联合2245973检查：后文撤离的是阿联酋军队，此文否认的是南方过渡委员会部队撤离，保持不同动作。'])
annotations['2245965']['taxonomy_fit_gap']='RC1缺少军事部署/撤离及其否认子类，以coverage_update承载具体归因表述；未伪装为新冲突爆发或停火。'
retain(2245973,'也门政府通报阿联酋已开始撤军并提供飞机与人员规模，区别于此前例行通话背景。',[
    event('coverage_update','reports_withdrawal','也门政府称阿联酋军队于2025年12月31日开始撤离；也门官方电视台称4架运输机载有数百名阿联酋士兵及装备从赖扬机场起飞。此前美方与阿联酋、沙特通话是背景，未披露协议。',ROWS['2245973']['body'],
        [part('也门政府','government'),part('阿拉伯联合酋长国','government','object'),part('也门官方电视台','organization','related')],
        [reject('narrative_intensity','具体军事进展不自动说明新闻关注度增减。')],
        [measure('departing_military_aircraft_count',4,{'code':'count'},'四架','本次通报运输机数量','count'),measure('departing_soldier_scale','数百名',{'code':'category'},'数百名阿联酋士兵','原文模糊规模，不编造数值','categorical')],assertion='statement',status='ongoing')],
    ['与2245965主体不同，不将一方否认撤军和另一方实际撤军标作同一动作冲突。'])
annotations['2245973']['taxonomy_fit_gap']='军事撤离缺少精确子类，coverage_update保留归因事实；不是正式停火协议。'

# These position figures are economic facts even though RC1 has no dedicated
# positioning subtype. Preserve the report and quantities, with an explicit fit
# gap; do not turn speculative positions into market liquidity or stock returns.
for doc,specs in [
    (2245991,[('gold','COMEX黄金','increase',3411,137541,'3,411手','137,541手','净多头'),('silver','COMEX白银','decrease',432,23864,'432手','23,864手','净多头'),('copper','COMEX铜','increase',9,75996,'9手','75,996手','净多头')]),
    (2245992,[('wti','WTI','decrease',8067,12452,'8,067手','12,452手','净空头'),('natural_gas','天然气','decrease',37185,127281,'37,185份合约','127,281份合约','净多头')]),
    (2245993,[('treasury','美国国债期货','decrease',37884,8742,'37,884份合约','8,742份','净空头')])]:
    es=[]
    for key,name,direction,change,level,change_raw,level_raw,side in specs:
        sidecode='net_long' if side=='净多头' else 'net_short'
        es.append(event('coverage_update','reports_position_change',f'CFTC报告截至12月23日当周，{name}投机者{side}头寸'+('增加' if direction=='increase' else '减少')+f'{change}份合约至{level}份；不同品种和多空口径分别保留。',ROWS[str(doc)]['body'],
            [part('美国商品期货交易委员会','regulator'),part(name,'product','object')],
            [reject('narrative_intensity','持仓存量/变化不是媒体覆盖强度；没有注意力增减证据。')],
            [measure(key+'_'+sidecode+'_'+direction,change,{'code':'count'},change_raw,'截至12月23日当周；'+side+'变动绝对规模','absolute_change'),measure(key+'_'+sidecode+'_position',level,{'code':'count'},level_raw,'截至12月23日当周；'+side+'期末存量','count')]))
    retain(doc,'CFTC分品种投机持仓是明确定位数据，保留净多/净空和增减，不解读为已实现价格方向。',es)
    annotations[str(doc)]['taxonomy_fit_gap']='RC1没有持仓子类，coverage_update仅作可审计载体，不错误映射为流动性、交易量或波动率。'

retain(2245981,'原油出现2020年以来最大年度跌幅及布油历史最长连跌，超过普通微小日内报价的信息量；日内与年度分别标注。',[
    event('commodity_price_measurement','declines','WTI结算价57.42美元/桶、日跌0.91%；主连2025年累跌约20%。布伦特结算价60.85美元/桶、日跌0.78%；主连全年累跌超18%、连续第三年下跌。两者均为2020年以来最大年度跌幅。',ROWS['2245981']['body'],
        [part('WTI原油','commodity'),part('布伦特原油','commodity','related')],
        [emit('commodity_pricing','decrease','WTI原油','原文WTI和布油日线、年线均下跌；作用域和期间在量化字段区分。'),reject('supply_availability','没有供应量或供给行动。'),reject('inventory','没有库存测量。')],
        [measure('wti_settlement_price',57.42,{'code':'currency_per_unit','currency':'USD','denominator':'barrel'},'57.42美元/桶','当日结算'),measure('wti_daily_decline',0.91,{'code':'percent'},'收跌0.91%','日跌幅绝对值','relative_change'),measure('wti_annual_decline_approximate',20,{'code':'percent'},'累跌约20%','2025年主连；约数，跌幅绝对值','relative_change'),
         measure('brent_settlement_price',60.85,{'code':'currency_per_unit','currency':'USD','denominator':'barrel'},'60.85美元/桶','当日结算'),measure('brent_daily_decline',0.78,{'code':'percent'},'收跌0.78%','日跌幅绝对值','relative_change'),measure('brent_annual_decline_lower_bound',18,{'code':'percent'},'累跌超18%','2025年主连；跌幅绝对值严格下界','relative_change'),measure('brent_consecutive_declining_years',3,{'code':'count'},'年线三连跌','连续年度下跌年数','count')])])

retain(2245966,'全文包括涨价爆料、内存成本压力、机构价格预测、HBM报价上涨以及消费卡囤积改装；均保留归因，传闻不写成已执行涨价。',[
    event('price_measurement','reportedly_plans_price_rises','韩国产业链爆料称AMD最早2026年1月、英伟达约2026年2月起分阶段上调GPU价格，涉及消费级和数据中心产品；消息未获公司确认。',
        '据韩国产业链相关爆料，这一轮内存价格上涨不仅将影响家用PC的消费级GPU，数据中心级别的算力产品也会提价。其中， AMD最早可能在2026年1月涨价，而英伟达则计划在2026年2月前后调涨价格 。',
        [part('AMD','organization'),part('英伟达','organization','related')],
        [emit('pricing','increase','AMD','供应链消息预计GPU将涨价，范围包括AMD及英伟达；尚非实际实施。','expected')],assertion='allegation',status='planned',certainty='uncertain',stage='rumor'),
    event('price_measurement','reportedly_targets_price','爆料预计英伟达RTX 5090最高可能涨至5000美元；原文对照2025年建议零售价1999美元、上市初炒价超过4000美元、目前零售价约3000美元。',
        '据爆料称，这轮涨价将主要影响最新一代产品，例如RTX 50 Blackwell系列和AMD的RX 9000系列。其中， 旗舰款RTX 5090预计将大幅涨价，最高可能会飙至5000美元 。 作为参考，英伟达在2025年1月初发布旗舰款显卡5090，官方建议零售价为1999美元。从实际购买的角度来看，这款显卡上市初期一度被炒到4000美元以上，目前零售价刚回落到3000美元左右。',
        [part('英伟达','organization'),part('RTX 5090','product','object'),part('RX 9000','product','related')],
        [emit('pricing','increase','英伟达','涨至5000美元是爆料中的可能上限，不是实现价或确定指导价。','expected')],
        [measure('rtx5090_forecast_price_upper_bound',5000,{'code':'currency_per_unit','currency':'USD','denominator':'GPU card'},'最高可能会飙至5000美元','未来可能上限'),measure('rtx5090_launch_recommended_price',1999,{'code':'currency_per_unit','currency':'USD','denominator':'GPU card'},'官方建议零售价为1999美元','2025年1月发布时建议价'),measure('rtx5090_early_market_price_lower_bound',4000,{'code':'currency_per_unit','currency':'USD','denominator':'GPU card'},'被炒到4000美元以上','上市早期严格下界'),measure('rtx5090_current_market_price_approximate',3000,{'code':'currency_per_unit','currency':'USD','denominator':'GPU card'},'3000美元左右','报道时约数')],assertion='allegation',status='planned',certainty='uncertain',stage='rumor'),
    event('cost_measurement','reports_cost_pressure','业内人士称内存价格近半年翻倍，仅内存部分已使显卡制造成本增加80%；这是具名产品供应链的归因观点，未验证企业利润变化。',
        '有业内人士透露，涨价的主要动机是内存价格近半年翻倍上涨，仅内存部分就已使显卡制造成本增加了80%。',
        [part('显卡','product'),part('内存','product','related'),part('业内人士',None,'related')],
        [emit('cost','increase','显卡','原文明确制造成本增加80%，保留匿名业内人士归因。'),reject('profitability','成本上升不等同于已发生利润变化，未披露售价传导或利润。')],
        [measure('memory_price_growth',100,{'code':'percent'},'内存价格近半年翻倍上涨','近半年；翻倍规范化为增长100%','relative_change'),measure('gpu_manufacturing_cost_growth',80,{'code':'percent'},'制造成本增加了80%','业内人士所述内存因素造成的成本增加','relative_change')],assertion='statement',certainty='uncertain'),
    event('price_measurement','forecasts','Counterpoint预计内存价格在原文所述“明年第二季度前”还将额外上涨超过40%；跨年相对日期保留原文，未擅自指定年份。',
        '市场研究机构 Counterpoint也认为，内存价格在明年第二季度前还将额外上涨超过40%。',
        [part('Counterpoint','organization'),part('内存','product','object')],
        [emit('pricing','increase','内存','研究机构的价格预测方向，不是内存报价已完成上调。','expected')],
        [measure('memory_forecast_price_growth_lower_bound',40,{'code':'percent'},'额外上涨超过40%','未来涨幅严格下界；原文明年第二季度前','relative_change')],assertion='expectation',status='planned',certainty='possible',stage='market_expectation'),
    event('price_measurement','reports_price_increase','原文称H200所需HBM3e内存供应商价格已上涨20%；H200单块3万—4万美元且每片搭载6颗HBM3e是成本暴露背景。',
        '举例而言，英伟达的H200芯片单块价格在3-4万美元之间，每片需要搭载6颗HBM3e内存。据悉，这种高带宽内存的供应商价格已经上涨了20%。',
        [part('HBM3e内存','product'),part('英伟达','organization','related'),part('H200','product','related')],
        [emit('pricing','increase','HBM3e内存','报道明确称供应商价格已上涨20%，消息源未具体具名。')],
        [measure('hbm3e_price_growth',20,{'code':'percent'},'价格已经上涨了20%','报道所述本轮供应商涨价','relative_change'),measure('h200_unit_price_lower_bound',30000,{'code':'currency_per_unit','currency':'USD','denominator':'chip'},'单块价格在3-4万美元之间','H200价格区间下限'),measure('h200_unit_price_upper_bound',40000,{'code':'currency_per_unit','currency':'USD','denominator':'chip'},'单块价格在3-4万美元之间','H200价格区间上限'),measure('hbm3e_units_per_h200',6,{'code':'count'},'每片需要搭载6颗HBM3e','每片H200所需HBM3e颗数','count')],assertion='statement',certainty='uncertain'),
    event('supply_disruption','reports_shortages','原文称部分消费显卡面临断货，部分芯片定制工厂囤积RTX 5060 Ti、RTX 5070、RTX 5080并扩充显存用于AI；未披露工厂名单或规模。',
        'AI产业对消费级显卡的冲击不仅限于内存暴涨，一些大众消费级别的显卡也在面临断货的冲击。一些芯片定制工厂正在大量囤积并扩容RTX 5060 Ti、RTX 5070、RTX 5080等显卡的显存，使得这些游戏显卡能够用于部分AI应用。',
        [part('显卡','product'),part('芯片定制工厂',None,'related'),part('RTX 5060 Ti','product','related'),part('RTX 5070','product','related'),part('RTX 5080','product','related')],
        [emit('supply_availability','decrease','显卡','原文明确消费级显卡面临断货，范围仅限报道所指产品。'),reject('supplier_risk','无供应商违约、资信或违规事实。'),reject('cost','这一动作未提供改装成本或采购成本增量。')],assertion='statement',status='ongoing',certainty='uncertain')])

retain(2245979,'驾驶员报告全程零接管横穿美国构成具体技术展示，但仍需驾驶员监督，不能认定普遍无人驾驶安全性；同时保留文内具体产品与商业进展。',[
    event('performance_demonstration','demonstrates','特斯拉车主大卫·摩斯称使用Model 3及FSD V14.2.1.25零人工接管完成美国东西海岸2732.4英里（约4397公里）行程，历时2天20小时，含充电站停车。他称没有险情且累计零接管超过1万英里；系统仍须驾驶员监督，这不是独立安全验证。',
        ROWS['2245979']['body'],
        [part('特斯拉','organization'),part('大卫·摩斯',None,'related'),part('Model 3','product','related'),part('FSD V14.2.1.25','technology','object')],
        [emit('technology_capability','increase','特斯拉','所报道的特定条件零接管跨美示范为能力进展；不推广到无人监督认证或一般安全表现。')],
        [measure('demonstration_distance_miles','2732.4英里',{'code':'category'},'2732.4英里','本次跨美行程','categorical'),measure('demonstration_distance_km_approximate','约4397公里',{'code':'category'},'约4397公里','原文同一距离换算近似值，不重复计数','categorical'),measure('demonstration_duration','2天又20个小时',{'code':'category'},'2天又20个小时','本次行程时长','categorical'),measure('driver_takeover_count',0,{'code':'count'},'没有进行任何人工接管','本次示范，车主自报','count'),measure('cumulative_zero_takeover_distance_lower_bound','超过1万英里',{'code':'category'},'全程没有接管车辆行驶超过1万英里','该车主累计里程，不是本次行程','categorical'),measure('supercharger_stop_count_approximate','近30个',{'code':'category'},'近30个超充站','报道展示的近似停靠站数','categorical')],assertion='statement',status='completed',stage='implementation'),
    event('technology_milestone','adds_feature','特斯拉近期FSD V14更新加入查阅FSD行程历史功能；版本号不是性能测量。',
        '作为这项挑战的契机，特斯拉在近期的FSD V14更新中加入了查阅FSD行程历史的功能。',
        [part('特斯拉','organization'),part('FSD V14','technology','object')],
        [emit('technology_capability','increase','特斯拉','增加可查阅历史的具体软件功能，不推断驾驶性能提高。')],status='completed',stage='implementation'),
    event('product_launch','launches','文内背景称特斯拉从“去年6月”起使用改装Model Y推出Robotaxi服务；跨年相对日期不擅自指定年份。',
        '去年6月起，特斯拉使用改装版Model Y推出Robotaxi服务，近期也开始在无人类监督员的情况下展开测试。',
        [part('特斯拉','organization'),part('Robotaxi','product','object'),part('Model Y','product','related')],
        [emit('product_portfolio','not_applicable','特斯拉','具体服务上市是产品组合状态变化，无法由一项产品推出量化整体组合大小。'),reject('technology_capability','单纯上线不额外证明性能。'),reject('operational_risk','未报告事故或安全风险测量。')],status='completed',stage='implementation'),
    event('performance_demonstration','tests','原文称特斯拉近期已开始在无人类监督员情况下测试Robotaxi；这是测试阶段而非全面获准无人运营。',
        '去年6月起，特斯拉使用改装版Model Y推出Robotaxi服务，近期也开始在无人类监督员的情况下展开测试。',
        [part('特斯拉','organization'),part('Robotaxi','product','object')],
        [emit('technology_capability','unknown','特斯拉','测试条件明确，但未给成功率、测试结果或可比性能，不能凭启动测试判断能力幅度。')],status='ongoing',stage='implementation'),
    event('coverage_update','offers_trial','特斯拉在北美对配备Hardware 4车辆提供30天FSD免费试用；原文称从“去年11月底”开始。试用后美国一次性购买8000美元或月订阅99美元，未声称调价。',
        '去年11月底开始，为了提高车主对FSD功能的认知，特斯拉在北美推出为期30天的免费试用，所有配备Hardware 4的车辆都能参与。试用结束后，美国司机可一次性购买该软件，费用为8000美元，或按月订阅，每月99美元。',
        [part('特斯拉','organization'),part('FSD','technology','object'),part('Hardware 4','technology','related')],
        [reject('narrative_intensity','促销目的为提高认知，不是实际关注强度已增加的测量。')],
        [measure('fsd_free_trial_duration',30,{'code':'calendar_day'},'30天','免费试用期限'),measure('fsd_one_time_purchase_price',8000,{'code':'currency_per_unit','currency':'USD','denominator':'software purchase'},'8000美元','美国一次性购买'),measure('fsd_monthly_subscription_price',99,{'code':'currency_per_unit','currency':'USD','denominator':'month'},'每月99美元','美国订阅月费')],status='ongoing',stage='implementation')])
annotations['2245979']['unit_gaps']=[dict(unit='mile',numeric_candidates=[2732.4,10000],roles=['trip_actual','cumulative_strict_lower_bound'],numeric_factor_eligible=False),dict(unit='km',numeric_candidates=[4397],approximate=True,numeric_factor_eligible=False),dict(unit='hour',numeric_candidates=[68],derivation='2*24+20; candidate only',numeric_factor_eligible=False)]
annotations['2245979']['taxonomy_fit_gap']='免费试用促销尚无精准子类，coverage_update仅承载具体促销条件；其他事件使用技术/产品子类。'

# Explicit same-action review: Treasury is literally named in both reports;
# retain OFAC as the executing agency in the later report. Common scope omits
# the counts that were not public in the earlier flash.
for doc in ['2245978','2245990']:
    c=annotations[doc]['events'][0]
    c['scope']={'description':'美国对委内瑞拉石油运输对象实施的新一轮制裁','geographies':['美国','委内瑞拉'],'products':['原油运输']}
    c['same_action_group']='us_venezuela_oil_shipping_sanctions_20251231'
    c['same_action_reason']='两篇同日财联社报道对应美国财政部同一轮涉委原油运输制裁；后篇补足公司和船只数量，前篇未提供数量。共同主体取两文均明确出现的美国财政部，OFAC保留执行机构身份。'
late=annotations['2245990']['events'][0]
late['participants'][0]['role']='related'
late['participants'].insert(0,part('美国财政部','government'))

# Reconsider the economic-content gate after the full calibration: absence of
# enacted rules does not erase a specifically attributed AI risk assessment.
retain(2245960,'本吉奥提出前沿AI已出现自我保护行为及法律关闭权风险，属于具名专家的具体技术治理风险观点，简短保留而非公司宣传。法律权利哲学争论和既有模型例子作为背景，不当作新法规或本次产品发布。',[
    event('coverage_update','reports_ai_safety_assessment','财联社报道约书亚·本吉奥警告前沿AI出现规避监督/关闭的自我保护倾向，并反对赋予AI阻碍人类关闭系统的法律权利；这是专家风险评估，不是已验证事故或已实施监管。',
        '有“AI教父”之称的约书亚·本吉奥(Yoshua Bengio)最新警告称，不应赋予人工智能(AI)任何权利，当前前沿AI模型已显示出“自我保护”倾向，人类必须保有随时关闭系统的能力，否则可能带来严重风险。',
        [part('财联社','organization'),part('约书亚·本吉奥',None,'related'),part('人工智能','technology','object')],
        [reject('narrative_intensity','单篇专家评估无法证明媒体关注强度增加。')],assertion='statement',certainty='uncertain'),
    event('coverage_update','reports_ai_rights_counterview','Sentience Institute联合创始人Jacy Reese Anthis反对只以控制和胁迫建立人机关系，主张基于感知存在福祉审慎分配AI权利；保留与本吉奥的不同观点，不归并为同一政策结论。',
        '对于本吉奥的观点，Sentience Institute联合创始人Jacy Reese Anthis提出了不同意见。他认为，如果人类与数字智能的关系仅建立在控制与胁迫上，将无法实现安全共存。 Anthis强调，应在充分考量所有感知存在福祉的基础上，谨慎地分配AI权利，既不应一刀切赋予所有AI权利，也不应完全否认任何AI的权利。',
        [part('财联社','organization'),part('Jacy Reese Anthis',None,'related'),part('Sentience Institute','organization','related')],
        [reject('narrative_intensity','对立观点不提供关注量比较。')],assertion='statement',certainty='uncertain')])
annotations['2245960']['taxonomy_fit_gap']='AI技术治理风险与权利观点无精确子类，coverage_update保留报道/归因；未代替专家创建个人实体或归因于政府。'
annotations['2245960']['context_review']=['保留全文反方观点；近四成民调、Claude已可结束对话、马斯克不应折磨AI等作为论证背景，非本次独立新增经济动作。']

# Distinct issuers/products remain atomic even inside a single paragraph.
from copy import deepcopy
gpu=annotations['2245966']['events']
amd=gpu[0]
amd['summary']='韩国产业链爆料称AMD最早可能于2026年1月开始分阶段上调GPU价格；涉及消费级及数据中心产品，尚未获公司确认。'
nvidia=deepcopy(amd)
nvidia['summary']='韩国产业链爆料称英伟达计划约2026年2月起分阶段上调GPU价格；涉及消费级及数据中心产品，尚未获公司确认。'
nvidia['participants']=[part('英伟达','organization'),part('AMD','organization','related')]
nvidia['channel_decisions'][0]['entity']='英伟达'
gpu.insert(1,nvidia)
gpu[2]['measurements'][0]['comparisons']=[{'comparison_type':'explicit_other_reference','reference_index':i} for i in [1,2,3]]
oil=annotations['2245981']['events'][0]
brent=deepcopy(oil)
oil['summary']='WTI原油结算价57.42美元/桶、日跌0.91%；主连2025年累跌约20%，为2020年以来最大年度跌幅。'
oil['measurements']=oil['measurements'][:3]
oil['channel_decisions'][0]['reason']='WTI日线与年线均明确下跌，分别保留期间口径。'
brent['summary']='布伦特原油结算价60.85美元/桶、日跌0.78%；主连2025年累跌超18%，连续第三年下跌并创最长连跌纪录，为2020年以来最大年度跌幅。'
brent['measurements']=brent['measurements'][3:]
brent['participants']=[part('布伦特原油','commodity'),part('WTI原油','commodity','related')]
brent['channel_decisions'][0]['entity']='布伦特原油'
brent['channel_decisions'][0]['reason']='布油日线与年线均明确下跌，分别保留期间口径。'
annotations['2245981']['events'].append(brent)

# The 02:24 source is the earlier material observation also repeated at 06:30.
# These three manually reviewed contracts have significant annual moves;
# smaller zinc/lead/nickel annual returns remain curation context only.
metal_events=[]
for name,price,day_change,annual,quote,day_raw,annual_raw in [
    ('LME期铜',12423,-136,41,'LME期铜收跌136美元，报12423美元/吨，2025年累计上涨超41%。','收跌136美元','2025年累计上涨超41%'),
    ('LME期铝',2996,16,17,'LME期铝收涨16美元，报2996美元/吨，2025年累涨逾17%。','收涨16美元','2025年累涨逾17%'),
    ('LME期锡',40556,-1398,39,'LME期锡收跌1398美元，报40556美元/吨，2025年累涨超39%。','收跌1398美元','2025年累涨超39%')]:
    effect=emit('commodity_pricing','increase',name,'方向仅描述原文明示2025年累计上涨；当日价格变化是单列背景，不以年度方向覆盖当日涨跌。',quote=annual_raw)
    effect['scope']={'description':name+'2025年全年累计价格涨幅'};effect['measurement_indices']=[2]
    metal_events.append(event('commodity_price_measurement','reports_year_end_price',quote,quote,[part(name,'commodity')],
        [effect,reject('supply_availability','没有供应数量或生产动作。'),reject('inventory','没有库存数据。')],
        [measure('year_end_settlement_price',price,{'code':'currency_per_unit','currency':'USD','denominator':'tonne'},str(price)+'美元/吨','2025年最后交易日结算价'),
         measure('daily_settlement_price_change',day_change,{'code':'currency_per_unit','currency':'USD','denominator':'tonne'},day_raw,'2025年最后交易日相对前一结算日的价格变化；非年度涨幅','absolute_change'),
         measure('annual_price_growth_strict_lower_bound',annual,{'code':'percent'},annual_raw,'2025全年累计涨幅严格下界','relative_change')]))
retain(2245970,'铜、锡及铝的显著2025年度价格涨幅已在02:24披露；06:30摘要也保留这些事实，早讯不能误排导致首次公开信息丢失。保留三个品种的年度涨幅及源内结算背景。',metal_events,
    context=['锌、铅、镍的常规结算及全年约3%至超8%涨幅没有独立新增催化，按本次低信息行情取舍不另建事件；原文原样保留。','美元/吨可由已注册currency_per_unit及tonne分母表达，不把价格误记为吨位或count。'])

if __name__=='__main__':
    save(BASE/'support/initial_review_candidates.json',list(annotations.values()))
    print('Reviewed candidates:',len(annotations))
