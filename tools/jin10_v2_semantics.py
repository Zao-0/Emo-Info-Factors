"""Source annotations for the fixed 671-document RC1 corrective experiment.

This module reads only input_manifest.json, never the v1 events/candidates.
It is a bounded annotation experiment, not a production keyword extractor.
IDs, entity records, action resolution and timestamps belong to the assembler.
"""
import json
import re
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'data/structured_events/jin10/20260915'
from jin10_day_store import read_json
ROWS = read_json('input_manifest.json')
C = []
GAPS = []
DISPOSITIONS = {}

def body(i):
    r = ROWS[i]['raw']
    return r.get('body') or r['headline']

def segment(i, anchor, stop=None):
    t = body(i)
    a = t.index(anchor)
    if stop is not None:
        return t[a:t.index(stop, a)]
    z = re.search(r'[。；\n]', t[a:])
    return t[a:a + z.end()] if z else t[a:]

def ef(channel, direction, *, scope=None, subject=None, state=None, reason=None, components=None):
    return dict(channel=channel, direction=direction, scope=scope, subject=subject,
                state=state, reason=reason, components=components or [])

def add(i, sub, actor, verb, effects='', *, quote=None, related=(), objects=(),
        scope=None, status='reported', stage=None, assertion='statement', certainty='confirmed',
        condition=None, group=None, gap=None, partial=False):
    q = quote or body(i)
    assert q in body(i), (i, q)
    assert actor in body(i), (i, actor)
    fx = [ef(*x.split(':')) for x in effects.split(',') if x] if isinstance(effects, str) else effects
    if stage is None:
        stage = ('corporate_guidance' if status == 'planned' else
                 'implementation' if verb in {'launches','enters','integrates','produces','delivers','operates','borrows','obtains','resumes','suspends','attacks','acquires'} else
                 'official_decision' if verb in {'adopts','approves','appoints','sanctions','extends','rules','rejects','grants'} else
                 'revision' if verb in {'raises','lowers','revises'} else 'formal_announcement')
    if status == 'planned' and certainty == 'confirmed': certainty = 'possible'
    ps = [(actor, 'subject')] + [(x, 'object') for x in objects] + [(x, 'related') for x in related]
    ps = list(dict.fromkeys(ps))
    for name, _ in ps: assert name in body(i), (i, name)
    c = dict(source_index=i, subtype=sub, actor=actor, verb=verb, quote=q,
             scope=scope or q, participants=ps, effects=fx, status=status, stage=stage,
             assertion=assertion, certainty=certainty, condition=condition,
             group=group, gap=gap, partial=partial, measurements=[])
    C.append(c)
    if gap: GAPS.append(dict(source_index=i, kind='taxonomy_fit', reason=gap, quote=q))
    if sub.endswith('_measurement') or sub in {'activity_release','inflation_release','employment_release','commodity_inventory_update','commodity_supply_update'}:
        GAPS.append(dict(source_index=i, kind='measurement_lifecycle', reason='RC1没有measurement/observation生命周期；formal_announcement仅表示该观测已披露，不表示新公司决议。', quote=q))
        if stage == 'formal_announcement': c['stage'] = 'formal_announcement'
    return c

def measurement(c, metric, value, code, raw, *, currency=None, denominator=None,
                value_type='level', label=None, scope=None, comparison=None, qualifier=None):
    assert raw in c['quote'], (c['source_index'], raw, c['quote'])
    unit = {'code':code}
    if currency: unit['currency'] = currency
    if denominator: unit['denominator'] = denominator
    c['measurements'].append(dict(metric=metric, value=value, unit=unit, value_type=value_type,
        raw=raw, label=label or '原文所述期间；未擅自补足日期', scope=scope or c['scope'],
        comparison=comparison, qualifier=qualifier))
    return c['measurements'][-1]

def physical(c, metric, raw, *, numeric_value=None, physical_unit=None, value_type='level'):
    # Do not misuse count or unit_unknown for a KNOWN but unregistered physical unit.
    m = measurement(c, metric, raw, 'category', raw, value_type='categorical')
    GAPS.append(dict(source_index=c['source_index'], kind='unsupported_physical_unit', metric=metric,
        raw_value_text=raw, numeric_value=numeric_value, physical_unit=physical_unit,
        intended_value_type=value_type,
        reason='RC1未登记该实物单位；生产JSON保留原文类别值，sidecar保留数值候选；禁止冒充count或unit_ambiguous。'))
    return m

def table(text):
    """Each table line is an individually authored semantic decision."""
    for line in text.strip().splitlines():
        if not line.strip() or line.lstrip().startswith('#'): continue
        a = line.split('|')
        a += [''] * max(0, 5-len(a))
        i, sub, actor, verb, effects = a[:5]
        opts = {}
        if len(a)>5 and a[5]:
            opts['status']='planned'; opts['stage']=a[5]
        if len(a)>6 and a[6]: opts['related']=a[6].split('~')
        if len(a)>7 and a[7]: opts['quote']=segment(int(i), a[7])
        add(int(i), sub, actor, verb, effects, **opts)

