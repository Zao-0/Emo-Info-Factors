"""Source-by-source review of the frozen r3 partial cohort (423 documents).

The tables are human/agent annotations of the supplied text, not automatic
completeness rules. Dates, model identifiers and rhetoric are not measurements.
"""
import json
import re
from pathlib import Path

TARGETS=json.loads(Path(__file__).with_name('jin10_20260916_partial_review_targets.json').read_text())

# index | literal actor | subtype | realization | source-specific review
# R reported; P proposed/planned; V attributed view/forecast; O ongoing; D denial.
SPECS='''
4|欧洲央行员工委员会|coverage_update|R|员工要求澄清拉加德是否提前离任，并担忧信任受损；没有宣布离任
6|英国|trade_agreement|P|据金融时报，英国、日本、土耳其寻求将汽车业纳入欧盟欧洲制造体系，尚未达成
14|马来西亚国家石油公司|partnership_agreement|O|与合作伙伴推进甲烷排放技术评估中心建设，未给投资额或建成日期
16|马来西亚国家石油公司|partnership_agreement|R|与日本金属与能源安全组织、JGC、道达尔能源达成合作
17|马来西亚国家石油公司|partnership_agreement|R|与东南亚各国签署甲烷测量监测及能力发展备忘录
21|传化智联|technology_milestone|R|TF45E易加工稀土顺丁橡胶首次试生产完成；新能源轮胎应用；另有条件性替代需求判断
25|先导智能|order_measurement|O|三季度以来持续获头部客户订单，多条产线设备并行交付，覆盖固态电池核心工艺设备
27|灯塔专业版|activity_release|R|截至9月15日12时49分年度票房含预售突破290亿，并列出票房前五影片
39|俄罗斯国防部|conflict_outbreak|R|俄国防部称俄军在黑海击中两艘船，只是俄方通报
45|俄罗斯国防部|conflict_outbreak|R|俄方称在乔尔诺莫尔斯克港击中一艘货船和一艘军用物资渡轮
73|国家卫生健康委|rule_adoption|R|已发布托育综合服务中心通知，提出建设运营进度与枢纽功能要求；不是产品发布
75|美国国家运输安全委员会|coverage_update|R|安全委员会批评FAA回应建议，关键安全系统未同意强装，并计划敦促国会立法
76|CME|coverage_update|V|CME市场隐含本次加息25bp概率超92%；另有10年美债收益率与2%通胀目标背景，不是新CPI公布
77|韩国|coverage_update|V|韩国财长提名人表示关注债市，未给新增措施；低信息沟通
78|韩国|coverage_update|V|韩国财长提名人承诺必要时稳定市场，条件性沟通而非已采取措施
82|乌克兰|executive_appointment|R|总统政令任命伊戈尔·克利缅科为国家网络安全协调中心负责人
87|埃克森美孚|recommendation_publication|V|高管认为中东LNG中断短期、长期供应地位未变；不是供应恢复事实
90|阿曼液化天然气公司|coverage_update|V|CEO预计海峡危机很快结束，既有长期增产规划不变；没有新项目或增量投资承诺
111|摩根士丹利|recommendation_publication|V|将今年不变预测改为9月及12月各加息25bp；非央行决定
114|马来西亚央行|partnership_agreement|R|与日本财务省签署推动本币贸易投资结算的协议
122|路透调查|recommendation_publication|V|2026及2027美国房价涨幅预测及第二季度调查旧预测分别保留
123|摩根士丹利|recommendation_publication|V|预计欧洲央行2026年12月加息25bp
124|摩根士丹利|recommendation_publication|V|预计欧洲央行2027年12月降息25bp，幅度方向为负
128|香港旅游发展局|activity_release|R|8月与前8个月访港旅客分别披露，均为初步/约数，并有2019年以来单月新高背景
129|也门武装部队|conflict_outbreak|R|据哈达斯，也门空军袭击胡塞赫兰山武器库；媒体所在国沙特不是攻击方
131|也门武装部队|conflict_outbreak|R|据哈达斯，也门空军袭击胡塞朱巴武器库
133|挪威统计局|recommendation_publication|V|预计2026年再加息一次、2027至2028年降息四次
138|波兰央行|forward_guidance|V|行长认为年末前利率可能不变、不排除2027Q1加息；保留弱条件预期
139|波兰央行|policy_assessment|V|行长认为宽松财政可能延长通胀回落；没有已发生新政策
140|波兰央行|recommendation_publication|V|央行预测12月及次年6月通胀，两个期间分别保存
144|日本央行|coverage_update|V|报道市场预计本周日本央行加息；日本10年国债收益率变动不是政策加息幅度
145|俄罗斯国防部|conflict_outbreak|R|俄方通报无人机打击敖德萨物流中心、两艘船及西部铁路；不能把乌克兰当攻击方
147|匈牙利统计局|activity_release|R|7月未经调整工业产出同比终值，与初值持平
153|日本自卫队|technology_failure|R|据匿名人士，全球鹰在鸟取近海失联，飞机舰艇搜寻中；未证实坠毁
155|阿根廷经济部|tariff_setting|R|反倾销否定终裁，不征税；洗衣机容量及产品排除范围、税号、生效时间均保留
157|法国电力公司|supply_disruption|R|劳工抗议导致法国电力供应减少5GW，不是5GWh电量
163|法国国家统计与经济研究所|inflation_release|R|8月HICP同比终值2.6%，初值2.7%，7月2.4%；初值不当作前月
166|南非政府|credit_facility|R|与金砖新开发银行签署10亿美元基建贷款协议；未宣称已全部提款
170|俄罗斯|conflict_outbreak|R|代理州长称俄袭击造成扎波罗热部分断电，未量化持续时间
188|朱雀二号改进型遥七运载火箭|technology_milestone|R|9月15日发射成功，千帆极轨19组10星入轨；型号数字不是测量
200|尼日利亚液化天然气公司|utilization_measurement|R|当前利用率82%至83%的区间
205|尼日利亚液化天然气公司|coverage_update|V|预计利用率达到95%才解除不可抗力；未宣布已解除
207|联发科|product_launch|R|天玑9600Pro发布，2nm对比前代3nm性能提高14%、功耗下降23%；技术规格不是业务增速
209|韩国央行|policy_assessment|R|8月纪要揭示分歧；回顾8月27日加息25bp至3%，不把回顾当本次决定
210|中密控股|order_contract|R|中标小额代采爆破片订单；非机械密封产品订单、未切入爆破片领域
217|黑龙江边检总站|activity_release|R|免签政策一周年，出入境总人次与俄籍入境人次及各自同比不能混合
220|尼日利亚液化天然气公司|facility_suspension|P|3号生产线停运维修至2026年底；3为编号，不是停运三条线
222|日本|tax_rate_setting|P|内阁批准2027财年税制改革，为4月食品税削减铺路，尚非实际税率已下降
230|伊朗伊斯兰革命卫队|conflict_outbreak|R|革命卫队称海峡以东击落一架MQ-1；型号不算数量
232|AmSpec|commodity_supply_update|R|9月1日至15日马来西亚棕榈油出口吨数与环比下降分别记录
235|春秋航空|production_measurement|R|8月与累计载客、客座率与综合载运率、机队新增与存量分别保留；源文增长0.92%不擅改百分点
241|明泰铝业|divestiture|R|出售三门峡铝业股权方案已终止，仍持股；不是完成出售或收购
242|珠免集团|control_rights_change|P|股权转让推进中；海投96.28%、免税23%、预计间接持股44.95%不同层级；对价已支付及担保解除进度单列
256|伦敦金属交易所|commodity_inventory_update|R|六种金属库存变化分别计量，正负方向不相互抵销
262|道达尔能源|partnership_agreement|P|拟与Mistral AI合作提升勘探及延长油田寿命，未确认产量增加
274|北京大北农生物技术有限公司|permit_grant|R|三叠加转化事件大豆经巴西CTNBio安全审查并获种植许可；非仅临床试验
277|中国东航|production_measurement|R|8月客运运力、旅客周转、客座率及货邮周转分指标，同比百分点不混用
287|阶跃|product_launch|R|StepAudio 3系列五款模型发布；3为版本，5为产品数量
289|维康药业|permit_grant|R|黄甲软肝颗粒临床补充申请获批，可开展III期肝纤维化试验；不是上市许可
291|中国东航|production_measurement|R|8月客运运力与旅客货邮周转、客座率、飞机引退及期末机队；正文未明确三项亿数单位
295|世龙实业|credit_facility|R|获得股票回购专项贷款承诺函，未提款；另存既有回购资金及价格上下界
299|安彩高科|industry_outlook_revision|V|管理层预计Q3/Q4光伏玻璃供需改善、价格筑底；H1新增装机下降是背景，不当作公司销售
301|国家发展改革委|spending_program|R|安排3000万元灾后恢复预算内投资；救灾应急响应与资金安排不同，不重复计投资
303|恒瑞医药|permit_grant|R|HRS-4139获临床试验批准，用于中重度斑块状银屑病；不是药品上市
304|华锡有色|control_rights_change|P|与中国五矿重大合作可能改变控制权，筹划中未确定；继续停牌及不超过3交易日另存
307|百大集团|coverage_update|D|异常波动后确认无未披露重大事项、经营正常；列举股份回购等不代表实际回购
313|印度贸易部|activity_release|R|8月商品出口额
314|汉邦科技|share_buyback|R|截至9月15日累计回购股数、占比、价格区间及已支付额；既有方案额度和最高价分离
316|印度贸易部|activity_release|R|8月商品进口额
317|印度|activity_release|R|8月商品贸易逆差及市场预期，逆差值用明确口径
319|土耳其佐鲁能源公司|coverage_update|R|已聘顾问寻找融资机会，未签贷款；涨停10%为股价背景
327|国家超算互联网|product_launch|R|上线智能体、场景、技能、内容组件等累计运营指标；不是全部本次新发布
329|乌克兰|conflict_outbreak|R|总统称打击锡兹兰炼油厂、塔甘罗格无人机设施、奥廖尔准备发射点及黑海目标
331|孚能科技|coverage_update|R|暂无丰田合作；第二代半固态量产交付能力及广汽东风三一客户定点同时保留，不制造丰田合作
333|华润置地|sales_measurement|R|8月合同销售金额增长、销售面积下降是两个维度，约数保留
335|法国|coverage_update|V|财长声称金融业稳健，为一般性安抚沟通，未给新措施
338|迪拜航空|capacity_plan|P|2026年计划接收额外11架737MAX，届时机队超100；不是已接收
347|英国海事贸易行动办公室|conflict_outbreak|R|收到延迟报告称海峡船只遭不明物体袭击；归因与发生时间不确定
348|德国智库ZEW|recommendation_publication|V|研究方认为财政和出口支持增长；不是新GDP数据公布
349|德国智库ZEW|recommendation_publication|V|研究方称信心指标稳定、谨慎乐观；无数值不补数值
353|印度贸易部|activity_release|R|8月黄金进口额
358|中孚电力|investment_program|P|拟改造5、6号机组，董事会已审议仍需审批；28个月建设期和改造后利润收益率为预估
364|联合国|public_health_emergency|V|官员评估埃博拉控制初见成效，但规模巨大需数月；不写疫情已结束
366|赛力斯|partnership_agreement|O|即日起主导问界定义设计营销零售服务，华为赋能；保留用户权益及其他品牌不受影响
367|俄罗斯军队|conflict_outbreak|R|据报道袭击亚霍丁边境口岸，未额外推断停运
369|中国神华|production_measurement|R|8月煤产量煤销量油品销量及累计油品销量与各自同比
372|江苏路维兴投资有限公司|divestiture|P|询价转让初步定价及收盘价折价比例、参与机构、六个月限售；不涉及控制权改变
373|天承科技|listing|P|筹划H股发行上市，需公司审议及监管批准，不改变实控人；未获得审批
376|沙特|coverage_update|R|记者报道麦加首次预警、民防在三地启动系统；预警不是袭击已发生
379|抖音电商|sales_measurement|R|过去一年农品订单与三年增长、内容供给指标；非本年新增收入
382|俄罗斯央行|policy_assessment|V|估算燃料冲击贡献通胀0.7至0.8个百分点
385|旭辉集团|restructuring_agreement|R|列举七只债券重组议案均获持有人通过；9月16日复牌另存，未宣称债务已偿清
396|腾讯控股|share_buyback|R|9月15日实际回购金额与股数
402|美国众议院监督委员会|enforcement_investigation|O|民主党最高级别成员调查俄寡头涉嫌婚礼资助；非认定违法，也非全委员会结论
407|世界贸易组织|recommendation_publication|V|自由贸易区域碎片化情景GDP损失6.9%，未发生实际GDP下降
408|世贸组织|recommendation_publication|V|地缘集团分裂-5.1%与贸易体系改革扩展+2.9%是互斥情景
409|阿曼|coverage_update|R|阿曼称ELGAIA遭袭机舱火灾，拖带至港口中；未假定已经获救
419|中国中冶|order_measurement|R|1至8月新签合同及其中海外合同子集，不相加为总量
430|印尼财政部|debt_issuance|R|债券拍卖筹资34万亿印尼盾，已完成
431|凯撒旅业|coverage_update|R|孙公司付款2695万元后失联，涉嫌诈骗公安已立案，内查追偿中；不等于已确认净损失
432|IDC|activity_release|R|Q2联想x86出货、出货同比、收入及收入同比、排名；2014收购仅背景
439|乌克兰|coverage_update|V|总理警告无援助将削减预算，是条件风险而非预算已经削减
441|阿塞拜疆|commodity_supply_update|R|1至8月天然气出口量及同比，保留原文16.4亿立方米不外校
444|伊朗|governance_policy|R|已发布2026民防规划指令，针对战争结束停火全面战争三种准备情景，不是这些情景均发生
448|德国|coverage_update|V|总理将贸易合作减少归因美国新关税，属于归因评价不是新增关税
449|德国|coverage_update|V|总理批评贸易零和博弈，政治评价，低信息
451|德国|coverage_update|V|总理支持欧盟超越WTO贸易联盟提议，尚未成立联盟
454|阿塞拜疆|commodity_supply_update|R|1至8月石油出口吨数及同比
456|德国|coverage_update|V|防御能力支持经济韧性的概括意见，低信息
466|凯雷集团|coverage_update|R|CEO称正与AI伙伴用数据投资，未给新合作方或金额，简写宣传性进展
468|英国|coverage_update|V|发言人重视AI风险，未有新增监管措施
470|英国|coverage_update|V|发言人称略超起征点养老金领取者无需缴税，预算待公布细节，非现成完整税改
474|西班牙|investment_program|R|已批准机场网络投资130亿欧元，非款项已全部支出
481|德国|coverage_update|P|计划州选后与社民党达成进一步改革协议，未达成
487|德国|coverage_update|R|已邀请9月24日财政框架磋商、当天拟协调燃料措施，非措施已出台
490|Salesforce|product_launch|R|与英伟达联合推出基于NeMoTron的CRM推理模型KOA
492|Salesforce|product_launch|R|KOA试点客户已可用；2026冬季美国全面开放属计划
495|Salesforce|partnership_agreement|R|分别与AWS扩大AI集成、与谷歌云统一基础设施及AI代理；两关系分开
499|美国白宫国家经济委员会|coverage_update|V|哈塞特转述特朗普认为现有AI监管工具可用，未出台新规则
504|Salesforce|product_launch|R|推出AIForce接口层，无额外性能数字
510|宁波问鼎|investment_program|P|拟认缴基金11.2亿、19.4175%；控股股东共同投资涉及关联关系，22.04%是对宁德持股
511|美国白宫国家经济委员会|coverage_update|V|哈塞特称尊重次日联储任何决定，非预测加息或干预利率
526|Salesforce|partnership_agreement|R|与Google Cloud扩大企业AI合作协议
527|肯尼亚法院|legal_judgment|R|裁定Safaricom15%股份应归还财政部，非转让已交割
530|上海市信息安全测评认证中心|product_launch|R|9月14日发布生成式AI安全测试公共服务平台智测能手
544|英国|coverage_update|V|能源部长不担忧胡塞对能源供应影响，属于单方面风险判断
553|嘉信理财|activity_release|R|8月客户总资产与核心净新增资产及各自同比，去重正文重复数值
559|伯恩斯坦|recommendation_publication|V|判断施工成为数据中心瓶颈，施耐德维谛伊顿跑赢大市及各自目标价；不是股价或订单事实
567|甲骨文|investment_program|O|得州无碳风能项目超1.7GW及发电供应商；GW是规模不是投资金额
570|美国军方|conflict_outbreak|R|Axios引美国官员称周一摧毁两艘伊朗小艇；革命卫队此前试图夺取无人机，不认定已夺取
572|欧洲央行|activity_release|R|外汇储备下降1亿至3500亿欧元，非欧元汇率或新增政策动作
577|美光科技|technology_milestone|R|已实现512GB DDR5模块里程碑，2027H2 RDIMM量产仍预计
578|加拿大|coverage_update|P|总理寻求四大机场长期特许经营吸引私人投资，非已出售机场
579|加拿大|coverage_update|V|有条件愿与美国合作，条件为主权与传统获尊重
580|加拿大|diplomatic_agreement|P|十月拟与欧盟启动安全经济联盟谈判，非已达成联盟
581|加拿大|coverage_update|P|计划机场交易资金再投基建，养老基金只是候选方，非已签融资
588|英国政府|coverage_update|D|声明未改变对委内瑞拉选举评估、不支持任何党；缺少所指做法的上下文
593|惠誉评级|recommendation_publication|V|AI定价弱削弱资本开支持续性的信用研究观点，非资本开支实际削减
599|加拿大|budget_adoption|P|总理预计明年运营预算平衡，非整体财政余额已平衡
602|毕马威|layoffs|P|据金融时报，拟再裁英国咨询业务200岗
604|毕马威|layoffs|P|拟议英国咨询裁员约占员工4%，未确认完成
609|联邦快递|supply_contract|R|新可持续航油协议覆盖美国五机场，未来混合比例30至50%，非绝对供油数量
610|利比亚国家石油公司|facility_suspension|R|公司称阀门关闭导致三个油田停产；保留该源三油田口径，与另源两油田一泵站不覆盖改写
611|利比亚国家石油公司|coverage_update|V|阀门持续关闭或更多油田停产才可能宣布不可抗力，未宣布
612|加拿大|tax_base_revision|P|总理宣布将允许多数新资本投资即时费用化，税基处理非税率变更
616|法国|budget_adoption|P|据回声报，总理计划2027预算政府支出持平，非已通过预算
618|美国|coverage_update|V|特朗普批评既往最高法院判决，未新增判决或制度调整
627|沙特|supply_disruption|R|报道称通知欧洲炼油商取消9月货物；两油短线上行0.7美元是市场反应描述
639|沙特|supply_disruption|R|三名消息人士称部分9月下旬原油货物取消；管道关闭海运受阻背景保留，未扩展为全部客户
646|尼日利亚|inflation_release|R|8月CPI同比实际及市场预期
647|惠誉评级|recommendation_publication|V|对比利时担保债券计划缓冲能力的正面判断，未正式升级评级
658|美国人口普查局|activity_release|R|2025年官方贫困率，与补充贫困率不同
659|伊朗|executive_appointment|R|据IRIB，伊赫桑·坎杜齐获任领袖经济小组负责人
660|美国人口普查局|activity_release|R|2025年补充贫困率，与官方贫困率不同
664|安哥拉央行|policy_rate_setting|R|实际降息100bp至14.75%
668|OpenAI|partnership_agreement|O|正与Anthropic谷歌进行AI安全合作，未写成安全风险已解决
679|惠誉|industry_outlook_revision|R|旅游休闲行业展望上调积极，非主体信用评级升级
685|印度贸易部|activity_release|R|8月石油原油及产品进口金额
687|美国联邦航空管理局|spending_program|P|40亿美元资金中拟拨15亿空管现代化，子集不双算
701|加拿大|coverage_update|R|总理称峰会吸引五千亿资本承诺；货币未说明，不假定加元
707|德国|coverage_update|V|总理认为无燃料暴利税法律事实依据，非已废除税项
708|也门|coverage_update|D|也门否认威胁袭击麦加的沙特说法，保留冲突双方归因
709|伊朗伊斯兰革命卫队|conflict_outbreak|R|据Fars称击落第三架美无人机，第三为累计序数
714|Anthropic|product_launch|R|推出Claude Salesforce插件测试版，不是正式全量商用
715|加拿大|coverage_update|P|未来机场投资者不必加拿大籍，拟对外开放而非投资已到位
716|加拿大|market_entry|P|总理宣布机场特许经营向外国投资开放，未确认特许权成交
722|Vodacom|lawsuit_filing|P|将就Safaricom15%股份归还判决上诉；未写成已赢得上诉
724|Meta Platforms|product_launch|R|Meta One全球上线，单项及个人与企业创作者套餐月价分别保留
726|Cognition|partnership_agreement|R|与AWS签署多年战略合作，期限未具体量化
727|沙特|logistics_disruption|R|航运匿名消息称延布暂停装油；沙特阿美拒绝置评，不阻止提取报道事实
729|德国|coverage_update|P|联邦各州正制定高燃油价格救助提案，尚未出台
732|加拿大|coverage_update|V|总理称加欧合作使双方更强，仅概括支持
738|加拿大公共部门养老金投资委员会|investment_program|P|总理办公室称将推动加拿大投资增加30至40%，不是已实现增幅
740|美国|coverage_update|V|财长批评第三方诉讼融资收益，未出台监管
748|伊朗伊斯兰革命卫队|conflict_outbreak|R|伊朗消息称海峡上空击落第三架美军MQ-1，保留归因
751|以色列|inflation_release|R|8月CPI同比环比及各自市场预期分别保留
758|伊朗革命卫队|transport_restriction|R|革命卫队宣称封锁控制海峡并警告不安全航线，未独立验证所有流量归零
760|俄罗斯|conflict_outbreak|R|俄方称打击乌西部铁路基础设施
761|俄罗斯国防部|conflict_outbreak|R|俄方称打击伊兹梅尔港油轮
766|塞内加尔|credit_facility|P|预期年底前获IMF董事会批准新贷款，未获批未放款
767|开云集团|executive_appointment|R|索菲·马达洛尼获任集团秘书长
770|英国改革党|executive_departure|R|据报道威尔士负责人丹·托马斯辞职
779|俄罗斯乌拉尔原油|commodity_price_measurement|R|匿名人士称印度到港相对布伦特溢价升至8美元每桶；非原油绝对价
780|美国|coverage_update|V|能源部长认为沙特管道很快恢复，是恢复预期而非已重启
782|美国|coverage_update|V|能源部长预计数天内重开管道，无精确天数
784|刚果金矿业部|commodity_supply_update|R|H1铜出口172万吨增长4.5%，欧美销售占比翻倍，不是对欧美绝对出口翻倍
796|俄罗斯乌拉尔原油|commodity_price_measurement|R|匿名人士称印度交割相对布伦特溢价约8美元，8月约1美元，不能当绝对油价
798|谷歌|investment_program|R|设立1000万美元内华达能源影响基金，未声称全部已投出
799|肯尼迪中心|legal_judgment|R|临时禁令限制恢复特朗普建筑署名及广场改名；法院未具名，中心为受限制方
805|乌克兰|budget_adoption|P|议员称政府批准2027预算草案；政府阶段通过非最终立法/支出
806|法国央行|recommendation_publication|V|2026GDP增长预测0.4%
807|法国央行|recommendation_publication|V|调查预测Q3GDP增长0.1%，非已公布实际GDP
808|法国央行|recommendation_publication|V|下调今年GDP预测、预计明年回升；本条无数值，不跨源补数
815|伊朗|coverage_update|D|外长否认无防御能力、称将公布美伤亡；没有伤亡实际数
818|法国央行|recommendation_publication|V|2026至2028HICP预测及各自6月旧预测分开
819|法国央行|recommendation_publication|V|2027及2028GDP预测维持不变，不是实际增长
829|亚马逊|product_launch|P|计划自9月15日起推出美国Prime Video五项服务捆绑套餐
833|谷歌|product_launch|R|Gemini3.8 Live及Extended Thinking发布，最出色为公司宣传判断
838|加拿大|coverage_update|P|资源部长设定12个月能源矿业审查目标，非所有项目已批准
839|加拿大|coverage_update|V|部长认为税改激励商品投资，未证实新增投资
840|SpaceX|production_plan|P|星舰从第14次飞行开始轨道任务，拟部署星链V3及其他载荷
845|沙特空军|conflict_outbreak|R|胡塞称24小时沙特52次空袭也门，归因胡塞，不认证战果
849|美国国会预算办公室|recommendation_publication|V|2027Q1PCE年化通胀预测上调0.5个百分点；不是通胀率0.5%
852|美国汽车安全局|enforcement_investigation|R|要求特斯拉9月30日前回应Cybercab认证，非已认定违法或召回
854|特朗普政府|order_contract|P|匿名官员称拟28亿美元对以军售，含两类各2万炸弹，非正式通知审议，未获最终批准
856|美国司法部长|coverage_update|R|布兰奇称迪根诺瓦离职后相关案件继续；非案件新开立或判决
857|美国司法部长|coverage_update|V|赞成AI且若违法将调查，一般条件性执法表态，非已调查企业
858|沙特|conflict_outbreak|R|胡塞发言人称沙特24小时52次空袭及民用目标，威胁回应，未证实反击发生
864|加拿大|tax_base_revision|R|宣布生产力超级抵扣，扩大企业投资优惠；生产率就业为目的而非已实现
866|英伟达|coverage_update|V|黄仁勋主张控制AI推进节奏至获市场认可，安全商业观点，非已暂停产品
867|美国司法部长|coverage_update|V|拒答当前是否需反垄断豁免，不生成执法行动
873|摩根大通|coverage_update|D|联席总裁称戴蒙暂无卸任计划，不能提取离任
874|巴西谷物出口商协会|recommendation_publication|V|9月大豆出口预测由774万吨调至832万吨
879|摩根大通|earnings_guidance|V|Q3交易费用增长指引原文15%至10%顺序异常；保留文本不自行修正端点
880|伊朗|coverage_update|V|总统批评人权双标及表决心，无新增具体制裁或战斗行动
900|以色列|coverage_update|V|总理宣称哈马斯不会留在加沙、武装人员将受打击，未给新行动
902|世界银行国际开发协会|debt_issuance|R|消息人士称50亿美元5年可持续债已定价，票息4.875%；非世界银行贷款
908|美光科技|executive_appointment|R|任命Deirdre Hanford领导研究实验室
917|伊拉克|conflict_outbreak|R|Fars引伊拉克消息称埃尔比勒爆炸，未给肇事方
919|美国政府|rule_adoption|P|据匿名人士正要求墨西哥接受AI硬件出口新规、拟会谈及探讨降关税，非已采用新规
935|厄瓜多尔央行|recommendation_publication|V|上调2026GDP增长预测2.5至2.7，非实际GDP
937|美国众议院委员会|coverage_update|R|委员会投票建议认定藐视国会，尚非最终认定或法院判决
942|伊朗|conflict_outbreak|R|IRNA报道称格什姆岛听到海上爆炸，官方未回应，不虚构袭击方
943|微软|dividend|R|季度股息由每股91美分提高至98美分，非已支付或股价
944|CME|coverage_update|V|9月与10月累计加息情景概率分别列明，非两个月独立加息概率相加
946|美国总统|coverage_update|R|顾问称会见Anthropic讨论AI安全；没有协议、预算或监管结论
949|新西兰联储|executive_departure|P|助理行长凯伦·西尔克将离职，本条未给日期
952|太原卫星发射中心|technology_milestone|R|引力一号遥三成功发射9星，此为火箭第4次飞行，型号与任务次数区分
960|爱尔兰央行|recommendation_publication|V|2026GDP下降1.4%、2027与2028增长4.3%，旧预测与高不确定性分别保留
962|美国海岸警卫队|enforcement_investigation|R|证实军方FBI登轮调查网络攻击，未确认军事袭击或新增制裁
964|中国|coverage_update|R|核能会议倡议小堆国际合作，未签具体商业订单，低信息简记
966|沙特|conflict_outbreak|R|联军称拦截企图进入麦加空域的胡塞无人机，未独立验证
979|日本财务省|commodity_supply_update|R|8月原油进口同比、煤及LNG进口吨数同比，各商品口径分开
981|日本财务省|activity_release|R|8月对华亚洲美国欧盟出口同比并列，区域存在包含关系不可加总
982|伊朗|conflict_outbreak|R|伊媒报道格什姆爆炸声，未确认战斗原因
992|沙特|conflict_outbreak|R|联军称无人机未进入禁区前被拦截；2017袭击为历史，不新增本次袭击数
997|中信证券|recommendation_publication|V|PCB/CCL短期AI放量和传统涨价、中长期工艺材料升级的行业判断；非新增订单已落地
998|华泰证券|recommendation_publication|V|抛压缓和但增量资金观望、杠杆未持续流入，10月解禁风险；正反信息并存
1010|加拿大|trade_agreement|P|总理提出美加协议条件，拟下月加欧磋商；美国50%关税与加反制已生效单列
1012|上海合作组织开发银行|coverage_update|R|第五次多边磋商举行，未成立开发银行或发放贷款，低信息会议
1024|美国共和党|coverage_update|R|马西已提交防长弹劾条款，特权程序需两立法工作日处理；非已免职或定罪
1028|美国钢铁公司科希策|investment_program|P|拟投资约9亿欧元，未说明新贷款
1032|宇树科技|coverage_update|R|工商注册资本3.64亿增至4.04亿、登记机关变更；不推断等额现金融资或新增股数
1036|北京市统计局|activity_release|R|1至8月新房销售面积总量及住宅办公商业分项、各自同比
1037|韩国首尔高等法院|legal_judgment|R|尹锡悦作伪证案二审无罪，非所有涉案指控均无罪
1047|光启技术|technology_milestone|R|无人机商业化阶段、测试通过但仍优化研制；无人艇联合研制，未虚构订单收入
1059|瑞穗证券|recommendation_publication|V|预计能源成本使日本逆差持续，出口AI驱动但进口更快；能源回落为改善条件
1073|金十|coverage_update|R|市场晴雨表推广含沙特取消货物及停装背景，订阅引流，不当新增独立经济行动
1082|韩国|coverage_update|R|取消向国会报告美国投资计划的安排，不等于取消投资承诺
1086|大和|recommendation_publication|V|报告转述比亚迪2026/27海外销量及每车净利指引，并给予买入评级，保持不同说话主体
1095|中汽协|commodity_supply_update|R|8月与累计新能源车出口、环比同比；同比增长1.3倍表示+130%，非总量130%
1102|Mysteel|commodity_price_measurement|R|MMLC电池级碳酸锂早盘中间价及较昨日降价，非期货报价
1105|全国铁路|investment_program|R|1至8月已完成固定资产投资及同比，非新计划预算
1126|香港|coverage_update|P|五年规划提出大湾区低空跨境物流网络，非网络已建成
1127|自然资源部中国地质调查局|research_program|R|8月11日至9月8日黄岩岛海域地质调查完成；未宣称资源发现
1136|司法部|rule_adoption|P|统一大市场条例正在研究起草，非已经颁布施行
1137|美国|natural_disaster|R|路透报道洛杉矶直升机坠毁3人死亡，未给原因不推断冲突
1138|哈啰Robotaxi|equity_issuance|R|约1亿美元新融资完成、投后估值近30亿；领投与跟投明确，估值不是募资
1144|香港特区政府|coverage_update|P|规划探索低空合规基地及国际合作组织，尚未建成或成立
1145|国家天文台|technology_milestone|R|FAST团队发现双中子星系统及论文发表，不把天体型号数字当商业测量
1152|日本对外贸易委员会|coverage_update|V|主席主张日元升值有利日本，同时承认商社受益于弱日元；非实际汇率变动
1153|韩国首尔中央地方法院|legal_judgment|R|判朝鲜赔偿446亿韩元，非实际追回；1371韩元每美元仅参考汇率
1156|阿曼海事安全中心|logistics_disruption|O|油轮遭袭机舱火灾后拖带中、2人失踪，触雷原因是伊朗另方说法
'''

