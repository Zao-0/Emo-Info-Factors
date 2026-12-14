"""Retained-source legal-identity audit, separate from eligibility and ownership.

The archive scan checks registration-authority collisions across the entire
historical source, not just entities already selected into this product.
"""
from collections import defaultdict
import hashlib
from .production import BASE,WORK,CONTRACT_ROOT,read,write
from .store import GraphStore,encoded,utc_now,stable_id
from .gleif_extract import zipped_rows
from .canonical_audit import legal_key

OUT=BASE/'canonical_v8'
AUTH='Entity.RegistrationAuthority.'

def registration_key(row):
    authority=row.get(AUTH+'RegistrationAuthorityID')
    number=row.get(AUTH+'RegistrationAuthorityEntityID')
    if not authority or authority=='RA999999' or not number or number.strip().casefold() in {'n/a','na','not applicable','none','unknown','-','0'}:return None
    return (authority,number)

def scan():
    universe=read(BASE/'releases/02a-2024q1-2026q2-v7/universe.json')['entities']
    target={x['lei']:x for x in universe if x.get('lei')}
    regkeys={registration_key(x['gleif_row']) for x in target.values()}-{None}
    matches={};registrations=defaultdict(list);count=0
    for row in zipped_rows(BASE/'source_cache/gleif_lei_20231231.body'):
        count+=1;key=registration_key(row)
        if key in regkeys:
            registrations[key].append({k:row[k] for k in ['LEI','Entity.LegalName','Entity.EntityStatus','Registration.RegistrationStatus',AUTH+'RegistrationAuthorityID',AUTH+'RegistrationAuthorityEntityID']})
        if row['LEI'] in target:
            assert row==target[row['LEI']]['gleif_row'],'Universe archive row changed'
            assert row['LEI'] not in matches,'Repeated LEI in original archive'
            matches[row['LEI']]={'lei':row['LEI'],'entity_id':target[row['LEI']]['entity_id'],
                'row_sha256':hashlib.sha256(encoded(row).encode()).hexdigest(),
                'registration_key':list(key) if key else None,'legal_name':row['Entity.LegalName']}
        if count%500000==0:print('archive_rows',count,'matched',len(matches),flush=True)
    assert set(matches)==set(target)
    receipt=read(BASE/'source_cache/gleif_lei_20231231.receipt.json')
    with (BASE/'source_cache'/receipt['file']).open('rb') as stream:assert hashlib.file_digest(stream,'sha256').hexdigest()==receipt['sha256']
    write(OUT/'gleif_authority_audit.json',{'source_key':'gleif_lei_20231231','source_sha256':receipt['sha256'],
        'archive_rows_scanned':count,'core_lei_rows_verified':len(matches),'matches':list(matches.values()),
        'registration_collisions':[{'registration_key':list(key),'rows':rows} for key,rows in registrations.items() if len(rows)>1],
        'registration_lookup':{'|'.join(key):rows for key,rows in registrations.items()},'reviewed_at':utc_now()})
    print({'rows':count,'core_lei_rows':len(matches),'registration_collisions':sum(len(v)>1 for v in registrations.values())},flush=True)

def lei_checksum(lei):
    return len(lei)==20 and lei.isascii() and lei.isalnum() and int(''.join(c if c.isdigit() else str(ord(c)-55) for c in lei.upper()))%97==1


def classify_authority(item, audit):
    """Registration IDs are namespaced; retired duplicates are not new entities."""
    lei=item.get('lei')
    if not lei:return 'no_registered_LEI_anchor'
    if not lei_checksum(lei):return 'invalid_LEI_checksum'
    if item['entity_id']!=stable_id('ent','LEI',lei):return 'entity_id_authority_mismatch'
    match=next((x for x in audit['matches'] if x['lei']==lei),None)
    if not match or match['row_sha256']!=hashlib.sha256(encoded(item['gleif_row']).encode()).hexdigest():return 'archive_row_mismatch'
    key=registration_key(item['gleif_row'])
    if not key:return 'registration_authority_identifier_unresolved'
    rows=audit['registration_lookup'].get('|'.join(key),[])
    canonical=[x for x in rows if x['Registration.RegistrationStatus']!='DUPLICATE']
    if len(canonical)!=1 or canonical[0]['LEI']!=lei:return 'registration_collision_requires_reconciliation'
    return None


