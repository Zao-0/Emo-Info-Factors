"""Permanent synthetic finalization cases; no financial claims about real entities."""
from copy import deepcopy
from .examples import Case, scope, provenance, T


def build():
    c=Case('comparisons_and_surprise','Observed CPI decrease and enriched-consensus upside surprise coexist; revenue YoY is not an expectation surprise')
    e=c.event('cpi','macro_release','inflation_release','CPI实际3.2%，前值3.4%；外部一致预期3.0%。')
    actual=c.measurement(e,'cpi_actual','inflation_rate',3.2,value_type='level')
    prior=c.measurement(e,'cpi_prior','inflation_rate',3.4,value_type='level')
    consensus=c.measurement(e,'cpi_consensus','inflation_rate',3.0,value_type='level')
    for m,month in [(actual,'2024-03'),(prior,'2024-02'),(consensus,'2024-03')]:
        m['period']={'kind':'instant','start':{'precision':'month','value':month}}
    ev=c.evidence('consensus','Synthetic consensus vintage: CPI forecast 3.0%.',at='2024-04-01T08:00:00Z',outlet='synthetic_database')
    ev['source_role']='external_source'
    consensus['evidence_ids']=[ev['evidence_id']]
    consensus['provenance']={**provenance(consensus['evidence_ids']),'source_type':'enriched'}
    for key,reference,comparison_type in [('prior',prior,'prior_period'),('consensus',consensus,'consensus')]:
        change=c.measurement(e,'cpi_'+key+'_difference','inflation_rate_change',actual['value']-reference['value'],'percentage_point','absolute_change')
        change['provenance']={**provenance(list(dict.fromkeys(actual['evidence_ids']+reference['evidence_ids']))),'source_type':'derived',
            'derivation':{'operation':'subtract','input_measurement_ids':[actual['measurement_id'],reference['measurement_id']],'method_version':'arithmetic-v1'}}
        change['evidence_ids']=change['provenance']['evidence_ids']
        actual.setdefault('comparisons',[]).append({'comparison_type':comparison_type,
            'reference':{'measurement_id':reference['measurement_id'],'value':reference['value'],'unit':reference['unit'],'period':reference['period'],'provenance':deepcopy(reference['provenance'])},
            'difference':{'measurement_id':change['measurement_id'],'value':change['value'],'unit':change['unit'],'difference_type':'absolute'}})
        if key=='prior':c.effect(e,'cpi_prior','inflation','decrease',change)
    e=c.event('revenue_yoy','revenue_update','revenue_measurement','本期收入同比增长3%，原文未给出前期绝对收入或一致预期。')
    c.measurement(e,'revenue_yoy','revenue',3)
    c.effect(e,'revenue_yoy','revenue','increase',e['measurements'][0])
    # The original relative change needs a comparison kind, but no invented baseline level.
    e['measurements'][0]['reference_period_type']='prior_year_same_period'
    c.finish()

    c=Case('narrative_tone_and_intensity','Tone and attention are separate economic information axes')
    e=c.event('tone','narrative_update','sentiment_report','关于公司经营前景的评论比上期更乐观；未做证券回报预测。')
    c.effect(e,'tone','narrative_sentiment','increase')
    e=c.event('attention','narrative_update','coverage_update','同口径去重讨论数较上期下降，语气未评价。')
    c.effect(e,'attention','narrative_intensity','decrease')
    c.finish()

    c=Case('analyst_research_actions','Formal rating, valuation and research actions retain categorical and scalar distinctions')
    c.entity('analyst','示例研究机构',entity_type='organization')
    for sub in ['rating_initiation','rating_upgrade','rating_downgrade']:
        e=c.event(sub,'analyst_rating_action',sub,'研究机构正式执行'+sub+'；不自动生成市场叙事方向。',actor='ent_analyst',objects=['ent_company'])
        m=c.measurement(e,sub,'analyst_rating','Hold -> Buy' if sub=='rating_upgrade' else sub,'category','categorical')
        c.effect(e,sub,'research_rating',{'rating_initiation':'unknown','rating_upgrade':'increase','rating_downgrade':'decrease'}[sub],m,role='context')
    for sub,metric,channel in [('target_price_revision','target_price_change','valuation'),('earnings_estimate_revision','earnings_estimate','profitability'),('revenue_estimate_revision','revenue','revenue')]:
        e=c.event(sub,'analyst_estimate_action',sub,'研究机构将指定预测同比口径下调5%；为分析师预测，不是公司已实现业绩。',actor='ent_analyst',objects=['ent_company'],state='expected',sc=scope(basis=sub))
        m=c.measurement(e,sub,metric,-5)
        c.effect(e,sub,channel,'decrease',m)
    for sub in ['industry_outlook_revision','recommendation_publication']:
        e=c.event(sub,'research_publication',sub,'研究机构发布更乐观的行业展望/经济研究建议。',actor='ent_analyst',objects=['ent_company'])
        c.effect(e,sub,'narrative_sentiment','increase')
    c.finish()

    c=Case('credit_and_exchange_status','Formal credit and exchange designations are actions; category is not negative sentiment')
    c.entity('rating_agency','示例评级机构',entity_type='organization')
    c.entity('exchange','示例交易所',entity_type='organization')
    for sub in ['credit_rating_initial','credit_rating_upgrade','credit_rating_downgrade','credit_outlook_revision','credit_watch_placement','credit_watch_removal']:
        e=c.event(sub,'credit_rating_action',sub,'评级机构正式执行'+sub+'；按源评级刻度解释风险。',actor='ent_rating_agency',objects=['ent_company'])
        m=c.measurement(e,sub,'credit_rating',sub,'category','categorical')
        if sub in ['credit_rating_upgrade','credit_rating_downgrade']:
            c.effect(e,sub+'_risk','credit_risk','decrease' if sub.endswith('upgrade') else 'increase',m,role='context',inferred='map_credit_rating_action__credit_risk',assumptions=['明确评级刻度：较高评级对应较低信用风险；不映射证券收益'])
        else:c.effect(e,sub,'credit_risk','unknown',m,role='context')
    for sub in ['st_designation','st_removal','star_st_designation','star_st_removal','risk_warning_designation','risk_warning_removal']:
        e=c.event(sub,'market_status_action',sub,'交易所正式执行证券风险警示类别变更：'+sub,actor='ent_exchange',objects=['ent_company'])
        m=c.measurement(e,sub,'exchange_risk_status',sub,'category','categorical')
        c.effect(e,sub,'market_structure','not_applicable',m,role='context')
    c.finish()

    c=Case('esg_review_evidence_gates','Routine review, allegation, violation and remediation have different evidence gates')
    for key,sub,trigger,channel,direction in [
        ('routine','routine_supplier_review','routine_policy','strategic_relationship','not_applicable'),
        ('allegation_review','allegation_triggered_investigation','concrete_allegation','supplier_risk','increase'),
        ('violation','confirmed_supplier_violation','confirmed_violation','supplier_risk','increase')]:
        e=c.event(key,'investigation_action',sub,{'routine':'按年度政策开展供应商常规ESG审查，无具体违规指控。','allegation_review':'具名污染违规指控触发客户调查，交付合同可能受影响。','violation':'源确认供应商违反排污约定，交付受限。'}[key])
        e['review_trigger']=trigger
        c.effect(e,key,channel,direction,inferred='map_investigation_action__'+channel if direction=='increase' else None)
    e=c.event('remediation','remediation_action','remediation_completion','经复核整改已完成，原合规风险得到缓解。')
    e['review_trigger']='remediation';c.effect(e,'remediation','legal_risk','decrease')
    c.finish(episode=True)

    c=Case('object_and_participant_links','Government sanction targets and both acquisition participants can link directly')
    c.entity('government','示例政府',entity_type='government')
    e=c.event('sanction','trade_action','sanction_imposition','政府对示例公司实施具名制裁。',actor='ent_government',objects=['ent_company'])
    c.link(e,'sanction','direct_entity')
    e=c.event('acquisition','ma_action','acquisition','收购方收购示例公司。',actor='ent_government',objects=['ent_company'])
    c.link(e,'acquisition_target','direct_entity')
    e=c.event('acquisition_buyer','ma_action','acquisition','示例公司收购政府持有资产。',objects=['ent_government'])
    c.link(e,'acquisition_buyer','direct_entity')
    c.finish()


if __name__=='__main__':build()
