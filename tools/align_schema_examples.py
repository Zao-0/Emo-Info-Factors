"""Upgrade synthetic storage examples to RC1. Never migrates historical datasets."""
try:
    from workspace_paths import workspace_path
except ModuleNotFoundError:
    from _workspace import workspace_path
from copy import deepcopy
import json
from pathlib import Path
from schema_validation.validate import canonical_hash

ROOT=Path(__file__).resolve().parents[1]
VERSION='1.0.0-rc1'


def align():
    manifest=json.loads((workspace_path('examples/manifest.json', root=ROOT)).read_text(encoding='utf-8'))
    data=[(item,json.loads((workspace_path('examples', root=ROOT)/item['path']).read_text(encoding='utf-8'))) for item in manifest['valid']]
    versions={k:VERSION for k in ['vocabulary','event_taxonomy','sources','semantic_channels','economic_directions','relationship_types','linkage_methods','taxonomy_channel_mappings']}
    taxonomy={
        'capacity_change':('operations','capacity_update','capacity_measurement'),
        'revenue_change':('financial_performance','revenue_update','revenue_measurement'),
        'customer_concentration':('commercial','customer_risk_update','concentration_update'),
        'conditional_tightening':('monetary_policy','policy_communication','forward_guidance'),
        'rate_increase':('monetary_policy','rate_action','policy_rate_setting'),
        'supplier_allegation':('esg','controversy_action','environmental_allegation'),
        'customer_investigation':('esg','investigation_action','customer_investigation'),
        'product_launch':('innovation','product_action','product_launch')}
    actions={}; old_cluster=next(r for i,r in data if i['schema']=='event_cluster')
    data=[(i,r) for i,r in data if i['schema']!='event_cluster']
    def add(schema,key,r): data.append(({'schema':schema,'path':f'valid/{schema}.{key}.json'},r))
    for item,r in data:
        if 'registry_versions' in r:r['registry_versions']=deepcopy(versions)
        if item['schema']=='event_asset':
            old=r.pop('link_type');r['linkage_method']={'one_hop_supplier':'relationship_graph','direct_mention':'direct_entity'}.get(old,old)
            r['support_record_ids']=['rec_entity_'+r['target_entity_id'][4:],r['decision']['security']['record_id']]
            r['support_record_ids'] += [e['relationship']['record_id'] for e in r['graph_path']]
            if r['linkage_method']!='relationship_graph':
                for key in ['graph_path','graph_distance','max_graph_distance']:r.pop(key)
        if item['schema']!='structured_event':continue
        for e in r['events']:
            e['taxonomy'].update(zip(['event_family','event_type','event_subtype'],taxonomy[e['taxonomy']['event_subtype']]))
            e['scope']={'description':'Source economic action scope','entity_ids':[p['entity_id'] for p in e['participants'] if p['resolution_status']=='resolved']}
            if e['event_id']=='evt_accelerator':e['scope']['business_unit_ids']=['ent_ascend']
            e['driver_ids']=[];e['industry_ids']=[]
            for n,m in enumerate(e['quantitative_evidence']):m['measurement_id']='msr_'+e['event_id'][4:]+'_'+str(n)
            e['semantic_channels']=[]
            if e['event_id']=='evt_guidance':
                e['semantic_channels']=[{'effect_id':'eff_guidance','channel_id':'monetary_stance','economic_direction':'increase','direction_basis':'rule_inference','direction_evidence_status':'supported',
                    'perspective':'source','entity_id':'ent_central_bank','scope':deepcopy(e['scope']),'state':'conditional','measurement_refs':[],'components':[],
                    'provenance':{'source_type':'inferred','evidence_ids':['evd_guidance'],'method':'Interpret explicit tightening guidance on monetary constraint axis',
                        'rule_id':'map_policy_communication__monetary_stance','assumptions':['Conditional guidance only; no stock return sign or invented rate magnitude']}}]
            if e['taxonomy']['event_type']=='investigation_action':e['review_trigger']='concrete_allegation'
            identity={'actor_entity_ids':sorted(p['entity_id'] for p in e['participants'] if p['role']=='subject' and p['resolution_status']=='resolved'),
                'object_entity_ids':sorted(p['entity_id'] for p in e['participants'] if p['role']=='object' and p['resolution_status']=='resolved'),
                'event_type':e['taxonomy']['event_type'],'event_subtype':e['taxonomy']['event_subtype'],'scope_key':canonical_hash(e['scope']),
                'occurrence_key':'supplier_allegation_2024_04_02' if e['event_id'] in ['evt_esg_allegation','evt_esg_repeat'] else 'source_action:'+e['event_id']}
            fingerprint=canonical_hash(identity);aid='act_'+fingerprint[:24];e['economic_action_id']=aid
            pin={'event_id':e['event_id'],'record_id':r['record_id']}
            if aid not in actions:
                actions[aid]={'schema_version':VERSION,'record_id':'rec_action_'+e['event_id'][4:],'recorded_at':e['time']['available_at'],'registry_versions':deepcopy(versions),
                    'economic_action_id':aid,'identity':identity,'identity_fingerprint':fingerprint,'identity_status':'resolved','identity_explanation':'Resolved source action anchor, actors, objects, mechanism and scope; amounts/outlets excluded.',
                    'events':[],'availability':{k:e['time'][k] for k in ['known_from','available_at']}}
            actions[aid]['events'].append(pin)
    esg_ids=[]
    for aid,a in actions.items():
        add('economic_action',aid,a)
        is_esg=a['identity']['event_type'] in ['controversy_action','investigation_action']
        if is_esg:esg_ids.append(aid)
        members=[{'event':pin,'action_id':aid} for pin in a['events']]
        reports=[]
        for pin in a['events']:
            extraction=next(r for i,r in data if r['record_id']==pin['record_id'])
            raw=next(r for i,r in data if r['record_id']==extraction['source_document']['record_id'])
            reports.append({'report_id':'rpt_'+pin['event_id'][4:],'document':extraction['source_document'],'outlet_id':raw['source'],
                'provenance_root_id':'root_supplier_statement' if is_esg else 'root_'+raw['document_id'][4:],'event_ids':[pin['event_id']],'observed_at':raw['availability']['known_from']})
        cluster=deepcopy(old_cluster)
        suffix='supplier_esg' if a['identity']['event_subtype']=='environmental_allegation' else aid[4:]
        cluster.update({'record_id':'rec_cluster_'+suffix,'recorded_at':a['recorded_at'],'registry_versions':deepcopy(versions),'event_cluster_id':'clu_'+suffix,
            'economic_action_id':aid,'cluster_kind':'same_action','canonical_event':a['events'][0],'members':members,'reports':reports,'availability':a['availability'],
            'first_observed_at':min(x['observed_at'] for x in reports),'last_observed_at':max(x['observed_at'] for x in reports),
            'counts':{'report_count':len(reports),'unique_outlet_count':len({r['outlet_id'] for r in reports}),'provenance_root_count':len({r['provenance_root_id'] for r in reports}),'independent_action_count':1}})
        if not is_esg:cluster.pop('event_episode_id',None)
        add('event_cluster',suffix,cluster)
    episode={'schema_version':VERSION,'record_id':'rec_episode_supplier_esg','recorded_at':old_cluster['recorded_at'],'registry_versions':deepcopy(versions),
        'event_episode_id':'epi_supplier_esg','title':'One allegation and three independent customer investigations','economic_action_ids':esg_ids,'independent_action_count':len(esg_ids),
        'transitions':[],'availability':old_cluster['availability']}
    add('event_episode','supplier_esg',episode)
    for item,r in data:
        if item['schema']=='impact_output':
            for f in r['information_state']:f['lineage_record_ids']=['rec_episode_supplier_esg']
        if item['schema']=='quant_dataset' and r['record_type']=='row':
            for f in r['features']:
                if 'rec_cluster_supplier_esg' in f['lineage_record_ids']:f['lineage_record_ids']=['rec_episode_supplier_esg']
        path=workspace_path('examples', root=ROOT)/item['path'];path.write_text(json.dumps(r,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    manifest['valid']=[i for i,r in data]
    # Invalid fixtures start from RC1 records, so failures test the intended defect.
    def find(rid):return deepcopy(next(r for i,r in data if r['record_id']==rid))
    invalids=[]
    for name,kind,rid,mutate in [
        ('missing_event_id','structured_event','rec_extraction_guidance',lambda r:r['events'][0].pop('event_id')),
        ('invalid_timestamp','raw_news','rec_raw_guidance',lambda r:r.update(published_at_utc='2024-02-30T08:00:00Z')),
        ('future_lifecycle','structured_event','rec_extraction_guidance',lambda r:r['events'][0]['lifecycle'].update(actual_effective_at={'precision':'date','value':'2024-04-03'})),
        ('ambiguous_measurement','structured_event','rec_extraction_decision',lambda r:r['events'][0].update(quantitative_evidence=[{'magnitude':0.0025}])),
        ('invalid_reference','event_asset','rec_link_technology',lambda r:r.update(event='evt_accelerator'))]:
        r=find(rid);mutate(r);path=f'invalid/{name}.json';(workspace_path('examples', root=ROOT)/path).write_text(json.dumps(r,indent=2)+'\n',encoding='utf-8')
        invalids.append({'schema':kind,'path':path,'reason':name})
    manifest['invalid']=invalids
    import hashlib
    for item,r in data:
        if item['schema']=='quant_dataset' and r['record_type']=='manifest':
            r['row_shards'][0]['sha256']=hashlib.sha256((workspace_path('examples/valid/quant_dataset.row.json', root=ROOT)).read_bytes()).hexdigest()
            r['content_sha256']=canonical_hash(r['row_shards'])
            (workspace_path('examples', root=ROOT)/item['path']).write_text(json.dumps(r,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    (workspace_path('examples/manifest.json', root=ROOT)).write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':align()