def review():
    if WORK.name!='production_work_v13':raise RuntimeError('Fresh reviewed v8 work required')
    marker=WORK/'closed_scope_reviews.json'
    if marker.exists():raise RuntimeError('Never overwrite signed-off scope review decisions')
    audit=read(OUT/'gleif_authority_audit.json');receipt=read(BASE/'source_cache/gleif_lei_20231231.receipt.json')
    assert audit['source_sha256']==receipt['sha256'] and audit['archive_rows_scanned']>=audit['core_lei_rows_verified']
    universe=read(WORK/'universe.json')['entities'];histories=read(WORK/'field_history_ingestion.json')
    history_leis={r['lei'] for r in histories['entities']};bad_chain={r['entity_id'] for r in histories['unresolved']}
    store=GraphStore(WORK/'graph.sqlite',CONTRACT_ROOT,readonly=True)
    versions=defaultdict(list)
    for _,r in store.records('entity'):versions[r['entity_id']].append(r)
    decisions=[];pending=[];by_quarter=[];now=utc_now()
    from schema_validation.validate import ROOT
    for q in read(ROOT/'config/entity_graph_history_2024q1_2026q2.json')['snapshot_policy']['quarters']:
        cutoff=q['knowledge_cutoff'];state=store.select('entity',known_at=cutoff,include_inactive=True)
        current={r['entity_id']:r for r in state};keys=defaultdict(set)
        for r in state:
            for name in [r['canonical_name']]+[a['name'] for a in r['aliases'] if a['alias_type']=='legal']:
                keys[legal_key(name)].add(r['entity_id'])
        conflicts=set().union(*(ids for ids in keys.values() if len(ids)>1)) if keys else set()
        closed=0
        for item in universe:
            eid=item['entity_id'];lei=item.get('lei');reason=classify_authority(item,audit)
            if not reason and (lei not in history_leis or eid in bad_chain):reason='legal_field_history_chain_incomplete'
            if not reason and eid in conflicts:reason='contemporaneous_legal_alias_collision'
            if not reason and eid not in current:reason='no_contemporaneous_entity_assertion'
            anchors=[r for r in versions[eid] if r['temporal']['known_from']<=cutoff and any(
                x['source_id']=='gleif' and ('#LEI='+str(lei) in x['reference'] or '/'+str(lei)+'/field-modifications?' in x['reference'])
                for x in r['provenance']['external_sources'])]
            if not reason and not anchors:reason='registered_identity_proof_not_in_admitted_record'
            if reason:
                pending.append({'entity_id':eid,'quarter':q['quarter'],'reason':reason});continue
            anchor=min(anchors,key=lambda r:(r['temporal']['known_from'],r['recorded_at']))
            key=registration_key(item['gleif_row']);registration_rows=audit['registration_lookup']['|'.join(key)]
            evidence=sorted({current[eid]['record_id'],anchor['record_id']})
            decisions.append({'entity_id':eid,'quarter':q['quarter'],'area':'canonical_identity','state':'complete_supported',
                'reviewed_at':now,'knowledge_cutoff':cutoff,'evidence_record_ids':evidence,
                'review_method':'Exact LEI authority ID/checksum; original historical archive row equality and full-archive registrar-ID collision audit; visible admitted LEI proof; consistent legal-field history; contemporaneous canonical/legal-alias collision check. Explicit retired-DUPLICATE cases reviewed separately; no fuzzy-name or ticker merge.',
                'coverage_boundary':'Identity of this registered legal entity within the declared source-bounded universe and documented aliases, as of this quarter cutoff. Does not certify listing status, tradability, ultimate control, economic importance, or that all business counterparties are known.',
                'authority':{'lei':lei,'registration_authority_id':key[0],'registration_entity_id':key[1],
                  'archive_row_sha256':hashlib.sha256(encoded(item['gleif_row']).encode()).hexdigest(),
                  'archive_source_key':audit['source_key'],'archive_source_sha256':audit['source_sha256'],
                  'retired_duplicate_LEIs':[x['LEI'] for x in registration_rows if x['LEI']!=lei]},
                'identity_model':'Legal entity; corporate group, economic parent and securities remain distinct.'})
            closed+=1
        by_quarter.append({'quarter':q['quarter'],'closed_canonical_reviews':closed,'pending_canonical_reviews':len(universe)-closed})
    store.close()
    write(marker,decisions)
    write(WORK/'canonical_identity_review.json',{'reviewed_at':now,'closed_entity_quarters':len(decisions),
        'distinct_core_entities_with_closed_review':len({r['entity_id'] for r in decisions}),
        'pending_entity_quarters':len(pending),'pending':pending,'by_quarter':by_quarter,
        'archive_authority_audit':'gleif_authority_audit.json','authority_collision_review':audit['registration_collisions'],
        'no_publicly_unresolved_completion_shortcut':True,'eligibility_review_performed':False})
    write(WORK/'gleif_authority_audit.json',audit)
    print({'closed_entity_quarters':len(decisions),'core_entities':len({r['entity_id'] for r in decisions}),
           'pending_reasons':dict(__import__('collections').Counter(x['reason'] for x in pending))},flush=True)


