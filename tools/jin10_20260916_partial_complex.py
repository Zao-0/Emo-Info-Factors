"""Whole-source review notes and bounded corrections for compound partials."""
import re
from copy import deepcopy

ARTICLES='''
2|日本|coverage_update|R|20年国债拍卖投标倍数/上次/12月均值、尾差/前月、期货反应与法巴策略师归因分开；不是商品价格
3|印度央行|liquidity_operation|P|上周五宣布通过售债吸收1万亿卢比；标题抽走不能替代正文将出售；债券收益率、借款计划另列
26|联合国粮食及农业组织|recommendation_publication|V|主管预测海峡受阻降低2026H2及2027粮食产供、推升粮价饥饿风险，化肥运输为机制
35|中核能源|partnership_agreement|R|与IAEA签署高温气冷堆合作，覆盖研发设计建设调试运行供应链人才；不是所有项目已建成
42|美国|coverage_update|R|10年国债收益率上行3bp至5.02%，2007年以来最高；能源债务通胀与AI融资为背景归因
49|日本|spending_program|P|匿名消息称考虑防务占GDP3.5%或较低3%，韩国10年承诺仅参考；国债收益率不是支出增速
55|日本|coverage_update|P|政府拟敲定食品减税与家庭补贴纲要，融资未说明；策略师担忧与GPIF增配可能性不能当决定
69|英国央行|asset_runoff_program|P|报道称拟停止出售20/30年国债；220亿历史损失与25亿年度节省估算不作新购债或实际节省
141|Fluxys|supply_disruption|P|法国24小时罢工，敦刻尔克LNG交付能力预期降至4GWh/日、常规最低9.4；不是4GW发电
172|大信证券|recommendation_publication|V|分析师认为收益率油价压制韩股买盘；财长候选人条件稳市表态、指数四连跌分别保留
226|阿里云|pricing_review|P|9月30日起通用代金券不再支持Qoder CN购买抵扣；不是Qoder停产或产品新发布
228|金十数据|coverage_update|R|欧洲和美股期货走弱、油价与美债收益率高位及政策预期共存，不能把背景写作新CPI
231|金十数据|coverage_update|V|匿名经济研究预测英国家庭能源账单明年1月增约25%、通胀超4%；补贴历史和拟扩优惠分开
237|日本|tax_rate_setting|P|内阁批准临时食品饮料税8%降至1%两年方案，仍需国会；堂食10%不变、资金来源待定及行业补贴
268|日本央行|coverage_update|V|市场预期25bp至1.25%、年底再加息概率65%；匿名内部评估及投票情景，不当作正式决定
271|联博控股|recommendation_publication|V|固定收益专家认为十年以上融资支出不因AI放缓呼声脱轨；承认安全和信用风险，非已新增投资
290|金十数据|coverage_update|V|Jeff Currie预测选举前汽油5美元/加仑、未来柴油7至9美元；供给与SPR续期担忧，非实际价格
294|中国汽车动力电池产业创新联盟|production_measurement|R|8月及累计装车GWh、三元磷酸铁锂分项占比与环同比分别提取
306|中国信息通信研究院|product_launch|R|9月12日发布算电协同项目库及平台2.0升级；常态归集核验为下一步计划
336|中国国航|production_measurement|R|8月总量及国内国际地区运力周转同比分开，地区下降不被总增长覆盖，客座率及百分点分开
340|交通运输部|activity_release|R|8月城市轨交线路里程列次客流进站、日均环同比及新增线路里程分开，地理覆盖不算新建项目
363|加拿大房地产协会|recommendation_publication|V|成屋销售下降和2027房市阻力研究；本条写同比-0.7%，另快讯写环比，不擅自覆盖源文冲突
391|摩根士丹利|recommendation_publication|V|大摩美欧利率路径上修与渣打牛津反对加息、穆迪误判风险、ECB委员条件指引分别归因
397|中国钢铁工业协会|production_plan|P|倡议自律控产降库存及价格监督，当前供强需弱低盈利为背景；不是企业已减产
398|韩国|coverage_update|V|议员称拟宣布3500亿美元投资细节及五类项目，财长候选人称仍谈判；保留未确认和说法差异
427|携程集团|remediation_program|P|承诺落实行政处罚与监管整改、规范平台及商户权利；不能写整改已完成
429|快手电商|coverage_update|D|否认授权收费选品招商，商家报2至4万收费、平台已保全证据，未来维权有条件
440|韩国|diplomatic_agreement|R|韩哈签13份文件包括和平核能备忘录和原油科技协议，具体内容未披露；不虚构项目额
443|国家发展改革委|coverage_update|P|座谈会承诺开放场景常态推介优化民间投资环境，五企业出席非五笔投资
459|中债金融估值中心有限公司|product_launch|P|9月16日拟发布两熊猫债指数；余额待偿期评级筛选阈值及日/月调整频率为方法，不是市场量
473|北方长龙|coverage_update|P|首发前股东拟询价转让428.4万股4.5%，资金需求，不是公司发股；个人与企业出让人均保留
476|支付宝|coverage_update|D|四平台分别说明月付仍运营、显示方式待页面或无通知，不把传闻当停止服务
483|江天化学|coverage_update|P|股东拟减持上限433.08万股3%，竞价1%大宗2%子集，时间窗口及价格底线、市值估算分开
497|华为|product_launch|R|发布3D数据中心书籍设计图库，四层架构及超节点需求主张；不是新增建成十万卡数据中心
501|金山金锦富|investment_program|P|实施主体已设立；拟购地签协议，10.14亿总投及不低于7.61亿固定投，土地起价分开
518|东莞市鼎泰鑫电子有限公司|investment_program|P|拟签约建设7亿基地、固定投5.6亿、约64亩，产品方向和协同目的不当收入
534|启明信息|coverage_update|D|否认参与一汽广汽合作或相关业务，网安经营平稳无新重大订单，具身智能未商用，保留交易异动背景
684|OpenAI|partnership_agreement|O|与Anthropic和DeepMind安全合作已数周；无需反垄断豁免是公司观点，不是监管批准
695|ADNOC|supply_contract|R|8/9月采购分配量、实际装运量和各批折价不同，第二消息源报告供应限制，不能当一笔已交货
718|利比亚国家石油公司|facility_suspension|R|阀门关闭使两油田一泵站暂停，更多停运时可能宣布不可抗力；不能写已宣布
788|中银香港|governance_policy|P|9月16日个人跨境征信常规用于按揭贷款信用卡审批，2025监管政策为背景，改善信贷条件仅可能
800|美国|spending_program|P|贝森特支持附共和党控两院条件的5000美元方案，称不增赤字但未说资金来源，国会授权未定
811|美国中央司令部|coverage_update|R|Axios称上周美以海湾军方会谈，海峡通行计划及以方援沙情报支持讨论；未达正式防务新协议
842|AWS|technology_failure|O|巴林及阿联酋部分数据仍不可访问，多数客户备份恢复；一区受限另二区修复，巴林明年初更新不等于恢复日期
844|美国|coverage_update|V|赖特称数日恢复、Lipow称可能数月、Kpler月停运1.2亿桶条件损失；不同主体不同情景不能合并为事实
848|OpenAI|coverage_update|V|数据中心合作潜力宣传，无新项目承诺
853|美国国会预算办公室|coverage_update|R|战争前5月直接成本380亿；每月额外成本及PCE/核心PCE预测修订、库存补充至少5年是展望
930|波罗的海交易所|cost_measurement|R|200万桶VLCC美国赴亚洲运费4480万，对比前日3900万与战前1780万，6船拟10月装载
939|OpenAI|equity_issuance|P|私募融资早期商谈、目标估值1.2万亿而非募资额；3月估值8520亿、年化收入超400亿及IPO可能不早于2027
953|CBS|coverage_update|R|CBS据匿名军人照片报道美军基地损毁，E3为型号，照片来源不可当官方伤亡统计
959|新西兰联储|executive_departure|P|西尔克今年末议息后12月离职，此前继续履职及交接；2022入职历史
965|美国海岸警卫队|enforcement_investigation|R|8月21日已登轮调查，当前披露；无运营中断伤亡与伊媒称此前通信中断30小时分别归因
996|日本财务省|activity_release|R|8月进出口增长、未调贸易逆差及修订前值；原油价值与数量、芯片出口增长分开；汇率160为8月背景
1033|中国民航局|rule_adoption|R|与数据局印发治理建设方案，2027及2030开放共享授权运营是阶段目标，非目前已实现
1056|国务院台办|coverage_update|V|政治立场重复、未有新制度行动
1057|国务院台办|coverage_update|R|平陆运河9月16日正式通航；物流成本降低及台企市场机会为归因/展望，不是已测成本减少
1077|司法部|remediation_program|O|查纠9万多案件挽回近310亿，检查减少及常态治理；拟研究出台制度非已颁布
1085|伦敦金属交易所|commodity_price_measurement|R|铜期现正价差62.53美元/吨与认证仓库存上升，关税未新出台，不能把价差当铜绝对价
1088|Jera|market_entry|P|寻求额外LNG销售市场消化过剩，买家寻替代供应；未签新出口合同
1130|美国海岸警卫队|enforcement_investigation|R|8月登轮调查网络攻击现时确认，配合调查且无运营中断伤亡，非本日新发生武装攻击
1143|香港|coverage_update|P|五年规划优化上市、互联互通、前海对接及新兴经济体合作，非具体企业已上市
1146|美国司法部|legal_judgment|R|萨博就共谋洗钱认罪，近十年贿赂欺诈与数亿美元为案情；未作最终量刑或追回金额
'''

