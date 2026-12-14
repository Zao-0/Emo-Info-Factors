"""Admit fiscal-period-specific principal activities from the full core catalog.

Different fiscal periods are distinct observations, so a late correction of an
old annual report cannot supersede a newer reporting period's evidence.
"""
from collections import defaultdict,Counter
from copy import deepcopy
import hashlib,re,shutil
from .production import BASE,WORK,RELEASE,CONTRACT_ROOT,read,write,provenance,base_record
from .store import GraphStore,load_bundle,stable_id,record_id,utc_now
from .expansion import merged
from .business_notes import principal_notes
from .principal_activity_admit import document_identity,statement_rejection
from .historical_insert import insert
from .full_annual_history import OUT,PARENT,full_report_year

def period_on_cover(pages,year):
    text=''.join(''.join(p.split()) for p in pages[:4])
    for y,last in ((2022,'二'),(2023,'三'),(2024,'四'),(2025,'五')):
        for zero in ('零','〇','○'):text=text.replace('二'+zero+'二'+last,str(y))
    return bool(re.search(str(year)+r'年',text))

def amended_rank(title):
    if any(t in title for t in ('更新前','更正前','修订前')):return 0
    if any(t in title for t in ('修订','更新后','更正后')):return 2
    return 1

def select_observations():
    records=[(k,r) for k,r in load_bundle(PARENT/'records.jsonl') if k!='snapshot']
    profiles=defaultdict(list)
    for k,r in records:
        if k=='entity':profiles[r['entity_id']].append(r)
    existing={(r['source_key'],r['reporting_scope']) for r in read(PARENT/'principal_activity_admission.json')['admissions']}
    extraction={r['source_key']:r for r in read(OUT/'extraction_results.json')}
    selected=[];screened=[]
    for row in read(OUT/'download_results.json'):
        item={k:row[k] for k in ('entity_id','code','source_key','report_year')};item['rejected_statements']=[]
        e=extraction.get(row['source_key'])
        if row['download_status']!='retained' or not e or e['status']!='extracted':
            item['state']='source_or_extraction_unresolved';screened.append(item);continue
        cache=BASE/'source_cache'/e['cache_file']
        assert hashlib.sha256(cache.read_bytes()).hexdigest()==e['cache_sha256']
        pages=read(cache);matches=[]
        if not period_on_cover(pages,row['report_year']):
            item['state']='report_period_not_corroborated_on_cover';screened.append(item);continue
        assert full_report_year(row['announcementTitle'])==row['report_year']
        for name in sorted({r['canonical_name'] for r in profiles[row['entity_id']]}):
            if len(name)<7 or not document_identity(pages,name,row['code']):continue
            blocks=principal_notes(pages,name)
            if blocks:matches.append((name,blocks))
        if len(matches)!=1:
            item['state']='no_unambiguous_issuer_principal_note';screened.append(item);continue
        name,blocks=matches[0]
        identity=min((r for r in profiles[row['entity_id']] if r['canonical_name']==name),key=lambda r:(r['temporal']['known_from'],r['recorded_at']))
        groups=defaultdict(list)
        for block in blocks:
            for s in block['statements']:
                reason=statement_rejection(s)
                if reason:item['rejected_statements'].append({'text':s['text'],'reason':reason});continue
                groups[s['reporting_scope']].append({**s,'note_start_page':block['start_page'],'note_end_page':block['end_page']})
        added=0;old=0
        for scope,statements in groups.items():
            if (row['source_key'],scope) in existing:old+=1;continue
            selected.append({**{k:row[k] for k in ('entity_id','code','source_key','catalog_source_key','report_year','publication_date')},
                'announcement_id':row['announcementId'],'title':row['announcementTitle'],'adjunct_url':row['adjunctUrl'],
                'legal_name':name,'identity_record_id':identity['record_id'],'identity_known_from':identity['temporal']['known_from'],
                'publication_known_from':row['publication_date']+'T15:59:59.999999Z',
                'known_from':max(row['publication_date']+'T15:59:59.999999Z',identity['temporal']['known_from']),
                'reporting_scope':scope,'statements':statements,'extraction':e})
            added+=1
        item['state']='accepted_explicit_activity_subset' if added else 'already_admitted_v10' if old else 'unresolved_semantic_boundary'
        screened.append(item)
    # Do not guess the order of conflicting same-day annual versions.
    groups=defaultdict(list)
    for r in selected:groups[(r['entity_id'],r['report_year'],r['reporting_scope'],r['publication_date'])].append(r)
    rejected=set()
    for group in groups.values():
        values={tuple(s['activity'] for s in r['statements']) for r in group}
        if len(values)>1 and (len({amended_rank(r['title']) for r in group})<len(group)):
            for r in group:rejected.add((r['source_key'],r['reporting_scope']))
    for r in screened:
        if any(key==r['source_key'] for key,_ in rejected):r['state']='ambiguous_same_day_revision_order'
    selected=[r for r in selected if (r['source_key'],r['reporting_scope']) not in rejected]
    return records,sorted(selected,key=lambda r:(r['known_from'],r['publication_date'],amended_rank(r['title']),r['source_key'])),screened

