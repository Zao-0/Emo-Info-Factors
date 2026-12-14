"""Explicit ontology-to-storage event projection, used for contract regression.

Caller supplies the containing extraction header and storage document mapping.
This is a deterministic representation adapter, not news extraction.
"""
from copy import deepcopy


def project_event(event, effects, evidence):
    by_id={e['evidence_id']:e for e in evidence}
    def scope(s):
        return {'entity_ids':s['entity_ids'],'products':s['products'],'geographies':s['regions'],'business_unit_ids':s['business_units'],
            'business_segments':s['segments'],'description':s['metric_basis']+'; '+s['period']}
    def prov(p):
        result={'source_type':p['source_type']}
        if p['source_type']=='enriched':
            result['external_sources']=[{'source_id':by_id[eid]['outlet_id'],'reference':by_id[eid]['source_reference'],
                'source_version':by_id[eid]['source_version'],'known_from':by_id[eid]['known_from'],'retrieved_at':by_id[eid]['available_at']} for eid in p['evidence_ids']]
        else:result['evidence_ids']=p['evidence_ids']
        if p['source_type']=='inferred':result.update(method=p['rule_id'],rule_id=p['rule_id'],assumptions=p['assumptions'],dependency_record_ids=p['dependency_record_ids'])
        if p['source_type']=='derived':result['derivation']=deepcopy(p['derivation'])
        return result
    observed={'source_type':'observed','evidence_ids':event['evidence_ids']}
    measures=[]
    for m in event['measurements']:
        projected={'measurement_id':m['measurement_id'],'metric':m['metric'],'measurement':{'status':'present','value':m['value']},'unit':m['unit'],
            'value_type':m['value_type'],'period':m.get('period',{'kind':'unspecified','label':m['scope']['period']}),'scope':scope(m['scope']),'provenance':prov(m['provenance'])}
        if 'reference_period_type' in m:projected['reference_period_type']=m['reference_period_type']
        if 'comparisons' in m:
            projected['comparisons']=deepcopy(m['comparisons'])
            for c in projected['comparisons']:c['reference']['provenance']=prov(c['reference']['provenance'])
        measures.append(projected)
    projected_effects=[]
    for e in effects:
        effect={k:deepcopy(v) for k,v in e.items() if k not in ['record_id','known_from','available_at','event_id']}
        effect['scope']=scope(e['scope']);effect['provenance']=prov(e['provenance'])
        for component in effect['components']:component['scope']=scope(component['scope'])
        projected_effects.append(effect)
    evd=[]
    used=set(event['evidence_ids'])
    def collect(node):
        if isinstance(node,dict):
            used.update(node.get('evidence_ids',[]))
            for v in node.values():collect(v)
        elif isinstance(node,list):
            for v in node:collect(v)
    collect(event['measurements']);collect(effects)
    for e in evidence:
        if e['evidence_id'] not in used:continue
        evd.append({'evidence_id':e['evidence_id'],'document':{'document_id':e['document_id'],'record_id':'rec_raw_'+e['document_id'][4:]},
            'source_role':'supplied_document' if e['source_role']=='supplied_document' and e['document_id']==event['document_id'] else 'external_document',
            'known_from':e['known_from'],'locator':{'kind':'document','reference':e['source_reference']},'quote':e['text'],'content_sha256':e['content_sha256']})
    result={'event_id':event['event_id'],'economic_action_id':event['economic_action_id'],'taxonomy':{**event['taxonomy'],'provenance':observed},
        'participants':[{'role':role,'mention':eid,'resolution_status':'resolved','entity_id':eid,'provenance':observed} for role,field in [('subject','actor_entity_ids'),('object','object_entity_ids'),('related','related_entity_ids')] for eid in event[field]],
        'scope':scope(event['scope']),'action':{'verb':'reports','description':event['statement'],'provenance':observed},
        'driver_ids':event['driver_ids'],'industry_ids':event['industry_ids'],
        'event_status':{'assertion_type':{'reported_fact':'fact'}.get(event['assertion_status'],event['assertion_status']),
            'status':'planned' if event['state'] in ['planned','expected'] else 'reported','certainty':'possible' if event['state']=='conditional' else 'confirmed','conditional':event['state']=='conditional','provenance':observed},
        'time':{'valid_from':None,'valid_to':None,'known_from':event['known_from'],'available_at':event['available_at']},
        'lifecycle':{'stage':event['lifecycle_stage'],'status':'active','provenance':observed},'quantitative_evidence':measures,
        'semantic_channels':projected_effects,'evidence':evd,'interpretations':[],'conditions':[{'text':event['statement'],'provenance':observed}] if event['state']=='conditional' else []}
    if 'review_trigger' in event:result['review_trigger']=event['review_trigger']
    return result