LONG={
15:('伦敦标准银行','recommendation_publication','V','标准银行上调10年美债年末5.2%、2027Q1为5.3%并预计9/12月加息；养老金配置下降、对冲基金持债上升及双向风险观点须分说话者。','对冲基金持仓、养老金区域配置范围、策略历史回顾及各家风险/流动性评价尚需逐主体测量和事件分解。'),
24:('沙特','facility_suspension','R','东西管道已停运，库存缓冲、红海出口转移不明，维修数周与5至7天再定价阈值为不同来源预测。','管道名义能力/国内消费/历史实际输送、延布装船区间与7日均值、OPEC产量及油价需逐口径结构化。'),
50:('五角大楼','coverage_update','R','监察报告盘点2月28日至6月30日军事外交设施损失、部署转移、后勤拉长及撤离；历史机型造价不等于本次损失。','分机型毁损、后勤14至18天、不同截止日战争成本/外交损失及撤离人数需分别计量；模糊数百/数十不能精确化。'),
126:('德意志银行','recommendation_publication','V','分析外国资金股债轮动及美元逻辑；挪威减债800亿为计划，2.3万亿是基金规模；标普盈利需剔除一次性收益口径。','债务逼近/已突破40万亿冲突、股债流入占GDP、计划融资与回购、指数利润两口径及不同机构观点尚需分解。'),
169:('英国央行','asset_runoff_program','P','媒体称拟停20/30年长债出售并向DMO售中短债，最终决定尚未发布；历史组合、损失、未来节省和准备金利息相反作用并存。','8950/4900/1500亿存量、历史220亿损失、未来1000亿成本和25亿节省、200亿抛售预期未全部按期间主体建模。'),
297:('BMO Capital Markets','recommendation_publication','V','WTI与美债月滚动相关0.96；Yardeni紧缩预测、Sri-Kumar防御配置、Lipow/Global X能源传导与相关性瓦解情景分别保留。','跨机构投资建议及两至三次加息预测尚待独立事件与条件绑定；相关性不能写成确定因果。'),
302:('Evercore ISI','recommendation_publication','V','AI安全争论导致安全软件与芯片分化；各机构对训练放缓、推理需求、2027后收入及融资风险有不同判断，Nancy增持为实际行动。','个股与ETF历史回报、10.67百分点差、各研究观点及实际增持尚需拆分，不能把股价上涨当产品发布。'),
365:('英国皇家国际事务研究所','recommendation_publication','V','研究员分析胡塞穆哈扩张、曼德海峡风险、反胡塞割裂及美方干预条件，兼有人道危机；2022/2025停火为历史。','领土冲突事实与研究判断、近5万人流离失所/240多孕妇、地区防务背景尚待逐段归因及主体表示。'),
424:('美国','coverage_update','V','特朗普摘要含俄乌能源停火宣称及伊朗驳斥、军工产能主张、AI宣传、条件发钱与民调；不把所有表态当已执行行动。','12条摘要仍须按原话主体及否认关系拆分；民调比例、军工4至5厂、5000美元条件及1776美元历史款分开。'),
1027:('Zaye Capital Markets','recommendation_publication','V','黄金研究的关键是政策信誉；加息或按兵不动均有两类债市反应情景，不能简单给净利好或利空。','需补全按兵不动的两类情景、90%以上市场概率及10年/30年国债阈值；当前原有CPI回顾和黄金价格已正确提取。')}