# Direct economic actions and disclosures, reviewed against saved text.
table('''
24|sanction_imposition|欧盟|extends|trade_barriers:unchanged
27|credit_facility|LATAM|obtains|debt:unknown,liquidity:unknown
28|diplomatic_agreement|加拿大|signs|||西班牙~英国
29|lawsuit_filing|纽约市|challenges|legal_risk:increase||马姆达尼~特朗普政府
41|coverage_update|SkyShowtime|explores||corporate_guidance|派拉蒙~康卡斯特
43|legal_settlement|雅培|settles|legal_risk:decrease,cost:increase||美国司法部
45|commodity_inventory_update|美国战略石油储备|declines|inventory:decrease
47|production_plan|英国石油公司|plans||corporate_guidance|惠廷炼油厂
50|coverage_update|道达尔能源|opens_discussions|||伊拉克
51|coverage_update|欧盟|seeks||policymaker_guidance
54|market_entry|Waymo|enters|market_access:increase||拉斯维加斯
55|market_entry|Waymo|enters|market_access:increase||拉斯维加斯
56|capacity_measurement|Waymo|operates|capacity:unknown
58|rule_adoption|印度政府|adopts|regulatory_burden:increase||UPI
59|product_launch|Anthropic|launches|product_portfolio:not_applicable||Claude
60|technology_milestone|Claude|integrates|technology_capability:increase||嘉信理财~贝莱德~Addepar~Orion
62|diplomatic_agreement|国际原子能机构|admits|||东帝汶民主共和国
64|product_launch|谷歌云|launches|product_portfolio:not_applicable,technology_capability:increase||英伟达~RTX PRO 6000 Blackwell GPU
68|product_launch|Anthropic|launches|product_portfolio:not_applicable,technology_capability:increase||Claude for Financial Advisors~贝莱德~Vanguard~嘉信理财~iCapital
71|coverage_update|欧洲央行|calls_for||policymaker_guidance|马查多
72|coverage_update|欧盟委员会|plans_meeting||preannouncement|冯德莱恩~加拿大~卡尼
77|activity_release|俄罗斯央行|declines|macro_activity:decrease
78|target_price_revision|美国银行|raises|valuation:increase||标普500指数~萨维塔·萨勃拉马尼安
82|commodity_supply_update|沙特|increases|supply_availability:increase|||本月前10天
88|unit_creation|欧洲议会|establishes|organizational_structure:not_applicable|preannouncement|加拿大
92|coverage_update|美国参议员|discusses||preannouncement
93|price_measurement|波罗的海交易所|rises|pricing:increase
95|coverage_update|美银|assesses|||莫伊尼汉
96|coverage_update|美银|assesses|||莫伊尼汉
98|product_launch|苹果|launches|product_portfolio:not_applicable||iOS 27~iPadOS 27~macOS 27
99|product_launch|苹果|launches|product_portfolio:not_applicable||Siri
100|product_launch|苹果|launches|product_portfolio:not_applicable||Siri~iOS~iPadOS~watchOS~欧盟
101|liquidity_operation|美联储|absorbs|liquidity:decrease
103|product_launch|苹果|launches|product_portfolio:not_applicable,technology_capability:increase||Siri AI~Apple Intelligence~iOS 27~欧盟
104|earnings_guidance|美国银行|forecasts|revenue:unknown|corporate_guidance|莫伊尼汉
105|earnings_guidance|美国银行|forecasts|revenue:unchanged|corporate_guidance|莫伊尼汉
108|coverage_update|纽约市议会|calls_for||policymaker_guidance|YouTube
109|demand_guidance|美国银行|assesses|demand:unknown||莫伊尼汉
112|demand_guidance|美国银行|assesses|demand:unknown||莫伊尼汉
114|diplomatic_agreement|国际原子能机构|admits|||东帝汶
116|coverage_update|美国参议院|discusses||preannouncement|美国商务部长
117|technology_milestone|诺斯罗普|assembles|technology_capability:increase||美国空军~哨兵
118|technology_milestone|诺斯罗普|plans_test|technology_capability:unknown|corporate_guidance|哨兵
123|conflict_outbreak|以色列|attacks|operational_risk:increase||黎巴嫩
126|coverage_update|欧盟委员会|proposes||preannouncement|冯德莱恩~亨娜·维尔库宁
127|recommendation_publication|加拿大皇家银行|forecasts|narrative_sentiment:increase|market_expectation|加拿大央行~弗朗西斯·唐纳德
133|acquisition|OpenAI|acquires|organizational_structure:not_applicable,strategic_relationship:not_applicable||Glass Imaging
134|sanction_imposition|美国财政部|sanctions|trade_barriers:increase,market_access:decrease||俄罗斯外贸银行~伊朗
137|coverage_update|沙特民防部门|warns|||纳季兰
138|coverage_update|沙特民防部门|clears_warning|||纳季兰
139|transport_restriction|伊朗革命卫队|restricts|operational_risk:increase,trade_barriers:increase,supply_availability:decrease||ElGaia~霍尔木兹海峡
143|asset_purchase_program|纽约联储|plans_purchases|liquidity:unknown|preannouncement
148|equity_issuance|英国支付交付公司|seeks_financing|equity_share_count:unknown,liquidity:unknown|preannouncement|万事达~Visa
155|price_measurement|新西兰房地产协会|declines|pricing:decrease
156|conflict_outbreak|也门政府军|attacks|operational_risk:increase||胡塞武装
157|conflict_outbreak|也门武装部队|attacks|operational_risk:increase||胡塞武装
159|conflict_outbreak|沙特|attacks|operational_risk:increase||也门
162|sanction_imposition|美国财政部|sanctions|trade_barriers:increase,market_access:decrease||俄罗斯外贸银行~伊朗
164|coverage_update|OpenAI|plans_meeting||preannouncement
172|coverage_update|美国中央司令部|denies|||伊朗伊斯兰革命卫队~ElGaia
175|capacity_plan|贝尔|expands|capacity:increase|corporate_guidance|莫~萨斯喀彻温
176|capacity_plan|贝尔|expands|capacity:increase,capital_expenditure:unknown|corporate_guidance|萨斯喀彻温
181|conflict_outbreak|胡塞武装|intercepts|operational_risk:increase||沙特~叶海亚·萨雷亚
187|sentiment_report|Tempus AI|supports_caution|narrative_sentiment:decrease||Eric Lefkofsky~Anthropic~OpenAI~SpaceX
188|rule_repeal|美国环境保护局|proposes_repeal|regulatory_burden:decrease|preannouncement|李·泽尔丁
189|cost_guidance|美国环境保护局|estimates_savings|cost:decrease|policymaker_guidance|李·泽尔丁
194|restructuring_agreement|世界银行|seeks_restructuring|debt:unknown|market_expectation|彭安杰~塞内加尔
195|conflict_outbreak|北约|scrambles|operational_risk:increase||立陶宛国家危机管理中心
196|legal_judgment|美国法官|blocks|legal_risk:unknown||特朗普政府
197|recommendation_publication|MacroRiskAdvisors|forecasts|narrative_sentiment:decrease|market_expectation|Dean Curnutt~美联储~标普500指数
198|order_contract|波音|secures_contract|demand:increase||美国海军~MQ-25A
200|conflict_outbreak|北约|intercepts|operational_risk:increase||立陶宛国家危机管理中心
201|technology_milestone|美国空军|discloses_capability|technology_capability:increase||特洛伊·迈因克
204|earnings_guidance|圭亚那政府|raises|revenue:increase|policymaker_guidance
209|recommendation_publication|CME|publishes_expectations||market_expectation|美联储
210|coverage_update|沙特民防部门|warns|||海米斯穆谢特~艾卜哈
211|coverage_update|沙特民防部门|clears_warning|||海米斯穆谢特~艾卜哈
214|budget_adoption|哥伦比亚国会|approves|fiscal_spending:unknown
218|technology_milestone|谷歌|enables|technology_capability:increase||Anthropic~Claude
219|investment_program|甲骨文|continues|capital_expenditure:unknown|corporate_guidance|新墨西哥州
220|governance_policy|迪士尼|seeks_return|governance_structure:not_applicable|corporate_guidance
224|conflict_outbreak|胡塞武装|attacks|operational_risk:increase
225|sentiment_report|CrowdStrike|expects_demand|narrative_sentiment:increase
232|inventory_measurement|美国国防部|discloses_shortfall|inventory:decrease
236|conflict_outbreak|北约|intercepts|operational_risk:increase
245|governance_policy|微软|adopts|governance_structure:not_applicable
246|product_launch|云知声|launches|product_portfolio:not_applicable,technology_capability:increase||U2-Flash
249|recommendation_publication|中信证券|recommends|narrative_sentiment:increase
250|recommendation_publication|中金公司|recommends|narrative_sentiment:increase
253|legal_judgment|美国最高法院|blocks|legal_risk:unknown
258|trading_resumption|广汽集团|resumes|market_structure:not_applicable
260|legal_judgment|美国|blocks|legal_risk:unknown
270|coverage_update|山子高科|denies|||哪吒汽车~浙江太乙圣莲企业管理合伙企业（有限合伙）
272|conflict_outbreak|波兰武装部队|scrambles|operational_risk:increase||俄罗斯~乌克兰
274|transport_restriction|大连海事局|restricts|trade_barriers:increase,supply_availability:decrease|preannouncement|黄海
276|recommendation_publication|银河证券|assesses|narrative_sentiment:unknown
287|rule_adoption|市场监管总局|adopts|regulatory_burden:increase
288|coverage_update|联合国安理会|plans_meeting||preannouncement|曼德海峡
296|industry_demand_update|台积电|discloses_demand|demand:increase,capacity:unknown||英伟达~苹果~亚马逊AWS~Annapurna~联发科~谷歌
307|liquidity_measurement|全国碳排放权交易市场|discloses_turnover|market_liquidity:unknown
308|natural_disaster|尼泊尔|suffers_disaster|operational_risk:increase
313|listing|青岛海永顺创新科技股份有限公司|files|market_structure:not_applicable|preannouncement|中泰证券~海尔集团公司~北交所
322|rating_upgrade|贝莱德|upgrades|research_rating:increase||Wei Li
334|rule_adoption|平陆运河|designates|regulatory_burden:unknown,market_access:unknown
338|production_plan|中国海油|begins_construction|production:increase||卡塔尔伯哈尼油田
340|investment_program|韩国|negotiates|capital_expenditure:unknown|preannouncement|美国
341|equity_issuance|SB Energy|files|equity_share_count:unknown,liquidity:unknown|preannouncement|软银~纳斯达克
342|supply_disruption|联合国|warns_shortage|supply_availability:decrease||加沙~以色列
343|equity_issuance|SB Energy|files|equity_share_count:unknown,liquidity:unknown|preannouncement|软银集团~纳斯达克
345|joint_venture_formation|灵心巧手|establishes|strategic_relationship:not_applicable||千味央厨~郑州千巧科技有限公司
354|rule_adoption|国家医保局|adopts|regulatory_burden:unknown,market_access:increase
361|inventory_measurement|国家统计局|declines|inventory:decrease
379|logistics_disruption|吉达机场|suspends|supply_availability:decrease
383|coverage_update|沙特民防部门|clears_warning|||延布~吉达~塔伊夫~吉赞~艾卜哈~欧拉
385|executive_appointment|广汽零部件有限公司|appoints|governance_structure:not_applicable||望军~广州汽车集团股份有限公司
387|activity_release|菲律宾央行|increases|macro_activity:increase
391|coverage_update|沙特民防部门|clears_warning|||延布~吉达~塔伊夫~艾卜哈~吉赞
399|production_measurement|国民技术|ships|production:unknown|||公司面向
400|order_measurement|努比亚NaviX Ultra|receives_reservations|demand:unknown||京东~豆包手机助手
402|coverage_update|市场监管总局|calls_for||policymaker_guidance
404|price_contract|苹果|accepts_prices|pricing:increase||三星电子~DRAM~NAND
407|natural_disaster|美国国家飓风中心|forecasts_weakening|operational_risk:decrease|market_expectation|Norbert
411|logistics_disruption|霍尔木兹海峡|declines|supply_availability:decrease
415|coverage_update|河南省自然资源厅|proposes||preannouncement
418|production_measurement|洪都航空|increases|production:increase
419|technology_milestone|道通科技|completes_test|technology_capability:increase||AIDC 800V HVDC
425|executive_appointment|上海黄金交易所|appoints|governance_structure:not_applicable||郭大勇~中国银联
430|capacity_plan|韩国气候能源环境部|plans_grid|capacity:increase|policymaker_guidance
431|production_plan|印尼镍业有限公司|suspends_ramp|production:unknown
432|commodity_price_measurement|国家统计局|assesses|commodity_pricing:unknown|market_expectation|王冠华
434|logistics_disruption|霍尔木兹海峡|declines|supply_availability:decrease||Kpler
462|product_launch|中铁工程装备集团|launches|product_portfolio:not_applicable,technology_capability:increase||中铁隧道局~中铁四局~中铁1662号
464|recommendation_publication|华尔街日报|publishes_expectations||market_expectation|日本央行~美联储~贝森特
469|target_price_revision|加拿大皇家银行|lowers|valuation:decrease||麦当劳
470|conflict_outbreak|伊朗伊斯兰革命卫队|intercepts|operational_risk:increase||MQ-1
473|liquidity_operation|印度央行|lends|liquidity:increase
478|fx_policy_action|印度央行|intervenes|fx_rate:unknown
479|equity_issuance|江苏蔚蓝锂芯集团股份有限公司|increases_capital|equity_share_count:unknown,liquidity:unknown||CHENKAI
480|conflict_outbreak|波兰武装部队|ends_operation|operational_risk:decrease
485|inventory_measurement|五角大楼|discloses_shortfall|inventory:decrease||国防部
486|unit_reorganization|字节跳动|integrates|organizational_structure:not_applicable||豆包~飞书~火山引擎~梁汝波
488|technology_milestone|芯粤能|deploys|technology_capability:increase||芯聚能
492|regulatory_investigation|钟山区监委|investigates|legal_risk:increase||陈挺~茅台（上海）融资租赁有限公司
496|order_contract|雷科防务|secures_orders|demand:increase||山海
497|investment_program|盖茨基金会|commits|capital_expenditure:unknown|corporate_guidance
509|industry_demand_update|德国|declines|demand:decrease
516|coverage_update|商务部|plans_implementation||policymaker_guidance
518|public_health_emergency|美国宾夕法尼亚州法医办公室|discloses_death|operational_risk:increase
519|listing|波士顿动力|defers_ipo|market_structure:not_applicable|market_expectation|现代汽车~Atlas
525|brand_creation|诺和诺德|renames|organizational_structure:not_applicable||Novo
530|revenue_measurement|韩国农水产食品流通公社|exceeds|revenue:increase
531|rule_adoption|国务院国资委|requires|regulatory_burden:increase
533|capacity_guidance|IIR Energy|forecasts_decline|capacity:decrease|market_expectation
534|coverage_update|中国人民银行|offers_incentive||policymaker_guidance|曹媛媛
535|rule_adoption|工业和信息化部|requires|regulatory_burden:increase||柯吉欣
537|coverage_update|伊朗外交部|discloses_cancellation|||沙特阿拉伯~阿曼
538|sentiment_report|伊朗外交部|criticizes|narrative_sentiment:decrease||以色列
540|coverage_update|伊朗外交部|describes
541|coverage_update|市场监管总局|warns_enforcement||policymaker_guidance|周卫军
543|diplomatic_agreement|外交部|describes_agreement|||习近平~莫迪~中印
544|sentiment_report|外交部|expresses_concern|narrative_sentiment:decrease||郭嘉昆~也门~红海
545|sentiment_report|外交部|criticizes|narrative_sentiment:decrease||郭嘉昆
546|coverage_update|伊朗外交部|calls_for
547|working_capital_update|工业和信息化部|shortens_terms|cash_flow:unknown||柯吉欣
548|coverage_update|伊朗外交部|denies|||巴加埃~国际原子能机构~格罗西~特朗普
551|coverage_update|中国证监会|guides_disclosure||policymaker_guidance|郭瑞明
552|coverage_update|工业和信息化部|plans_monitoring||policymaker_guidance|柯吉欣
553|coverage_update|伊朗外交部|denies|||巴加埃~美国
554|policy_assessment|中国人民银行|assesses|monetary_stance:unknown||曹媛媛
555|technology_milestone|硅宝科技|undergoes_validation|technology_capability:unknown
556|diplomatic_agreement|伊朗外交部|describes_agreement|||阿曼~巴加埃
559|rule_adoption|市场监管总局|enforces_disclosure|regulatory_burden:increase||周卫军
560|sentiment_report|伊朗外交部|defends|narrative_sentiment:increase||美国
562|coverage_update|伊朗外交部|denies|||巴加埃
563|coverage_update|外交部|calls_for_dialogue|||郭嘉昆~佩斯科夫
564|sales_measurement|名创优品|exceeds|revenue:increase||YOYO
565|sales_measurement|零跑汽车|discloses_sales|demand:unknown
566|coverage_update|工业和信息化部|offers_financing_support||policymaker_guidance|柯吉欣
567|coverage_update|民政部|denies|||国盛民安
568|investment_program|工业和信息化部|plans_fund|capital_expenditure:unknown|policymaker_guidance|财政部~中国人民银行
569|forward_guidance|欧洲央行|signals_review|monetary_stance:unknown||西姆库斯
570|policy_assessment|欧洲央行|monitors|monetary_stance:unknown||西姆库斯
571|coverage_update|外交部|offers_cooperation||policymaker_guidance|郭嘉昆~金砖
572|forward_guidance|欧洲央行|keeps_options|monetary_stance:unknown||西姆库斯
573|working_capital_update|中国人民银行|discloses_decline|cash_flow:unknown||曹媛媛
574|commodity_supply_update|埃克森美孚|forecasts|supply_availability:unknown|corporate_guidance
578|commodity_supply_update|壳牌|loses_supply|supply_availability:decrease
582|product_launch|宇树科技|launches|product_portfolio:not_applicable,technology_capability:increase||G1+
584|policy_assessment|欧洲央行|expresses_concern|monetary_stance:unknown||卡兹米尔
585|inflation_release|欧洲央行|forecasts|inflation:increase|policymaker_guidance|卡兹米尔
586|policy_assessment|欧洲央行|assesses|monetary_stance:unknown||卡兹米尔
587|forward_guidance|欧洲央行|keeps_options|monetary_stance:unknown||卡兹米尔
588|conflict_outbreak|胡塞武装|attacks|operational_risk:increase||沙特
590|demand_guidance|壳牌|forecasts|demand:increase|corporate_guidance
593|industry_demand_update|壳牌|forecasts|demand:increase|corporate_guidance
595|coverage_update|埃克森美孚|discloses_incident
596|conflict_outbreak|胡塞武装|attacks|operational_risk:increase||沙特
598|logistics_disruption|马士基|reconfigures|supply_availability:unknown||赫伯罗特
600|activity_release|德国经济部|slows|macro_activity:unknown
605|supply_restoration|马士基|resumes|supply_availability:increase||赫伯罗特~苏伊士运河
607|supply_contract|MET International|signs|strategic_relationship:not_applicable||壳牌
610|coverage_update|伊朗外交部|sets_conditions|||巴加埃~美国
611|equity_issuance|一汽汽车金融有限公司|increases_capital|equity_share_count:unknown,liquidity:unknown||中国第一汽车股份有限公司~吉林银行股份有限公司
612|commodity_supply_update|壳牌|forecasts_replacement|supply_availability:increase|corporate_guidance
615|conflict_outbreak|俄罗斯|attacks|operational_risk:increase||乌克兰
616|working_capital_update|中国人民银行|shortens_terms|cash_flow:unknown||曹媛媛
617|commodity_supply_update|壳牌|forecasts_replenishment|supply_availability:increase|corporate_guidance|霍尔木兹海峡
621|conflict_outbreak|胡塞武装|attacks|operational_risk:increase||沙特阿拉伯
622|demand_guidance|埃克森美孚|forecasts|demand:increase|corporate_guidance
623|recommendation_publication|惠誉评级|assesses|narrative_sentiment:increase
626|coverage_update|伊朗外交部|describes_cooperation|||巴加埃~土耳其
630|share_buyback|德马科技|plans_buyback|capital_distribution:unknown|preannouncement
635|capacity_measurement|埃克森美孚|discloses_capacity|capacity:unknown
636|rule_adoption|国际电工委员会|publishes_standard|regulatory_burden:unknown||瑞士~法国~韩国
637|sentiment_report|埃克森美孚|expects_rebalance|narrative_sentiment:increase|corporate_guidance
639|share_buyback|艾芬达|plans_buyback|capital_distribution:unknown|preannouncement
641|transport_restriction|唐山海事局|restricts|trade_barriers:increase,supply_availability:decrease|preannouncement|渤海
642|share_buyback|百傲化学|repurchases|capital_distribution:unknown
649|revenue_measurement|赣粤高速|discloses_revenue|revenue:unknown
656|research_program|亿帆医药|discloses_delay|research_resources:unknown||波兰
658|technology_milestone|聚灿光电|delivers_samples|technology_capability:increase
659|coverage_update|伊朗|objects|||穆罕默德·伊斯拉米~国际原子能机构
660|inventory_measurement|泸州老窖|reduces_inventory|inventory:decrease
663|investment_program|嘉化能源|subscribes|capital_expenditure:unknown|preannouncement|西藏榕展投资中心（有限合伙）~天津高榕长赢股权投资基金合伙企业（有限合伙）
664|permit_grant|国家药监局|grants|market_access:increase||华润赛科~华润双鹤~依折麦布阿托伐他汀钙片
666|investment_program|君正集团|plans_subscription|capital_expenditure:unknown|preannouncement|君正化工~天津高榕长赢股权投资基金合伙企业
669|recommendation_publication|高盛|revises_forecast||market_expectation|英国央行
''')

