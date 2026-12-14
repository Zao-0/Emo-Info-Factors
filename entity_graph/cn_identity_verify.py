"""Independent source, dependency and point-in-time checks for registered joins."""
from collections import defaultdict
import hashlib
from datetime import datetime
from zoneinfo import ZoneInfo
from .production import BASE,read
from .store import encoded
from .gleif_extract import zipped_rows
from .identity_review import registration_key,lei_checksum
from .cn_identity_proofs import registration_witnesses
from .cn_identity_review import verify_history,identity_changes,conflicts_and_current

def verify(root,store):
    audit=read(root/'cn_gleif_authority_audit.json');anchors=read(root/'registered_identity_anchors.json')
    raw_validation=read(root/'cn_identity_page_validation.json')
    assert raw_validation['status']=='passed' and raw_validation['proof_records']==len(anchors)
    raw_checks={r['record_id']:r for r in raw_validation['results']}
    assert set(raw_checks)=={r['record_id'] for r in anchors}
    assert raw_validation['original_pdf_pages']==sum(len(r['original_page_text_hashes']) for r in raw_checks.values())
    candidates={x['lei']:x for x in audit['matches']};keys={tuple(x['registration_key']) for x in candidates.values()}
    registrations=defaultdict(list);matches=set();identities={};count=0
    for raw in zipped_rows(BASE/'source_cache/gleif_lei_20231231.body'):
        count+=1;key=registration_key(raw)
        if key in keys:registrations['|'.join(key)].append({k:raw[k] for k in ('LEI','Entity.LegalName','Entity.EntityStatus','Registration.RegistrationStatus')})
        if raw['LEI'] in candidates:
            assert candidates[raw['LEI']]['row_sha256']==hashlib.sha256(encoded(raw).encode()).hexdigest()
            matches.add(raw['LEI'])
            identities[raw['LEI']]={'name':raw['Entity.LegalName'],'registration_key':list(key)}
    assert matches==set(candidates) and count==audit['archive_rows_scanned']
    assert dict(registrations)==audit['registration_lookup']
    core={r['entity_id']:r for r in read(root/'universe.json')['entities']}
    for anchor in anchors:
        assert lei_checksum(anchor['lei'])
        assert identities[anchor['lei']]=={'name':anchor['legal_name'],'registration_key':anchor['registration_key']}
        assert candidates[anchor['lei']]['entity_id']==anchor['entity_id']
        assert core[anchor['entity_id']]['seed']['symbol']==anchor['code']
        proof=anchor['proof'];number=anchor['registration_key'][1]
        doc=read(BASE/'source_cache'/(proof['source_key']+'.pages.json'))
        witnesses,error=registration_witnesses(doc,anchor['legal_name'],number,anchor['code'])
        assert not error and witnesses==proof['witnesses']
        raw_check=raw_checks[anchor['record_id']]
        assert raw_check['source_key']==proof['source_key'] and raw_check['entity_id']==anchor['entity_id']
        assert raw_check['status']=='passed'
        required_pages={str(p) for w in proof['witnesses'] for p in range(w['start_page'],w['page']+1)}
        assert set(raw_check['original_page_text_hashes'])==required_pages
        receipt=read(BASE/'source_cache'/(proof['source_key']+'.receipt.json'))
        assert receipt['sha256']==raw_check['source_sha256']
        for page,digest in raw_check['original_page_text_hashes'].items():assert hashlib.sha256(doc[int(page)-1].encode('utf8')).hexdigest()==digest
        catalog=read(BASE/'source_cache'/(proof['catalog_source_key']+'.body'))
        rows=[r for r in catalog['announcements'] if r['announcementId']==proof['announcement_id']]
        assert len(rows)==1 and rows[0]['secCode']==anchor['code']
        date=datetime.fromtimestamp(rows[0]['announcementTime']/1000,ZoneInfo('Asia/Shanghai')).date().isoformat()
        assert date==proof['publication_date'] and '/'+date+'/' in rows[0]['adjunctUrl']
        proof_record=store.get_record(anchor['record_id'])[1]
        assert proof_record['entity_id']==anchor['entity_id'] and proof_record['canonical_name']==anchor['legal_name']
        assert proof_record['temporal']['known_from']==anchor['identity_known_from']
        assert anchor['identity_known_from']>=max(proof['known_from'],'2023-12-31T23:59:59.999999Z')
        assert proof_record['temporal']['available_at']==anchor['available_at']
        survivors=[r for r in registrations['|'.join(anchor['registration_key'])] if r['Registration.RegistrationStatus']!='DUPLICATE']
        assert len(survivors)==1 and survivors[0]['LEI']==anchor['lei']
    histories={r['lei']:r for r in read(root/'cn_identity_review.json')['histories']}
    for h in histories.values():verify_history(h)
    reviews=[r for r in read(root/'closed_scope_reviews.json') if r.get('review_method')=='cninfo_exact_registered_identity_bridge']
    anchor_map={r['entity_id']:r for r in anchors};states={}
    for row in reviews:
        cutoff=row['knowledge_cutoff'];anchor=anchor_map[row['entity_id']]
        if cutoff not in states:states[cutoff]=conflicts_and_current(store,cutoff)
        current,conflicts=states[cutoff]
        assert anchor['entity_id'] not in conflicts and anchor['record_id'] in row['evidence_record_ids']
        assert current[anchor['entity_id']]['record_id'] in row['evidence_record_ids']
        assert anchor['identity_known_from']<=cutoff
        assert 'unresolved_full_annual_retrieval' not in anchor['unresolved']
        assert not any(isinstance(x,dict) and anchor['proof']['known_from']<=x['known_from']<=cutoff for x in anchor['unresolved'])
        assert not any(e['attributes']['date'][:10]+'T23:59:59.999999Z'<=cutoff for e in identity_changes(histories[anchor['lei']]))
    return {'status':'passed','original_archive_rows_rechecked':count,'candidate_rows_rechecked':len(matches),
        'admitted_registered_identity_proofs':len(anchors),'new_closed_entity_quarters':len(reviews),
        'original_pdf_pages_reextracted':raw_validation['original_pdf_pages']}
