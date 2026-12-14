"""Full annual-report operating observations; no assertion of direct ownership.

The explicit note-level issuer definition binds the subject. Annual publication
and already-admitted exact legal identity jointly bound public knowledge.
"""
import re,shutil,hashlib
from collections import Counter,defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo
from .production import BASE,WORK,RELEASE,CONTRACT_ROOT,read,write,provenance,base_record
from .store import GraphStore,load_bundle,stable_id,record_id,utc_now
from .expansion import merged
from .canonical import compact
from .historical_insert import insert

PREVIOUS=BASE/'releases/02a-2024q1-2026q2-v9'
OUT=BASE/'operating_v10'

def statement_rejection(statement):
    value=statement['activity']
    if any(x in value for x in ('许可证','批准','许可','禁止','经营范围','业务范围','限制项目')):
        return 'permitted_business_boundary_requires_further_review'
    if any(x in value for x in ('分立','新设公司','子公司主要包括','布局','拟','将从事','计划','未来')):
        return 'historical_or_prospective_or_mixed_subject_statement'
    if len(value)>350:return 'long_mixed_activity_list_requires_further_review'
    return None

def document_identity(pages,name,code):
    first=''.join(compact(p) for p in pages[:20])
    if not (compact(name) in ''.join(compact(p) for p in pages[:4]) or
            re.search(r'(?:公司(?:的)?(?:法定)?中文名称|中文全称|法定中文名称|公司名称)[^。；]{0,60}'+re.escape(compact(name)),first)):
        return False
    return bool(re.search(r'(?:股票代码|证券代码)[^。；]{0,55}'+re.escape(code)+r'(?!\d)',first))

def observations():
    records=[(k,r) for k,r in load_bundle(PREVIOUS/'records.jsonl') if k!='snapshot']
    by_id={r['record_id']:r for _,r in records}
    core={r['entity_id']:r for r in read(PREVIOUS/'universe.json')['entities']}
    accepted=[];screened=[]
    for row in read(OUT/'principal_activity_candidates.json'):
        result={k:row[k] for k in ('entity_id','code','source_key')};result['rejected_statements']=[]
        if row['state']!='candidate_for_semantic_review':
            result['state']='no_unambiguous_bounded_note';screened.append(result);continue
        match=row['matches'][0];pages=read(BASE/'source_cache'/(row['source_key']+'.pages.json'))
        assert core[row['entity_id']]['seed']['symbol']==row['code']
        if not document_identity(pages,match['name'],row['code']):
            result['state']='issuer_cover_or_security_code_unresolved';screened.append(result);continue
        original=read(BASE/'source_cache'/(row['catalog_source_key']+'.body'))
        catalog=[r for r in original['announcements'] if r['announcementId']==row['announcement_id']]
        assert len(catalog)==1 and catalog[0]['secCode']==row['code']
        source=catalog[0]
        assert source['announcementTime']==row['announcement_time'] and source['adjunctUrl']==row['adjunct_url']
        assert '2022' in source['announcementTitle'] and '摘要' not in source['announcementTitle']
        date=datetime.fromtimestamp(source['announcementTime']/1000,ZoneInfo('Asia/Shanghai')).date().isoformat()
        assert '/'+date+'/' in source['adjunctUrl']
        receipt=read(BASE/'source_cache'/(row['source_key']+'.receipt.json'))
        assert receipt['url'].endswith(source['adjunctUrl'])
        identity=by_id[match['identity_record_id']]
        assert identity['entity_id']==row['entity_id'] and identity['canonical_name']==match['name']
        assert identity['temporal']['known_from']==match['identity_known_from']
        groups=defaultdict(list)
        for block in match['blocks']:
            for statement in block['statements']:
                reason=statement_rejection(statement)
                if reason:result['rejected_statements'].append({'text':statement['text'],'reason':reason});continue
                groups[statement['reporting_scope']].append({**statement,'note_start_page':block['start_page'],'note_end_page':block['end_page']})
        for scope,statements in groups.items():
            accepted.append({**{k:row[k] for k in ('entity_id','code','source_key','catalog_source_key','announcement_id','adjunct_url','title')},
                'legal_name':match['name'],'identity_record_id':identity['record_id'],'identity_known_from':match['identity_known_from'],
                'publication_date':date,'publication_known_from':date+'T15:59:59.999999Z',
                'known_from':max(date+'T15:59:59.999999Z',match['identity_known_from']),
                'report_year':2022,'reporting_scope':scope,'statements':statements})
        result['state']='accepted_explicit_activity_subset' if groups else 'unresolved_semantic_boundary'
        screened.append(result)
    # Two different announcement bytes are retained as separate observations,
    # even if the statement is unchanged. Absence is never a termination event.
    return records,sorted(accepted,key=lambda r:(r['known_from'],r['publication_date'],r['entity_id'],r['source_key'])),screened