def one(i):
    xs=[c for c in C if c['source_index']==i]
    assert len(xs)==1,(i,len(xs))
    return xs[0]

# Correct status/taxonomy fits explicitly; a proposal is not a decision.
for i, reason in {
    41:'战略选项探索没有实际交易，不强配为收购或出售。',
    50:'仅同意启动投资讨论；没有投资承诺或已完成投资的证据。',
    51:'计划寻求免费碳配额，RC1无监管请求/提案子类。',
    71:'SRT透明度监管呼吁，不是货币政策行动。',
    92:'AI立法讨论，尚未形成具体通过或生效规则。',
    108:'议员呼吁，不等于纽约市已经颁布YouTube禁令。',
    116:'AI法案仍处讨论阶段，是否立法高度不确定。',
    126:'已拟定将公布的监管提案；不是已通过的儿童法案。',
    194:'世界银行表达债务重组愿望；未声称重组协议已签署。',
    209:'CME期货隐含概率不是央行指引；research_publication是RC1最近似的信息发布容器。',
    334:'航区等级认定，RC1无精确航道分类子类。',
    340:'跨国投资仍在讨论，不能将备忘录所列规模解释为实付投资。',
    415:'土地安排征求意见稿；未生效，缺少proposal子类。',
    519:'管理层否认近期IPO可能；不是撤销一个已确定的IPO。',
    525:'企业名称更新用brand_creation近似；不声称新成立法律主体。',
    595:'炼厂火炬事件不能单凭文字断言产能停产或风险增加。',
    669:'机构利率预测修订；不是央行forward_guidance或已经加息。',
}.items():
    c=one(i);c['gap']=reason;GAPS.append(dict(source_index=i,kind='taxonomy_fit',reason=reason,quote=c['quote']))
for i in [139,159,175,195,431]:one(i)['certainty']='uncertain'
for i in [172,270,548,553,562,567]:one(i)['assertion']='denial'
one(194).update(subtype='coverage_update',effects=[],verb='hopes',status='planned',certainty='possible')
one(24)['effects']=[ef('trade_barriers','unchanged',reason='延长既有制裁期限，没有声称制裁强度提高；期限单独测量。')]
one(617)['condition']='一旦霍尔木兹海峡重新开放'
one(622)['condition']='随着经济状况改善'

# Incremental Waymo assertions: keep the early entry and later fleet facts apart.
for i in [54,55]:
    one(i).update(group='waymo_las_vegas_entry_20260914',scope='Waymo：拉斯维加斯付费无人出租车服务开通')
c=one(56);c['quote']=segment(56,'目前','，并');c['scope']='Waymo美国商业车队存量'
measurement(c,'commercial_fleet_count_lower_bound',4000,'count','4,000辆',value_type='count',qualifier='strict_lower_bound')
c=add(56,'capacity_guidance','Waymo','expands','capacity:increase',quote=segment(56,'并将在'),status='planned',stage='corporate_guidance',scope='Waymo全年商业车队扩张')
c=add(119,'market_entry','Waymo','enters','market_access:increase',quote=segment(119,'Alphabet','此次运营'),related=['Alphabet','拉斯维加斯'],scope='Waymo：拉斯维加斯付费无人出租车服务开通',group='waymo_las_vegas_entry_20260914')
measurement(c,'service_city_count',15,'count','第15个',value_type='count')
c=add(119,'capacity_plan','Waymo','expands','capacity:increase',quote=segment(119,'公司表示','Waymo表示'),status='planned',scope='Waymo拉斯维加斯阶段性车队扩张')
measurement(c,'initial_fleet_size_description','数十辆','category','数十辆',value_type='categorical')
measurement(c,'planned_fleet_size_description','数百辆','category','数百辆',value_type='categorical')
c=add(119,'market_entry','Waymo','plans_access','market_access:increase',quote=segment(119,'Waymo表示','此次运营'),status='planned',scope='Waymo拉斯维加斯机场与高速公路服务后续开放')
c=add(119,'partnership_agreement','Waymo','contracts_operation','strategic_relationship:not_applicable',quote=segment(119,'此次运营','目前'),related=['Moove'],scope='Waymo与Moove拉斯维加斯车队运营')
c=add(119,'capacity_measurement','Waymo','operates','capacity:unknown',quote=segment(119,'目前','公司此前'),scope='Waymo美国商业车队存量')
measurement(c,'commercial_fleet_count_lower_bound',4000,'count','4000辆',value_type='count',qualifier='strict_lower_bound')
c=add(119,'order_measurement','Waymo','serves','demand:unknown',quote=segment(119,'目前','公司此前'),scope='Waymo美国每周付费乘车订单')
measurement(c,'weekly_paid_ride_count_lower_bound',500000,'count','50万次',value_type='count',qualifier='strict_lower_bound')
c=add(119,'demand_guidance','Waymo','targets','demand:unknown',quote=segment(119,'公司此前'),status='planned',scope='Waymo全球全年城市与每周订单目标',related=['伦敦','东京'])
measurement(c,'target_service_city_count',20,'count','20个',value_type='count')
measurement(c,'target_weekly_paid_ride_count',1000000,'count','100万次',value_type='count')

# Concrete A-L cases and explicitly named participants. No lookups/enrichment.
measurement(one(27),'loan_principal',505000000,'currency','5.05亿美元',currency='USD')
measurement(one(24),'sanctions_extension_duration',7,'calendar_day','7天')
measurement(one(43),'settlement_payment_lower_bound',384000000,'currency','3.84亿美元',currency='USD',qualifier='strict_lower_bound')
physical(one(45),'inventory_change_approx','下降约360万桶',numeric_value=-3600000,physical_unit='barrel',value_type='absolute_change')
physical(one(45),'inventory_level','2.85亿桶',numeric_value=285000000,physical_unit='barrel')
measurement(one(45),'inventory_historical_comparison','1982年以来最低水平','category','1982年以来最低水平',value_type='categorical')
measurement(one(58),'fee_exemption_payment_ceiling',2000,'currency','2000印度卢比',currency='INR',qualifier='upper_bound')
measurement(one(62),'membership_count',182,'count','182个',value_type='count')
measurement(one(114),'membership_count',182,'count','182个',value_type='count')
measurement(one(93),'tanker_daily_charter_cost_lower_bound',1000000,'currency_per_unit','每天100万美元',currency='USD',denominator='day',qualifier='strict_lower_bound')
measurement(one(101),'reverse_repo_acceptance',1420000000,'currency','14.2亿美元',currency='USD')
measurement(one(101),'counterparty_count',4,'count','4个',value_type='count')
for val,raw,name in [(1600000000,'16亿','investment_banking_fee_guidance_lower'),(1800000000,'18亿美元','investment_banking_fee_guidance_upper')]:
    measurement(one(104),name,val,'currency',raw,currency='USD',label='2026年第三季度')
measurement(one(175),'planned_capacity_multiple',4,'ratio','四倍')
measurement(one(176),'planned_datacenter_capacity',1200,'megawatt','1.2吉瓦')
measurement(one(176),'planned_capex',50000000000,'currency','500亿美元',currency='USD')
measurement(one(189),'projected_compliance_cost_saving',-370000000,'currency','3.7亿美元',currency='USD',value_type='absolute_change')
measurement(one(198),'contract_value',562000000,'currency','5.62亿美元',currency='USD')
measurement(one(214),'approved_budget',634900000000000,'currency','634.9万亿比索',currency='COP')
measurement(one(400),'reservation_count_lower_bound',360000,'count','36万台',value_type='count',qualifier='strict_lower_bound')
measurement(one(497),'committed_investment',1000000000,'currency','10亿美元',currency='USD',label='两年内')
physical(one(533),'offline_refinery_capacity','49.4万桶/日',numeric_value=494000,physical_unit='barrel/day')
physical(one(533),'available_refinery_capacity_change','减少4.4万桶/日',numeric_value=-44000,physical_unit='barrel/day',value_type='absolute_change')
physical(one(533),'next_week_offline_refinery_capacity','54.4万桶/日',numeric_value=544000,physical_unit='barrel/day')

# Conditional state policy statements have governmental subjects AND exact speakers.
for i in [63,65,66,81]:
    cond = ('如果俄罗斯同意能源停火' if i==65 else '合作伙伴确保俄罗斯停止袭击乌克兰能源设施、基础设施及粮食供应路线')
    c=add(i,'coverage_update','乌克兰','offers_conditional_ceasefire',related=['泽连斯基','俄罗斯'] if '俄罗斯' in body(i) else ['泽连斯基'],
          status='planned',stage='policymaker_guidance',certainty='possible',condition=cond,
          gap='RC1缺少停火提议/条件意愿分类；coverage_update保留讲话，不使用ceasefire_agreement。')

def comparison(c, metric, actual, prior, unit, actual_raw, prior_raw, *, consensus=None, consensus_raw=None, value_type='level', currency=None):
    measurement(c,metric,actual,unit,actual_raw,value_type=value_type,currency=currency,comparison='actual')
    measurement(c,metric,prior,unit,prior_raw,value_type=value_type,currency=currency,comparison='prior_period')
    if consensus is not None:measurement(c,metric,consensus,unit,consensus_raw,value_type=value_type,currency=currency,comparison='consensus')

comparison(one(469),'analyst_target_price',290,295,'currency','290美元','295美元',currency='USD')
comparison(one(78),'year_end_index_target',7400,7100,'index_point','7400点','7100点')
measurement(one(78),'twelve_month_index_target',7800,'index_point','7800点',label='未来12个月')
comparison(one(204),'petroleum_revenue_guidance',6500000000,2700000000,'currency','65亿美元','27亿美元',currency='USD')
one(204)['measurements'][-1]['comparison']='company_guidance'