def make_observation(row,identity):
    driver=row['reporting_scope']+'_disclosed_principal_activities'
    # Retain the v10 FY2022 convention; all subsequent years have their own ID.
    token=[row['entity_id'],driver] if row['report_year']==2022 else [row['entity_id'],driver,row['report_year']]
    xid=stable_id('exp','cninfo-full-annual-principal-activity',token)
    pages=sorted({p for s in row['statements'] for p in range(s['note_start_page'],s['note_end_page']+1)})
    p=merged(identity['provenance'],
        provenance(row['source_key'],'cninfo_disclosure',row['publication_known_from'],'PDF-pages='+','.join(map(str,pages))+';principal-activity-note;report-year='+str(row['report_year'])),
        provenance(row['catalog_source_key'],'cninfo_disclosure',row['publication_known_from'],'announcementId='+row['announcement_id']+';publication-metadata'))
    r=base_record('exposure',xid,p);assert r['temporal']['known_from']==row['known_from']
    scope=('Issuer and subsidiaries as collectively reported; no direct issuer operation, equity, voting rights or control of named subsidiaries inferred. '
        if row['reporting_scope']=='issuer_and_subsidiaries' else
        'Issuer-reported activities; direct issuer versus consolidated operating boundary is unresolved. ')
    r.update(exposure_id=xid,entity_id=row['entity_id'],exposure_kind='revenue_driver',driver_id=driver,
        driver_channel_id='business_model',target_channel_id='revenue',sensitivity='structural',
        scope={'entity_ids':[row['entity_id']],'business_segments':list(dict.fromkeys(s['activity'] for s in row['statements'])),
        'description':scope+'Fiscal '+str(row['report_year'])+' disclosure observation, public on '+row['publication_date']+'. Fiscal periods are separate observations; an older-period correction does not supersede newer-period evidence. Unknown economic start/end remain null. No continuous operation, revenue share, geographic mix, customer or supplier identity, numeric sensitivity or return direction inferred; omission is not termination.'})
    r['record_id']=record_id('exposure',r);return r

def main():
    if WORK.name!='production_work_v16' or RELEASE!='02a-2024q1-2026q2-v11':raise RuntimeError('Fresh v11 required')
    if (WORK/'graph.sqlite').exists():raise RuntimeError('Never overwrite a production admission')
    records,rows,screened=select_observations();by_id={r['record_id']:r for _,r in records};additions=[]
    existing={r['exposure_id'] for k,r in records if k=='exposure'}
    for row in rows:
        r=make_observation(row,by_id[row['identity_record_id']]);row['record_id']=r['record_id'];row['exposure_id']=r['exposure_id']
        assert r['exposure_id'] not in existing,'Existing exposure requires an explicit historical-chain migration'
        additions.append(('exposure',r))
    projected,crosswalk,added=insert(records,additions,RELEASE)
    assert all(not r['reasons'] for r in crosswalk)
    mapping={r['input_record_id']:r['record_id'] for r in added}
    WORK.mkdir(exist_ok=True);store=GraphStore(WORK/'graph.sqlite',CONTRACT_ROOT)
    with store.transaction():
        for k,r in projected:store.append(k,r)
    store.close()
    # Copy only build inputs from the previous working inventory, as frozen in
    # its immutable release. Never carry old snapshots or derived QA forward.
    input_names=[p.name for p in (BASE/'production_work_v15').glob('*.json')]
    for name in input_names:
        if name in ('parent_release.json','record_projection.json'):continue
        if (PARENT/name).exists():shutil.copy2(PARENT/name,WORK/name)
    for row in rows:row['record_id']=mapping[row['record_id']]
    report={'admitted_records':len(rows),'unique_exposures':len({r['exposure_id'] for r in rows}),
        'distinct_core_entities':len({r['entity_id'] for r in rows}),
        'by_report_year':dict(Counter(r['report_year'] for r in rows)),
        'by_reporting_scope':dict(Counter(r['reporting_scope'] for r in rows)),
        'complete_exposure_review':False,'reviewed_at':utc_now(),'parent_facts_byte_identical':len(records),
        'admissions':rows,'screened_reports':screened,'screening_counts':dict(Counter(r['state'] for r in screened))}
    write(WORK/'full_annual_activity_admission.json',report)
    write(WORK/'full_annual_catalog_collection.json',read(OUT/'catalog_collection.json'))
    write(WORK/'full_annual_download_results.json',read(OUT/'download_results.json'))
    write(WORK/'full_annual_extraction_results.json',read(OUT/'extraction_results.json'))
    write(WORK/'full_annual_collection_pause.json',read(OUT/'collection_pause.json'))
    write(WORK/'parent_release.json',{'release_id':PARENT.name,'records_sha256':read(PARENT/'manifest.json')['records_sha256'],
        'projection_crosswalk':'record_projection.json','preservation':'All parent facts remain byte-identical; additional fiscal-period-specific operating observations are appended.'})
    write(WORK/'record_projection.json',{'source_release':PARENT.name,'target_release':RELEASE,'rows':crosswalk})
    print({k:v for k,v in report.items() if k not in ('admissions','screened_reports')},flush=True)

if __name__=='__main__':main()