def verify_review_artifacts(root,store):
    """Re-read the full original archive and independently check review evidence."""
    audit=read(root/'gleif_authority_audit.json');universe=read(root/'universe.json')['entities']
    by_lei={r['lei']:r for r in universe if r.get('lei')};by_entity={r['entity_id']:r for r in universe}
    keys={registration_key(r['gleif_row']) for r in by_lei.values()}-{None}
    actual=defaultdict(list);seen=set();count=0
    matches={r['lei']:r for r in audit['matches']}
    for raw in zipped_rows(BASE/'source_cache/gleif_lei_20231231.body'):
        count+=1;key=registration_key(raw)
        if key in keys:
            actual['|'.join(key)].append({k:raw[k] for k in ['LEI','Entity.LegalName','Entity.EntityStatus','Registration.RegistrationStatus',AUTH+'RegistrationAuthorityID',AUTH+'RegistrationAuthorityEntityID']})
        if raw['LEI'] in by_lei:
            assert raw==by_lei[raw['LEI']]['gleif_row']
            assert hashlib.sha256(encoded(raw).encode()).hexdigest()==matches[raw['LEI']]['row_sha256']
            assert raw['LEI'] not in seen;seen.add(raw['LEI'])
    assert seen==set(by_lei) and count==audit['archive_rows_scanned']
    assert dict(actual)==audit['registration_lookup']
    from .completeness import validated_reviews
    from schema_validation.validate import ROOT
    quarters=read(ROOT/'config/entity_graph_history_2024q1_2026q2.json')['snapshot_policy']['quarters']
    cutoffs={r['quarter']:r['knowledge_cutoff'] for r in quarters}
    facts={r['record_id']:r for _,r in store.records()};reviews=read(root/'closed_scope_reviews.json')
    validated_reviews(reviews,set(by_entity),set(cutoffs),set(facts),facts_by_id=facts,quarter_cutoffs=cutoffs)
    reviewed_by_quarter=defaultdict(list)
    for row in reviews:reviewed_by_quarter[row['quarter']].append(row)
    for q,rows in reviewed_by_quarter.items():
        state=store.select('entity',known_at=cutoffs[q],include_inactive=True);aliases=defaultdict(set)
        for r in state:
            for name in [r['canonical_name']]+[a['name'] for a in r['aliases'] if a['alias_type']=='legal']:aliases[legal_key(name)].add(r['entity_id'])
        conflicts=set().union(*(v for v in aliases.values() if len(v)>1)) if aliases else set()
        current={r['entity_id']:r for r in state}
        for row in rows:
            if row.get('review_method')=='cninfo_exact_registered_identity_bridge':continue
            eid=row['entity_id'];item=by_entity[eid];lei=item['lei']
            assert row['area']=='canonical_identity' and row['state']=='complete_supported'
            assert classify_authority(item,audit) is None and eid not in conflicts
            assert current[eid]['record_id'] in row['evidence_record_ids']
            assert any(x['source_id']=='gleif' and ('#LEI='+lei in x['reference'] or '/'+lei+'/field-modifications?' in x['reference'])
                       for rid in row['evidence_record_ids'] for x in facts[rid]['provenance']['external_sources'])
            assert row['authority']['archive_row_sha256']==matches[lei]['row_sha256']
    report=read(root/'canonical_identity_review.json')
    assert report['closed_entity_quarters']==len(reviews)
    assert len(reviews)+len(report['pending'])==len(by_entity)*len(cutoffs)
    assert len({(r['entity_id'],r['quarter']) for r in reviews+report['pending']})==len(by_entity)*len(cutoffs)
    bridge_validation=None
    if any(r.get('review_method')=='cninfo_exact_registered_identity_bridge' for r in reviews):
        from .cn_identity_verify import verify
        bridge_validation=verify(root,store)
    return {'status':'passed','original_archive_rows_rechecked':count,'registered_core_rows_rechecked':len(seen),
            'closed_entity_quarters':len(reviews),'pending_entity_quarters':len(report['pending']),
            'review_does_not_certify_eligibility':True,'registered_identity_bridge_validation':bridge_validation}

if __name__=='__main__':
    import sys
    review() if '--review' in sys.argv else scan()