# The same release contains separate indicator actions, not one macro/mixed blob.
for i,sub,metric,actual,prior,expect,direction in [
    (348,'activity_release','fixed_asset_investment_yoy',-7.2,-6.7,-7.2,'decrease'),
    (349,'activity_release','industrial_value_added_yoy',5.2,4.5,4.8,'increase'),
    (350,'activity_release','retail_sales_yoy',.4,.6,.8,'increase'),
    (351,'employment_release','unemployment_rate',5.3,5.2,5.2,'decrease'),
    (355,'activity_release','industrial_value_added_mom',.54,.11,None,'increase'),
    (362,'activity_release','retail_sales_mom',-.13,.06,None,'decrease'),
    (364,'activity_release','fixed_asset_investment_mom',-.5,-1.42,None,'decrease'),
    (190,'inflation_release','export_price_yoy',42.4,49.1,None,'decrease'),
    (191,'inflation_release','import_price_yoy',15.6,18.7,None,'decrease'),
]:
    ch={'employment_release':'employment','inflation_release':'inflation'}.get(sub,'macro_activity')
    actor='中国' if i>=348 else '韩国'
    c=add(i,sub,actor,'discloses_indicator',ch+':'+direction,scope=metric+'；2026年8月所述统计口径')
    nums=re.findall(r'[-+]?\d+(?:\.\d+)?%',c['quote'])
    comparison(c,metric,actual,prior,'percent',nums[0],nums[-1],consensus=expect,consensus_raw=nums[1] if expect is not None else None,value_type='level' if i==351 else 'relative_change')
    if i==351:c['effects'][0]['reason']='失业率5.2%升至5.3%，按RC1就业正轴反向解释；不是就业增长。'
    if i in [190,191]:c['effects'][0]['reason']='通胀轴是同比价格涨幅；与前值比较下降，不把正通胀率当通胀加速。'

# A broad series can retain regional/product components; distinct series stay apart.
STAT_SPECS=[
 (352,'activity_release','工业增加值','macro_activity:increase','industrial_value_added'),
 (353,'activity_release','房地产开发投资','macro_activity:decrease','real_estate_investment'),
 (357,'activity_release','固定资产投资','macro_activity:decrease','fixed_asset_investment'),
 (358,'activity_release','社会消费品零售额','macro_activity:increase','retail_sales'),
 (361,None,'新建商品房待售库存',None,'housing_inventory'),
 (363,'activity_release','房地产到位资金','macro_activity:decrease','property_developer_funding'),
 (365,'production_measurement','原煤产量','production:decrease','coal_production'),
 (368,'activity_release','工业增加值环比修订','macro_activity:increase','industrial_value_added'),
 (370,'production_measurement','天然气产量','production:increase','natural_gas_production'),
 (371,'activity_release','零售总额环比修订','macro_activity:decrease','retail_sales'),
 (374,'employment_release','失业率与就业情况','employment:decrease','unemployment'),
 (375,'activity_release','网上零售额','macro_activity:increase','online_retail_sales'),
 (378,'activity_release','装备与高技术制造增加值','macro_activity:increase','manufacturing_value_added'),
 (388,'activity_release','分品类零售额','macro_activity:increase','retail_sales'),
 (389,'activity_release','知识产权与高技术投资','macro_activity:increase','high_technology_investment'),
 (423,'activity_release','固定资产投资','macro_activity:decrease','fixed_asset_investment'),
 (424,'activity_release','六张网投资','macro_activity:increase','infrastructure_investment'),
 (426,'activity_release','进口需求','macro_activity:increase','import_demand'),
 (429,'employment_release','就业结构','employment:mixed','unemployment'),
]

def stats(c, metric, *, percentages='relative_change'):
    """Extract only explicitly written statistical values, with local clause scopes.

    Dates, product version numbers and article IDs are not measurements. Physical
    quantities are kept losslessly as categorical values when RC1 lacks a unit.
    """
    q=c['quote'];start=q.find('日讯，');offset=start+3 if start>=0 else 0
    text=q[offset:]
    pattern=r'(?P<n>[-+]?\d[\d,]*(?:\.\d+)?)(?P<scale>万亿|亿|万)?(?P<u>个百分点|%|美元|港元|人民币|元|平方米|兆瓦时|千瓦时|吉瓦|兆瓦|吨/年|吨|桶/日|桶|立方米|Nm3/h|小时|人次|架|台|辆|条|股|件|人|班|TEU|标箱|天)(?P<den>/(?:股|吨|Gb|桶|盎司|克|千克))?'
    for m in re.finditer(pattern,text):
        n=float(m['n'].replace(',',''));scale={'万亿':1e12,'亿':1e8,'万':1e4,None:1}[m['scale']];u=m['u'];raw=m[0]
        range_upper=m['n'].startswith('-') and m.start()>0 and text[m.start()-1] in '%元0123456789'
        if range_upper:n=abs(n)  # 4%-5% is a positive range, not negative growth.
        begin=max(text.rfind('。',0,m.start()),text.rfind('；',0,m.start()),text.rfind('\n',0,m.start()))+1
        end=re.search(r'[。；\n]',text[m.end():]);end=m.end()+end.end() if end else len(text)
        scope=text[begin:end];before=text[begin:m.start()];near=before[-16:]
        if u in ['%','个百分点']:
            sign=-1 if re.search(r'(下降|下跌|减少|下滑|回落|缩短|降幅|收窄)[^，,；。]*$',near) else 1
            if u=='个百分点' and '降幅' in before and '收窄' in near:
                sign=1  # A narrower negative growth rate is an increase in that rate.
            if m['n'].startswith(('-','+')):sign=1
            val=n*sign;code='percentage_point' if u=='个百分点' else 'percent'
            typ='absolute_change' if code=='percentage_point' else percentages
            suffix='_growth_rate_change' if code=='percentage_point' else '_rate' if percentages=='level' else '_growth'
            if re.search(r'(失业率|持股比例|股权比例|占|利率为|客座率为|利用率为|概率)[^，,；。]*$',before[-45:]):typ='level';suffix='_rate';val=n
            if '同比' in before[-35:]:period='同比；原文参考期'
            elif '环比' in before[-35:]:period='环比；原文参考期'
            else:period='原文所述统计期'
            bound='upper_bound' if re.search(r'(不超|不超过|不高于|至多)[^，,；。]*$',near) else 'lower_bound' if re.search(r'(不低于|至少)[^，,；。]*$',near) else 'strict_lower_bound' if re.search(r'(超过|突破|超)[^，,；。]*$',near) else 'approximate' if re.search(r'(近|约)[^，,；。]*$',near) else None
            if range_upper:bound='range_upper'
            measurement(c,metric+suffix+('_'+bound if bound else ''),val,code,raw,value_type=typ,label=period,scope=scope,qualifier=bound)
        elif u in ['美元','港元','人民币','元']:
            currency='USD' if '美元' in u else 'HKD' if '港元' in u else 'CNY'
            bound='upper_bound' if re.search(r'(不超|不超过|不高于|至多)[^，,；。]*$',near) else 'lower_bound' if re.search(r'(不低于|至少)[^，,；。]*$',near) else 'strict_lower_bound' if re.search(r'(超过|突破)[^，,；。]*$',near) else 'approximate' if re.search(r'(接近|约)[^，,；。]*$',near) else None
            den=m['den'][1:] if m['den'] else None
            measurement(c,metric+('_price' if den else '_value')+('_'+bound if bound else ''),n*scale,'currency_per_unit' if den else 'currency',raw,currency=currency,denominator=den,scope=scope,qualifier=bound)
        elif u in ['人次','架','台','辆','条','股','件','人','班']:
            count=round(n*scale,6)
            if count.is_integer():measurement(c,metric+'_count',int(count),'count',raw,value_type='count',scope=scope)
        elif u in ['吉瓦','兆瓦']:measurement(c,metric+'_capacity',n*scale*(1000 if u=='吉瓦' else 1),'megawatt',raw,scope=scope)
        elif u=='天':measurement(c,metric+'_duration',n*scale,'calendar_day',raw,scope=scope)
        else:physical(c,metric+'_level',raw,numeric_value=n*scale,physical_unit=u)

for i,sub,scope,fx,metric in STAT_SPECS:
    c=one(i) if sub is None else add(i,sub,'国家统计局','discloses_indicator',fx,scope=scope+'；2026年8月发布')
    if i==429:
        c['effects']=[ef('employment','mixed',components=[('decrease','部分行业就业同比减少'),('increase','信息服务与住宿餐饮就业增加')])]
    stats(c,metric,percentages='level' if i in [374,429] else 'relative_change')
    if i in [368,371]:c['stage']='revision'

for anchor,scope in [('房屋施工面积','房地产房屋施工'),('房屋新开工面积','房地产新开工'),('房屋竣工面积','房地产竣工')]:
    i=359;t=body(i);a=t.index(anchor,t.index('日讯'));nexts=[t.find(x,a+len(anchor)) for x in ['房屋新开工面积','房屋竣工面积']];z=min([x for x in nexts if x>a] or [len(t)])
    c=add(i,'activity_release','国家统计局','declines','macro_activity:decrease',quote=t[a:z],scope=scope);stats(c,{'房地产房屋施工':'housing_construction','房地产新开工':'housing_starts','房地产竣工':'housing_completion'}[scope])
for anchor,stop,scope in [('原油生产稳定增长。','原油加工降幅收窄。','原油产出'),('原油加工降幅收窄。',None,'原油加工')]:
    c=add(369,'production_measurement','国家统计局','discloses_indicator','production:'+('increase' if scope=='原油产出' else 'decrease'),quote=segment(369,anchor,stop) if stop else body(369)[body(369).index(anchor):],scope=scope);stats(c,'crude_production' if scope=='原油产出' else 'crude_refining')
for i in [360,428]:
    c=add(i,'industry_demand_update','国家统计局','discloses_housing_demand',
          [ef('demand','mixed',components=[('decrease','新建商品房销售面积同比-12.1%'),('increase','二手房网签面积同比+10.6%')])],scope='2026年1—8月新房和二手房交易面积')
    stats(c,'housing_transaction_area')
    if i==360:
        # Price/value is a different quantity; do not treat sale proceeds as area.
        c['measurements']=[m for m in c['measurements'] if m['unit']['code']!='currency' and '销售额' not in m['scope']]
        r=add(i,'sales_measurement','国家统计局','declines','revenue:decrease',quote=segment(i,'新建商品房销售额'),scope='2026年1—8月新建商品房销售额');stats(r,'new_home_sales_revenue')
    else:measurement(c,'housing_total_transaction_description','总量趋于稳定','category','总量趋于稳定',value_type='categorical')

# Product production figures are separate atomic quantities.
for q,metric,dir in [
 ('钢材11475万吨，同比下降5.5%','steel_production','decrease'),('水泥12908万吨，下降11.7%','cement_production','decrease'),
 ('十种有色金属710万吨，增长1.6%','nonferrous_metal_production','increase'),('乙烯360万吨，增长3.6%','ethylene_production','increase'),
 ('汽车269.7万辆，下降2.7%','automobile_production','decrease'),('新能源汽车164.7万辆，增长21.9%','new_energy_vehicle_production','increase'),
 ('发电量9438亿千瓦时，下降0.8%','electricity_production','decrease'),('原油加工量5907万吨，下降6.9%','crude_refining','decrease')]:
    c=add(376,'production_measurement','国家统计局','discloses_indicator','production:'+dir,quote=q,scope=metric);stats(c,metric)
for name,raw,metric in [('锂离子电池','57.2%','lithium_battery_production'),('工业机器人','34.6%','industrial_robot_production'),('3D打印设备','29.9%','printing_equipment_production')]:
    c=add(377,'production_measurement','国家统计局','increases','production:increase',related=[name],scope=metric)
    measurement(c,metric+'_yoy',float(raw[:-1]),'percent',raw,value_type='relative_change',label='2026年8月同比')
c=add(356,'production_measurement','国家统计局','discloses_generation',
      [ef('production','mixed',components=[('decrease','火力发电同比下降4.3%'),('increase','水电、核电、风电、太阳能发电同比增加')])],scope='2026年8月分发电方式产出及总量')
stats(c,'electricity_production')

# Per-commodity inventory changes must not be a single contradictory inventory.
for name,word,num in re.findall(r'(铜|锌|镍|铅|锡|铝)库存(增加|减少)(\d+)吨',body(580)):
    q=f'{name}库存{word}{num}吨';c=add(580,'commodity_inventory_update','伦敦金属交易所','increases' if word=='增加' else 'decreases','inventory:'+('increase' if word=='增加' else 'decrease'),quote=q,related=[name],scope='LME'+name+'库存')
    physical(c,'inventory_change',q,numeric_value=int(num)*(1 if word=='增加' else -1),physical_unit='tonne',value_type='absolute_change')

