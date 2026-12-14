"""Independent dependency, raw-source, schema and quarter replay checks."""
from collections import Counter
from pathlib import Path
import json,re
from jsonschema import Draft202012Validator, FormatChecker
from .context_candidates import (OUT,PARENT,ContextProduct,digest,visible,latest_context,
    candidates,memberships,regional_context,compact,hk_rows,VERSION)
from .production import BASE,read,write
from .store import load_bundle,utc_now
from .gleif_extract import zipped_rows
from schema_validation.validate import instant

KINDS=['industry_classification','principal_activity','headquarters_address',
       'disclosed_contact_office','historical_hk_security_reference',
       'supplier_manufacturing_geography','government_award_announcement','important_operating_site']
SCHEMA={'$schema':'https://json-schema.org/draft/2020-12/schema','type':'object',
    'required':['schema_version','observation_id','entity_id','kind','value','temporal','sources','dependency_record_ids','evidence_status','observation_period','continuity'],
    'properties':{'schema_version':{'const':VERSION},'observation_id':{'type':'string','pattern':'^obs_'},
      'entity_id':{'type':'string','pattern':'^ent_'},'kind':{'enum':KINDS},
      'evidence_status':{'const':'source_observation'},'value':{'type':['string','object','array']},
      'sources':{'type':'array','minItems':1,'items':{'type':'object','required':['url','sha256','retrieved_at','locator'],
        'properties':{'url':{'type':'string'},'sha256':{'type':'string','pattern':'^[0-9a-f]{64}$'},'retrieved_at':{'type':'string','format':'date-time'},'locator':{'type':'string'}}}},
      'dependency_record_ids':{'type':'array','minItems':1,'uniqueItems':True,'items':{'type':'string','pattern':'^rec_'}},
      'temporal':{'type':'object','additionalProperties':False,'required':['known_from','available_at','recorded_at','valid_from','valid_to'],
        'properties':{**{k:{'type':'string','format':'date-time'} for k in ['known_from','available_at','recorded_at']},
                      'valid_from':{'type':'null'},'valid_to':{'type':'null'}}}}}

def main():
    p=ContextProduct();rows=p.rows;by_id={r['observation_id']:r for r in rows}
    assert len(by_id)==len(rows)
    parent={r['record_id']:r for k,r in load_bundle(PARENT/'records.jsonl')}
    assert digest(PARENT/'records.jsonl')==p.manifest['parent_records_sha256']
    validator=Draft202012Validator(SCHEMA,format_checker=FormatChecker())
    receipts={}
    for f in (BASE/'source_cache').glob('*.receipt.json'):
        r=read(f);receipts[(r['url'],r['sha256'])]=r
    source_pairs=set();pdf_pages=set();hk_count=0
    for r in rows:
        validator.validate(r);t=r['temporal'];assert instant(t['known_from'])<=instant(t['available_at'])<=instant(t['recorded_at'])
        for dep in r['dependency_record_ids']:
            assert dep in parent and instant(parent[dep]['temporal']['known_from'])<=instant(t['known_from'])
        for s in r['sources']:
            key=(s['url'].split('#')[0],s['sha256']);assert key in receipts,key
            source_pairs.add(key);assert instant(s['retrieved_at'])<=instant(t['available_at'])
        if r['kind']=='historical_hk_security_reference':
            src=r['sources'][0];page=int(re.fullmatch(r'PDF page (\d+)',src['locator'])[1])
            text=read(BASE/'source_cache'/(src['source_key']+'.pages.json'))[page-1]
            assert r['value'] in hk_rows(text);hk_count+=1;pdf_pages.add((src['source_key'],page))
            # Do not combine an unverified current directory currency with old issuer evidence.
            assert not any('hkex_full_securities_20261026'==s.get('source_key') for s in r['sources'])
        if r['kind']=='industry_classification' and r.get('historical_publication_date')=='unresolved':
            assert t['known_from']>=r['sources'][0]['retrieved_at']
        if r['kind'] in ('headquarters_address','disclosed_contact_office','supplier_manufacturing_geography'):
            assert r['government_tie']=='unresolved'
    for pair in source_pairs:
        rec=receipts[pair];assert digest(BASE/'source_cache'/rec['file'])==rec['sha256']
    # Read HQ fields from the original complete GLEIF archive, not the universe copy.
    baseline=[r for r in rows if r['kind']=='headquarters_address' and r['observation_period']=='2023-12-31']
    wanted={re.search(r'LEI=([A-Z0-9]+)',r['sources'][0]['locator'])[1]:r for r in baseline}
    found=set();scanned=0
    for raw in zipped_rows(BASE/'source_cache/gleif_lei_20231231.body'):
        scanned+=1;lei=raw['LEI']
        if lei in wanted:
            r=wanted[lei]
            for field,value in r['value'].items():assert raw.get('Entity.HeadquartersAddress.'+field,'')==value
            found.add(lei)
    assert found==set(wanted)
    quarters=read('config/entity_graph_history_2024q1_2026q2.json')['snapshot_policy']['quarters'];checks=0
    core={r['entity_id'] for r in read(PARENT/'universe.json')['entities']};gaps=[]
    for q in quarters:
        cutoff=q['knowledge_cutoff'];s=read(OUT/'snapshots'/(q['quarter']+'.json'));v=latest_context(rows,cutoff)
        assert s['observation_ids']==[r['observation_id'] for r in v]
        assert s['candidates']==candidates(rows,cutoff)
        assert s['memberships']==memberships(v) and s['regional_context']==regional_context(v)
        assert not visible(rows,cutoff,mode='operational_replay')
        for c in s['candidates']:
            assert c['evidence_status']=='hypothesis_only' and c['direct_relationship_confirmed'] is False
            assert c['probability'] is None and c['strength'] is None
            assert c['source_entity_id']!=c['target_entity_id']
            assert instant(c['temporal']['known_from'])<=instant(cutoff)
            for dep in c['dependency_observation_ids']:
                assert dep in s['observation_ids']
                assert instant(by_id[dep]['temporal']['known_from'])<=instant(c['temporal']['known_from'])
        activity={r['entity_id'] for r in v if r['kind'] in ('industry_classification','principal_activity')}
        regional={r['entity_id'] for r in regional_context(v)}
        gaps.append({'quarter':q['quarter'],'core_denominator':len(core),
            'without_industry_or_activity':sorted(core-activity),'without_regional_context':sorted(core-regional),
            'regional_core_entities':len(core&regional),'regional_auxiliary_entities':len(regional-core),
            'risk_eligibility_not_reviewed_by_this_supplement':True})
        checks+=1
    report={'status':'passed','validated_at':utc_now(),'schema_valid_observations':len(rows),
        'source_files_hash_verified':len(source_pairs),'historical_hk_reference_observations':hk_count,
        'historical_hk_source_pages':len(pdf_pages),'gleif_original_rows_scanned':scanned,
        'gleif_headquarters_baselines_verified':len(found),'quarter_replays':checks,
        'no_future_information':'passed','historical_operational_replay':'empty_as_required',
        'candidate_edges_in_rc1_graph':0,'government_tie_inferred_from_address':False,
        'current_hk_directory_backfilled':False,'coverage_complete':False}
    write(OUT/'observation.schema.json',SCHEMA);write(OUT/'coverage_gaps.json',gaps);write(OUT/'validation.json',report)
    print(json.dumps(report),flush=True)

if __name__=='__main__':main()
