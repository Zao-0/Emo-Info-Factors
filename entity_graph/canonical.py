"""Audited legal-identity projection into a new immutable release.

Old releases remain byte-for-byte intact. Every input fact has a crosswalk to
its projected record. Identity evidence sets a public-knowledge floor; source
positions, economic dates and quantities are never inferred from the merge.
"""
from collections import defaultdict,Counter
from copy import deepcopy
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
import hashlib
from .production import BASE,WORK,RELEASE,CONTRACT_ROOT,read,write,provenance
from .store import GraphStore,IDENTITY,load_bundle,record_id,utc_now,encoded
from .expansion import merged

PREVIOUS=BASE/'releases/02a-2024q1-2026q2-v5'
AUDIT=BASE/'canonical_v6'
# Reviewed page locators, not a fuzzy-name merge rule. Sanhua's source conflict
# is deliberately absent from this allowlist.
PROOFS={
    '协鑫集团有限公司':('1216621871',[105],'91320000583783720B'),
    '牧原实业集团有限公司':('1216647248',[118],'914113256767297233'),
    '浙江恒逸集团有限公司':('1215791317',[1,2],'91330109143586141L'),
    '巨星控股集团有限公司':('1206956350',[89],'913301046680178300'),
    '航天信息股份有限公司':('1216278488',[4,5],'600271'),
    '海亮集团有限公司':('1218431992',[1,5],'913306811462584935'),
    '华峰集团有限公司':('1216555870',[66],'913303811456357609'),
    'tcl科技集团股份有限公司':('1216280932',[8],'000100'),
    '浙江荣盛控股集团有限公司':('1216478209',[96],'9133000079338631XM'),
}

def compact(text):return ''.join(text.split()).casefold()

def reviewed_resolutions(records):
    universe={r['entity_id']:r for r in read(PREVIOUS/'universe.json')['entities']}
    roots={}
    for kind,r in records:
        if kind=='entity' and not r.get('supersedes_record_id'):roots[r['entity_id']]=r
    collection=read(AUDIT/'disclosure_collection.json');catalog={}
    for group in collection['catalogs']:
        for row in group['rows']:catalog[row['source_key']]=(row,row['catalog_source_key'])
    for group in read(AUDIT/'publication_witnesses.json'):
        assert len(group['matches'])==1
        catalog[group['source_key']]=(group['matches'][0],group['catalog_source_key'])
    result=[]
    for case in read(AUDIT/'exact_name_cases.json'):
        if case['name'] not in PROOFS:continue
        primary=next(c for c in case['candidates'] if c['core'])
        auxiliary=next(c for c in case['candidates'] if not c['core'])
        aid,pages,identifier=PROOFS[case['name']];key='cninfo_pdf_'+aid
        text=read(BASE/'source_cache'/(key+'.pages.json'))
        excerpt=''.join(compact(text[page-1]) for page in pages)
        assert compact(case['name']) in excerpt and identifier.casefold() in excerpt
        row,ckey=catalog[key]
        date=datetime.fromtimestamp(row['announcementTime']/1000,ZoneInfo('Asia/Shanghai')).date().isoformat()
        assert '/'+date+'/' in row['adjunctUrl']
        known=date+'T15:59:59.999999Z'
        p=merged(provenance(key,'cninfo_disclosure',known,'PDF-pages='+','.join(map(str,pages))+';legal-identity='+identifier),
                 provenance(ckey,'cninfo_disclosure',known,'announcementId='+aid),
                 roots[primary['entity_id']]['provenance'],roots[auxiliary['entity_id']]['provenance'])
        u=universe[primary['entity_id']]
        if u.get('lei'):
            registrations=primary['registration']
            assert identifier in registrations.values(),'Historical registration authority mismatch'
            p=merged(p,provenance('gleif_lei_20231231','gleif','2023-12-31T23:59:59.999999Z','LEI='+u['lei']))
            method='Exact legal name plus issuer-disclosed registration number equals archived GLEIF registration authority identifier'
        elif identifier in ('000100','600271'):
            assert identifier==u['seed']['symbol']
            method='Exact legal issuer name and dated exchange security code match the retained fund issuer identity; shareholder name is the identical full legal name'
        else:
            method='Exact full legal name in official ACFIC province-qualified enterprise roster and issuer controlling-shareholder identity table; table registration identifier retained, no brand or parent-name substitution'
        floor=max([x['known_from'] for x in p['external_sources']]+[roots[primary['entity_id']]['temporal']['known_from'],roots[auxiliary['entity_id']]['temporal']['known_from']])
        result.append({'alias_entity_id':auxiliary['entity_id'],'canonical_entity_id':primary['entity_id'],
                       'legal_name':primary['name'],'registration_or_security_identifier':identifier,
                       'identity_known_from':floor,'reviewed_at':utc_now(),'method':method,
                       'source_key':key,'pages':pages,'provenance':p})
    assert len(result)==9
    return result