# Currency quotations use the quote's axis, never a generic "domestic currency".
def fx(i, actor, q, currency, denominator, level, raw, *, change=None, prior=None, prior_raw=None, unit='currency_per_unit'):
    direction = ('increase' if change>0 else 'decrease' if change<0 else 'unchanged') if change is not None else ('increase' if level>prior else 'decrease' if level<prior else 'unchanged') if prior is not None else 'unknown'
    c=add(i,'fx_measurement',actor,'quotes','fx_rate:'+direction,quote=q,scope=denominator+'以'+currency+'报价；'+q)
    if prior is not None:comparison(c,'fx_quote',level,prior,unit,raw,prior_raw,currency=currency if unit=='currency' else None)
    else:measurement(c,'fx_quote' if unit!='index_point' else 'currency_index_level',level,unit,raw,currency=currency if unit=='currency_per_unit' else None,denominator=denominator if unit=='currency_per_unit' else None)
    if prior is not None:
        for m in c['measurements']:
            if unit=='currency_per_unit':m['unit'].update(currency=currency,denominator=denominator)
    if change is not None:measurement(c,'fx_quote_change',change,'percent',re.search(r'\d+(?:\.\d+)?%',q)[0],value_type='relative_change')
    return c

c=fx(166,'美元指数',segment(166,'衡量','截至'),'USD','DXY',99.388,'99.388',change=.27,unit='index_point')
for name,currency,denom,level,prior,raw,old in [
 ('欧元','USD','EUR',1.1557,1.1596,'1.1557美元','1.1596美元'),
 ('英镑','USD','GBP',1.3511,1.3525,'1.3511美元','1.3525美元'),
 ('日元','JPY','USD',154.05,153.72,'154.05日元','153.72日元'),
 ('瑞士法郎','CHF','USD',.8163,.8166,'0.8163瑞士法郎','0.8166瑞士法郎'),
 ('加元','CAD','USD',1.3902,1.3865,'1.3902加元','1.3865加元'),
 ('瑞典克朗','SEK','USD',9.7412,9.7044,'9.7412瑞典克朗','9.7044瑞典克朗')]:
    t=body(166);at=t.index(raw);start=max(t.rfind('；',0,at),t.rfind('。',0,at),t.rfind('，',0,at))+1
    # The comma preceding the quote is before "1 EUR"; include complete pair.
    end=t.find('；',at);end=end+1 if end>=0 else len(t)
    if name=='英镑':end=t.index('。',at)+1
    fx(166,name,t[start:end],currency,denom,level,raw,prior=prior,prior_raw=old)
for i,actor,currency,denom,level,raw,change in [
 (380,'美元兑日元','JPY','USD',154.790,'154.790',.3),
 (603,'英镑兑美元','USD','GBP',1.3482,'1.3482',None),
 (614,'欧元兑美元','USD','EUR',1.1538,'1.1538',-.51),
 (628,'美元指数','USD','DXY',99.59,'99.59',.50),
 (314,'林吉特','MYR','USD',4.08,'4.08',None),
 (475,'印度卢比','INR','USD',95.75,'95.75',None),
 (491,'新台币','TWD','USD',31.836,'31.836',None),
 (284,'人民币','CNY','USD',6.7670,'6.7670',None),
 (631,'人民币','CNY','USD',6.7071,'6.7071',None)]:
    c=fx(i,actor,body(i),currency,denom,level,raw,change=change,unit='index_point' if denom=='DXY' else 'currency_per_unit')
    if i in [314,475,491]:c['effects'][0]['direction']='increase';c['effects'][0]['reason']='原文明示本币贬值；按数值实际采用每美元本币报价，反向换轴。'
    if i in [284,631]:c['effects'][0]['direction']='decrease';c['effects'][0]['reason']='原文明示人民币升值；数值为每美元人民币报价，反向换轴。'
    if i==603:c['effects'][0]['direction']='decrease';measurement(c,'fx_quote_point_change',-10,'category','10点',value_type='categorical')
for i in [618,406]:
    for q in re.split('[；;]',body(i)):
        for actor,ccy,den in [('美元指数','USD','DXY'),('欧元兑美元','USD','EUR'),('英镑兑美元','USD','GBP'),('美元兑日元','JPY','USD'),('美元兑韩元','KRW','USD'),('澳元兑美元','USD','AUD')]:
            if actor not in q:continue
            # In the article, each clause may be comma-separated; capture explicitly.
            m=re.search(re.escape(actor)+r'[^。；]*?(?:上涨|下跌|涨幅扩大至)(\d+(?:\.\d+)?)%[，,](?:现报|报|达|至)(\d+(?:\.\d+)?)',q)
            if not m:continue
            change=float(m[1])*(-1 if '下跌' in m[0] else 1)
            fx(i,actor,m[0],ccy,den,float(m[2]),m[2],change=change,unit='index_point' if den=='DXY' else 'currency_per_unit')
for line in body(283).splitlines()[1:]:
    m=re.search(r'(.+?)/(.+?)报([\d.]+)，(上调|下调).*',line)
    if not m:continue
    base,quote=m[1],m[2];actor=base.replace('100','');raw=m[3]
    ccy={'人民币':'CNY','俄罗斯卢布':'RUB','林吉特':'MYR'}[quote]
    denom={'美元':'USD','欧元':'EUR','港元':'HKD','英镑':'GBP','澳元':'AUD','加元':'CAD','100日元':'100 JPY','人民币':'CNY','新西兰元':'NZD','瑞士法郎':'CHF','新加坡元':'SGD'}[base]
    c=fx(283,actor,line,ccy,denom,float(raw),raw)
    c['effects'][0]['direction']='increase' if m[4]=='上调' else 'decrease'
    pm=re.search(r'([\d.]+)点',line)
    if pm:measurement(c,'fx_quote_point_change',('+' if m[4]=='上调' else '-')+pm[0],'category',pm[0],value_type='categorical')

# Quoted commodity prices are admitted by their registered subtype; equity prices
# remain market context. Bounds such as "超" are not converted to exact changes.
COMMODITY_DOCS=[38,89,129,130,131,132,136,171,213,215,277,290,315,329,339,372,373,390,398,403,409,410,421,487,489,498,506,522,524,539,557,558,561,575,576,632,662,665]
COMMODITY_NAMES=['上海黄金交易所黄金T+D','上海黄金交易所白银T+D','黄金T+D','白银T+D','WTI原油','布伦特原油','美国原油期货','现货黄金','现货白银','纽约期金','纽约期银','沪金','沪银','SC原油','碳酸锂','英国近月天然气','荷兰近月批发天然气','德国次日交付基荷电价','上海金','SPDR Gold Trust','iShares Silver Trust']
for i in COMMODITY_DOCS:
    t=body(i)
    if i in [213,215,487,489]:
        actor='iShares Silver Trust' if 'iShares' in t else 'SPDR Gold Trust'
        c=add(i,'commodity_inventory_update',actor,'discloses_holdings','inventory:'+('decrease' if '减少' in t else 'unchanged'))
        for raw in re.findall(r'\d+(?:\.\d+)?吨',t):physical(c,'etf_metal_holdings'+('_change' if '25.28' in raw else '_level'),raw,physical_unit='tonne')
        continue
    if i in [38,89,329,398,403,390,524]:
        # Multi-brand or ambiguous paired quote needs an explicit annotation below.
        continue
    names=[]
    for name in COMMODITY_NAMES:
        if name in t and not any(name in longer for longer in names):names.append(name)
    for name in names:
        start=t.index(name);later=[t.find(n,start+len(name)) for n in names if n!=name];end=min([p for p in later if p>start] or [len(t)])
        q=t[start:end];d='decrease' if re.search(r'跌|下跌|下挫|下调',q) else 'increase' if re.search(r'涨|上涨|走高',q) else 'unknown'
        c=add(i,'commodity_price_measurement',name,'quotes','commodity_pricing:'+d,quote=q,scope=name+'原文交易时段')
        for m in re.finditer(r'(\d+(?:\.\d+)?)%',q):
            qual='strict_lower_bound' if re.search(r'超[^，。]*$',q[max(0,m.start()-3):m.start()]) else 'approximate' if '近' in q[max(0,m.start()-3):m.start()] else None
            measurement(c,'commodity_price_change'+('_bound' if qual else ''),float(m[1])*(-1 if d=='decrease' else 1),'percent',m[0],value_type='relative_change',qualifier=qual)
        for m in re.finditer(r'(\d+(?:\.\d+)?)(美元|元|欧元)/(盎司|桶|吨|克|千克|兆瓦时)',q):
            measurement(c,'commodity_price',float(m[1]),'currency_per_unit',m[0],currency={'美元':'USD','元':'CNY','欧元':'EUR'}[m[2]],denominator=m[3])
        if not c['measurements']:stats(c,'commodity_price')

# New/secondary housing prices: comparable city-tier components, no mixing YoY
# with MoM into an invented aggregate direction.
for i in [304,305,319]:
    t=body(i)
    if i==304:
        c=add(i,'price_measurement','国家统计局','discloses_prices',[ef('pricing','mixed',components=[('increase','一线城市商品住宅环比上涨'),('decrease','二三线城市商品住宅环比下降')])],scope='2026年8月商品住宅价格环比')
        continue
    for kind in ['新建商品住宅','二手住宅']:
        start=t.index('8月份，',t.index('日讯')) if kind=='新建商品住宅' else t.index('8月份，一线城市二手')
        end=t.index('8月份，一线城市二手') if kind=='新建商品住宅' else len(t)
        q=t[start:end];direction='mixed' if (i==305 or kind=='新建商品住宅') else 'decrease'
        fx0=[ef('pricing','mixed',components=[('increase','上海等上涨城市'),('decrease','北京或二三线城市下跌')])] if direction=='mixed' else 'pricing:decrease'
        c=add(i,'price_measurement','国家统计局','discloses_prices',fx0,quote=q,scope=f'2026年8月{kind}'+('环比' if i==305 else '同比'));stats(c,'housing_price')
for m in re.finditer(r'(北京|上海|广州|深圳)8月(新建商品住宅|二手住宅)价格环比([+\-\d.]+)%（前值([+\-\d.]+)%），同比([+\-\d.]+)%（前值([+\-\d.]+)%）',body(310)):
    for period,a,b in [('mom',3,4),('yoy',5,6)]:
        val=float(m[a]);c=add(310,'price_measurement',m[1],'discloses_prices','pricing:'+('increase' if val>0 else 'decrease' if val<0 else 'unchanged'),quote=m[0],scope=m[1]+m[2]+period)
        comparison(c,'housing_price_'+period,val,float(m[b]),'percent',m[a]+'%',m[b]+'%',value_type='relative_change')

# Policy operations are distinct from the net daily liquidity calculation.
for i in [295,298]:
    for anchor,amount,metric,label in [('5970亿元',597000000000,'overnight_reverse_repo_amount','隔夜'),('5000亿元',500000000000,'outright_reverse_repo_amount','六个月')]:
        c=add(i,'liquidity_operation','中国央行','injects','liquidity:increase',scope='20260915 '+label+'逆回购',group='pboc_20260915_'+metric)
        measurement(c,metric,amount,'currency',anchor,currency='CNY',label=label)
    if i==295:
        c=add(i,'liquidity_operation','中国央行','does_not_inject','liquidity:unknown',quote=segment(i,'2026年9月15日7天期'),scope='20260915 七天逆回购')
        measurement(c,'seven_day_reverse_repo_amount',0,'currency','零',currency='CNY')
    else:
        c=add(i,'liquidity_operation','中国央行','net_injects','liquidity:increase',scope='20260915公开市场净投放；不得与毛投放重复加总')
        for metric,val,raw in [('net_liquidity_injection',592000000000,'5920亿元'),('seven_day_reverse_repo_maturity',1000000000,'10亿元'),('overnight_reverse_repo_maturity',504000000000,'5040亿元')]:measurement(c,metric,val,'currency',raw,currency='CNY')