EXCLUSIONS={77:'泛泛关注债市，没有新增措施或条件变化。',335:'未提供新增政策或数据的行业稳健安抚表态。',
 449:'概括性政治批评，未提供新增贸易措施。',456:'概括性防务和经济韧性论述，无增量安排。',468:'重复重视AI风险，无具体措施。',
 511:'尊重未来决策的礼节性沟通，没有利率观点。',618:'批评过去判决，未有新增法律行动。',732:'概括支持合作，无新增内容。',
 867:'拒答是否反垄断豁免，没有可抽取的新措施。',880:'政治谴责和决心表态，无新增具体行动。',900:'笼统战斗决心，不是新战斗通报。',
 946:'仅会议和议题、无新结论；保留原文，不伪造合作协议。',964:'一般性交流倡议，无具体新协议。',1012:'例行磋商记录，无新成果或机构成立。',
 1073:'数据产品订阅推广；旧新闻和行情背景不作为新经济动作。',1056:'重复政治立场与批评，无新规则行动。',848:'数据中心合作潜力和资源优势的宣传性表态，未给新项目。'}

GOVERNMENT={'俄罗斯国防部','也门武装部队','国家卫生健康委','美国国家运输安全委员会','香港旅游发展局',
 '匈牙利统计局','日本自卫队','阿根廷经济部','南非政府','黑龙江边检总站','国家发展改革委','印度贸易部',
 '美国众议院监督委员会','印尼财政部','美国白宫国家经济委员会','肯尼亚法院','美国人口普查局','美国联邦航空管理局',
 '刚果金矿业部','美国国会预算办公室','美国汽车安全局','特朗普政府','美国司法部长','美国政府','美国众议院委员会',
 '美国总统','太原卫星发射中心','美国海岸警卫队','日本财务省','北京市统计局','韩国首尔高等法院','司法部',
 '自然资源部中国地质调查局','香港特区政府','国家天文台','韩国首尔中央地方法院','阿曼海事安全中心','英国政府'}
