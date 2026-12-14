"""Explicitly reviewed, source-pinned identities for the January 1 smoke cohort."""
from cls_event_batch import BASE,load,save,sources
from cls_candidate_helpers import part
import re

def update():
    path=BASE/'support/cross_batch_reviews.json';reviews=load(path)
    rows={}
    for folder in sorted((BASE/'work').glob('cls_*')):
        if re.fullmatch(r'cls_\d{8}_\d{5}',folder.name) and (folder/'receipt.json').exists():
            rows.update({r['document_id']:r for r in load(folder/'structured_event.json')})
    raw={r['document_id']:r for r in sources('20260101')}
    def member(doc,sub,actor=None,contains=None,**extra):
        doc='doc_cls_detail_'+str(doc)
        es=[e for e in rows[doc]['events'] if e['taxonomy']['event_subtype']==sub and (actor is None or any(p['mention']==actor and p['role']=='subject' for p in e['participants'])) and (contains is None or contains in e['action']['description'])]
        assert len(es)==1,(doc,sub,len(es))
        return dict(document_id=doc,content_hash=raw[doc]['content_hash']['value'],event_id=es[0]['event_id'],**extra)
    additions=[
      dict(group='zhangzhou_phase1_commercial_operation_20260101',reason='四篇描述同一2号机组商业运行使漳州一期全面投产的里程碑。以原文明示项目“漳州核电”为运营节点主体，披露控股公司则保留为related，不把项目冒充独立法人。每篇数量及预测独立保留，不向摘要回填机组、供电或考核时长。',scope={'description':'漳州核电华龙一号一期全面建成投入商业运行'},members=[
        member(2245964,'factory_opening',participants=[part('漳州核电','business_unit'),part('华龙一号','technology','related')],channel_entity_overrides={'capacity':'漳州核电','production':'漳州核电'}),
        member(2246176,'factory_opening',participants=[part('漳州核电','business_unit'),part('中国核电','organization','related'),part('华龙一号','technology','related')],channel_entity_overrides={'capacity':'漳州核电','production':'漳州核电'}),
        member(2246190,'factory_opening',participants=[part('漳州核电','business_unit'),part('华龙一号','technology','related')],channel_entity_overrides={'capacity':'漳州核电','production':'漳州核电'}),
        member(2246202,'factory_opening',participants=[part('漳州核电','business_unit'),part('华龙一号','technology','related')],channel_entity_overrides={'capacity':'漳州核电','production':'漳州核电'})]),
      dict(group='turkey_chinese_ordinary_passport_visa_20260102',reason='五篇转述同一12月31日土耳其总统令、同一中国普通护照适用对象；后文搜索增长是独立动作，不并入免签动作。只披露免签的报道不回填其他来源的生效日或停留天数。持证人群无RC1实体类型，保留未解析而不伪装为地区。',scope={'description':'2025年12月31日土耳其总统令对持中国普通护照公民实行免签入境'},members=[member(2245968,'rule_adoption'),member(2246007,'rule_adoption'),member(2246016,'rule_adoption'),member(2246067,'rule_adoption'),member(2246114,'rule_adoption',participants=[part('土耳其','government'),part('中国普通护照公民',None,'object')])]),
      dict(group='xiaomi_year_end_vehicle_sales_202512',reason='同日短讯与晚间行业长文重复小米2025年12月交付超5万辆；晚文补全年销量/目标，均属年末经营数据披露。各数字及月份/全年期间留在各自原文事件，不回填短讯。',scope={'description':'小米汽车2025年末交付与销量成绩披露，月份及全年口径分别保留'},members=[member(2246037,'sales_measurement'),member(2246201,'sales_measurement','小米汽车')]),
      dict(group='im_motors_2025_vehicle_sales',reason='两文均披露智己2025年销量81017辆创新高，晚文补月度里程碑；晚文的首次月度盈利是另一个利润动作。',scope={'description':'智己汽车2025年销量及年末月度销量进展'},members=[member(2246047,'sales_measurement'),member(2246201,'sales_measurement','智己汽车')]),
      dict(group='voyah_2025_vehicle_deliveries',reason='两文全年交付150169辆、同比87%完全一致，晚文增加12月口径；单位和期间保留，不把月交付再计入全年总量。',scope={'description':'岚图汽车2025年末交付数据披露，全年与12月口径分别保留'},members=[member(2246053,'sales_measurement'),member(2246201,'sales_measurement','岚图汽车')]),
      dict(group='three_gorges_navigation_2025_activity_release',reason='三文均引用长江三峡通航管理局相同2025年14415闸次、1.73亿吨、8.66%及子项统计。统一原文明示披露主体为政府管理局，运营设施单列业务节点；早文特有民生物资吨数不补进后文。',scope={'description':'长江三峡通航管理局披露2025年三峡枢纽通航量统计'},members=[
        member(2246029,'activity_release',participants=[part('长江三峡通航管理局','government'),part('三峡枢纽','business_unit','object')],channel_entity_overrides={'macro_activity':'三峡枢纽'}),
        member(2246094,'activity_release',participants=[part('长江三峡通航管理局','government'),part('三峡枢纽','business_unit','object')],channel_entity_overrides={'macro_activity':'三峡枢纽'}),
        member(2246146,'activity_release',participants=[part('长江三峡通航管理局','government'),part('三峡枢纽','business_unit','object')],channel_entity_overrides={'macro_activity':'三峡枢纽'})]),
      dict(group='leapmotor_2025_year_end_deliveries',reason='早讯和长文均为零跑同次年末交付披露，12月60423、全年596555一致；同比百分比精度不同照原文保留，次年百万目标另为指引动作。',scope={'description':'零跑汽车2025年末月度及全年交付披露'},members=[member(2246038,'sales_measurement'),member(2246180,'sales_measurement','零跑汽车')]),
      dict(group='li_auto_2025_year_end_deliveries',reason='两文12月44246及历史累计1540215完全一致，是同次交付披露；长文新增季度、全年及同比降幅不得写回早讯。',scope={'description':'理想汽车2025年末交付数据披露，季度、全年和累计口径分别保留'},members=[member(2246046,'sales_measurement'),member(2246180,'sales_measurement','理想汽车')]),
      dict(group='xpeng_2025_year_end_deliveries',reason='小鹏两文12月37508、全年429445对应同次年末交付，全年同比126%与125.94%为不同报告精度原样保留，季度未达指引只属于长文。',scope={'description':'小鹏汽车2025年末交付数据披露'},members=[member(2246142,'sales_measurement'),member(2246180,'sales_measurement','小鹏汽车')]),
      dict(group='nio_2025_year_end_deliveries',reason='两文蔚来12月48135、全年326028相同，54.6%/54.59%与46.9%/46.88%精度不同照各来源保存；长文品牌分项不反填。',scope={'description':'蔚来汽车2025年末交付数据披露，品牌和期间分项分别保留'},members=[member(2246143,'sales_measurement'),member(2246180,'sales_measurement','蔚来汽车')]),
      dict(group='zeekr_2025_year_end_deliveries',reason='三文同一极氪12月30267及2025年末交付，短讯下界超22.4万和品牌长文224133并存不互换。早讯在原文中也明确出现简称“极氪”，采用这个共同字面主体，保留9X子车型为独立数量事件。',scope={'description':'极氪2025年末品牌整体交付数据披露'},members=[member(2246134,'sales_measurement',participants=[part('极氪')],channel_entity_overrides={'demand':'极氪'}),member(2246186,'sales_measurement','极氪',contains='30267'),member(2246201,'sales_measurement','极氪')]),
      dict(group='geely_2026_vehicle_sales_target',reason='董事会快讯及行业长文均披露吉利2026年345万辆总目标和极氪30万、领克40万品牌目标；首讯独有吉利品牌275万、新能源222万不加到长文，不与2025实绩合并。',scope={'description':'吉利汽车董事会2026年销量目标与品牌、新能源子项'},members=[member(2246169,'demand_guidance'),member(2246201,'demand_guidance','吉利汽车')]),
      dict(group='berkshire_buffett_ceo_departure_20251231',reason='五篇均为巴菲特12月31日卸任CEO但继续担任董事长；各篇原文均出现机构共同字面简称“伯克希尔”，依同一人物、职务、日期将简称归一。阿贝尔继任另为任命动作，不并入离任。',scope={'description':'伯克希尔沃伦·巴菲特2025年12月31日卸任CEO并继续任董事长'},members=[member(doc,'executive_departure',participants=[part('伯克希尔'),part('沃伦·巴菲特',None,'related')],channel_entity_overrides={'governance_structure':'伯克希尔'}) for doc in [2246003,2246007,2246008,2246016,2246133]])]
    for label,contract in [('copper','LME期铜'),('tin','LME期锡'),('aluminium','LME期铝')]:
        additions.append(dict(group='lme_'+label+'_2025_year_end_price',reason='02:24收盘报价与06:30摘要复述同一'+contract+'2025年末年度表现；早讯保留源内日线变化/结算水平，摘要只有年度涨幅，不能回填日线数字，也不能推迟最初来源时点。',scope={'description':contract+'2025年末价格与年度累计表现披露'},members=[member(2245970,'commodity_price_measurement',contract),member(2246007,'commodity_price_measurement',contract)]))
    bykey={x['group']:x for x in additions};existing={x['group'] for x in reviews}
    reviews=[bykey.get(x['group'],x) for x in reviews]+[x for x in additions if x['group'] not in existing]
    save(path,reviews)
    print('Explicit source-pinned review groups:',len(reviews))

if __name__=='__main__':update()