# Multi-action corporate flashes, selected clauses rather than whole-article verbs.
for i,sub,actor,verb,fx0,anchor,stop,planned in [
 (333,'technology_milestone','博迁新材','completes_validation','technology_capability:increase','公司铜粉产品',None,False),
 (333,'production_measurement','博迁新材','increases_shipments','production:increase','2026年上半年',None,False),
 (395,'inventory_measurement','滨化股份','maintains_stock','inventory:unknown','公司丙烷、丁烷',None,False),
 (395,'research_program','滨化股份','develops','research_resources:unknown','公司正加速',None,True),
 (399,'revenue_measurement','国民技术','has_no_revenue','revenue:unknown','同时，公司表示',None,False),
 (400,'product_launch','努比亚NaviX Ultra','plans_launch','product_portfolio:not_applicable','据悉，该机',None,True),
 (418,'order_measurement','洪都航空','holds_orders','demand:unknown','当前，',None,False),
 (419,'technology_milestone','道通科技','plans_test','technology_capability:unknown','并即将',None,True),
 (425,'executive_appointment','上海黄金交易所','nominates','governance_structure:not_applicable','提名为','。',True),
 (486,'investment_program','字节跳动','increases_resources','capital_expenditure:increase','公司会投入',None,True),
 (488,'research_program','芯粤能','develops','research_resources:unknown','并联合开发','。',True),
 (488,'order_measurement','芯粤能','receives_intent','demand:unknown','在乘用车',None,True),
 (527,'utilization_measurement','凯盛新材','operates','capacity_utilization:unknown','今年以来',None,False),
 (527,'price_measurement','凯盛新材','raises_prices','pricing:increase','今年以来',None,False),
 (620,'order_measurement','芯碁微装','holds_orders','demand:unknown','下半年来看','；',False),
 (620,'technology_milestone','芯碁微装','undergoes_validation','technology_capability:unknown','先进封装设备','；',False),
 (620,'capacity_guidance','芯碁微装','expands','capacity:increase','全年来看',None,True),
 (638,'facility_restart','众泰汽车','restarts','production:increase','公司目前正全力','。',False),
 (638,'technology_milestone','众泰汽车','trial_produces','technology_capability:increase','全新A0级车型','。',False),
 (638,'cash_flow_measurement','众泰汽车','faces_funding_pressure','liquidity:unknown','同时公司目前',None,False),
 (661,'investment_program','广合科技','plans_capex','capital_expenditure:unknown','公司预计','；',True),
 (661,'debt_issuance','广合科技','plans_issuance','debt:unknown,liquidity:unknown','公司已于',None,True),
]:
    c=add(i,sub,actor,verb,fx0,quote=segment(i,anchor,stop),status='planned' if planned else 'reported')
    if i==425:c['participants'].append(('郭大勇','related'))
    if i==638 and sub=='cash_flow_measurement':c['condition']='资金到位情况存在不确定性'
    if i==661:stats(c,'planned_capex' if sub=='investment_program' else 'planned_convertible_financing')

for sub,anchor,fx0,metric in [('revenue_measurement','2026年上半年实现营业收入','revenue:decrease','revenue'),('profit_measurement','归属于上市公司股东','profitability:decrease','net_profit')]:
    c=add(646,sub,'寿仙谷','declines',fx0,quote=segment(646,anchor),scope=metric+'2026年上半年');stats(c,metric)
c=add(646,'cost_measurement','寿仙谷','incurs_charge','cost:increase',quote=segment(646,'净利润下降主要'),scope='补税滞纳金及政府补助变动');stats(c,'profit_reconciliation')
for sub,metric,fx0,raw,val in [
 ('capacity_measurement','available_seat_km_yoy','capacity:increase','5.64%',5.64),
 ('production_measurement','revenue_passenger_km_yoy','production:increase','6.26%',6.26),
 ('utilization_measurement','passenger_load_factor','capacity_utilization:increase','89.48%',89.48),
 ('capacity_measurement','aircraft_fleet_count','capacity:increase','133架',133)]:
    c=add(633,sub,'吉祥航空','discloses_indicator',fx0,scope=metric,related=['九元航空'])
    measurement(c,metric,val,'count' if sub=='capacity_measurement' and metric=='aircraft_fleet_count' else 'percent',raw,value_type='count' if metric=='aircraft_fleet_count' else 'level' if metric=='passenger_load_factor' else 'relative_change')
    if metric=='aircraft_fleet_count':
        measurement(c,'aircraft_added',2,'count','2架',value_type='count');measurement(c,'aircraft_retired',0,'count','0架',value_type='count')
    if metric=='passenger_load_factor':measurement(c,'passenger_load_factor_change_as_reported',.52,'percent','0.52%',value_type='relative_change',qualifier='source_percent_not_silently_relabelled_percentage_points')
for metric,scope in [('passenger_throughput','旅客吞吐量'),('cargo_throughput','货邮吞吐量')]:
    c=add(657,'production_measurement','上海机场','discloses_flows',[ef('production','mixed',components=[('increase','浦东国际机场'+scope),('decrease','虹桥国际机场'+scope)])],related=['浦东国际机场','虹桥国际机场'],scope=scope)
    # Select the two scope-specific clauses, avoiding passenger/cargo cross-copy.
    for q in re.findall(scope+r'[^；。]*?(?:增长|下降)[\d.]+%',body(657)):
        dummy={**c,'quote':q,'measurements':[]};stats(dummy,metric);c['measurements'].extend(dummy['measurements'])
c=add(667,'industry_demand_update','乘联分会','discloses_divergence',[ef('demand','mixed',components=[('decrease','国内乘用车及微型电动车需求'),('increase','出口与高端电动车需求')])],related=['崔东树'],scope='8月乘用车国内/海外与产品细分需求');stats(c,'passenger_vehicle_sales')
for i in [648,650]:
    c=add(i,'trading_halt','大商所','schedules_closure','market_structure:not_applicable',status='planned',stage='preannouncement',scope='2026'+('国庆' if i==648 else '中秋')+'休市与复市日历')
    measurement(c,'trading_calendar_notice',body(i),'category',body(i),value_type='categorical')

# Scheduled political appointments: explicit institutional actors, named people
# remain unresolved because RC1's entity universe does not define a person type.
for i in [163,184,393,625,629,670]:
    DISPOSITIONS[i]=dict(kind='ontology_gap',reason='政治人事/自然人主体无精确RC1实体与动作分类；保留全文候选，不伪装公司高管或国家地区动作。')
    GAPS.append(dict(source_index=i,kind='unsupported_political_personnel',quote=body(i),reason=DISPOSITIONS[i]['reason']))

# Additional short-source decisions and explicit corrections after source reread.
one(225).update(verb='warns',effects=[ef('narrative_sentiment','decrease',scope='AI安全风险',reason='原文说放慢开发不能消除安全风险；不是网络安全公司需求指引。')])
one(225)['participants'].append(('乔治·库尔茨','related'))
one(260).update(actor='美国波士顿联邦地区法院',participants=[('美国波士顿联邦地区法院','subject'),('塞勒','related'),('国土安全部','object')])
one(187)['scope']='Tempus AI对AI失控风险的担忧与放缓开发呼吁'
table('''
25|sentiment_report|欧洲央行|warns_dependence|narrative_sentiment:decrease||拉加德
46|coverage_update|伊朗塔斯尼姆通讯社|denies|||特朗普~伊朗
49|coverage_update|美国政府|holds_talks|||万斯~胡塞武装~阿联酋~沙特
52|coverage_update|德国财政部长|calls_for|||德商银行
57|coverage_update|德国财政部长|meets|||裕信银行
61|coverage_update|丹麦|seeks_cooperation||policymaker_guidance|美国~弗雷泽里克森~格陵兰岛
67|sentiment_report|乌克兰|expresses_doubt|narrative_sentiment:decrease||泽连斯基~俄罗斯
69|conflict_outbreak|伊拉克北部库尔德自治区|suffers_attack|operational_risk:increase||伊朗库尔德反政府武装
70|coverage_update|乌克兰|seeks_support||policymaker_guidance|泽连斯基
75|commodity_supply_update|霍尔木兹海峡|carries_supply|supply_availability:unknown||特朗普
83|commodity_supply_update|沙特阿拉伯|increases_supply|supply_availability:increase||沙特阿美~Vortexa~Kpler~沙特能源部~赖特
87|coverage_update|伊拉克|denies_threat|||伊拉克总理
91|coverage_update|英国政府|considers_support||policymaker_guidance|伯纳姆~沙特~胡塞武装~米利班德
94|coverage_update|埃及总统府|plans_meeting||preannouncement|塞西~沙特
97|conflict_outbreak|沙特|attacks|operational_risk:increase||胡塞武装
113|demand_guidance|美国银行|forecasts_slowdown|demand:decrease|corporate_guidance|莫伊尼汉
124|coverage_update|欧洲议会国际贸易委员会|calls_for_partnership||policymaker_guidance|贝恩德·朗格~加拿大
125|sentiment_report|法国|condemns|narrative_sentiment:decrease||巴罗~俄罗斯~乌克兰~北约
135|coverage_update|乌克兰|seeks_sanctions||policymaker_guidance|泽连斯基~俄罗斯
140|commodity_supply_update|委内瑞拉|may_export|supply_availability:unknown|policymaker_guidance|伯古姆
141|coverage_update|伊朗|states_position|||佩泽希齐扬~美国
142|coverage_update|美国内政部长|considers_options||policymaker_guidance|伯古姆
145|coverage_update|伊朗|rejects_talks|||佩泽希齐扬~美国
146|coverage_update|伊朗|denies_intent|||佩泽希齐扬~沙特阿拉伯
147|coverage_update|伊朗|calls_for_cooperation|||佩泽希齐扬
150|coverage_update|伊朗|offers_cooperation||policymaker_guidance|佩泽希齐扬~印度
152|coverage_update|伊朗|denies|||佩泽希齐扬~美国
153|coverage_update|OpenAI|meets|||奥尔特曼~特朗普~Anthropic
154|coverage_update|乌克兰|seeks_vote||policymaker_guidance|泽连斯基
158|sentiment_report|伊朗|condemns|narrative_sentiment:decrease||佩泽希齐扬~以色列~美国
160|asset_purchase_program|纽约联储|continues_reinvestment|monetary_stance:unchanged,liquidity:unknown|preannouncement|美联储
161|diplomatic_agreement|土耳其|describes_step|||埃尔多安~沙特~巴基斯坦
173|coverage_update|伊朗|holds_talks|||阿拉格齐~黎巴嫩~以色列
179|sentiment_report|路透社|publishes_poll|narrative_sentiment:increase||益普索~特朗普
180|sentiment_report|路透社|publishes_poll|narrative_sentiment:unknown||益普索~民主党~共和党
182|sentiment_report|路透社|publishes_poll|narrative_sentiment:decrease||益普索~特朗普
192|conflict_outbreak|伊朗|suffers_attack|operational_risk:increase
193|coverage_update|世界银行|plans_meeting||preannouncement|彭安杰~塞内加尔
205|coverage_update|伊朗最高国家安全委员会|rejects_talks|||雷扎伊~特朗普
266|research_program|工业和信息化部|sets_research_program|research_resources:increase|policymaker_guidance|国家发展改革委
267|research_program|工信部|sets_research_program|research_resources:increase|policymaker_guidance|国家发改委
273|research_program|工信部|sets_research_program|research_resources:increase|policymaker_guidance|国家发改委
275|research_program|工信部|sets_research_program|research_resources:increase|policymaker_guidance|国家发改委~RISC-V
278|research_program|工信部|sets_research_program|research_resources:increase|policymaker_guidance|国家发改委
280|coverage_update|财政部|holds_talks|||廖岷~加中贸易理事会~德马雷
281|research_program|工信部|sets_research_program|research_resources:increase|policymaker_guidance|国家发改委
285|research_program|工信部|sets_research_program|research_resources:increase|policymaker_guidance|国家发改委
291|research_program|工信部|sets_research_program|research_resources:increase|policymaker_guidance|国家发改委~北斗
294|research_program|工信部|sets_research_program|research_resources:increase|policymaker_guidance|国家发改委~CLink
346|rule_repeal|美国环保署|repeals|regulatory_burden:decrease
381|coverage_update|香港|plans_publication||preannouncement|李家超
401|coverage_update|国家能源局|holds_talks|||王宏志~吉列尔莫·新野~秘鲁能源和矿业部
413|coverage_update|澳大利亚|plans_meeting||preannouncement|沙特阿拉伯~阿卜杜勒阿齐兹·本·萨勒曼
414|coverage_update|澳大利亚|plans_meeting||preannouncement|Chris Bowen~沙特
420|tax_rate_setting|日本政府|plans_tax_cut|tax_burden:decrease|preannouncement|高市早苗
422|conflict_outbreak|乌克兰|suffers_explosion|operational_risk:increase
436|conflict_outbreak|Ozon|suffers_attack|operational_risk:increase||俄罗斯
437|transport_restriction|马来西亚|seizes_cargo|trade_barriers:increase,supply_availability:decrease||以色列
439|industry_demand_update|车百会研究院|forecasts_divergence|demand:mixed|market_expectation|张永伟
440|coverage_update|国家统计局|calls_for_support||policymaker_guidance|付凌晖
443|logistics_disruption|霍尔木兹海峡|declines|supply_availability:decrease||Kpler
451|conflict_outbreak|俄罗斯|suffers_attack|operational_risk:increase
452|commodity_supply_update|日本|does_not_release|supply_availability:unknown|policymaker_guidance|赤泽亮正
454|activity_release|国家统计局|increases|macro_activity:increase
455|coverage_update|泰国石油管理局|assesses_potential
459|activity_release|泰国投资促进委员会|increases|macro_activity:increase||Santitarn Sathirathai
466|conflict_outbreak|乌克兰|suffers_attack|operational_risk:increase||基辅市长
468|conflict_outbreak|乌克兰|suffers_attack|operational_risk:increase||维塔利·克利奇科~俄罗斯
490|fx_measurement|泰铢|depreciates|fx_rate:decrease||Santitarn Sathirathai
493|spending_program|美国战争部|commits|fiscal_spending:unknown|preannouncement|The Elmet Group Co.
529|natural_disaster|印尼国家搜救局|discloses_casualties|operational_risk:increase
549|coverage_update|外交部|objects|||郭嘉昆~巴拿马~穆利诺~美国
577|conflict_outbreak|伊拉克|suffers_attack|operational_risk:increase
589|policy_assessment|欧洲央行|assesses|monetary_stance:unknown||卡兹米尔
594|sentiment_report|法国|condemns|narrative_sentiment:decrease||巴罗~俄罗斯~乌克兰~波兰
634|coverage_update|隆基绿能|discloses_trigger||preannouncement|隆22转债
653|coverage_update|香江科技（集团）股份有限公司|guarantees|||镇江香江云动力科技有限公司~上海启斯云计算有限公司~永赢金融租赁有限公司~城地香江
654|rule_adoption|市场监管总局|adopts|regulatory_burden:unknown
655|sentiment_report|沙特|faces_concern|narrative_sentiment:decrease||沙特阿美~胡塞武装~伊朗外交部
''')
one(439)['effects'][0]['components']=[('decrease','国内销量预计-18%'),('increase','出口预计+55%')]
one(113)['condition']='如果利率大幅上升'
one(140)['condition']='作为与美国达成协议的一部分'
one(205)['condition']='在满足伊朗的条件之前绝不会谈判'
for i in [46,145,146,152,205]:one(i)['assertion']='denial'
for i in [634,653]:
    one(i)['gap']='RC1缺少'+('可转债下修触发条件' if i==634 else '第三方融资担保')+'的精确子类；不得伪装实际融资。'
    GAPS.append(dict(source_index=i,kind='taxonomy_fit',reason=one(i)['gap'],quote=body(i)))
