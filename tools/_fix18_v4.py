import json,copy,re,pathlib
from _author_jin10_00013_00022 import WORK,BYID
from _revise_jin10_00015_00022_v2 import decisions
p=WORK/'candidates/jin10_20260917_00018.jsonl'; rows=[json.loads(x) for x in p.read_text(encoding='utf8').splitlines()]
def ce(base,sub,summary,quote=None,meas=None):
 e=copy.deepcopy(base); e['subtype']=sub;e['verb']='records_'+sub;e['summary']=summary;e['quote']=quote or e['quote'];e['channel_decisions']=decisions(sub);e['measurements']=meas or [];return e
# s0 split
base=rows[0]['events'][0]; body=base['quote']
e1=ce(base,'customer_contract','越捷航空即将达成租赁22架飞机的协议。',body,[{'metric':'aircraft_lease_count','raw':'22架飞机','value':22,'unit':{'code':'count'},'value_type':'count','label':'拟租赁飞机数'}])
e2=ce(base,'customer_contract','越捷航空与SpaceX签署机载互联网服务合同。',body)
rows[0]['events']=[e1,e2]
# s1 add named counterpart events, keep existing
base=rows[1]['events'][0]; b=base['quote']
extra=[ce(base,'coverage_update','墨菲石油和雪佛龙预计与越南石油天然气集团宣布协议。',b),ce(base,'coverage_update','埃克森美孚预计与越南炼油石化公司宣布协议。',b)]
rows[1]['events'][1:1]=extra; rows[1].setdefault('taxonomy_fit_gap',[]).append('拟宣布且多项可能不具约束力，按coverage保留具体协议方。')
# s3 remove false total debt attribution; split history and operational story
base=rows[3]['events'][0]; b=base['quote']
e0=ce(base,'coverage_update','智谱刚以“小股大债”结构完成总额50亿美元再融资；原文未披露其中债务与股权各自金额。',b,[{'metric':'mixed_financing_total','raw':'总额50亿美元','value':'总额50亿美元','unit':{'code':'category'},'value_type':'categorical','label':'小股大债总额'}])
e1=ce(base,'debt_refinancing','智谱7月完成40亿美元再融资用于算力扩容。',b,[{'metric':'july_refinancing','raw':'40亿美元','value':4000000000,'unit':{'code':'currency','currency':'USD'},'value_type':'level','label':'7月再融资'}])
e2=ce(base,'debt_refinancing','智谱9月11日再次融资50亿美元并扩大算力布局。',b,[{'metric':'september_refinancing','raw':'50亿美元','value':5000000000,'unit':{'code':'currency','currency':'USD'},'value_type':'level','label':'9月11日再融资'}])
e3=ce(base,'coverage_update','GLM-5发布后模型调用需求量暴增10倍并迅速耗尽算力储备，智谱停售Coding plan；扩容后算力已能支持业务增长和更大模型研发。',b,[{'metric':'model_call_demand_change','raw':'暴增10倍','value':'暴增10倍','unit':{'code':'category'},'value_type':'categorical','label':'调用需求原文倍数'}])
rows[3]['events']=[e0,e1,e2,e3]; rows[3].setdefault('taxonomy_fit_gap',[]).append('混合融资结构不把总额伪作债务金额；停售与扩容现状按coverage保留。')
# permit market access
rows[6]['events'][0]['channel_decisions']=decisions('permit_grant',{'market_access':('increase','智界RX','actual','牌照仅开放L3道路测试准入。')})
# s8 rate pricing is market expectation, not sentiment
rows[8]['events'][0]=ce(rows[8]['events'][0],'coverage_update','CPI公布后市场下调英国央行加息押注，但仍倾向认为到2027年底将加息四次。'); rows[8].setdefault('taxonomy_fit_gap',[]).append('市场利率路径定价不作为叙事情绪方向。')
# s11 tour no capability
rows[11]['events'][0]=ce(rows[11]['events'][0],'coverage_update','Cybercab将自9月17日起在北京、上海等地巡展；巡展只展示设计和理念，不证明新增技术能力。'); rows[11].setdefault('taxonomy_fit_gap',[]).append('产品巡展不是技术能力增加。')
# s12 split exact 12 stances
b=rows[12]['events'][0]['quote']; base=rows[12]['events'][0]; lines=[x.strip() for x in b.splitlines() if re.match(r'\d+\.',x.strip())]
rows[12]['events']=[ce(base,'coverage_update',re.sub(r'^\d+\.\s*','',x),x) for x in lines]; rows[12]['reason']='逐人保留12名官员的原话、条件和立场，不合并为阵营标签。'; rows[12].setdefault('taxonomy_fit_gap',[]).append('逐人政策观点按coverage保留，避免将条件性观点写成美联储统一预测。')
# s14 policy assessment no monetary direction
rows[14]['events'][0]=ce(rows[14]['events'][0],'policy_assessment','CNBC调查预计日本央行加息25个基点至1.25%；五分之三受访者预计未来一个月日元在155至160区间。',meas=rows[14]['events'][0]['measurements'])
# s15 continuing trade measures
rows[15]['events'][0]['channel_decisions']=decisions('rule_adoption',{'regulatory_burden':('unchanged','中国无螺栓钢制货架','actual','日落复审终裁维持现行双反措施。'),'market_access':('unchanged','中国无螺栓钢制货架','actual','现行反倾销和反补贴措施继续有效。')})
# s16 split current and guidance
rev=rows[16]['events'][1]; rev['summary']='智谱当前全业务ARR为18亿美元。'; rev['measurements']=[x for x in rev['measurements'] if x['raw']=='18亿美元']; rev['channel_decisions']=decisions('revenue_measurement')
g=ce(rev,'earnings_guidance','智谱将年末ARR指引从24亿美元上调25%至30亿美元。',rev['quote'],[x for x in rows[16]['events'][1].get('measurements',[]) if x['raw']!='18亿美元'])
g['channel_decisions']=decisions('earnings_guidance',{'revenue':('increase','智谱','expected','年末ARR指引由24亿上调至30亿美元。')})
rows[16]['events'][1:]=[rev,g]
# s18 attack repair as coverage
rows[18]['events'][0]=ce(rows[18]['events'][0],'coverage_update','巴林铝业CEO称3月伊朗袭击造成的冶炼厂损坏已经修复。'); rows[18].setdefault('taxonomy_fit_gap',[]).append('战损修复不属于环境修复。')
# s20 conflict effect not disaster
rows[20]['events'][0]['subtype']='conflict_outbreak'; rows[20]['events'][0]['channel_decisions']=decisions('conflict_outbreak',{'operational_risk':('increase','加沙城','actual','战损居民楼倒塌造成至少11人死亡、近100人失踪。')})
# s22 add exact audit fields as categorical measurements
E=rows[22]['events'][0]
for metric,raw in [('application_date','2026年6月15日'),('dumping_period','2025年7月1日~2026年6月30日'),('injury_period','2023年1月1日~倾销调查期结束')]: E['measurements'].append({'metric':metric,'raw':raw,'value':raw,'unit':{'code':'category'},'value_type':'categorical','label':metric})
codes='72193100、72193210、72193290、72193310、72193390、72193410、72193490、72193510、72193590、72199020、72199080、72202021、72202029、72202041、72202049、72202081、72202089、72209020和72209080';E['measurements'].append({'metric':'cn_codes','raw':codes,'value':codes,'unit':{'code':'category'},'value_type':'categorical','label':'涉案CN编码'})
# s23 split economist expectation
base=rows[23]['events'][0]; b=base['quote']; rows[23]['events'].append(ce(base,'policy_assessment','路透调查多数经济学家预计美联储明日加息，并在3月底前至少再加息一次。',b))
# s24 sales/installation channels and missing item3
rows[24]['events'][1]['channel_decisions']=decisions('sales_measurement',{'demand':('increase','新能源汽车','actual','出口量同比增长1.3倍。')})
rows[24]['events'][7]['channel_decisions']=decisions('capacity_measurement')
base=rows[24]['events'][2]; rows[24]['events'].insert(2,ce(base,'coverage_update','华为与赛力斯合作模式调整后，华为资源聚焦其余四大品牌。',base['quote'])) ; rows[24].setdefault('taxonomy_fit_gap',[]).append('资源聚焦表述按coverage保留，不推断经济方向。')
p.write_text(''.join(json.dumps(x,ensure_ascii=False,separators=(',',':'))+'\n' for x in rows),encoding='utf8')