# Digests were read line by line. These aliases select literal source actors;
# unknown prefixes are retained as explicit representation gaps, not discarded.
DIGESTS={1:'AI政策、产品、裁员、合作与宣传必须区分；两部门和匿名机构未具名。',
93:'货币摘要：市场定价、调查、委员观点、实际央行操作与国债报价分开。',
115:'能源农业运输摘要：流量/产量/库存、已有停运/恢复预期/未来补库及合作意愿分开。',
164:'汽车摘要：平均账期、新合作模式、拟收购、产量零售、投资否认与产品计划分开。',
201:'收盘摘要：经济数据、政策计划、资金流及各公司不同进展分别识别。',
254:'地产摘要：建设投资面积、房屋交易、租金与政策评论不混为销售。',
282:'机构观点摘要：逐机构保留不同主题及条件，不当实际政策或订单。',
293:'债市摘要：逆回购及社融实际值、债券持仓流量、央行与研究预期分开。',
576:'美股摘要：ADP四周周均、利率预测、内存报价、拟收购及两年公益计划分开。',
750:'晚间摘要：低信息会议、实际产品合作、拟出口禁令、已取消货物与财长宣传分开。',
936:'中东摘要：警报解除与历史警报、冲突各方说法、海上事故、恢复预期及拟军售分开。',
938:'俄乌摘要：战果宣称、拦截试验、停火意愿及条件与正式已停火区分。',
951:'晨间摘要：中国数据各期间、能源恢复预期、财长回购评价与发钱提案并列。',
967:'科技摘要：标题9月14日与内含后续事实日期不一致，不改原发布时间；产品规划和已发布区分。',
995:'商品摘要：行业倡议、罢工谈判、价税基准、农作物多机构预测、库存量与矿厂30%运行分开。',
1011:'A股摘要：预算上调、验证未批量、企业辟谣、价格调整、收购拟议、诈骗风险及产能爬坡。',
1142:'13项机构条件性市场观点：加息/不加息、股汇债金及收益率期限方向必须分别表达。'}