def rewrite(value,mapping):
    if isinstance(value,dict):return {k:rewrite(v,mapping) for k,v in value.items()}
    if isinstance(value,list):return [rewrite(v,mapping) for v in value]
    return mapping.get(value,value) if isinstance(value,str) else value

def mentions(value,ids):
    if isinstance(value,dict):return set().union(*(mentions(v,ids) for v in value.values())) if value else set()
    if isinstance(value,list):return set().union(*(mentions(v,ids) for v in value)) if value else set()
    return {value} if isinstance(value,str) and value in ids else set()

def project(records,resolutions,ordinary_record_ids,release_id):
    """Pure except real processing timestamps; one crosswalk row per input fact."""
    aliases={r['alias_entity_id']:r for r in resolutions}
    mapping={k:r['canonical_entity_id'] for k,r in aliases.items()}
    if len(set(mapping.values()))!=len(mapping) or set(mapping)&set(mapping.values()):
        raise ValueError('Ambiguous, chained or cyclic identity decisions')
    groups=defaultdict(list);cores=defaultdict(list)
    for kind,old in records:
        if kind not in IDENTITY or kind=='snapshot':continue
        if kind=='entity' and old['entity_id'] in mapping.values():cores[old['entity_id']].append(old)
        candidate=rewrite(old,mapping);deps=mentions(old,set(aliases))
        reasons=[]
        if deps:reasons.append('reviewed_legal_identity')
        for alias in sorted(deps):
            resolution=aliases[alias]
            candidate['temporal']['known_from']=max(candidate['temporal']['known_from'],resolution['identity_known_from'])
            candidate['provenance']=merged(candidate['provenance'],resolution['provenance'])
        if old['record_id'] in ordinary_record_ids:
            assert kind=='relationship' and old['relationship_type']=='owned_by'
            candidate['source_entity_id'],candidate['target_entity_id']=candidate['target_entity_id'],candidate['source_entity_id']
            candidate['relationship_type']='investor_in';reasons.append('ordinary_equity_investment_direction')
        groups[(kind,candidate[IDENTITY[kind]])].append((old,candidate,reasons,deps))
    result=[];crosswalk=[]
    for (kind,sid),versions in sorted(groups.items()):
        affected=any(reasons for _,_,reasons,_ in versions)
        # An auxiliary identity contributes a sourced full legal name while the
        # existing core profile remains authoritative for its other attributes.
        for old,candidate,reasons,deps in versions:
            if kind=='entity' and old['entity_id'] in aliases:
                earlier=[r for r in cores[sid] if r['temporal']['known_from']<=candidate['temporal']['known_from']]
                if not earlier:raise ValueError('Identity projection lacks contemporaneous core profile')
                core=max(earlier,key=lambda r:(r['temporal']['known_from'],r['recorded_at']))
                for field in ('entity_type','aliases','listing_status','parent_entity_ids','business_scope','profile','status'):
                    candidate[field]=rewrite(deepcopy(core[field]),mapping)
                candidate['provenance']=merged(candidate['provenance'],core['provenance'])
                candidate['profile']['description']={'text':'Full legal identity reconciled with the dated registration/security evidence. Other core profile attributes are retained from the contemporaneous core record; undisclosed rights and business fields remain unknown.',
                                                     'provenance':deepcopy(candidate['provenance'])}
                candidate['profile']['provenance']=deepcopy(candidate['provenance'])
        versions.sort(key=lambda x:(x[1]['temporal']['known_from'],bool(kind=='entity' and x[0]['entity_id'] in aliases),x[0]['recorded_at'],x[0]['record_id']))
        previous=None
        for old,candidate,reasons,deps in versions:
            if affected:
                # Preserve original core observations before the resolution floor.
                candidate.pop('supersedes_record_id',None)
                if previous:candidate['supersedes_record_id']=previous
                candidate['recorded_at']=utc_now();candidate['temporal']['available_at']=candidate['recorded_at']
                if kind!='exposure':candidate['snapshot_version']=release_id
                candidate['record_id']=record_id(kind,candidate)
                if not reasons:reasons=['relinearized_identity_or_investment_history']
            else:candidate=deepcopy(old)
            previous=candidate['record_id'];result.append((kind,candidate))
            crosswalk.append({'kind':kind,'original_record_id':old['record_id'],'projected_record_id':candidate['record_id'],
                              'original_sha256':hashlib.sha256(encoded(old).encode()).hexdigest(),
                              'projected_sha256':hashlib.sha256(encoded(candidate).encode()).hexdigest(),
                              'original_stable_id':old[IDENTITY[kind]],'projected_stable_id':candidate[IDENTITY[kind]],
                              'original_known_from':old['temporal']['known_from'],'projected_known_from':candidate['temporal']['known_from'],
                              'identity_dependencies':sorted(deps),'reasons':reasons})
    return result,crosswalk