def make_observation(row,identity):
    driver=row['reporting_scope']+'_disclosed_principal_activities'
    xid=stable_id('exp','cninfo-full-annual-principal-activity',[row['entity_id'],driver])
    pages=sorted({p for s in row['statements'] for p in range(s['note_start_page'],s['note_end_page']+1)})
    p=merged(identity['provenance'],
        provenance(row['source_key'],'cninfo_disclosure',row['publication_known_from'],'PDF-pages='+','.join(map(str,pages))+';2022-principal-activity-note'),
        provenance(row['catalog_source_key'],'cninfo_disclosure',row['publication_known_from'],'announcementId='+row['announcement_id']+';publication-metadata'))
    r=base_record('exposure',xid,p)
    assert r['temporal']['known_from']==row['known_from']
    boundary=('Issuer and subsidiaries as collectively reported. This consolidated reporting boundary does not assert direct issuer operations, legal equity, voting rights or control of any named subsidiary. '
        if row['reporting_scope']=='issuer_and_subsidiaries' else
        'Issuer-reported activities; the statement does not resolve direct issuer versus consolidated operations. No direct legal-entity operating attribution is inferred. ')
    r.update(exposure_id=xid,entity_id=row['entity_id'],exposure_kind='revenue_driver',driver_id=driver,
        driver_channel_id='business_model',target_channel_id='revenue',sensitivity='structural',
        scope={'entity_ids':[row['entity_id']],'business_segments':list(dict.fromkeys(s['activity'] for s in row['statements'])),
            'description':boundary+'Fiscal 2022 principal-activity observation, public on '+row['publication_date']+'. Latest disclosed observation, not evidence of continuous operation. Unknown economic start/end remain null; omission is not expiration. No customer, supplier, revenue share, geographic mix, quantitative sensitivity or return direction inferred.'})
    r['record_id']=record_id('exposure',r)
    return r

def main():
    if WORK.name!='production_work_v15' or RELEASE!='02a-2024q1-2026q2-v10':raise RuntimeError('Fresh v10 required')
    if (WORK/'graph.sqlite').exists():raise RuntimeError('Never overwrite a production admission')
    records,observed,screened=observations();facts={r['record_id']:r for _,r in records}
    additions=[]
    for row in observed:
        r=make_observation(row,facts[row['identity_record_id']]);row['record_id']=r['record_id'];row['exposure_id']=r['exposure_id']
        additions.append(('exposure',r))
    projected,crosswalk,added=insert(records,additions,RELEASE)
    mapping={r['input_record_id']:r['record_id'] for r in added}
    assert all(not r['reasons'] and r['original_record_id']==r['projected_record_id'] for r in crosswalk)
    WORK.mkdir(exist_ok=True)
    store=GraphStore(WORK/'graph.sqlite',CONTRACT_ROOT)
    with store.transaction():
        for kind,r in projected:store.append(kind,r)
    store.close()
    names=('universe.json','field_history_ingestion.json','accounting_consolidation_coverage.json','cninfo_admission.json',
        'apple_supplier_admission.json','market_admission.json','shareholder_admission.json','operating_exposure_admission.json',
        'eligibility_evidence.json','qdii_mapping_admission.json','mapping_lifecycle_admission.json','canonical_identity_resolutions.json',
        'closed_scope_reviews.json','canonical_identity_review.json','gleif_authority_audit.json','registered_identity_anchors.json',
        'cn_identity_admission.json','cn_gleif_authority_audit.json','disclosure_collection.json','registration_proofs.json',
        'historical_insertion_report.json','cn_identity_review.json','cn_identity_page_validation.json','cn_identity_visual_review.json',
        'cn_identity_candidate_history.json')
    for name in names:shutil.copy2(PREVIOUS/name,WORK/name)
    for row in observed:row['record_id']=mapping[row['record_id']]
    report={'admitted_records':len(observed),'distinct_core_entities':len({r['entity_id'] for r in observed}),
        'unique_exposures':len({r['exposure_id'] for r in observed}),'by_reporting_scope':dict(Counter(r['reporting_scope'] for r in observed)),
        'reviewed_at':utc_now(),'review_method':'bounded_financial_note_and_explicit_subject_with_conservative_semantic_exclusions',
        'complete_exposure_review':False,'parent_facts_byte_identical':len(records),'admissions':observed,'screened_reports':screened}
    write(WORK/'principal_activity_admission.json',report)
    write(WORK/'parent_release.json',{'release_id':PREVIOUS.name,'records_sha256':read(PREVIOUS/'manifest.json')['records_sha256'],
        'projection_crosswalk':'record_projection.json','preservation':'All parent facts remain byte-identical; only newly recovered operating exposures are added.'})
    write(WORK/'record_projection.json',{'source_release':PREVIOUS.name,'target_release':RELEASE,'rows':crosswalk})
    print({k:v for k,v in report.items() if k not in ('admissions','screened_reports')},flush=True)

if __name__=='__main__':main()