one(634)['condition']='未来二十个交易日内另有五个交易日满足低价条件；触发后仍需决定是否下修'
for i in [69,97,159,181,192,224,422,436,451,466,468,470,577,588,596,621]:
    for c in C:
        if c['source_index']==i:c.update(assertion='statement',certainty='uncertain')

# BAC guidance: fee revenue, sales/trading revenue and conditional demand differ.
for sub,scope,fx0,anchor,planned in [
 ('earnings_guidance','三季度投行收入','revenue:decrease','莫尼汉预计',True),
 ('earnings_guidance','三季度销售交易收入','revenue:unchanged','销售和交易业务收入',True),
 ('demand_guidance','当前交易项目储备','demand:unknown','交易项目储备',False),
 ('demand_guidance','利率条件下融资需求','demand:decrease','如果利率上升',True)]:
    c=add(230,sub,'美国银行','forecasts' if planned else 'assesses',fx0,quote=segment(230,anchor),status='planned' if planned else 'reported',related=['莫尼汉'],scope=scope)
    if '条件' in scope:c['condition']='如果利率上升'
    if scope=='三季度投行收入':
        measurement(c,'investment_banking_fee_guidance_lower',1600000000,'currency','16',currency='USD')
        measurement(c,'investment_banking_fee_guidance_upper',1800000000,'currency','18亿美元',currency='USD')
        measurement(c,'prior_year_investment_banking_fees',2000000000,'currency','20亿美元',currency='USD',label='去年同期')

# Remaining material numerical disclosures use explicit semantic prefixes.
for i,metric in {77:'corporate_fx_sales',127:'policy_rate_forecast',133:'acquisition_valuation',175:'datacenter_capacity',179:'presidential_approval',180:'congressional_poll_support',182:'dividend_proposal_opposition',198:'contract_value',204:'petroleum_revenue_guidance',209:'policy_outcome_probability',214:'approved_budget',266:'electronics_industry_target',273:'process_platform_size',307:'carbon_market_turnover',308:'disaster_casualties',338:'offshore_construction_contract',340:'us_investment_plan',341:'ipo_financing_ceiling',343:'ipo_financing_ceiling',387:'remittances',404:'memory_contract_price',415:'land_allocation_proposal',430:'transmission_tower_change',434:'vessel_transit_count',439:'vehicle_sales_forecast',443:'vessel_transit_count',454:'high_technology_investment',459:'foreign_investment_growth',473:'marginal_lending_facility',479:'registered_capital',485:'military_inventory_cost',490:'baht_value',493:'government_investment',497:'committed_investment',509:'new_car_registration',530:'agricultural_export_revenue',564:'product_sales_revenue',565:'export_vehicle_count',573:'receivable_voucher_balance',574:'lng_supply_share',590:'lng_sales_growth',593:'lng_market_growth',611:'registered_capital',616:'payment_term_change',630:'buyback_authorization',639:'buyback_authorization',642:'buyback_execution',649:'toll_service_revenue',653:'guarantee_exposure',663:'fund_subscription',664:'drug_development_spending',666:'fund_subscription',669:'policy_rate_forecast'}.items():
    c=one(i)
    if not c['measurements']:stats(c,metric,percentages='level' if i in [179,180,182,209,307,574,653,663,666] else 'relative_change')

for i,metric,a,p in [(441,'l_money_supply_yoy',8,9.4),(446,'m2_money_supply_mom',.3,.7),(447,'l_money_supply_mom',-.5,.8)]:
    c=add(i,'activity_release','韩国','discloses_money_supply',scope=metric,gap='RC1缺少货币存量统计通道；macro_activity不是货币余额，不机械发射。')
    nums=re.findall(r'-?\d+(?:\.\d+)?%',c['quote']);comparison(c,metric,a,p,'percent',nums[0],nums[-1],value_type='relative_change')
fx(460,'纽元兑美元',body(460),'USD','NZD',.5757,'0.5757',change=-.32)
for i in [202,223]:
    actor='好市多' if i==202 else '新西兰房地产协会'
    c=add(i,'price_measurement',actor,'changes_prices','pricing:'+('increase' if i==202 else 'decrease'),scope='Kirkland双瓶装机油售价' if i==202 else '新西兰经季调房屋中位价格')
    if i==202:
        comparison(c,'motor_oil_pack_price',57.99,30,'currency','57.99美元','30美元',currency='USD');c['measurements'][-1]['qualifier']='approximate'
        r=add(i,'coverage_update',actor,'limits_purchases',related=['Kirkland Signature','美孚1号'],scope='每账户每周购买限制',gap='RC1缺少零售商限购动作；不将限购直接解释为需求下滑。')
        for name,val,raw in [('purchase_limit',2,'2件'),('mobil_purchase_limit',5,'5件')]:measurement(r,name,val,'count',raw,value_type='count')
        measurement(r,'mobil_pack_price',43.99,'currency','43.99美元',currency='USD')
    else:
        for period in ['mom','yoy']:measurement(c,'median_house_price_'+period,-1.3,'percent','1.3%',value_type='relative_change',label=period)
        r=add(i,'order_measurement',actor,'declines','demand:decrease',scope='新西兰全国房屋销售数量与成交周期');stats(r,'house_sales')
for i in [435,484]:
    actor='镍业公司' if i==435 else 'Nickel Industries';plant='Excelsior' if i==435 else 'Excelsior Nickel Cobalt'
    c=add(i,'production_plan',actor,'suspends_ramp','production:unknown',quote=segment(i,'镍业公司因缺水' if i==435 else '由于供水不足'),related=[plant],scope='Excelsior暂停产能爬坡')
    c=add(i,'utilization_measurement',actor,'operates_below_capacity','capacity_utilization:unknown',quote=segment(i,'这家悉尼上市公司' if i==435 else '在供水约束'),related=[plant],scope='Excelsior缺水期间产能利用率',status='planned',condition='供水约束持续期间')
    measurement(c,'capacity_utilization',30,'percent','30%',value_type='level')
    c=add(i,'production_plan','IMIP','may_reduce_output','production:decrease',quote=segment(i,'本月早些时候' if i==435 else '印度尼西亚莫罗瓦利工业园'),status='planned',condition='如果无法找到新的水源',scope='IMIP缺水时产量下降30%至40%')
    measurement(c,'conditional_output_decline_lower',-30,'percent','30%',value_type='relative_change');measurement(c,'conditional_output_decline_upper',-40,'percent','40%',value_type='relative_change')

def paragraph(i,n):return re.split(r'\n\s*\n',body(i))[n].strip()
def para(i,n,sub,actor,verb,fx0='',**opts):
    return add(i,sub,actor,verb,fx0,quote=paragraph(i,n),**opts)

# Long articles: reviewed main actions plus exact-source propagation below.
# Omitted material candidates stay visible in the paragraph coverage audit.
for i,n,sub,actor,verb,fx0,planned in [
 (0,0,'recommendation_publication','高盛','revises_forecast','',True),
 (0,2,'recommendation_publication','CME','publishes_expectations','',True),
 (0,7,'inflation_release','美国劳工统计局','discloses_inflation','inflation:unchanged',False),
 (1,0,'coverage_update','威尔士','plans_meeting','',True),
 (2,0,'coverage_update','欧洲央行','faces_leadership_discussion','',True),
 (2,1,'executive_departure','欧洲央行','may_depart','governance_structure:not_applicable',True),
 (3,0,'recommendation_publication','日本央行','is_expected_to_hike','',True),
 (3,8,'inflation_release','日本','discloses_inflation','inflation:unknown',False),
 (4,2,'coverage_update','甲骨文','confirms_cancellation','',False),
 (4,5,'investment_program','甲骨文','increases_spending','capital_expenditure:increase',False),
 (4,8,'margin_measurement','甲骨文','contracts_margin','profitability:decrease',False),
 (4,10,'layoffs','甲骨文','reduces_workforce','workforce:decrease',True),
 (4,10,'cost_guidance','甲骨文','raises_cost_estimate','cost:increase',True),
 (6,0,'supply_disruption','沙特','suspends_pipeline','supply_availability:decrease',False),
 (6,2,'commodity_inventory_update','延布港','faces_depletion','inventory:decrease',False),
 (6,3,'capacity_measurement','延布港','discloses_storage','capacity:unknown',False),
 (9,1,'commodity_price_measurement','柴油','rises','commodity_pricing:increase',False),
 (10,0,'conflict_outbreak','乌克兰','suffers_attack','operational_risk:increase',False),
 (10,1,'conflict_outbreak','乌克兰国家铁路公司','discloses_attack','operational_risk:increase',False),
 (11,0,'conflict_outbreak','胡塞武装','advances','operational_risk:increase',False),
 (12,0,'narrative_emergence','加元','attracts_attention','narrative_intensity:increase',False),
 (12,1,'fx_measurement','日元','appreciates','fx_rate:increase',False),
 (13,0,'coverage_update','伊朗','postpones_talks','',False),
 (15,0,'recommendation_publication','路透社','publishes_survey','',True),
 (16,0,'investment_program','东方汇理','buys_bonds','capital_expenditure:unknown',False),
 (17,0,'coverage_update','美国','faces_debt_ceiling','',True),
 (19,0,'recommendation_publication','国际清算银行','warns','narrative_sentiment:decrease',False),
 (20,1,'recommendation_publication','晨星','forecasts','',True),
 (22,0,'sentiment_report','美股','faces_concern','narrative_sentiment:decrease',False),
 (23,0,'price_measurement','美国国债','rises_in_yield','pricing:unknown',False),
 (221,0,'sentiment_report','特朗普','defends_ai','narrative_sentiment:increase',False),
 (282,0,'recommendation_publication','CME','publishes_expectations','',True),
 (367,0,'coverage_update','Nick Timiraos','assesses_policy_conflict','',True),
 (412,0,'legal_judgment','美国最高法院','blocks','legal_risk:unknown',False),
 (412,7,'legal_judgment','美国第一巡回上诉法院','blocks','legal_risk:unknown',False),
 (453,1,'sentiment_report','Anthropic','urges_caution','narrative_sentiment:decrease',False),
 (453,26,'narrative_emergence','AI','attracts_warnings','narrative_intensity:increase',False),
 (453,27,'technology_failure','OpenAI','breaches_platforms','technology_capability:unknown',False),
 (461,1,'commodity_inventory_update','美国战略石油储备','depletes','inventory:decrease',False),
 (461,2,'sentiment_report','雪佛龙','warns','narrative_sentiment:decrease',False),
 (461,4,'commodity_price_measurement','柴油','rises','commodity_pricing:increase',False),
 (484,11,'industry_demand_update','印度尼西亚镍矿商协会','discloses_decline','demand:decrease',False),
 (484,14,'production_measurement','PT Bumi Mineral Sulawesi','cuts_production','production:decrease',False),
 (484,14,'layoffs','PT Bumi Mineral Sulawesi','furloughs','workforce:decrease',True),
 (484,19,'quota_setting','印度尼西亚能源与矿产资源部','sets_quota','trade_barriers:unknown',False),
]:
    c=para(i,n,sub,actor,verb,fx0,status='planned' if planned else 'reported',stage='market_expectation' if planned and sub=='recommendation_publication' else None,partial=True)
    if i==3 and n==0:c['gap']='市场预期的主体是未具名交易者，不能作为日本央行承诺；候选待研究主体消歧。'
    if i==23:c['gap']='RC1没有债券收益率测量通道；pricing不可把收益率当债券价格。';c['effects']=[]
    if sub in ['recommendation_publication','cost_guidance','inflation_release','commodity_inventory_update','capacity_measurement','layoffs','quota_setting']:stats(c,{'cost_guidance':'restructuring_cost','inflation_release':'inflation','layoffs':'workforce','quota_setting':'nickel_production_quota'}.get(sub,'source_'+sub))

