"""Six manually reviewed Goldman source assertions; not a text classifier."""
from cls_candidate_helpers import emit

def apply(annotations):
    recommendations={'reports_china_equity_overweight_recommendation','recommends_china_overweight','publishes_china_overweight_forecast'}
    for a in annotations:
        for e in a['events']:
            if e['verb'] in recommendations:
                assert any(p['mention']=='高盛' and p['role']=='subject' for p in e['participants'])
                e['subtype']='recommendation_publication'
                e['status']='reported'
                e['channel_decisions']=[emit('narrative_sentiment','increase','中国','具名机构明确建议高配中国股票，表示机构配置观点；非实际资金流入或已实现回报。',state='expected')]
            elif e['verb']=='raises_tsmc_target_price':
                assert any(p['mention']=='高盛' and p['role']=='subject' for p in e['participants'])
                e['subtype']='target_price_revision'
                e['channel_decisions']=[emit('valuation','increase','台积电','机构明确上调目标价格35%，表示估值观点上调，非股价上涨或已实现盈利。',state='expected')]
