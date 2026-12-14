"""Verify actual source pages, issuer joins, reporting boundary and PIT selection."""
from collections import defaultdict
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
import hashlib
from .production import BASE,read
from .business_notes import principal_notes
from .principal_activity_admit import document_identity,statement_rejection
from schema_validation.validate import instant

def verify(root,store):
    report=read(root/'principal_activity_admission.json');rows=report['admissions']
    raw=read(root/'principal_activity_page_validation.json')
    assert raw['status']=='passed' and raw['proof_records']==len(rows)
    checked={r['record_id']:r for r in raw['results']}
    assert len(checked)==len(rows) and set(checked)=={r['record_id'] for r in rows}
    groups=defaultdict(list);checks=0
    for row in rows:
        fact=store.get_record(row['record_id'])[1];identity=store.get_record(row['identity_record_id'])[1]
        pages=read(BASE/'source_cache'/(row['source_key']+'.pages.json'))
        assert document_identity(pages,row['legal_name'],row['code'])
        blocks=principal_notes(pages,row['legal_name'])
        expected=[{**s,'note_start_page':b['start_page'],'note_end_page':b['end_page']} for b in blocks for s in b['statements']
            if not statement_rejection(s) and s['reporting_scope']==row['reporting_scope']]
        assert row['statements']==expected
        catalog=read(BASE/'source_cache'/(row['catalog_source_key']+'.body'))
        source=[r for r in catalog['announcements'] if r['announcementId']==row['announcement_id']]
        assert len(source)==1 and source[0]['secCode']==row['code']
        date=datetime.fromtimestamp(source[0]['announcementTime']/1000,ZoneInfo('Asia/Shanghai')).date().isoformat()
        assert date==row['publication_date'] and '/'+date+'/' in source[0]['adjunctUrl']
        assert identity['entity_id']==fact['entity_id']==row['entity_id']
        assert identity['canonical_name']==row['legal_name'] and identity['temporal']['known_from']==row['identity_known_from']
        assert fact['temporal']['known_from']==row['known_from']==max(row['identity_known_from'],date+'T15:59:59.999999Z')
        assert fact['temporal']['valid_from'] is None and fact['temporal']['valid_to'] is None
        assert fact['scope']['entity_ids']==[row['entity_id']]
        assert fact['scope']['business_segments']==list(dict.fromkeys(s['activity'] for s in expected))
        assert fact['driver_id']==row['reporting_scope']+'_disclosed_principal_activities'
        assert fact['exposure_kind']=='revenue_driver' and fact['sensitivity']=='structural'
        assert 'not evidence of continuous operation' in fact['scope']['description']
        raw_check=checked[row['record_id']];receipt=read(BASE/'source_cache'/(row['source_key']+'.receipt.json'))
        assert raw_check['source_sha256']==receipt['sha256'] and raw_check['source_key']==row['source_key']
        assert raw_check['entity_id']==row['entity_id'] and raw_check['status']=='passed'
        expected_pages=set(range(1,min(20,len(pages))+1))|{p for s in expected for p in range(s['note_start_page'],s['note_end_page']+1)}
        assert set(raw_check['original_page_text_hashes'])=={str(p) for p in expected_pages}
        for page,digest in raw_check['original_page_text_hashes'].items():
            assert hashlib.sha256(pages[int(page)-1].encode('utf8')).hexdigest()==digest
        groups[fact['exposure_id']].append((row,fact))
    states={}
    def selected(at,mode='public_information_replay'):
        key=(at,mode)
        if key not in states:states[key]={r['exposure_id']:r for r in store.select('exposure',known_at=at,mode=mode)}
        return states[key]
    amendments=0
    for xid,versions in groups.items():
        versions.sort(key=lambda item:(item[1]['temporal']['known_from'],item[1]['recorded_at']))
        first=versions[0][1];before=(instant(first['temporal']['known_from'])-timedelta(microseconds=1)).isoformat().replace('+00:00','Z')
        assert xid not in selected(before);checks+=1
        for index,(row,fact) in enumerate(versions):
            at=fact['temporal']['known_from'];known=[f for _,f in versions if f['temporal']['known_from']<=at]
            assert selected(at)[xid]['record_id']==known[-1]['record_id'];checks+=1
            assert xid not in selected(at,'operational_replay');checks+=1
            assert selected(fact['temporal']['available_at'],'operational_replay')[xid]['record_id']==fact['record_id'];checks+=1
            if index:
                assert fact['supersedes_record_id']==versions[index-1][1]['record_id'];amendments+=1
                assert row['publication_date']>=versions[index-1][0]['publication_date']
    assert raw['original_pdf_pages']==sum(len(r['original_page_text_hashes']) for r in checked.values())
    return {'status':'passed','admitted_records':len(rows),'unique_exposures':len(groups),
        'original_pdf_pages_reextracted':raw['original_pdf_pages'],'pit_boundary_checks':checks,
        'additional_disclosure_revisions':amendments,'original_identity_and_publication_metadata_checked':True,
        'permitted_business_not_admitted':True,'no_direct_issuer_or_control_inference':True}