def main():
    if RELEASE==PREVIOUS.name or WORK.name in ('production_work_v7','production_work_v8'):raise RuntimeError('Explicit fresh release/work required; previous work builds retained')
    if (WORK/'graph.sqlite').exists():raise RuntimeError('Never overwrite a projection')
    records=[(k,r) for k,r in load_bundle(PREVIOUS/'records.jsonl') if k!='snapshot']
    resolutions=reviewed_resolutions(records)
    ordinary={r['record_id'] for r in read(PREVIOUS/'shareholder_admission.json')['admissions']}
    projected,crosswalk=project(records,resolutions,ordinary,RELEASE)
    WORK.mkdir(exist_ok=True);store=GraphStore(WORK/'graph.sqlite',CONTRACT_ROOT)
    with store.transaction():
        for kind,r in projected:store.append(kind,r)
    store.close()
    for resolution in resolutions:
        resolution['available_at']=max(r['temporal']['available_at'] for kind,r in projected
                                      if kind=='entity' and r['entity_id']==resolution['canonical_entity_id'])
    aliases={r['alias_entity_id']:r['canonical_entity_id'] for r in resolutions}
    rmap={r['original_record_id']:r['projected_record_id'] for r in crosswalk}
    new={r['record_id']:r for _,r in projected}
    for name in ('universe.json','field_history_ingestion.json','accounting_consolidation_coverage.json',
                 'cninfo_admission.json','apple_supplier_admission.json','market_admission.json','shareholder_admission.json',
                 'operating_exposure_admission.json','eligibility_evidence.json'):
        value=rewrite(read(PREVIOUS/name),{**aliases,**rmap})
        if isinstance(value,dict):
            for row in value.get('admissions',[]):
                if row.get('record_id') in new and 'known_from' in row:row['known_from']=new[row['record_id']]['temporal']['known_from']
        if name=='shareholder_admission.json':value['canonical_relationship_type']='investor_in';value['canonical_direction']='holder_to_issuer'
        if name=='universe.json':
            for row in value['entities']:
                resolution=next((r for r in resolutions if r['canonical_entity_id']==row['entity_id']),None)
                if resolution and resolution['registration_or_security_identifier']=='000100':
                    row['legal_name_resolved_known_from']=min(row['legal_name_resolved_known_from'],resolution['identity_known_from'])
        write(WORK/name,value)
    write(WORK/'parent_release.json',{'release_id':PREVIOUS.name,'records_sha256':read(PREVIOUS/'manifest.json')['records_sha256'],
                                    'projection_crosswalk':'record_projection.json','preservation':'Immutable parent plus one-to-one audited canonical projection; unchanged records remain byte-identical'})
    write(WORK/'canonical_identity_resolutions.json',resolutions)
    write(WORK/'record_projection.json',{'source_release':PREVIOUS.name,'target_release':RELEASE,'rows':crosswalk})
    write(WORK/'canonical_projection_report.json',{'source_facts':len(records),'projected_facts':len(projected),
          'identity_resolutions':len(resolutions),'remaining_exact_name_conflicts':1,
          'ordinary_shareholding_records_normalized':len(ordinary),'record_actions':dict(Counter('unchanged' if not r['reasons'] else 'projected' for r in crosswalk)),
          'knowledge_floors_raised':sum(r['original_known_from']!=r['projected_known_from'] for r in crosswalk),
          'unresolved':[{'name':'三花控股集团有限公司','reason':'2021 and 2022 issuer annual reports print 19-character registration identifier 911330624720002522J; archived GLEIF gives 91330624720002522J. Original PDF page visually verified. No silent typo correction or merge.',
                         'source_keys':['cninfo_pdf_1212667588','cninfo_pdf_1216687189','gleif_lei_20231231']}],
          'full_canonical_review_complete':False})
    print(read(WORK/'canonical_projection_report.json'),flush=True)

if __name__=='__main__':main()
