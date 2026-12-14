"""Validate the full issuer catalog, source inventory and admitted fiscal facts."""
from collections import defaultdict,Counter
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
import hashlib
from .production import BASE,read
from .full_annual_history import full_report_year
from .full_annual_activities import period_on_cover,amended_rank
from .principal_activity_admit import document_identity,statement_rejection
from .business_notes import principal_notes
from schema_validation.validate import instant

def verify(root,store):
    catalog=read(root/'full_annual_catalog_collection.json');core={r['entity_id']:r for r in read(root/'universe.json')['entities']}
    assert catalog['issuer_count']==len(catalog['catalogs'])==650
    sources={};seen=set()
    for c in catalog['catalogs']:
        assert c['entity_id'] not in seen and core[c['entity_id']]['seed']['symbol']==c['code'];seen.add(c['entity_id'])
        original={};totals=set()
        for page,key in enumerate(c['catalog_keys'],1):
            receipt=read(BASE/'source_cache'/(key+'.receipt.json'));form=receipt['request_form']
            assert form['stock'].split(',')[0]==c['code'] and form['pageNum']==page
            assert form['seDate']=='2023-01-01~2026-06-30' and form['category']=='category_ndbg_szsh;'
            raw=read(BASE/'source_cache'/(key+'.body'));totals.add(raw['totalAnnouncement'])
            for r in raw.get('announcements') or []:
                assert r['secCode']==c['code'];original[r['announcementId']]={**r,'catalog_source_key':key}
        assert len(totals)==1 and len(original)==next(iter(totals))==c['totalAnnouncement']==c['unique_announcements']
        expected={r['announcementId'] for r in original.values() if r['adjunctType']=='PDF' and full_report_year(r['announcementTitle']) is not None}
        assert expected=={r['announcementId'] for r in c['rows']} and c['catalog_count_consistent']
        for r in c['rows']:
            raw=original[r['announcementId']]
            assert all(raw[k]==r[k] for k in raw)
            date=datetime.fromtimestamp(r['announcementTime']/1000,ZoneInfo('Asia/Shanghai')).date().isoformat()
            assert r['publication_date']==date and '/'+date+'/' in r['adjunctUrl']
            assert r['report_year']==full_report_year(r['announcementTitle'])
            sources[r['source_key']]={**r,'entity_id':c['entity_id'],'code':c['code']}
    downloads=read(root/'full_annual_download_results.json');pause=read(root/'full_annual_collection_pause.json')
    assert len(downloads)==len(sources) and {r['source_key'] for r in downloads}==set(sources)
    assert dict(Counter(r['download_status'] for r in downloads))==pause['counts']
    retained={r['source_key']:r for r in downloads if r['download_status']=='retained'}
    extraction={r['source_key']:r for r in read(root/'full_annual_extraction_results.json')}
    assert set(extraction)==set(retained)
    for key,row in retained.items():
        receipt=read(BASE/'source_cache'/(key+'.receipt.json'));meta=extraction[key]
        assert meta['status']=='extracted' and row['sha256']==receipt['sha256']==meta['source_sha256']
        assert hashlib.sha256((BASE/'source_cache'/meta['cache_file']).read_bytes()).hexdigest()==meta['cache_sha256']
    report=read(root/'full_annual_activity_admission.json');rows=report['admissions'];raw=read(root/'full_annual_page_validation.json')
    checks={r['record_id']:r for r in raw['results']};assert raw['status']=='passed' and raw['proof_records']==len(rows)==len(checks)
    boundary_checks=0;q2_future=0
    q2={r['record_id'] for r in store.select('exposure',known_at='2026-03-31T23:59:59.999999Z')}
    for row in rows:
        r=store.get_record(row['record_id'])[1];i=store.get_record(row['identity_record_id'])[1];source=sources[row['source_key']]
        assert source['entity_id']==row['entity_id']==r['entity_id']==i['entity_id']
        assert row['report_year']==source['report_year'] and row['extraction']==extraction[row['source_key']]
        pages=read(BASE/'source_cache'/row['extraction']['cache_file'])
        assert period_on_cover(pages,row['report_year']) and document_identity(pages,row['legal_name'],row['code'])
        assert i['canonical_name']==row['legal_name'] and row['identity_known_from']==i['temporal']['known_from']
        expected=[{**s,'note_start_page':b['start_page'],'note_end_page':b['end_page']} for b in principal_notes(pages,row['legal_name']) for s in b['statements'] if not statement_rejection(s) and s['reporting_scope']==row['reporting_scope']]
        assert row['statements']==expected
        assert r['scope']['business_segments']==list(dict.fromkeys(s['activity'] for s in expected))
        assert r['temporal']['known_from']==row['known_from']==max(row['identity_known_from'],source['publication_date']+'T15:59:59.999999Z')
        assert r['temporal']['valid_from'] is None and r['temporal']['valid_to'] is None
        assert 'Fiscal '+str(row['report_year'])+' disclosure observation' in r['scope']['description']
        c=checks[row['record_id']];assert c['source_key']==row['source_key'] and c['source_sha256']==retained[row['source_key']]['sha256']
        expected_pages=set(range(1,min(20,len(pages))+1))|{p for s in expected for p in range(s['note_start_page'],s['note_end_page']+1)}
        assert set(c['original_page_text_hashes'])=={str(p) for p in expected_pages}
        for page,digest in c['original_page_text_hashes'].items():assert hashlib.sha256(pages[int(page)-1].encode('utf8')).hexdigest()==digest
        before=(instant(row['known_from'])-timedelta(microseconds=1)).isoformat().replace('+00:00','Z')
        assert row['record_id'] not in {r['record_id'] for r in store.select('exposure',known_at=before)}
        assert row['record_id'] in {r['record_id'] for r in store.select('exposure',known_at=row['known_from'])}
        assert row['record_id'] not in {r['record_id'] for r in store.select('exposure',known_at=row['known_from'],mode='operational_replay')}
        assert row['record_id'] in {r['record_id'] for r in store.select('exposure',known_at=r['temporal']['available_at'],mode='operational_replay')};boundary_checks+=4
        if row['known_from']>'2026-03-31T23:59:59.999999Z':assert row['record_id'] not in q2;q2_future+=1
    assert raw['original_pdf_pages']==sum(len(c['original_page_text_hashes']) for c in checks.values())
    return {'status':'passed','closed_issuer_catalogs':len(seen),'catalog_full_reports':len(sources),
        'retained_original_reports':len(retained),'not_collected_at_user_pause':pause['counts']['not_collected_at_user_pause'],
        'admitted_records':len(rows),'original_pdf_pages_reextracted':raw['original_pdf_pages'],
        'pit_boundary_checks':boundary_checks,'q2_intraperiod_records_excluded_from_opening_snapshot':q2_future,
        'separate_fiscal_observations_not_continuous_operation':True}