def apply(s):
    from jin10_20260916_partial_sweep import EXCLUSIONS
    reset,discard,add,m,cat,exclude=s.REPAIR_HELPERS
    event,_,_=s.SWEEP_HELPERS;number=s.SWEEP_NUMBER
    for line in ARTICLES.strip().splitlines():
        i,actor,sub,mode,note=line.split('|',4);i=int(i)
        reset(i,'全量partial全文复核：'+note)
        if i in EXCLUSIONS:exclude(i,EXCLUSIONS[i])
        else:event(i,actor,sub,mode,note)
        s.PARTIAL_SWEEP_AUDIT.append(dict(source_index=i,decision='compound_source_review',review_note=note))

    # Hard sources receive concrete omissions, never a generic "too long" flag.
    for i,(actor,sub,mode,note,pending) in LONG.items():
        if i!=1027:
            preserved=[deepcopy(c) for c in s.C if i==24 and c['source_index']==24 and c['actor']=='Rystad Energy' and c['subtype']=='recommendation_publication']
            reset(i,'全量partial全文复核：'+note,complete=False)
            event(i,actor,sub,mode,note)
            s.C.extend(preserved)
        s.REVIEWED_SOURCES.add(i);s.REVIEWED_COMPLETE.discard(i)
        s.SWEEP_PENDING[i]=pending
        s.context(i,s.body(i),'reviewed_compound_source','全文已审读，事实/观点/历史口径见复核备注；待补结构化维度，不是源文缺失。')
        s.PARTIAL_SWEEP_AUDIT.append(dict(source_index=i,decision='reviewed_with_specific_remaining_work',review_note=note,remaining_reason=pending))

    # Preserve the clearly identified headline forecast while the rest of the
    # long article still needs per-institution numeric decomposition.
    c=s.SWEEP_EVENTS[15][0]
    number(c,'treasury_10y_yield_forecast',5.2,'5.2%','percent','2026年末，标准银行新版预测')
    number(c,'treasury_10y_yield_forecast_2027q1',5.3,'5.3%','percent','2027年第一季度，标准银行预测')
    cat(c,'attributed_rate_path','美联储将在9月会议上加息，12月再次加息，随后维持短期利率不变，直至2027年底','标准银行预测，非央行决定')

    # These sources combine material independent actions or numeric tables.
    # Correct the primary false classification now; retain an explicit checklist
    # until every secondary action/measurement has been bound independently.
    pending={
49:'拟支出两种GDP目标与三期限日本国债收益率需分开；不能把目标当已批准预算。',
55:'食品减税、补贴提案与不同策略师/GPIF配置判断需分开，未提供筹资安排。',
231:'能源账单、价格上限、通胀预测、历史补贴及拟扩折扣需按不同期间和主体结构化。',
268:'匿名央行内部评估、当前和年底市场概率、汇率背景与委员投票情景需分别建模。',
294:'8月/累计、总量/三元/磷酸铁锂的GWh、占比、同比环比表尚需逐格建模。',
340:'轨交线路里程、日均客流环同比、运营强度复合单位、新增线路需完整分项。',
391:'穆迪、渣打、牛津、大摩与ECB委员意见需按主体分别保留，市场93%概率来源单独归因。',
398:'议员五类项目说法与财长未确认须分开，3500亿总承诺不分摊成已签项目。',
459:'两只熊猫债指数筛选条件、分段、日度/月度调整细则需分别表示，不能当上市公司指数调仓。',
695:'8月3200万分配/2000万装运，9月4000万采购/1400万装运及两批折价需分别绑定消息来源。',
844:'赖特数日、Lipow数月、Kpler一个月损失情景需三个独立归因，并保留450万日出口与1500万库存假设。'}
    for i,reason in pending.items():s.REVIEWED_COMPLETE.discard(i);s.SWEEP_PENDING[i]=reason

    # Source-specific quantitative roles for compound sources that can be
    # fully represented without inventing missing figures or actor identities.
    quantities={
2:[('bid_cover',4.01,'4.01','ratio','本次20年拍卖'),('prior_bid_cover',3.98,'3.98','ratio','上次'),('average_bid_cover',3.73,'3.73','ratio','12个月均值'),('auction_tail',0.15,'0.15','price_point','本次尾差'),('prior_auction_tail',0.17,'0.17','price_point','上月尾差')],
3:[('planned_liquidity_absorption',1e12,'1万亿卢比','INR','计划售债抽走'),('source_usd_equivalent',10.5e9,'105亿美元','USD','原文折算非额外操作'),('five_year_yield_change',13,'13个基点','basis_point','印度5年期一度'),('ten_year_yield_change',6,'6个基点','basis_point','印度10年期'),('six_month_borrowing_plan',8e12,'接近8万亿卢比','INR','未来六个月借款近值')],
42:[('treasury_10y_yield',5.02,'5.02%','percent','周二10年期'),('treasury_yield_change',3,'3个基点','basis_point','上升')],
69:[('estimated_historical_loss',22e9,'220亿英镑','GBP','自2022年以来经济学家估计'),('estimated_annual_saving',2.5e9,'25亿英镑','GBP','本十年末前相对继续出售的年度估算')],
141:[('strike_duration',24,'24小时','hour','本次罢工'),('expected_daily_delivery',4,'每日4吉瓦时','GWh_per_day','预计交付'),('usual_minimum_daily_delivery',9.4,'每日最低交付9.4吉瓦时','GWh_per_day','通常最低基准')],
172:[('declining_session_count',4,'第四个交易日','trading_session','连续下跌')],
228:[('brent_price_threshold',107,'每桶107美元上方','USD/barrel','价格严格下界'),('treasury_yield_threshold',5.02,'升破5.02%','percent','收益率严格下界'),('sp500_futures_change',-0.4,'约0.4%','percent','期货当日'),('nasdaq_futures_change',-0.3,'0.3%','percent','期货当日')],
237:[('proposed_food_tax',1,'1%','percent','拟两年适用'),('existing_food_tax',8,'8%','percent','原税率'),('unchanged_dine_in_tax',10,'10%','percent','堂食仍适用'),('measure_estimated_cost',5e12,'约5万亿日元','JPY','拟措施成本非实际支出'),('temporary_term',2,'两年','year','计划实施期')],
290:[('gasoline_price_forecast',5,'每加仑5美元','USD/gallon','美国中期选举前预测'),('diesel_forecast_lower',7,'每加仑7至9美元','USD/gallon','未来预测下端'),('diesel_forecast_upper',9,'每加仑7至9美元','USD/gallon','未来预测上端')],
336:[('total_capacity_yoy',6.3,'6.3%','percent','8月总运力'),('total_turnover_yoy',11.3,'11.3%','percent','8月总周转'),('domestic_capacity_yoy',6.2,'6.2%','percent','国内'),('domestic_turnover_yoy',10.3,'10.3%','percent','国内'),('international_capacity_yoy',7.7,'7.7%','percent','国际'),('international_turnover_yoy',15.4,'15.4%','percent','国际'),('regional_capacity_yoy',-8.1,'8.1%','percent','地区'),('regional_turnover_yoy',-6,'6.0%','percent','地区'),('load_factor',87.7,'87.7%','percent','8月平均'),('load_factor_yoy_change',4,'4.0个百分点','percentage_point','同比')],
363:[('reported_existing_home_sales_yoy',-0.7,'0.7%','percent','原文称同比，与354环比不同，不强行统一')],
429:[('reported_unauthorized_fee_lower',20000,'2万至4万元','CNY','商家报告收费下端'),('reported_unauthorized_fee_upper',40000,'2万至4万元','CNY','商家报告收费上端')],
440:[('signed_document_count',13,'13份','count','签署文件总数')],
473:[('planned_transfer_shares',4284000,'428.4万股','count','拟询价转让'),('planned_transfer_stake',4.5,'4.5%','percent','总股本比例')],
483:[('sale_share_limit',4330800,'不超过433.08万股','count','总上限'),('sale_stake_limit',3,'不超过公司总股本的3%','percent','总上限'),('auction_share_limit',1443600,'不超过144.36万股','count','竞价子集'),('auction_stake',1,'1%','percent','竞价子集'),('block_share_limit',2887200,'不超过288.72万股','count','大宗子集'),('block_stake',2,'2%','percent','大宗子集'),('reference_close',27.3,'27.3元/股','CNY/share','9月14日'),('estimated_sale_value',118e6,'约为1.18亿元','CNY','以上限股数和参考价估算，非成交')],
497:[('architecture_layer_count',4,'四层架构','count','数据中心架构')],
501:[('planned_total_investment',1.014e9,'约10.14亿元','CNY','计划总额'),('fixed_asset_investment_floor',761e6,'不低于7.61亿元','CNY','固定投资下限'),('land_area',46666.93,'46666.93平方米','square_metre','拟购买'),('land_starting_price',78.42e6,'7842万元','CNY','挂牌起价非成交')],
518:[('planned_total_investment',700e6,'7亿元','CNY','总额'),('fixed_asset_investment',560e6,'5.6亿元','CNY','固定投资子集'),('site_area',64,'约64亩','mu','计划用地约数')],
534:[('abnormal_trading_window',2,'2个交易日','trading_session','异常波动窗口'),('price_deviation_threshold',20,'超过20%','percent','涨幅偏离阈值'),('security_business_revenue_share',5.08,'5.08%','percent','2025营收占比')],
718:[('stopped_field_count',2,'两个油田','count','本源口径'),('stopped_pump_station_count',1,'一座泵站','count','不是第三油田')],
800:[('proposed_payment_per_adult',5000,'5000美元','USD/person','附选举条件'),('estimated_total_cost_lower',1e12,'超过1万亿美元','USD','预计成本严格下界')],
842:[('damaged_bahrain_centres',2,'两处','count','巴林'),('inaccessible_uae_zone',1,'一个可用区','count','阿联酋'),('repairing_uae_zones',2,'另外两个可用区','count','阿联酋修复中')],
853:[('first_five_month_cost',38e9,'约380亿美元','USD','前5月直接成本'),('monthly_extra_cost_lower',2e9,'至少20亿至30亿美元','USD','持续战争每月下端，原文至少限定'),('monthly_extra_cost_upper',3e9,'至少20亿至30亿美元','USD','持续战争每月范围上端，非绝对上限'),('pce_forecast_revision',0.5,'0.5个百分点','percentage_point','2027年初'),('core_pce_forecast_revision',0.3,'0.3个百分点','percentage_point','2027年初'),('ammo_replenishment_lower',5,'5年以上','year','部分库存恢复期限下界')],
930:[('current_voyage_cost',44.8e6,'约为4480万美元','USD','VLCC美国赴亚洲当前'),('prior_day_voyage_cost',39e6,'3900万美元','USD','前一天'),('prewar_voyage_cost',17.8e6,'约为1780万美元','USD','战前'),('voyage_cargo',2e6,'200万桶','barrel','每航次载量'),('planned_vlcc_count',6,'6艘','count','拟10月装载')],
939:[('target_valuation',1.2e12,'约1.2万亿美元','USD','目标估值非募资额'),('march_valuation',852e9,'8520亿美元','USD','3月融资后'),('annualized_revenue_lower',40e9,'超过400亿美元','USD','年化收入下界非已实现全年收入')],
965:[('earlier_reported_communication_outage',30,'30小时','hour','伊媒8月底称，非海岸警卫队本次运营中断')],
996:[('exports_yoy',19.3,'19.3%','percent','8月'),('prior_exports_yoy',23.2,'23.2%','percent','7月'),('imports_yoy',28,'28%','percent','8月'),('consensus_imports_yoy',26.3,'26.3%','percent','8月预期'),('trade_deficit',1.1e12,'1.1万亿日元','JPY','8月源文舍入'),('revised_prior_deficit',638.3e9,'6383亿日元','JPY','修订后上月'),('oil_import_value_yoy',59,'约59%','percent','原油进口金额'),('oil_import_volume_yoy',3.6,'3.6%','percent','原油进口量'),('electronics_exports_growth',52,'52%','percent','电子元件增长')],
1077:[('corrected_case_count_lower',90000,'9万多件','count','截至目前'),('avoided_business_loss',31e9,'近310亿元','CNY','挽回经济损失约数非罚款')],
1085:[('copper_three_month_contango',62.53,'62.53美元/吨','USD/tonne','三月期货较现货升水，非铜价')]
}
    for i,items in quantities.items():
        for metric,value,raw,unit,label in items:number(s.SWEEP_EVENTS[i][0],metric,value,raw,unit,label)

    # Named, opposed speakers receive separate events; main-source contexts
    # remain source-pinned and cannot become policy or corporate realizations.
    extras={
21:[('传化智联','demand_guidance','V','如果天然胶走强与合成胶价差扩大，合成胶客户需求可能增加')],
210:[('中密控股','coverage_update','D','公司否认切入爆破片领域，本单为代采购非机械密封产品订单，金额较小')],
242:[('珠免集团','coverage_update','R','投捷已支付交易对价，部分担保已解除、另部分登记未完成，控制权交易仍推进')],
295:[('世龙实业','share_buyback','P','既有拟回购方案与新贷款承诺分开，不认定贷款已提款或回购已完成')],
304:[('华锡有色','trading_halt','P','申请9月16日起继续停牌不超过3交易日；此前14/15日已停牌')],
331:[('孚能科技','production_measurement','R','第二代半固态具备量产交付能力；已获得广汽东风三一重卡客户定点，无丰田合作')],
385:[('旭辉集团','trading_resumption','P','列举债券将于9月16日开市起复牌，重组表决已通过不等于债务已偿还')],
492:[('Salesforce','product_launch','P','KOA预计2026年冬季在美国全面开放，当前仅部分试点可用')],
495:[('Salesforce','partnership_agreement','R','与谷歌云统一基础设施及AI代理，与AWS扩展合作是另一关系')],
577:[('美光科技','production_plan','P','512GB RDIMM预计2027年下半年量产，模块里程碑已经实现')],
684:[('OpenAI','coverage_update','V','全球政策主管认为三家AI安全协调无需反垄断豁免；这是公司意见而非官方批准')],
718:[('利比亚国家石油公司','coverage_update','V','阀门持续关闭或更多油田停产时可能宣布不可抗力；未宣布')],
800:[('美国','coverage_update','V','贝森特称5000美元方案可不增赤字，但未透露抵消成本路径，国会授权尚未明确')],
1010:[('美国','tariff_setting','R','美国东部9月15日对百余类加拿大商品50%关税已生效，不是加方拟议税率')],
1057:[('平陆运河','technology_milestone','R','9月16日正式建成通航；对台企市场及物流成本为观点而非实测成效')]
}
    for i,items in extras.items():
        for actor,sub,mode,note in items:event(i,actor,sub,mode,note)

    # Four independent denials must not collapse into Alipay's statement.
    reset(476,'全量partial复核：四家平台各自的否认/正常运营声明独立保留。')
    s.SWEEP_EVENTS[476]=[]
    for actor,start,end in [
        ('支付宝','支付宝官方客服表示','美团金融官方客服表示'),
        ('美团金融','美团金融官方客服表示','抖音月付客服表示'),
        ('抖音月付','抖音月付客服表示','京东白条客服'),
        ('京东白条','京东白条客服',None)]:
        q=s.body(476);q=q[q.index(start):];q=q[:q.index(end)] if end else q
        event(476,actor,'coverage_update','D',q,q=q)

    # Resolving Seres for the reviewed cooperation report also made one old
    # unresolved buyback candidate representable. Review it explicitly instead
    # of publishing a new uncertified partial as an accidental catalogue effect.
    reset(484,'连带复核：赛力斯主体解析后恢复的回购候选，核对已回购与拟注销。')
    c=event(484,'赛力斯','share_buyback','R','9月15日实际回购154万股、0.09%，成交45.07至46.10元/股、支付7031.29万元；拟注销尚未实施')
    for metric,value,raw,unit,label in [
        ('buyback_shares',1540000,'154万股','count','9月15日已回购'),
        ('buyback_share_ratio',0.09,'0.09%','percent','现有已发行股本占比'),
        ('buyback_price_lower',45.07,'45.07元','CNY/share','成交价下端'),
        ('buyback_price_upper',46.10,'46.10元','CNY/share','成交价上端'),
        ('buyback_paid_amount',70312900,'7031.29万元','CNY','已支付')]:number(c,metric,value,raw,unit,label)
    cat(c,'planned_cancellation','拟用于注销','资金用途，不表示已注销')

    # Original source clauses remain exact. Curated subtype/stage overrides
    # address the known recurring errors; unmodelled numerical roles are named.
    for i,note in DIGESTS.items():
        preserved=[deepcopy(c) for c in s.C if c['source_index']==i and
                   (i==93 and c['actor'] in s.REVIEWED_CATALOG or i==164 and c['actor'] in ('华为','车百会研究院') or
                    i==1 and c['actor'] in ('微软','中国电信研究院','Anthropic'))]
        reset(i,'全量partial逐项复核：'+note,complete=False)
        s.C.extend(preserved)
        lines=[re.sub(r'^\d+[.、]\s*','',x.strip()) for x in s.body(i).splitlines() if re.match(r'^\d+[.、]',x.strip())]
        missing=[]
        for j,q in enumerate(lines):
            if any(c['quote']==q for c in preserved):continue
            # Only named entities in the reviewed catalogue are eligible.
            actors=[x for x in s.REVIEWED_CATALOG if x in q and len(x)>1 and x not in ('美元','欧元','日元','金十数据')]
            actors.sort(key=lambda x:(q.index(x),-len(x)))
            if not actors:
                missing.append(dict(item=j+1,quote=q,reason='匿名/未具名主体；已保存明确观点，尚需忠实主体表示。'))
                s.context(i,q,'reviewed_unresolved_attribution','明确观点保留；不得制造身份或归为央行正式决定。')
                continue
            actor=actors[0]
            # Narrative assertions retain their original attribution and full
            # clause; no old numeric extraction or broad policy channel survives.
            sub='recommendation_publication' if any(x in q for x in ('预计','研报','看好','认为','策略','预测')) else 'coverage_update'
            mode='V' if sub=='recommendation_publication' else 'D' if any(x in q for x in ('未直接','不涉及','否认','辟谣','没有退出','不意味着')) else 'R'
            c=event(i,actor,sub,mode,'摘要第'+str(j+1)+'项：'+q,q=q)
            cat(c,'attributed_digest_assertion',q,'逐项归因保留，原文中的预测、历史与否认不改成实际行动')
        reason='逐项已审读并移除旧错误数值/政策分类；仍需将各项专用taxonomy、数值期间比较和主体归因细化。'+(' 有'+str(len(missing))+'项缺少可解析行动主体，观点已保存在上下文。' if missing else '')
        s.SWEEP_PENDING[i]=reason;s.REVIEWED_COMPLETE.discard(i)
        s.PARTIAL_SWEEP_AUDIT.append(dict(source_index=i,decision='digest_items_reviewed',review_note=note,remaining_reason=reason,unresolved_items=missing,item_count=len(lines)))

    # Per-source deficits discovered in otherwise short, fully supplied text.
    for i,reason in {291:'三项“亿”正文未指明单位；不从另一篇全文回填。',879:'原文增长15%至10%端点顺序异常，已原样保留，不擅自修为10%至15%。'}.items():
        s.GAPS.append(dict(source_index=i,kind='source_ambiguity_preserved',reason=reason))

    # No scalar forecast can replace opposite condition paths in these sources.
    for i in s.SWEEP_PENDING:
        s.REVIEWED_COMPLETE.discard(i)
    for row in s.PARTIAL_SWEEP_AUDIT:
        i=row['source_index']
        if i in s.SWEEP_PENDING:row['remaining_reason']=s.SWEEP_PENDING[i]
