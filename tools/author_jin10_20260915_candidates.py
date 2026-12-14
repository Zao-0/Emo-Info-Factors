"""Source-grounded, model-authored annotations for this one-day extraction test.

This is a fixed reviewed annotation set, NOT a general keyword classifier.
It writes extraction candidates without persistent IDs or action fingerprints.
The separate assembler assigns identities and validates the RC1 records.
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'data/structured_events/jin10/20260915'
from jin10_day_store import read_json, write_legacy
ROWS = read_json('input_manifest.json')
C = []

def body(i):
    r = ROWS[i]['raw']
    return r.get('body') or r['headline']

def add(i, subtype, actor, *, quote=None, status='reported', assertion='statement',
        certainty='confirmed', stage='formal_announcement', group=None, scope=None,
        effects=None, measurements=None, condition=None, related=None, partial=False):
    text = body(i)
    quote = quote or text
    assert quote in text, (i, quote)
    # Evidence is source text. Actor references must have literal supporting text.
    assert actor in text, (i, actor)
    C.append(dict(source_index=i, taxonomy_candidate=subtype, actor_mention=actor,
                  quote=quote, status=status, assertion=assertion, certainty=certainty,
                  lifecycle_stage=stage, merge_key=group, scope_description=scope or quote,
                  effects=effects or [], measurements=measurements or [],
                  condition=condition, related_mentions=related or [], partial=partial))
    return C[-1]

# Each row below was classified from the saved source, not by keyword matching.
# Generic coverage_update is reserved for actual communications/commentary.
SPECS = '''
24|sanction_imposition|欧盟
25|coverage_update|欧洲央行
26|sentiment_report|美国
27|credit_facility|LATAM
28|diplomatic_agreement|加拿大
29|lawsuit_filing|纽约市
37|coverage_update|美国
39|coverage_update|美国参议员
41|coverage_update|SkyShowtime
43|legal_settlement|雅培
45|commodity_inventory_update|美国
46|coverage_update|伊朗
47|production_plan|英国石油公司
49|coverage_update|美国
50|investment_program|道达尔能源
51|rule_adoption|欧盟
52|coverage_update|德国
54|market_entry|Waymo
55|market_entry|Waymo
56|capacity_measurement|Waymo
57|coverage_update|德国
58|rule_adoption|印度政府
59|product_launch|Anthropic
60|technology_milestone|Claude
61|coverage_update|丹麦
62|coverage_update|国际原子能机构
63|ceasefire_agreement|乌克兰
64|product_launch|谷歌云
65|ceasefire_agreement|乌克兰
66|ceasefire_agreement|乌克兰
67|coverage_update|乌克兰
68|product_launch|Anthropic
69|conflict_outbreak|伊拉克
70|coverage_update|乌克兰
71|policy_assessment|欧洲央行
72|coverage_update|欧盟
73|capacity_plan|美国
74|production_measurement|美国
75|coverage_update|美国
77|activity_release|俄罗斯央行
78|target_price_revision|美国银行
81|ceasefire_agreement|乌克兰
82|commodity_supply_update|沙特
83|commodity_supply_update|沙特
84|coverage_update|美国
85|coverage_update|美国
86|rule_adoption|美国
87|coverage_update|伊拉克
88|unit_creation|欧洲议会
90|coverage_update|英国
91|coverage_update|英国
92|rule_adoption|美国参议员
93|price_measurement|波罗的海交易所
94|coverage_update|埃及
95|coverage_update|美银
96|coverage_update|美银
97|conflict_outbreak|沙特
98|product_launch|苹果
99|product_launch|苹果
100|product_launch|苹果
101|liquidity_operation|美联储
102|spending_program|美国
103|product_launch|苹果
104|earnings_guidance|美国银行
105|earnings_guidance|美国银行
107|coverage_update|美国
108|rule_adoption|纽约市议会
109|demand_guidance|美国银行
110|coverage_update|美国
111|sentiment_report|美国
112|demand_guidance|美国银行
113|demand_guidance|美国银行
114|coverage_update|国际原子能机构
115|sentiment_report|美国
116|rule_adoption|美国参议院
117|technology_milestone|诺斯罗普
118|technology_milestone|诺斯罗普
119|market_entry|Waymo
120|sentiment_report|加拿大
121|rule_adoption|美国
123|conflict_outbreak|以色列
124|coverage_update|欧洲议会
125|coverage_update|法国
126|rule_adoption|欧盟委员会
127|recommendation_publication|加拿大皇家银行
128|coverage_update|美国
133|acquisition|OpenAI
134|sanction_imposition|美国财政部
135|sanction_imposition|乌克兰
137|coverage_update|沙特民防部门
138|coverage_update|沙特民防部门
139|transport_restriction|伊朗革命卫队
140|coverage_update|美国
141|coverage_update|伊朗
142|coverage_update|美国
143|asset_purchase_program|纽约联储
145|coverage_update|伊朗
146|coverage_update|伊朗
147|coverage_update|伊朗
148|equity_issuance|英国支付交付公司
149|coverage_update|美国
150|coverage_update|伊朗
151|coverage_update|美国
152|coverage_update|伊朗
153|coverage_update|OpenAI
154|coverage_update|乌克兰
155|price_measurement|新西兰房地产协会
156|conflict_outbreak|也门政府军
157|conflict_outbreak|也门
158|coverage_update|伊朗
159|conflict_outbreak|沙特
160|asset_purchase_program|纽约联储
161|diplomatic_agreement|土耳其
162|sanction_imposition|美国财政部
164|coverage_update|OpenAI
172|coverage_update|美国中央司令部
173|coverage_update|伊朗
174|coverage_update|美国
175|capacity_plan|贝尔
176|capacity_plan|贝尔
177|sentiment_report|美国
178|sentiment_report|美国
179|coverage_update|路透社
180|coverage_update|路透社
181|conflict_outbreak|胡塞武装
182|coverage_update|路透社
183|sentiment_report|美国
185|sentiment_report|美国
186|coverage_update|美国
187|sentiment_report|Tempus AI
188|rule_repeal|美国环境保护局
189|coverage_update|美国环境保护局
190|inflation_release|韩国
191|inflation_release|韩国
192|conflict_outbreak|伊朗
193|coverage_update|世界银行
194|restructuring_agreement|塞内加尔
195|conflict_outbreak|北约
196|legal_judgment|美国
197|recommendation_publication|MacroRiskAdvisors
198|order_contract|波音
200|conflict_outbreak|北约
201|technology_milestone|美国
202|price_measurement|好市多
203|coverage_update|美国
204|earnings_guidance|圭亚那政府
205|coverage_update|伊朗
206|coverage_update|美国
209|coverage_update|美联储
210|coverage_update|沙特民防部门
211|coverage_update|沙特民防部门
214|budget_adoption|哥伦比亚
218|technology_milestone|谷歌
219|coverage_update|甲骨文
220|coverage_update|迪士尼
223|price_measurement|新西兰房地产协会
224|conflict_outbreak|胡塞武装
225|sentiment_report|CrowdStrike
227|coverage_update|美国
230|earnings_guidance|美国银行
232|inventory_measurement|美国国防部
236|conflict_outbreak|北约
237|coverage_update|美国
240|sentiment_report|美国
244|spending_program|美国
245|governance_policy|微软
246|product_launch|云知声
249|recommendation_publication|中信证券
250|recommendation_publication|中金公司
253|legal_judgment|美国最高法院
258|trading_resumption|广汽集团
259|liquidity_measurement|上交所
260|legal_judgment|美国
261|coverage_update|美国
266|rule_adoption|工业和信息化部
267|rule_adoption|工信部
270|coverage_update|山子高科
272|conflict_outbreak|波兰
273|rule_adoption|工信部
274|transport_restriction|大连海事局
275|rule_adoption|工信部
276|recommendation_publication|银河证券
278|rule_adoption|工信部
280|coverage_update|财政部
281|rule_adoption|工信部
285|rule_adoption|工信部
287|rule_adoption|市场监管总局
288|coverage_update|联合国安理会
291|rule_adoption|工信部
294|rule_adoption|工信部
295|liquidity_operation|中国央行
296|industry_demand_update|台积电
298|liquidity_operation|中国央行
304|price_measurement|国家统计局
305|price_measurement|国家统计局
307|liquidity_measurement|全国碳排放权交易市场
308|natural_disaster|尼泊尔
310|price_measurement|北京
313|listing|青岛海永顺创新科技股份有限公司
319|price_measurement|国家统计局
322|rating_upgrade|贝莱德
327|coverage_update|美国
328|coverage_update|沙特民防部门
333|technology_milestone|博迁新材
334|rule_adoption|平陆运河
338|production_plan|中国海油
340|investment_program|韩国
341|equity_issuance|SB Energy
342|supply_disruption|联合国
343|equity_issuance|SB Energy
345|joint_venture_formation|灵心巧手
346|rule_repeal|美国环保署
347|coverage_update|韩国
348|activity_release|中国
349|activity_release|中国
350|activity_release|中国
351|employment_release|中国
352|activity_release|国家统计局
353|activity_release|国家统计局
354|rule_adoption|国家医保局
355|activity_release|中国
356|production_measurement|国家统计局
357|activity_release|国家统计局
358|activity_release|国家统计局
359|activity_release|国家统计局
360|activity_release|国家统计局
361|inventory_measurement|国家统计局
362|activity_release|中国
363|activity_release|国家统计局
364|activity_release|中国
365|commodity_supply_update|国家统计局
366|coverage_update|委内瑞拉
368|activity_release|国家统计局
369|commodity_supply_update|国家统计局
370|commodity_supply_update|国家统计局
371|activity_release|国家统计局
374|employment_release|国家统计局
375|activity_release|国家统计局
376|production_measurement|国家统计局
377|production_measurement|国家统计局
378|activity_release|国家统计局
379|transport_restriction|吉达机场
381|coverage_update|香港
382|commodity_inventory_update|伦敦金属交易所
383|coverage_update|沙特民防部门
385|executive_appointment|广汽零部件有限公司
387|activity_release|菲律宾央行
388|activity_release|国家统计局
389|activity_release|国家统计局
391|coverage_update|沙特民防部门
395|inventory_measurement|滨化股份
398|price_measurement|金饰
399|sales_measurement|国民技术
400|order_measurement|努比亚
401|coverage_update|国家能源局
402|coverage_update|市场监管总局
403|price_measurement|招商银行
404|price_contract|苹果
406|fx_measurement|美元
407|natural_disaster|美国国家飓风中心
411|logistics_disruption|霍尔木兹海峡
413|coverage_update|澳大利亚
414|coverage_update|澳大利亚
415|rule_adoption|河南省自然资源厅
418|sales_measurement|洪都航空
419|technology_milestone|道通科技
420|tax_rate_setting|日本政府
422|conflict_outbreak|乌克兰
423|activity_release|国家统计局
424|activity_release|国家统计局
425|executive_appointment|上海黄金交易所
426|activity_release|国家统计局
428|activity_release|国家统计局
429|employment_release|国家统计局
430|investment_program|韩国
431|production_plan|印尼镍业有限公司
432|coverage_update|国家统计局
434|logistics_disruption|Kpler
435|production_plan|镍业公司
436|conflict_outbreak|俄罗斯
437|transport_restriction|马来西亚
438|activity_release|国家统计局
439|industry_demand_update|车百会研究院
440|coverage_update|国家统计局
441|activity_release|韩国
443|logistics_disruption|Kpler
446|activity_release|韩国
447|activity_release|韩国
449|coverage_update|韩国
451|conflict_outbreak|俄罗斯
452|commodity_supply_update|日本
454|activity_release|国家统计局
455|coverage_update|泰国石油管理局
458|acquisition|广汽集团
459|activity_release|泰国
462|technology_milestone|中铁工程装备集团
464|policy_rate_setting|日本央行
465|coverage_update|美国
466|conflict_outbreak|乌克兰
468|conflict_outbreak|乌克兰
469|target_price_revision|加拿大皇家银行
470|conflict_outbreak|伊朗伊斯兰革命卫队
473|liquidity_operation|印度央行
478|fx_policy_action|印度央行
480|coverage_update|波兰
479|equity_issuance|江苏蔚蓝锂芯集团股份有限公司
485|inventory_measurement|美国
486|unit_reorganization|字节跳动
488|technology_milestone|芯粤能
490|coverage_update|泰国
492|regulatory_investigation|茅台（上海）融资租赁有限公司
496|order_contract|雷科防务
497|investment_program|盖茨基金会
509|sales_measurement|德国
516|rule_adoption|商务部
518|public_health_emergency|美国
519|listing|波士顿动力
522|price_measurement|德国
525|unit_reorganization|诺和诺德
526|coverage_update|美国
527|price_measurement|凯盛新材
528|coverage_update|欧洲
529|coverage_update|印尼
530|activity_release|韩国
531|rule_adoption|国务院国资委
533|capacity_guidance|美国
534|policy_communication|中国人民银行
535|rule_adoption|工业和信息化部
537|coverage_update|伊朗外交部
538|coverage_update|伊朗外交部
540|coverage_update|伊朗外交部
541|rule_adoption|市场监管总局
542|coverage_update|韩国央行
543|diplomatic_agreement|外交部
544|coverage_update|外交部
545|coverage_update|外交部
546|coverage_update|伊朗外交部
547|working_capital_update|工业和信息化部
548|coverage_update|伊朗外交部
549|coverage_update|外交部
551|rule_adoption|中国证监会
552|rule_adoption|工业和信息化部
553|coverage_update|伊朗外交部
554|policy_assessment|中国人民银行
555|technology_milestone|硅宝科技
556|diplomatic_agreement|伊朗外交部
559|rule_adoption|市场监管总局
560|coverage_update|伊朗外交部
562|coverage_update|伊朗外交部
563|coverage_update|外交部
564|revenue_measurement|名创优品
565|sales_measurement|零跑汽车
566|rule_adoption|工业和信息化部
567|coverage_update|民政部
568|investment_program|工业和信息化部
569|policy_assessment|欧洲央行
570|policy_assessment|欧洲央行
571|coverage_update|外交部
572|forward_guidance|欧洲央行
573|working_capital_update|中国人民银行
574|commodity_supply_update|埃克森美孚
577|conflict_outbreak|伊拉克
578|commodity_supply_update|壳牌
580|commodity_inventory_update|伦敦金属交易所
582|product_launch|宇树科技
584|policy_assessment|欧洲央行
585|policy_assessment|欧洲央行
586|policy_assessment|欧洲央行
587|forward_guidance|欧洲央行
588|conflict_outbreak|胡塞武装
589|policy_assessment|欧洲央行
590|earnings_guidance|壳牌
593|demand_guidance|壳牌
594|coverage_update|法国
595|coverage_update|埃克森美孚
596|conflict_outbreak|胡塞武装
598|supply_restoration|马士基
600|activity_release|德国经济部
604|coverage_update|法国
605|supply_restoration|马士基
607|supply_contract|MET International
610|coverage_update|伊朗外交部
611|equity_issuance|一汽汽车金融有限公司
612|commodity_supply_update|壳牌
615|conflict_outbreak|俄罗斯
616|working_capital_update|中国人民银行
617|commodity_supply_update|壳牌
620|capacity_guidance|芯碁微装
621|conflict_outbreak|胡塞武装
622|demand_guidance|埃克森美孚
623|recommendation_publication|惠誉
630|share_buyback|德马科技
633|utilization_measurement|吉祥航空
635|coverage_update|埃克森美孚
636|rule_adoption|国际电工委员会
637|coverage_update|埃克森美孚
638|technology_milestone|众泰汽车
639|share_buyback|艾芬达
640|activity_release|交通运输部
641|transport_restriction|唐山海事局
642|share_buyback|百傲化学
643|coverage_update|印尼
644|coverage_update|印尼
645|coverage_update|印尼
646|periodic_results|寿仙谷
647|coverage_update|印尼
648|rule_adoption|大商所
649|revenue_measurement|赣粤高速
650|rule_adoption|大商所
652|coverage_update|印尼
654|rule_adoption|市场监管总局
655|coverage_update|沙特
656|research_program|亿帆医药
657|sales_measurement|上海机场
658|technology_milestone|聚灿光电
659|coverage_update|伊朗
660|inventory_measurement|泸州老窖
661|investment_program|广合科技
663|investment_program|嘉化能源
664|permit_grant|华润赛科
666|investment_program|君正集团
667|industry_demand_update|乘联分会
669|recommendation_publication|高盛
'''
for line in SPECS.strip().splitlines():
    i, subtype, actor = line.split('|')
    if subtype == 'policy_communication': subtype = 'forward_guidance'
    add(int(i), subtype, actor)

# Long articles: extract the lead development, with explicit partial coverage.
LONG = {0:('recommendation_publication','高盛'),1:('coverage_update','英国'),
2:('executive_departure','欧洲央行'),3:('policy_rate_setting','日本央行'),
4:('coverage_update','甲骨文'),6:('logistics_disruption','沙特'),
9:('commodity_supply_update','彭博社'),10:('conflict_outbreak','乌克兰'),
11:('conflict_outbreak','胡塞'),12:('coverage_update','加元'),
13:('coverage_update','伊朗'),15:('coverage_update','美联储'),
16:('investment_program','东方汇理'),17:('coverage_update','美国'),
19:('coverage_update','国际清算银行'),20:('coverage_update','美联储'),
22:('recommendation_publication','摩根大通'),23:('coverage_update','美国'),
221:('sentiment_report','美国'),226:('coverage_update','金十'),
231:('logistics_disruption','沙特'),254:('ceasefire_agreement','乌克兰'),
268:('coverage_update','美联储'),282:('coverage_update','美联储'),
367:('coverage_update','美联储'),412:('legal_judgment','美国最高法院'),
453:('coverage_update','人工智能'),461:('commodity_supply_update','美国'),
484:('production_plan','Nickel Industries')}
for i,(sub,actor) in LONG.items():
    text=body(i)
    if actor not in text:
        # Do not create an actor to accommodate a title-only or ambiguous article.
        continue
    paras=[x.strip() for x in text.split('\n') if x.strip()]
    chosen=next((p for p in paras if actor in p),text)
    add(i,sub,actor,quote=chosen,partial=True)

# Explicitly authored single-instrument price observations. Multi-instrument
# source quotes are split into separate candidates below instead of a mixed price.
PRICES={130:'美国原油',132:'美国原油',136:'布伦特原油',277:'碳酸锂',290:'纽约期银',
315:'碳酸锂',339:'WTI原油',372:'现货黄金',373:'纽约期金',409:'碳酸锂',410:'WTI原油',
498:'现货黄金',524:'上海金',557:'现货白银',558:'纽约期银',576:'纽约期银',632:'布伦特原油',665:'现货黄金',390:'上海金'}
for i,actor in PRICES.items(): add(i,'commodity_price_measurement',actor,assertion='fact')
FX={284:'人民币',314:'林吉特',380:'美元',460:'纽元',475:'印度卢比',491:'新台币',603:'英镑',614:'欧元',628:'美元',631:'人民币'}
for i,actor in FX.items(): add(i,'fx_measurement',actor,assertion='fact')

# Multiple commodities in one flash remain different scoped observations.
for i in [129,131,166,171,263,283,506,539,561,575,618,662]:
    text=body(i)
    if i==283:
        for q in re.findall(r'(?:100日元|美元|欧元|港元|英镑|澳元|加元|人民币|新西兰元|瑞士法郎|新加坡元)/[^；。\n]+',text):
            add(i,'fx_measurement',q.split('/')[0],quote=q,assertion='fact')
        continue
    if i in [166,618]:
        # Distinct explicitly quoted currency pairs, without transferring signs.
        for q in re.split('[；。\n，]',text):
            if any(x in q for x in ['美元指数','兑换','兑美元','兑日元']):
                actor=next((a for a in ['美元指数','欧元','英镑','美元','日元'] if a in q),None)
                if actor:add(i,'fx_measurement',actor,quote=q,assertion='fact')
        continue
    instruments=['黄金T+D','白银T+D','沪金','沪银','SC原油','轻质原油','布伦特原油','WTI原油','英国近月天然气','荷兰近月批发天然气','现货黄金','纽约期金','现货白银']
    matches=list(re.finditer('|'.join(re.escape(x) for x in instruments),text))
    for pos,m in enumerate(matches):
        q=text[m.start():matches[pos+1].start() if pos+1<len(matches) else len(text)].strip()
        add(i,'commodity_price_measurement',m.group(0),quote=q,assertion='fact')

# All numbered digests are explicitly split; these mappings refer to the saved
# line order, including repeated numbers in domestic/international sections.
DIGESTS={
199:[('conflict_outbreak','伊拉克'),('conflict_outbreak','胡塞武装'),('conflict_outbreak','以色列'),('coverage_update','伊朗'),('conflict_outbreak','胡塞武装'),('coverage_update','胡塞武装'),('conflict_outbreak','也门政府军'),('coverage_update','阿曼'),('transport_restriction','伊朗'),('commodity_supply_update','美国'),('commodity_supply_update','美国'),('price_measurement','波罗的海交易所'),('transport_restriction','伊朗革命卫队'),('coverage_update','伊朗革命卫队'),('conflict_outbreak','伊朗'),('coverage_update','特朗普'),('coverage_update','沙特'),('enforcement_investigation','伊朗'),('coverage_update','美国'),('coverage_update','伊拉克'),('coverage_update','伊朗')],
216:[('rule_adoption','证监会'),('rule_adoption','商务部'),('coverage_update','央行'),('liquidity_operation','央行'),('coverage_update','外交部'),('coverage_update','工信部'),('activity_release','央行'),('sentiment_report','特朗普'),('governance_policy','微软'),('listing','铠侠'),None,('coverage_update','英国'),('rule_adoption','欧盟'),('coverage_update','加州'),('ceasefire_agreement','特朗普'),None],
48:[('activity_release','央行'),('liquidity_operation','央行'),('coverage_update','工信部'),('rule_adoption','广州市人民政府'),('acquisition','广汽集团'),('coverage_update','英国'),('listing','铠侠'),('governance_policy','微软'),('commodity_inventory_update','美国'),None,('ceasefire_agreement','美国')],
239:[('facility_suspension','煤矿'),('facility_suspension','河南亚新钢铁'),('production_plan','多晶硅'),('rule_adoption','印尼能源与矿产资源部'),('supply_contract','E3 Lithium'),('production_measurement','美国农业部'),('supply_disruption','Bayan Resources'),('commodity_supply_update','国家粮食和物资储备数据中心'),('production_measurement','AgRural'),('commodity_supply_update','美国农业部'),('commodity_inventory_update','纯碱')],
269:[('liquidity_operation','央行'),('activity_release','央行'),('activity_release','央行'),('investment_program','工信部'),('coverage_update','工信部'),('rule_adoption','证监会'),('acquisition','广汽集团'),('listing','粤芯股份'),('credit_facility','润泽科技'),('acquisition','香山股份'),('order_contract','行云科技'),('capacity_plan','闽东电力'),('facility_restart','众泰汽车'),('acquisition','华之杰'),('listing','长川科技'),('equity_issuance','奥瑞德')],
279:[('share_buyback','天域半导体'),('product_launch','云知声'),('customer_acquisition','博泰车联'),('earnings_guidance','远见控股'),('production_measurement','大唐新能源'),('acquisition','广汽集团')],
450:[('price_contract','苹果'),('rule_adoption','两部门'),('rule_adoption','两部门'),('listing','铠侠'),('industry_demand_update','台积电'),('recommendation_publication','TrendForce'),('price_measurement','TrendForce'),('revenue_measurement','半导体'),('hiring','美光'),('coverage_update','韩国央行')],
523:[('rule_adoption','商务部'),('rule_adoption','矿山'),('rule_adoption','人工智能'),None,('research_program','思特威'),('coverage_update','国光股份'),('capacity_plan','华能蒙电'),('partnership_agreement','威迈斯'),('order_measurement','中船防务'),('cost_guidance','杉杉股份'),('order_contract','飞荣达'),('sales_measurement','精锻科技'),('capacity_plan','飞凯材料'),('coverage_update','协创数据'),('research_program','芯碁微装')],
624:[None,('liquidity_operation','财政部'),('rule_adoption','中证协'),('coverage_update','法国'),('debt_issuance','周大福'),('debt_issuance','顺丰控股'),None,('equity_issuance','智谱'),None,('debt_issuance','青岛国信发展')],
229:[('product_launch','苹果'),('product_launch','豆包'),('product_launch','Anthropic'),('rule_adoption','美国参议员'),('listing','Anthropic'),('governance_policy','微软'),('coverage_update','OpenAI'),('technology_milestone','谷歌'),('rule_adoption','欧盟'),('sentiment_report','特朗普'),('coverage_update','特朗普'),('coverage_update','Palantir'),('listing','铠侠'),('acquisition','广汽集团'),('rule_adoption','广州')]
}
for i,spec in DIGESTS.items():
    lines=[q for q in body(i).splitlines() if re.match(r'^\d+[.．]',q.strip())]
    assert len(lines)>=len(spec),(i,len(lines),len(spec))
    for q,entry in zip(lines,spec):
        if entry:
            sub,actor=entry
            add(i,sub,actor,quote=q,partial=True)

# Investment-bank digest: each institution's published opinion is one event.
for q in body(591).splitlines():
    m=re.match(r'^\d+\. ([^：]+)：',q)
    if m:add(591,'recommendation_publication',m.group(1),quote=q,partial=True)

# Long futures breakfast: select each substantive numbered economic development
# by a reviewed distinctive source phrase; exclude its repeated lead summary.
BREAKFAST={
'中钢协数据显示':('commodity_inventory_update','中钢协'),
'吕梁离石地区':('facility_suspension','煤矿'),
'河南亚新钢铁':('facility_suspension','河南亚新钢铁'),
'中国47港':('commodity_supply_update','Mysteel'),
'全球铁矿石发运':('commodity_supply_update','Mysteel'),
'Bayan Resources':('supply_disruption','Bayan Resources'),
'深圳市房地产中介协会':('sales_measurement','深圳市房地产中介协会'),
'巴西商贸部':('commodity_supply_update','巴西商贸部'),
'棕榈油商业库存':('commodity_inventory_update','Mysteel'),
'大豆到港量仍然较高':('production_plan','国家粮食和物资储备数据中心'),
'预计9月全月进口大豆':('commodity_supply_update','国家粮食和物资储备数据中心'),
'AgRural':('production_measurement','AgRural'),
'全国进口大豆港口库存':('commodity_inventory_update','大豆'),
'美国农业部数据显示':('commodity_supply_update','美国农业部'),
'每周作物生长报告':('production_measurement','美国农业部'),
'克里姆林宫':('coverage_update','克里姆林宫'),
'海伦石化三期':('facility_restart','海伦石化'),
'Rosenthal':('permit_grant','上期所'),
'美国将不再限制':('rule_repeal','美国'),
'乙二醇库存':('commodity_inventory_update','乙二醇'),
'Papeteries du Léman':('facility_suspension','Papeteries du Léman'),
'纯碱厂家总库存':('commodity_inventory_update','纯碱'),
'印尼能源与矿产资源部':('rule_adoption','印尼能源与矿产资源部'),
'鑫椤锂电表示':('production_plan','鑫椤锂电'),
'锌锭现货社会库存':('commodity_inventory_update','锌锭'),
'某头部多晶硅企业':('production_plan','多晶硅'),
'E3 Lithium':('supply_contract','E3 Lithium'),
'社会融资规模存量':('activity_release','央行'),
'广义货币':('activity_release','央行'),
}
seen_breakfast=set()
for q in body(228).splitlines():
    if not re.match(r'^\s*\d+\.',q):continue
    for phrase,(sub,actor) in BREAKFAST.items():
        if phrase in q and q not in seen_breakfast:
            # Prefer a later detailed repetition when it contains the same lead.
            add(228,sub,actor,quote=q,partial=True);seen_breakfast.add(q)
            break

add(626,'coverage_update','伊朗外交部')

# Long company-announcement roundup: one scoped company action per paragraph.
ROUNDUP={
'众泰汽车发布':'technology_milestone','香山股份公告':'acquisition',
'闽东电力公告':'coverage_update','高凯技术公告':'coverage_update','播恩集团公告':'acquisition',
'招商港口公告':'sales_measurement','ST万邦公告':'technology_milestone','联科科技公告':'investment_program',
'金天钛业公告':'equity_issuance','佰仁医疗公告':'permit_grant','赤天化公告':'permit_grant',
'天马科技公告':'sales_measurement','厦门国贸公告':'investment_program','华鲁恒升公告':'factory_opening',
'苏州昀冢电子':'coverage_update','中粮糖业公告':'coverage_update','华能国际公告':'debt_issuance',
'君正集团公告':'investment_program','嘉化能源公告':'investment_program','上海机场公告':'sales_measurement',
'寿仙谷公告':'periodic_results','百傲化学公告':'share_buyback','艾芬达公告':'share_buyback',
'吉祥航空公告':'utilization_measurement','德马科技公告':'share_buyback'}
for q in body(18).split('\n'):
    q=q.strip()
    for prefix,sub in ROUNDUP.items():
        if q.startswith(prefix):
            actor=prefix.replace('发布','').replace('公告','')
            add(18,sub,actor,quote=q,partial=True)

# Plans, expectations, allegations and denials are not completed actions.
PLANNED=[47,50,51,63,65,66,81,86,88,92,102,108,113,116,118,121,126,135,143,148,160,175,176,188,194,204,244,313,340,341,343,407,415,419,420,430,452,464,497,519,533,568,574,590,593,617,620,630,639,661,666]
RUMORED=[2,69,82,83,90,91,117,118,133,139,148,159,181,192,224,379,404,431,436,437,451,458,470]
DENIED=[46,67,145,146,152,172,205,270,548,553,560,562,567]
for c in C:
    i=c['source_index']
    if i in PLANNED:
        c.update(status='planned',assertion='expectation',certainty='possible',lifecycle_stage='preannouncement')
    if i in RUMORED:
        c['certainty']='uncertain'
    if i in DENIED:c['assertion']='denial'
    if i in [3,464]:c.update(status='planned',assertion='expectation',certainty='probable',lifecycle_stage='market_expectation')
    if i in [65,81,113,121,244,617]:
        c['condition']=c['quote'];c['certainty']='possible'
    if c['taxonomy_candidate']=='conflict_outbreak':
        c['assertion']='allegation';c['certainty']='uncertain'
    if c['taxonomy_candidate'] in ['activity_release','inflation_release','employment_release','commodity_price_measurement','fx_measurement']:
        c['assertion']='fact'
    if c['taxonomy_candidate'] in ['acquisition','listing','equity_issuance','investment_program','share_buyback'] and any(w in c['quote'] for w in ['拟','计划','考虑','将','承诺']):
        c.update(status='planned',lifecycle_stage='preannouncement')
    if c['taxonomy_candidate'] in ['earnings_guidance','capacity_guidance','cost_guidance']:
        c.update(status='planned',assertion='expectation',certainty='probable',lifecycle_stage='corporate_guidance')

# Strict merger decisions. Actor equality is normalized only inside an explicit
# same-release group. Raw chronology alone never establishes equivalence.
MERGES=[
('中国2026年8月国民经济活动数据发布','activity_release',[348,349,350,352,353,355,357,358,359,360,362,363,364,368,371,375,378,388,389,423,424,426,428,438,454]),
('中国2026年8月城镇调查失业率发布','employment_release',[351,374,429]),
('中国2026年8月住宅销售价格发布','price_measurement',[304,305,310,319]),
('中国2026年8月工业分产品产量发布','production_measurement',[356,376,377]),
('中国2026年8月能源生产数据发布','commodity_supply_update',[365,369,370]),
('中国2026年9月15日公开市场操作','liquidity_operation',[295,298]),
('韩国2026年8月进出口价格发布','inflation_release',[190,191]),
('韩国2026年7月货币供应发布','activity_release',[441,446,447]),
('Waymo拉斯维加斯付费服务启动','market_entry',[54,55,119]),
('Anthropic金融顾问Claude发布','product_launch',[59,68]),
('苹果Siri AI英语测试版发布','product_launch',[99,100,103]),
('美国银行2026年三季度收入指引','earnings_guidance',[104,105,230]),
('美国银行融资需求表述','demand_guidance',[109,112]),
('美国财政部2026年9月14日俄罗斯外贸银行制裁','sanction_imposition',[134,162]),
('纽约联储9月15日至10月14日购债安排','asset_purchase_program',[143,160]),
('国际原子能机构批准东帝汶入会','coverage_update',[62,114]),
('英国考虑支持沙特应对胡塞','coverage_update',[90,91]),
('美国AI注意义务法案讨论','rule_adoption',[92,116]),
('美国学生记者签证限制被暂缓','legal_judgment',[196,260]),
('新西兰2026年8月住房市场发布','price_measurement',[155,223]),
('贝尔萨斯喀彻温AI数据中心扩容计划','capacity_plan',[175,176]),
('立陶宛拦截不明无人机','conflict_outbreak',[195,200,236]),
('SB Energy日本发行申报','equity_issuance',[341,343]),
('霍尔木兹2026年9月14日船舶通行数据','logistics_disruption',[411,434,443]),
('印尼Excelsior镍钴工厂暂停爬坡','production_plan',[431,435,484]),
('基辅9月15日加油站及仓库遇袭','conflict_outbreak',[466,468]),
('马士基赫伯罗特恢复四条苏伊士服务','supply_restoration',[598,605]),
('美国国防部美伊战争库存报告','inventory_measurement',[232,485]),
('胡塞2026年9月14日海米斯穆谢特空军基地袭击','conflict_outbreak',[588,596,621]),
('电子信息制造业十五五规划发布','rule_adoption',[266,267,273,275,278,281,285,291,294]),
]
for key,sub,indices in MERGES:
    for c in C:
        if c['source_index'] in indices and c['taxonomy_candidate']==sub:
            c['merge_key']=key;c['scope_description']=key

# The two WTI settlement flashes report identical settlement data.
for c in C:
    if c['source_index'] in [130,132]:c['merge_key']='WTI2026年9月14日结算';c['scope_description']=c['merge_key']

# Match the announcement roundup back to the corresponding detailed flash.
# Only explicit company/action pairs in this reviewed table are eligible.
for actor,sub,other in [('德马科技','share_buyback',630),('吉祥航空','utilization_measurement',633),
    ('众泰汽车','technology_milestone',638),('艾芬达','share_buyback',639),
    ('百傲化学','share_buyback',642),('寿仙谷','periodic_results',646),
    ('上海机场','sales_measurement',657),('嘉化能源','investment_program',663),
    ('君正集团','investment_program',666)]:
    for c in C:
        if c['source_index'] in [18,other] and c['actor_mention']==actor and c['taxonomy_candidate']==sub:
            c['merge_key']=f'{actor}2026年9月14日{sub}公告';c['scope_description']=c['merge_key']

# Explicit benchmark names allow safe splitting; abbreviated paired quotes are
# kept in the review queue rather than inventing their omitted contract identity.
q=body(421)
for actor in ['WTI原油','布伦特原油']:
    start=q.index(actor);end=q.find('，布伦特原油',start)
    add(421,'commodity_price_measurement',actor,quote=q[start:end if end>=0 else len(q)])

# Unambiguous single-instrument price direction is an observed source effect.
for c in C:
    if c['taxonomy_candidate']=='commodity_price_measurement' and c['source_index'] not in [38,89,329,421]:
        q=c['quote'];up=bool(re.search(r'(?:上涨|涨幅|日内涨|收涨)',q));down=bool(re.search(r'(?:下跌|跌幅|日内跌|收跌)',q))
        if up!=down:
            c['effects']=[{'channel':'commodity_pricing','direction':'increase' if up else 'decrease','scope':c['actor_mention']+'；'+q}]

# Measurement candidates carry the literal number text. IDs, comparison deltas,
# and provenance conversion for a merged document are assigned by the assembler.
RELEASE_METRICS={348:'fixed_asset_investment_yoy',349:'industrial_value_added_yoy',
350:'retail_sales_yoy',351:'unemployment_rate',355:'industrial_value_added_mom',
362:'retail_sales_mom',364:'fixed_asset_investment_mom',190:'export_price_yoy',
191:'import_price_yoy',441:'money_supply_l_yoy',446:'money_supply_m2_mom',447:'money_supply_l_mom'}
for c in C:
    i=c['source_index'];q=c['quote']
    if i in RELEASE_METRICS:
        vals=list(re.finditer(r'(-?\d+(?:\.\d+)?)%',q))
        for j,m in enumerate(vals):
            role='actual' if j==0 else ('consensus' if '预期' in q[max(0,m.start()-5):m.start()] else 'prior_period')
            c['measurements'].append(dict(metric=RELEASE_METRICS[i],value=float(m.group(1)),unit={'code':'percent'},
                value_type='level' if i==351 else 'relative_change',raw_value_text=m.group(0),
                scope_label=q[:vals[0].start()].strip(),period_label='原文统计期：'+q[:vals[0].start()].strip(),
                comparison_role=role))
        continue
    # Financial values are retained only when the source explicitly names a unit.
    # Approximate/range values are labeled as bounds, never as exact point values.
    for m in re.finditer(r'(?P<qual>不超过|不超|不少于|不低于|超过|超|至少|至多|约|近)?(?P<num>-?\d[\d,]*(?:\.\d+)?)(?P<scale>万亿|亿|万)?(?P<unit>美元|港元|人民币|元|%|个基点|个百分点|兆瓦|吉瓦|人|辆|艘|架|天)(?![A-Za-z])',q):
        pre=q[max(0,m.start()-40):m.start()]
        post=q[m.end():m.end()+10]
        # Do not extract year/month/day, instrument model numbers, identifiers,
        # or enumerated metadata as measurements.
        if m.group('unit')=='天' and not any(w in pre for w in ['期限','储备','维持','持续','多','用时']):continue
        if m.group('unit') in ['人','辆','艘','架'] and ('年' in post[:1] or '第'==pre[-1:]):continue
        unit=m.group('unit');scale={'万亿':1e12,'亿':1e8,'万':1e4,None:1}[m.group('scale')]
        number=float(m.group('num').replace(',',''))*scale
        range_upper=bool(re.search(r'[\d%元瓦][~～—–-]$',pre) or (m.group('num').startswith('-') and pre[-1:] in '%元瓦'))
        range_lower=bool(re.match(r'[~～—–-]\s*\d',post))
        if range_upper:number=abs(number)
        currency={'美元':'USD','港元':'HKD','人民币':'CNY','元':'CNY'}
        value_type='level';metric='reported_amount'
        if unit in currency:
            u={'code':'currency','currency':currency[unit]}
            den=re.match(r'/([^，。；\s]+)',post)
            if den:u={'code':'currency_per_unit','currency':currency[unit],'denominator':den.group(1)};metric='reported_price'
            elif re.search(r'每(桶|盎司|克|千克|兆瓦时)\s*$',pre):
                u={'code':'currency_per_unit','currency':currency[unit],'denominator':re.search(r'每(桶|盎司|克|千克|兆瓦时)\s*$',pre).group(1)};metric='reported_price'
        elif unit=='%':
            u={'code':'percent'};metric='reported_percentage'
            if any(w in pre[-18:] for w in ['同比','环比','增长','上涨','上升','下降','下跌','涨幅','跌幅','增幅','降幅','跌','涨']):
                value_type='relative_change';metric='reported_relative_change'
                last_up=max([pre.rfind(w) for w in ['增长','上涨','上升','涨幅','增幅','涨']])
                last_down=max([pre.rfind(w) for w in ['下降','下跌','跌幅','降幅','跌','减少']])
                if last_down>last_up and number>0:number=-number
        elif unit in ['个基点','个百分点']:
            u={'code':'basis_point' if unit=='个基点' else 'percentage_point'};value_type='absolute_change';metric='reported_rate_change'
            if any(w in pre[-8:] for w in ['下降','下跌','减少','收窄']):number=-number
        elif unit in ['兆瓦','吉瓦']:
            u={'code':'megawatt'};number*=1000 if unit=='吉瓦' else 1;metric='power_capacity'
        elif unit=='天':u={'code':'calendar_day'};metric='reported_duration'
        else:u={'code':'count'};value_type='count';metric={'人':'person_count','辆':'vehicle_count','艘':'vessel_count','架':'aircraft_count'}[unit]
        qual=m.group('qual')
        if qual:metric+=('_lower_bound' if qual in ['不少于','不低于','超过','超','至少'] else '_upper_bound' if qual in ['不超过','不超','至多'] else '_approximate')
        if range_upper:metric+='_range_second_endpoint'
        if range_lower:metric+='_range_first_endpoint'
        c['measurements'].append(dict(metric=metric,value=number,unit=u,value_type=value_type,
            raw_value_text=m.group(0),scope_label=(pre+m.group(0)+post).strip(),period_label='原文局部上下文：'+(pre+m.group(0)+post).strip(),comparison_role=None))

# Cases requiring direct reading rather than inferred aggregate polarity.
for c in C:
    i=c['source_index']
    if i==428:
        c['effects']=[{'channel':'macro_activity','direction':'mixed','subject':'中国','scope':'2026年1—8月房地产成交面积：新建与二手住房',
            'components':[('decrease','新建商品房销售面积同比下降12.1%'),('increase','二手房网签面积同比增长10.6%')]}]
    if i in [439,667]:
        c['effects']=[{'channel':'demand','direction':'mixed',
            'components':[('decrease','国内汽车需求下降'),('increase','出口需求增长')]}]
    if i==657:
        c['effects']=[{'channel':'demand','direction':'mixed',
            'components':[('increase','浦东机场旅客及货邮吞吐量'),('decrease','虹桥机场旅客及货邮吞吐量')]}]
    if i in [104,105,230]:
        if i==105:c['effects']=[{'channel':'revenue','direction':'unchanged','scope':'第三季度销售和交易收入'}]
        if i==230:c['effects']=[{'channel':'revenue','direction':'decrease','scope':'第三季度投资银行收入同比'}]
    if i in [54,55,119]:c['effects']=[{'channel':'market_access','direction':'increase','scope':'Waymo拉斯维加斯付费叫车服务'}]
    if i==469:
        c['effects']=[{'channel':'valuation','direction':'decrease','subject':'麦当劳','scope':'加拿大皇家银行对麦当劳目标价'}]
        c['measurements']=[dict(metric='target_price',value=v,unit={'code':'currency','currency':'USD'},value_type='level',raw_value_text=str(v)+'美元',scope_label='加拿大皇家银行对麦当劳目标价',period_label='本次目标价修订，估值期限原文未说明',comparison_role=role) for v,role in [(290,'actual'),(295,'explicit_other_reference')]]
    if i==322:c['effects']=[{'channel':'research_rating','direction':'increase','subject':'新兴市场股票','scope':'贝莱德对新兴市场股票的评级'}]
    if i==660:c['effects']=[{'channel':'inventory','direction':'decrease','scope':'泸州老窖渠道库存总量'}]
    if i==527:c['effects']=[{'channel':'pricing','direction':'increase','scope':'氯化亚砜售价同比'}]
    if i in [190,191]:c['effects']=[{'channel':'inflation','direction':'decrease','scope':'韩国出口价格同比增速' if i==190 else '韩国进口价格同比增速'}]
    if i==439:c.update(status='planned',assertion='expectation',certainty='possible',lifecycle_stage='market_expectation')


OUT.mkdir(parents=True,exist_ok=True)
write_legacy('extraction_candidates.json',json.dumps(C,ensure_ascii=False,indent=2))
print(f'{len(C)} source extraction candidates from {len(set(c["source_index"] for c in C))} documents')
