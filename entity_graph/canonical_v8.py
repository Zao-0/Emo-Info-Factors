"""Resolve the remaining reviewed Sanhua identity with original 2021 evidence."""
from collections import Counter
from datetime import datetime
from zoneinfo import ZoneInfo
from .production import BASE,WORK,RELEASE,CONTRACT_ROOT,read,write,provenance
from .store import GraphStore,load_bundle,utc_now
from .canonical import compact,project,rewrite
from .expansion import merged

PREVIOUS=BASE/'releases/02a-2024q1-2026q2-v7'

def resolution(records):
    case=read(PREVIOUS/'canonical_resolution_unresolved.json')
    assert len(case)==1 and case[0]['normalized_name']=='三花控股集团有限公司'
    core=next(x['entity_id'] for x in case[0]['candidates'] if x['core'])
    alias=next(x['entity_id'] for x in case[0]['candidates'] if not x['core'])
    item=next(x for x in read(PREVIOUS/'universe.json')['entities'] if x['entity_id']==core)
    identifier='91330624720002522J'
    assert item['gleif_row']['Entity.RegistrationAuthority.RegistrationAuthorityEntityID']==identifier
    roots={r['entity_id']:r for k,r in records if k=='entity' and not r.get('supersedes_record_id')}
    proofs=[]
    for row in read(BASE/'canonical_v8/sanhua_downloads.json'):
        aid=row['announcementId'];page={'1210116407':30,'1210116408':13}[aid]
        source=read(BASE/'source_cache'/(row['source_key']+'.pages.json'))[page-1]
        assert compact('公司名称三花控股集团有限公司统一社会信用代码'+identifier) in compact(source)
        assert compact(item['gleif_row']['Entity.LegalAddress.FirstAddressLine']) in compact(source)
        date=datetime.fromtimestamp(row['announcementTime']/1000,ZoneInfo('Asia/Shanghai')).date().isoformat()
        assert date=='2021-05-28' and '/'+date+'/' in row['adjunctUrl']
        proofs.append(provenance(row['source_key'],'cninfo_disclosure',date+'T15:59:59.999999Z',
                                 'PDF-page='+str(page)+';legal-identity='+identifier))
    proofs.append(provenance('cninfo_sanhua_legal_20210527','cninfo_disclosure','2021-05-28T15:59:59.999999Z',
                             'announcementIds=1210116407,1210116408;publication-metadata'))
    proofs.append(provenance('gleif_lei_20231231','gleif','2023-12-31T23:59:59.999999Z','LEI='+item['lei']))
    p=merged(roots[core]['provenance'],roots[alias]['provenance'],*proofs)
    floor=max(x['known_from'] for x in p['external_sources'])
    return {'alias_entity_id':alias,'canonical_entity_id':core,'legal_name':case[0]['normalized_name'],
            'registration_or_security_identifier':identifier,'identity_known_from':floor,'reviewed_at':utc_now(),
            'method':'Original 2021 issuer legal opinion p30 and supplement p13 explicitly match exact legal name, domicile and 18-character registration identifier in the archived 2023-12-31 GLEIF row. Later annual-report 19-character text retained as a conflicting source transcription; no source bytes corrected.',
            'source_key':'cninfo_pdf_1210116407','pages':[30],'corroborating_source_key':'cninfo_pdf_1210116408','provenance':p}

def main():
    if WORK.name!='production_work_v13' or RELEASE!='02a-2024q1-2026q2-v8':raise RuntimeError('Explicit fresh v8 required')
    if (WORK/'graph.sqlite').exists():raise RuntimeError('Never overwrite an identity projection')
    records=[(k,r) for k,r in load_bundle(PREVIOUS/'records.jsonl') if k!='snapshot']
    reviewed=resolution(records);projected,crosswalk=project(records,[reviewed],set(),RELEASE)
    WORK.mkdir(exist_ok=True);store=GraphStore(WORK/'graph.sqlite',CONTRACT_ROOT)
    with store.transaction():
        for kind,r in projected:store.append(kind,r)
    store.close()
    reviewed['available_at']=max(r['temporal']['available_at'] for k,r in projected if k=='entity' and r['entity_id']==reviewed['canonical_entity_id'])
    identifiers={reviewed['alias_entity_id']:reviewed['canonical_entity_id'],**{r['original_record_id']:r['projected_record_id'] for r in crosswalk}}
    new={r['record_id']:r for k,r in projected}
    for name in ('universe.json','field_history_ingestion.json','accounting_consolidation_coverage.json','cninfo_admission.json',
                 'apple_supplier_admission.json','market_admission.json','shareholder_admission.json','operating_exposure_admission.json',
                 'eligibility_evidence.json','qdii_mapping_admission.json','mapping_lifecycle_admission.json'):
        value=rewrite(read(PREVIOUS/name),identifiers)
        if isinstance(value,dict):
            for row in value.get('admissions',[]):
                if row.get('record_id') in new and 'known_from' in row:row['known_from']=new[row['record_id']]['temporal']['known_from']
        write(WORK/name,value)
    write(WORK/'canonical_identity_resolutions.json',read(PREVIOUS/'canonical_identity_resolutions.json')+[reviewed])
    write(WORK/'parent_release.json',{'release_id':PREVIOUS.name,'records_sha256':read(PREVIOUS/'manifest.json')['records_sha256'],
            'projection_crosswalk':'record_projection.json','preservation':'Immutable parent plus audited one-to-one identity projection; no source text or economic interval rewritten.'})
    write(WORK/'record_projection.json',{'source_release':PREVIOUS.name,'target_release':RELEASE,'rows':crosswalk})
    write(WORK/'canonical_projection_report.json',{'source_facts':len(records),'projected_facts':len(projected),
        'identity_resolutions':1,'cumulative_identity_resolutions':10,'remaining_exact_name_conflicts':0,
        'ordinary_shareholding_records_normalized':0,'record_actions':dict(Counter('unchanged' if not r['reasons'] else 'projected' for r in crosswalk)),
        'knowledge_floors_raised':sum(r['original_known_from']!=r['projected_known_from'] for r in crosswalk),
        'unresolved':[],'resolved_source_conflict':{'name':reviewed['legal_name'],'source_text_unchanged':True,
          'original_conflict_source_keys':['cninfo_pdf_1212667588','cninfo_pdf_1216687189'],
          'resolving_source_keys':['cninfo_pdf_1210116407','cninfo_pdf_1210116408','cninfo_sanhua_legal_20210527','gleif_lei_20231231']},
        'full_canonical_review_complete':False})
    print(read(WORK/'canonical_projection_report.json'),flush=True)

if __name__=='__main__':main()