CENTRAL={'马来西亚央行','波兰央行','日本央行','韩国央行','俄罗斯央行','欧洲央行','安哥拉央行','法国央行','厄瓜多尔央行','新西兰联储','爱尔兰央行'}
REGIONS={'英国','乌克兰','韩国','日本','俄罗斯','沙特','印度','法国','加拿大','德国','阿塞拜疆','伊朗','阿曼','西班牙','美国','尼日利亚','塞内加尔','伊拉克','中国','香港','欧元区','新西兰','以色列'}
PRODUCT={'朱雀二号改进型遥七运载火箭','俄罗斯乌拉尔原油'}


def apply(s):
    reset,discard,add,m,cat,exclude=s.REPAIR_HELPERS
    s.PARTIAL_SWEEP_AUDIT=[]
    s.SWEEP_EVENTS={}
    s.SWEEP_PENDING={}

    def event(i,actor,sub,mode,note,q=None):
        q=q or s.body(i)
        assert actor in q,(i,actor)
        etype='government' if actor in GOVERNMENT else 'central_bank' if actor in CENTRAL else 'region' if actor in REGIONS else 'product' if actor in PRODUCT else 'industry' if actor=='全国铁路' else s.REVIEWED_CATALOG.get(actor,'organization')
        s.REVIEWED_CATALOG[actor]=etype
        c=add(i,sub,actor,{'V':'publishes_attributed_view','D':'denies_reported_claim','P':'announces_plan','O':'reports_ongoing_progress'}.get(mode,'reports_reviewed_development'),q,
              scope=note,etype=etype,status={'P':'planned','O':'ongoing'}.get(mode,'reported'),
              certainty='possible' if mode in ('P','V') else 'confirmed',
              assertion='expectation' if mode=='V' else 'denial' if mode=='D' else 'statement',
              stage='market_expectation' if mode=='V' else 'preannouncement' if mode=='P' else 'formal_announcement')
        if re.search(r'据报道|消息人士|知情人士|据悉|据.*(?:媒体|通讯社)|报道称',q) and mode not in ('P','V','D'):
            c['certainty']='uncertain'
        if actor=='金十数据':
            anchor=re.search(r'金十数据\d+月\d+日讯',s.body(i))
            assert anchor,(i,'publisher anchor')
            c['reporting_anchor']=anchor.group();c['publisher_mention']=actor
        if i==290:c['participants'].append(('Jeff Currie','related'))
        if i==231:c['participants'].append(('机构经济研究','related'))
        direct={'conflict_outbreak':('operational_risk','increase'),
                'supply_disruption':('supply_availability','decrease'),
                'facility_suspension':('operational_risk','increase')}
        if sub in direct and mode in ('R','O'):
            ch,di=direct[sub];c['effects']=[s.ef(ch,di,reason='仅对原文所报冲突、失灵或中断的运行/供给维度作方向判断，未推断股价。')]
        s.SWEEP_EVENTS.setdefault(i,[]).append(c)
        return c

    s.SWEEP_HELPERS=(event,m,cat)
    for line in SPECS.strip().splitlines():
        i,actor,sub,mode,note=line.split('|',4);i=int(i)
        assert i in TARGETS,i
        reset(i,'全量partial复核：'+note)
        if i in EXCLUSIONS:
            exclude(i,EXCLUSIONS[i])
        else:event(i,actor,sub,mode,note)
        s.PARTIAL_SWEEP_AUDIT.append(dict(source_index=i,review_note=note,decision='excluded_low_information' if i in EXCLUSIONS else 'source_specific_rewrite'))

    from jin10_20260916_partial_numbers import apply as quantities
    quantities(s)
    from jin10_20260916_partial_complex import apply as complex_review
    complex_review(s)
    done={x['source_index'] for x in s.PARTIAL_SWEEP_AUDIT}
    assert done==set(TARGETS),('Missing review',sorted(set(TARGETS)-done),'Unexpected',sorted(done-set(TARGETS)))
    assert len(done)==len(s.PARTIAL_SWEEP_AUDIT)
