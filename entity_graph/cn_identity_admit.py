"""Admit cross-source registered identities as historical RC1 profile revisions."""
from copy import deepcopy
from collections import defaultdict,Counter
from .production import BASE,WORK,RELEASE,CONTRACT_ROOT,read,write,provenance
from .store import GraphStore,load_bundle,record_id,utc_now
from .expansion import merged
from .canonical import rewrite
from .historical_insert import insert

PREVIOUS=BASE/'releases/02a-2024q1-2026q2-v8'
OUT=BASE/'canonical_v9'
ARCHIVE_KNOWN='2023-12-31T23:59:59.999999Z'

def main():
    if WORK.name!='production_work_v14' or RELEASE!='02a-2024q1-2026q2-v9':raise RuntimeError('Fresh v9 required')
    if (WORK/'graph.sqlite').exists():raise RuntimeError('Never overwrite an admission build')
    import sys
    if '--validate-only' not in sys.argv:
        assert len(read(OUT/'disclosure_collection.json')['catalogs'])==286,'Incomplete candidate collection'
        assert (OUT/'supplementary_disclosure_collection.json').exists(),'Supplemental title search still running'
        preliminary=read(OUT/'registration_proofs.json')['entities']
        assert not any(reason in ('catalog_pending','pdf_extraction_pending') for item in preliminary for reason in item['unresolved'] if isinstance(reason,str)), 'Extraction or catalog still pending'
    records=[(k,r) for k,r in load_bundle(PREVIOUS/'records.jsonl') if k!='snapshot']
    versions=defaultdict(list)
    for k,r in records:
        if k=='entity':versions[r['entity_id']].append(r)
    proofs=read(OUT/'registration_proofs.json');additions=[];anchors=[];unresolved=[]
    for item in proofs['entities']:
        if not item['proofs'] or 'registration_collision' in item['unresolved']:
            unresolved.append({'entity_id':item['entity_id'],'code':item['code'],'reasons':item['unresolved']});continue
        proof=min(item['proofs'],key=lambda r:(r['known_from'],r['source_key']))
        floor=max(proof['known_from'],ARCHIVE_KNOWN)
        prior=[r for r in versions[item['entity_id']] if r['temporal']['known_from']<=floor]
        if not prior:
            unresolved.append({'entity_id':item['entity_id'],'code':item['code'],'reasons':['no_prior_dated_issuer_anchor']});continue
        old=max(prior,key=lambda r:(r['temporal']['known_from'],r['recorded_at']))
        pages=sorted({p for w in proof['witnesses'] for p in range(w['start_page'],w['page']+1)});number=item['registration_key'][1]
        p=merged(old['provenance'],
            provenance(proof['source_key'],'cninfo_disclosure',proof['known_from'],'PDF-pages='+','.join(map(str,pages))+';issuer-registration='+number),
            provenance(proof['catalog_source_key'],'cninfo_disclosure',proof['known_from'],'announcementId='+proof['announcement_id']+';publication-metadata'),
            provenance('gleif_lei_20231231','gleif',ARCHIVE_KNOWN,'LEI='+item['lei']))
        r=deepcopy(old);r.pop('supersedes_record_id',None);r['provenance']=p
        r['recorded_at']=utc_now();r['temporal'].update(known_from=max(s['known_from'] for s in p['external_sources']),available_at=r['recorded_at'])
        r['snapshot_version']=RELEASE;r['canonical_name']=item['legal_name']
        r['profile']['description']={'text':old['profile']['description']['text']+' Registered legal identity: '+item['registration_key'][0]+'/'+number+'; LEI '+item['lei']+'. Exact issuer registration section and archived registration-authority identifier agree. This identity evidence does not establish ownership, control, listing compliance or tradability.', 'provenance':deepcopy(p)}
        r['profile']['provenance']=deepcopy(p);r['record_id']=record_id('entity',r)
        additions.append(('entity',r));anchors.append({**item,'proof':proof,'identity_known_from':r['temporal']['known_from'],
            'record_id':r['record_id'],'available_at':r['temporal']['available_at'],'retrospective_selection_not_historical_membership':True})
    projected,crosswalk,added=insert(records,additions,RELEASE)
    if '--validate-only' in sys.argv:
        import tempfile
        from pathlib import Path
        from .release import validate_production
        with tempfile.TemporaryDirectory(prefix='cn-identity-validation-',dir=OUT) as directory:
            assert Path(directory).resolve().is_relative_to(OUT.resolve())
            test_store=GraphStore(Path(directory)/'graph.sqlite',CONTRACT_ROOT)
            try:
                with test_store.transaction():
                    for kind,r in projected:test_store.append(kind,r)
                report=validate_production(test_store,require_snapshots=False)
                print({'validation_only':True,'new_profiles_checked':len(additions),'schema':report['schema_validation'],
                       'no_future_information':report['no_future_information']},flush=True)
            finally:test_store.close()
        return
    WORK.mkdir(exist_ok=True);store=GraphStore(WORK/'graph.sqlite',CONTRACT_ROOT)
    with store.transaction():
        for kind,r in projected:store.append(kind,r)
    store.close()
    mapping={r['original_record_id']:r['projected_record_id'] for r in crosswalk}
    mapping.update({r['input_record_id']:r['record_id'] for r in added})
    facts={r['record_id']:r for k,r in projected}
    anchors=rewrite(anchors,mapping)
    for anchor in anchors:anchor['available_at']=facts[anchor['record_id']]['temporal']['available_at']
    for name in ('universe.json','field_history_ingestion.json','accounting_consolidation_coverage.json','cninfo_admission.json',
                 'apple_supplier_admission.json','market_admission.json','shareholder_admission.json','operating_exposure_admission.json',
                 'eligibility_evidence.json','qdii_mapping_admission.json','mapping_lifecycle_admission.json',
                 'canonical_identity_resolutions.json','closed_scope_reviews.json','canonical_identity_review.json','gleif_authority_audit.json'):
        value=rewrite(read(PREVIOUS/name),mapping)
        if name=='universe.json':
            by_entity={r['entity_id']:r for r in anchors}
            for item in value['entities']:
                if item['entity_id'] in by_entity:
                    a=by_entity[item['entity_id']]
                    item['registered_identity_anchor']={k:a[k] for k in ('lei','registration_key','identity_known_from','available_at','record_id')}
                    item['legal_name_resolved_known_from']=min(item.get('legal_name_resolved_known_from',a['identity_known_from']),a['identity_known_from'])
        write(WORK/name,value)
    write(WORK/'registered_identity_anchors.json',anchors)
    write(WORK/'cn_identity_visual_review.json',read(OUT/'visual_review.json'))
    write(WORK/'cn_identity_admission.json',{'admitted_records':len(anchors),'distinct_core_entities':len(anchors),
        'candidate_entities':len(proofs['entities']),'anchors':anchors,'unresolved':unresolved,
        'full_canonical_review_complete':False,'source_year':2022,'source_archive_date':'2023-12-31'})
    candidate_histories=[read(p) for p in sorted((OUT/'field_history').glob('*.json')) if p.name!='download_status.json']
    assert len(candidate_histories)==len(proofs['entities']) and all(r['status']=='retrieved' for r in candidate_histories)
    write(WORK/'cn_identity_candidate_history.json',{'candidate_entities':len(candidate_histories),'histories':candidate_histories,
        'meaning':'Retained original field-change observations for identity review, not automatic profile/relationship/eligibility admissions.'})
    for name in ('cn_gleif_authority_audit.json','registration_proofs.json'):write(WORK/name,read(OUT/name))
    collection=read(OUT/'disclosure_collection.json')
    collection['catalogs']+=read(OUT/'supplementary_disclosure_collection.json')['catalogs']
    collection['catalogs']+=[read(p) for p in sorted((OUT/'full_catalogs_retry').glob('*.json'))]
    write(WORK/'disclosure_collection.json',collection)
    write(WORK/'parent_release.json',{'release_id':PREVIOUS.name,'records_sha256':read(PREVIOUS/'manifest.json')['records_sha256'],
        'projection_crosswalk':'record_projection.json','preservation':'Every parent fact is preserved through an audited one-to-one crosswalk; only affected revision-chain metadata changes.'})
    write(WORK/'record_projection.json',{'source_release':PREVIOUS.name,'target_release':RELEASE,'rows':crosswalk})
    write(WORK/'historical_insertion_report.json',{'source_facts':len(records),'new_facts':len(additions),
        'output_facts':len(projected),'record_actions':dict(Counter('projected' if r['reasons'] else 'unchanged' for r in crosswalk)),
        'knowledge_floors_raised':sum(r['original_known_from']!=r['projected_known_from'] for r in crosswalk),
        'economic_intervals_modified':0,'new_fact_crosswalk':added})
    print(read(WORK/'historical_insertion_report.json'),flush=True)

if __name__=='__main__':main()