# Digest entries are annotated as source-local clauses (no cross-document evidence).
DIGEST_RULES='''
铠侠|listing|considers_listing|market_structure:not_applicable|planned
微软|governance_policy|adopts|governance_structure:not_applicable|reported
广汽集团|acquisition|plans_acquisition|organizational_structure:not_applicable|planned
香山股份|acquisition|plans_acquisition|organizational_structure:not_applicable|planned
华之杰|acquisition|plans_acquisition|organizational_structure:not_applicable|planned
长川科技|listing|plans_listing|market_structure:not_applicable|planned
奥瑞德|equity_issuance|plans_financing|liquidity:unknown,equity_share_count:unknown|planned
润泽科技|credit_facility|seeks_facility|liquidity:unknown,debt:unknown|planned
行云科技|order_measurement|holds_orders|demand:unknown|reported
闽东电力|earnings_guidance|has_no_operating_revenue|revenue:unknown|planned
众泰汽车|facility_restart|restarts|production:increase|ongoing
粤芯股份|listing|schedules_ipo|market_structure:not_applicable|planned
天域半导体|share_buyback|plans_buyback|capital_distribution:unknown|planned
云知声|product_launch|launches|product_portfolio:not_applicable|reported
博泰车联|order_contract|wins_design|demand:increase|reported
远见控股|earnings_guidance|forecasts_loss|profitability:unknown|planned
大唐新能源|production_measurement|declines|production:decrease|reported
思特威|research_program|develops|research_resources:unknown|ongoing
国光股份|earnings_guidance|denies_material_effect|profitability:unchanged|reported
华能蒙电|capacity_plan|plans_commissioning|capacity:increase|planned
威迈斯|partnership_agreement|partners|strategic_relationship:not_applicable|reported
中船防务|order_measurement|holds_orders|demand:unknown|reported
杉杉股份|cost_guidance|forecasts_lower_rate|cost:decrease|planned
飞荣达|order_measurement|delivers|demand:unknown|ongoing
精锻科技|production_measurement|ships|production:unknown|reported
飞凯材料|capacity_plan|plans_construction|capacity:increase|planned
协创数据|coverage_update|denies_integration||reported
芯碁微装|supplier_onboarding|plans_validation|strategic_relationship:not_applicable|planned
河南亚新钢铁|facility_suspension|suspends|production:decrease,capacity:decrease|ongoing
E3 Lithium|supply_contract|signs_nonbinding_mou|strategic_relationship:not_applicable|planned
美国农业部|production_measurement|discloses_crop|production:unknown|reported
Bayan Resources|supply_disruption|declares_force_majeure|supply_availability:decrease|reported
国家粮食和物资储备数据中心|commodity_supply_update|forecasts_arrivals|supply_availability:unknown|planned
AgRural|production_measurement|discloses_planting|production:increase|reported
隆众资讯|industry_inventory_update|discloses_decline|inventory:decrease|reported
周大福|debt_issuance|plans_issuance|debt:unknown,liquidity:unknown|planned
顺丰控股|debt_issuance|plans_issuance|debt:unknown,liquidity:unknown|planned
智谱|equity_issuance|raises_financing|liquidity:unknown,equity_share_count:unknown|reported
青岛国信发展|debt_issuance|issues_debt|debt:unknown,liquidity:unknown|completed
苹果|product_launch|launches|product_portfolio:not_applicable|reported
豆包手机助手|product_launch|launches|product_portfolio:not_applicable|reported
Anthropic|product_launch|launches|product_portfolio:not_applicable|reported
谷歌|technology_milestone|enables|technology_capability:increase|reported
欧盟|coverage_update|proposes||planned
OpenAI|sentiment_report|supports_caution|narrative_sentiment:decrease|reported
证监会|rule_adoption|adopts|regulatory_burden:unknown|reported
商务部|coverage_update|plans_implementation||planned
工信部|coverage_update|sets_priorities||planned
央行|liquidity_operation|plans_operation|liquidity:unknown|planned
广州市|coverage_update|sets_priorities||planned
高盛|recommendation_publication|publishes_research||planned
小摩|recommendation_publication|publishes_research||planned
瑞银|recommendation_publication|publishes_research||planned
巴克莱|recommendation_publication|publishes_research||planned
法巴银行|recommendation_publication|publishes_research||planned
德意志银行|recommendation_publication|publishes_research||planned
中金|recommendation_publication|publishes_research||planned
中信建投|recommendation_publication|publishes_research|narrative_sentiment:increase|planned
华泰证券|recommendation_publication|publishes_research||planned
东方金诚|recommendation_publication|publishes_research||planned
天风证券|recommendation_publication|warns|narrative_sentiment:decrease|planned
中信证券|recommendation_publication|publishes_research||planned
浙商证券|recommendation_publication|publishes_research|narrative_sentiment:increase|planned
'''
DIGEST_AUDIT=[]
for i in [48,199,216,226,228,229,239,269,279,289,450,523,591,624]:
    text=body(i)
    chunks=list(re.finditer(r'(?:^|[\n ])\d+[.、](?!\d)[ \t]*(.*?)(?=(?:[\n ]\d+[.、](?!\d))|\Z)',text,re.S))
    for chunk in chunks:
        q=re.split(r'\n\s*(?:风险预警|今日重点关注)\s*\n',chunk[1])[0].strip();done=False
        # Headlines about a regulatory plan are not product launches simply
        # because a corporate name occurs in the same summary.
        for line in DIGEST_RULES.strip().splitlines():
            actor,sub,verb,fx0,status=line.split('|')
            if actor not in q:continue
            if actor in ['苹果','Anthropic'] and not any(w in q for w in ['推出','发布产品','接受三星']):continue
            if actor=='央行' and '逆回购' not in q:continue
            if actor=='美国农业部' and '出口检验' in q:sub='commodity_supply_update';fx0='supply_availability:unknown'
            if actor=='苹果' and '接受三星' in q:sub='price_contract';verb='accepts_prices';fx0='pricing:unknown'
            c=add(i,sub,actor,verb,fx0,quote=q,status=status,partial=True)
            if sub=='recommendation_publication':c['stage']='market_expectation'
            stats(c,{'debt_issuance':'financing_amount','equity_issuance':'financing_amount','credit_facility':'credit_limit','share_buyback':'buyback_authorization','acquisition':'acquisition_value','order_measurement':'order_backlog','production_measurement':'production','commodity_supply_update':'commodity_supply','industry_inventory_update':'inventory','earnings_guidance':'earnings_guidance'}.get(sub,'source_'+sub))
            done=True;break
        DIGEST_AUDIT.append(dict(source_index=i,quote=q,status='extracted' if done else 'requires_review',reason=None if done else '汇总条目未强配到错误taxonomy；待补充原子标注/契约适配。'))

from jin10_v2_review import apply_review
apply_review(globals())

# Propagate only EXACT text already semantically annotated in this rerun. This
# creates a new source event, never copies later source facts into an early flash.
from copy import deepcopy
seed=list(C)
for i,row in enumerate(ROWS):
    if len(body(i))<700:continue
    for c in seed:
        if c['source_index']==i or len(c['quote'])<25 or c['quote'] not in body(i):continue
        if c['actor'] not in body(i):continue
        if any(x['source_index']==i and x['subtype']==c['subtype'] and x['quote']==c['quote'] for x in C):continue
        if not all(n in body(i) for n,_ in c['participants']):continue
        new=deepcopy(c);new['source_index']=i;new['partial']=True
        # This exact, already reviewed source assertion is repeated verbatim.
        # Its scope/actor/object/type are unchanged; only the report is new.
        if not c['group']:
            import hashlib
            tag='verbatim_reviewed_'+hashlib.sha256((c['actor']+'|'+c['subtype']+'|'+c['verb']+'|'+c['scope']+'|'+c['quote']).encode()).hexdigest()[:20]
            c['group']=tag;new['group']=tag
        C.append(new)

# Primary named-person statements cannot satisfy RC1's nonempty resolved actor
# contract. Preserve candidates verbatim rather than inventing organization IDs.
PERSONAL=[26,37,39,73,74,84,85,86,90,102,107,110,111,115,120,121,128,149,151,174,177,178,183,185,186,203,206,227,237,240,244,261,327,347,366,449,465,526,594,604,643,644,645,647,652]
for i in PERSONAL:
    if any(c['source_index']==i for c in C):continue
    t=body(i)
    names=[x for x in ['特朗普','华纳','万斯','伯纳姆','约翰逊','卡尼','杰弗瑞斯','图恩','马克·凯利','舒默','麦康奈尔','纽森','奥巴马','罗德里格斯','李炯日','马克龙'] if x in t]
    if not names:
        DISPOSITIONS[i]=dict(kind='unresolved_actor',reason='讲话者为具职衔自然人；RC1没有person实体，不能替换为国家。')
        GAPS.append(dict(source_index=i,kind='unresolved_actor',quote=t,reason=DISPOSITIONS[i]['reason']));continue
    actor=names[0];sub='sentiment_report' if any(w in t for w in ['骗局','灾难','担忧']) else 'coverage_update'
    c=add(i,sub,actor,'states',quote=t,related=names[1:],gap='自然人主体无法满足RC1 action.identity.actor_entity_ids非空要求；候选进入隔离审计，不制造国家实体。')
    if sub=='sentiment_report':c['effects']=[ef('narrative_sentiment','increase' if '骗局' in t and '人工智能' in t else 'decrease')]
    if i in [102,244,121,227,186,526]:c.update(status='planned',certainty='possible',stage='policymaker_guidance',condition='原文所述选举或参选前提')

# Source-local candidate identity keys do not depend on emission order.
seen=set();unique=[]
for c in C:
    key=(c['source_index'],c['subtype'],c['actor'],c['verb'],c['scope'],c['quote'])
    if key not in seen:unique.append(c);seen.add(key)
C[:]=unique

from jin10_v2_human_repair import apply as apply_human_repair
apply_human_repair(globals())
from jin10_v2_final_review import apply as apply_final_review
apply_final_review(globals())
from jin10_v2_long_review import apply as apply_long_review
apply_long_review(globals())
from jin10_v2_digest_review import apply as apply_digest_review
apply_digest_review(globals())
