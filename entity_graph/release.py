"""Freeze ten truthful PIT manifests and run release-quality checks.

Schema/PIT validity and full-scope completion are independent gates. An
incomplete product must never be marked ready for the 03 production pipeline.
"""
from workspace_paths import workspace_path
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import unicodedata
from zoneinfo import ZoneInfo
from .production import *
from .contract import SOURCE_FILE
from .store import economic_active
from schema_validation.validate import validate_bundle, instant, known, available, canonical_hash, walk, ROOT


def ownership_cycles(relationships):
    """Flag cross holdings separately from the parent hierarchy."""
    graph=defaultdict(set)
    for r in relationships:
        if r['relationship_type'] in ('owned_by','subsidiary_of'):
            graph[r['source_entity_id']].add(r['target_entity_id'])
        elif r['relationship_type']=='investor_in':
            graph[r['target_entity_id']].add(r['source_entity_id'])
    number={};low={};stack=[];onstack=set();cycles=[]
    def visit(node):
        number[node]=low[node]=len(number);stack.append(node);onstack.add(node)
        for target in graph.get(node,()):
            if target not in number:visit(target);low[node]=min(low[node],low[target])
            elif target in onstack:low[node]=min(low[node],number[target])
        if low[node]==number[node]:
            component=[]
            while True:
                target=stack.pop();onstack.remove(target);component.append(target)
                if target==node:break
            if len(component)>1 or node in graph.get(node,set()):cycles.append(sorted(component))
    for node in list(graph):
        if node not in number:visit(node)
    return sorted(cycles)


def legal_name_audit_key(name):
    # Preserve all scripts, including Japanese kana and accented Latin letters.
    return ''.join(c for c in unicodedata.normalize('NFKC',name).casefold() if c.isalnum())


def first_decision(quarter):
    year=int(quarter[:4]);month=1+3*(int(quarter[-1])-1)
    start=f'{year}-{month:02d}-01'
    specs=[('XSHG','xshg-2019-2026.json','Asia/Shanghai'),('XHKG','xhkg-2023-2026.json','Asia/Hong_Kong'),('XNYS','xnys-2023-2026.json','America/New_York')]
    out=[]
    for code,file,tz in specs:
        path=ROOT/'config/calendars'/file;c=read(path)
        date=next(d for d in c['sessions'] if d>=start)
        time=datetime.fromisoformat(date+'T23:59:59.999999').replace(tzinfo=ZoneInfo(tz)).astimezone(timezone.utc).isoformat().replace('+00:00','Z')
        out.append({'calendar_id':code,'calendar_version':c['calendar_version'],'calendar_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'first_decision_date':date,'first_decision_cutoff':time,'decision_cutoff_version':'local-eod-v1'})
    return min(x['first_decision_cutoff'] for x in out),out


def contract_check():
    manifest=read(CONTRACT_ROOT/'contract_manifest.json')
    for file,sha in manifest['base_files_sha256'].items():
        assert hashlib.sha256(workspace_path(file, root=ROOT).read_bytes()).hexdigest()==sha, 'Base RC1 mutated: '+file
    for file,sha in manifest['files_sha256'].items():
        assert hashlib.sha256((CONTRACT_ROOT/file).read_bytes()).hexdigest()==sha, 'Compatibility contract mutated: '+file
    for path in (workspace_path('schemas', root=ROOT)).glob('*.json'):
        old=read(path);new=read(CONTRACT_ROOT/'schemas'/path.name)
        new['$id']=old['$id']
        if 'schema_version' in old.get('properties',{}):new['properties']['schema_version']=old['properties']['schema_version']
        if path.name=='common.schema.json':new['$defs']['registry_versions']['properties']['sources']=old['$defs']['registry_versions']['properties']['sources']
        assert old==new,'Unauthorized schema semantic change: '+path.name
    old=read(workspace_path('registries/sources_v1.json', root=ROOT));new=read(CONTRACT_ROOT/'registries'/SOURCE_FILE)
    assert all(new['sources'][k]==v for k,v in old['sources'].items())
    return {'status':'passed','base_rc1_unchanged':True,'schema_change_allowlist':'identifiers and source version only','new_official_sources':len(new['sources'])-len(old['sources'])}


def validate_production(store,require_snapshots=True):
    records=list(store.records())
    if require_snapshots:
        counts=Counter((r['quarter'],r['kind']) for k,r in records if k=='snapshot' and r['mode']=='quarterly_historical')
        assert len(counts)==40 and set(counts.values())=={1},'Ten complete quarterly snapshot sets required'
    validate_bundle(records,suite=store.suite)
    source_hashes=set()
    for _,r in records:
        for node in walk(r):
            for ext in node.get('external_sources',[]):
                assert ext['source_id'] not in ('synthetic_database','synthetic_source')
                assert instant(ext['known_from'])<=instant(known(r))
                assert instant(ext['retrieved_at'])<=instant(available(r))
                version=ext['source_version']
                assert version.startswith('sha256:')
                source_hashes.add((version[7:],ext['reference'].split('#')[0]))
    receipts={}
    for path in (BASE/'source_cache').glob('*.receipt.json'):
        row=read(path);receipts[(row['sha256'],row['url'])]=(path,row)
    for sha,url in source_hashes:
        assert (sha,url) in receipts,'Missing retained source '+url
        p,r=receipts[(sha,url)]
        assert r['url']==url
        actual=hashlib.file_digest((p.parent/r['file']).open('rb'),'sha256').hexdigest()
        assert actual==sha,'Source hash mismatch '+url
    for _,r in records:
        for node in walk(r):
            for ext in node.get('external_sources',[]):
                if '/field-modifications?' not in ext['reference']:continue
                p,receipt=receipts[(ext['source_version'][7:],ext['reference'].split('#')[0])]
                data=read(p.parent/receipt['file'])
                pinned=set(ext['reference'].split('#modification_ids=')[1].split(','))
                changes={x['id']:x['attributes'] for x in data['data']}
                assert pinned<=set(changes),'Source history locator is not closed'
                assert all(instant(changes[x]['date'])<=instant(ext['known_from']) for x in pinned),'Future change-log row'
    summary=[];replay_counts=[]
    for _,snap in store.records('snapshot'):
        expected=store.select(snap['kind'],known_at=snap['knowledge_cutoff'])
        assert sorted(x['record_id'] for x in expected)==snap['members']
        for r in expected:
            assert instant(known(r))<=instant(snap['knowledge_cutoff'])
            assert economic_active(r,snap['knowledge_cutoff'])
        replay_counts.append(len(expected))
    config=read(ROOT/'config/entity_graph_history_2024q1_2026q2.json')
    for q in config['snapshot_policy']['quarters']:
        state=store.state(known_at=q['knowledge_cutoff'])
        # An imported 2026 pipeline cannot pretend it operated in 2024-2026Q2.
        assert not any(store.state(known_at=q['knowledge_cutoff'],mode='operational_replay').values())
        parents={r['entity_id']:r['parent_entity_ids'] for r in state['entity']}
        def visit(node,path):
            assert node not in path,'Hierarchy cycle'
            for parent in parents.get(node,[]):visit(parent,path|{node})
        for node in parents:visit(node,set())
        summary.append({'quarter':q['quarter'],'knowledge_cutoff':q['knowledge_cutoff'],'ownership_cycle_components':ownership_cycles(state['relationship']),**{k:len(v) for k,v in state.items()}})
    # Exercise the actual 2026 contract amendment across the Q2 opening cutoff.
    early=store.select('relationship',known_at='2026-03-31T23:59:59.999999Z')
    late=store.select('relationship',known_at='2026-06-30T23:59:59.999999Z')
    assert all(instant(known(r))<instant('2026-04-01T00:00:00Z') for r in early)
    assert any(r.get('supersedes_record_id') for r in late)
    temporal={k:{field:sum(r['temporal'][field] is None for _,r in store.records(k)) for field in ('valid_from','valid_to')} for k in CORE_KINDS}
    return {'schema_validation':'passed','snapshot_replay_equality':'passed' if require_snapshots else 'not_run','no_future_information':'passed','source_hashes_checked':len(source_hashes),'operational_replay_backfill_exclusion':'passed','hierarchy_cycle_check':'passed','quarterly_coverage':summary,'record_counts':dict(Counter(k for k,r in records)),'admitted_core_record_count':sum(k in CORE_KINDS for k,r in records),'unique_counts':{k:len({r[{'entity':'entity_id','relationship':'relationship_id','exposure':'exposure_id','security_mapping':'mapping_id'}[k]] for _,r in store.records(k)}) for k in CORE_KINDS},'amendment_count':sum('supersedes_record_id' in r for k,r in records),'expired_record_count':sum(r.get('temporal',{}).get('valid_to') is not None for k,r in records),'inactive_entity_revisions':sum(r.get('status')=='inactive' and bool(r.get('supersedes_record_id')) for _,r in store.records('entity')),'temporal_null_counts':temporal}


def main():
    work=WORK;store=GraphStore(work/'graph.sqlite',CONTRACT_ROOT)
    config=read(ROOT/'config/entity_graph_history_2024q1_2026q2.json');calendars=[]
    for q in config['snapshot_policy']['quarters']:
        cutoff,meta=first_decision(q['quarter']);calendars.append({'quarter':q['quarter'],'markets':meta})
        store.freeze(quarter=q['quarter'],knowledge_cutoff=q['knowledge_cutoff'],first_decision_cutoff=cutoff,release_id=RELEASE,recorded_at=utc_now(),registry_versions=REG)
    output=BASE/'releases'/RELEASE;output.mkdir(parents=True,exist_ok=True)
    sha=store.export_bundle(output/'records.jsonl')
    qa=validate_production(store);qa['contract_validation']=contract_check()
    u=read(work/'universe.json');history=read(work/'history_ingestion.json') if (work/'history_ingestion.json').exists() else []
    field_history=read(work/'field_history_ingestion.json') if (work/'field_history_ingestion.json').exists() else {'entities':[],'unresolved':[]}
    all_records=list(store.records());core_ids={x['entity_id'] for x in u['entities']}
    cn=read(work/'cninfo_admission.json') if (work/'cninfo_admission.json').exists() else {}
    apple=read(work/'apple_supplier_admission.json') if (work/'apple_supplier_admission.json').exists() else {}
    shareholder=read(work/'shareholder_admission.json') if (work/'shareholder_admission.json').exists() else {}
    risk_by_entity=defaultdict(list)
    for row in cn.get('risk_observations',[]):risk_by_entity[row['entity_id']].append(row)
    from .eligibility import risk_state
    eligibility=read(work/'eligibility_evidence.json') if (work/'eligibility_evidence.json').exists() else {'events':[],'catalogs':[]}
    risk_events=defaultdict(list)
    for event in eligibility['events']:risk_events[event['entity_id']].append(event)
    for name in ('cninfo_admission.json','apple_supplier_admission.json','market_admission.json','shareholder_admission.json','parent_release.json','operating_exposure_admission.json','eligibility_evidence.json','canonical_identity_resolutions.json','record_projection.json','canonical_projection_report.json','qdii_mapping_admission.json','mapping_lifecycle_admission.json','closed_scope_reviews.json','canonical_identity_review.json','gleif_authority_audit.json'):
        if (work/name).exists():write(output/name,read(work/name))
    for name in ('registered_identity_anchors.json','cn_identity_admission.json','cn_gleif_authority_audit.json',
                 'disclosure_collection.json','registration_proofs.json','historical_insertion_report.json','cn_identity_review.json',
                 'cn_identity_page_validation.json','cn_identity_visual_review.json','cn_identity_candidate_history.json',
                 'principal_activity_admission.json','principal_activity_page_validation.json','principal_activity_visual_review.json',
                 'full_annual_activity_admission.json','full_annual_catalog_collection.json','full_annual_download_results.json',
                 'full_annual_extraction_results.json','full_annual_collection_pause.json','full_annual_page_validation.json','full_annual_visual_review.json',
                 'hk_counter_admission.json'):
        if (work/name).exists():write(output/name,read(work/name))
    core_rows=[]
    for q in qa['quarterly_coverage']:
        state=store.state(known_at=q['knowledge_cutoff'])
        q['core_entity_candidates_present']=sum(r['entity_id'] in core_ids for r in state['entity'])
        q['auxiliary_entities_present']=q['entity']-q['core_entity_candidates_present']
        q['verified_eligible_core_entities']=0
        q['excluded_from_eligible_core_by_observed_risk']=sum(risk_state(rows,q['knowledge_cutoff'])['eligibility']=='excluded_documented_adverse_state' for rows in risk_events.values()) if risk_events else sum(any(r['known_from']<=q['knowledge_cutoff'] for r in rows) for rows in risk_by_entity.values())
        q['eligibility_pending']=len(core_ids)-q['excluded_from_eligible_core_by_observed_risk']
        q['core_legal_names_resolved']=sum(x['legal_name_status']=='resolved' and x.get('legal_name_resolved_known_from','2023-01-01T00:00:00Z')<=q['knowledge_cutoff'] for x in u['entities'])
        q['core_with_security_mapping']=len({r['entity_id'] for r in state['security_mapping']} & core_ids)
        q['core_with_named_relationship']=len({eid for r in state['relationship'] for eid in (r['source_entity_id'],r['target_entity_id'])} & core_ids)
        q['core_with_exposure']=len({r['entity_id'] for r in state['exposure']} & core_ids)
        directory=output/'snapshots'/q['quarter'];directory.mkdir(parents=True,exist_ok=True)
        write(directory/'snapshot_refs.json',{r['kind']:{'snapshot_id':r['snapshot_id'],'record_id':r['record_id'],'members_sha256':r['members_sha256']} for _,r in store.records('snapshot') if r['quarter']==q['quarter']})
        for kind,rows in state.items():
            path=directory/(kind+'.jsonl')
            content=''.join(encoded(r)+'\n' for r in sorted(rows,key=lambda r:r['record_id']))
            if path.exists() and path.read_text(encoding='utf8')!=content:raise RuntimeError('Frozen quarter export changed: '+str(path))
            path.write_text(content,encoding='utf8',newline='\n')
    for item in u['entities']:
        eid=item['entity_id'];related=[r for k,r in all_records if k=='relationship' and eid in (r['source_entity_id'],r['target_entity_id'])]
        core_rows.append({'entity_id':eid,'category':item['category'],'legal_name_status':item['legal_name_status'],'risk_eligibility':'pending_verification','profile_records':sum(k=='entity' and r['entity_id']==eid for k,r in all_records),'distinct_relationships':len({r['relationship_id'] for r in related}),'exposure_records':sum(k=='exposure' and r['entity_id']==eid for k,r in all_records),'security_mapping_records':sum(k=='security_mapping' and r['entity_id']==eid for k,r in all_records),'operating_exposure_completeness':'unresolved','zero_counts_mean':'no_admitted_assertion_not_evidence_of_absence'})
    write(output/'entity_completeness.json',core_rows)
    names_index=defaultdict(list)
    for r in store.select('entity',known_at='2026-06-30T23:59:59.999999Z'):
        names_index[legal_name_audit_key(r['canonical_name'])].append({'entity_id':r['entity_id'],'name':r['canonical_name'],'core':r['entity_id'] in core_ids})
    duplicate_names=[{'normalized_name':name,'candidates':rows,'state':'unresolved_cross_source_identity; no silent ID merge'} for name,rows in names_index.items() if len(rows)>1]
    write(output/'canonical_resolution_unresolved.json',duplicate_names)
    source_runs={}
    for name in ('cninfo_downloads.json','cninfo_targeted_downloads.json','cninfo_unlabeled_downloads.json'):
        path=BASE/'expansion_20260923'/name
        if path.exists():source_runs[name]=dict(Counter(r['download_status'] for r in read(path)))
    catalogs=[]
    for year in (2022,2023,2024,2025):
        path=BASE/'expansion_20260923'/f'cninfo_index_{year}.json'
        if path.exists():
            data=read(path);catalogs.append({k:data[k] for k in ('report_year','initial_total','unique_announcements','catalog_count_consistent')})
    write(output/'source_collection_coverage.json',{'download_runs':source_runs,'catalogs':catalogs,'complete_catalog_verified':False,'admitted_profiles_by_report_year':dict(Counter(r['report_year'] for r in cn.get('admissions',[]))),'admitted_issuers_by_report_year':{str(y):len({r['entity_id'] for r in cn.get('admissions',[]) if r['report_year']==y}) for y in (2022,2023,2024,2025)}})
    consolidation_path=work/'accounting_consolidation_unresolved.json'
    if (work/'accounting_consolidation_coverage.json').exists():consolidation_report=read(work/'accounting_consolidation_coverage.json')
    else:
        consolidation=read(consolidation_path) if consolidation_path.exists() else []
        consolidation_report={'raw_source_observation_count':len(consolidation),'counts_by_source':dict(Counter(x['source_key'] for x in consolidation)),'admitted_relationship_count':0,'reason':'Accounting consolidation is not automatically legal share ownership, voting rights or operational control.','retained_rows':str(consolidation_path)}
    write(output/'accounting_consolidation_coverage.json',consolidation_report)
    mapped={r['entity_id'] for k,r in all_records if k=='security_mapping'}&core_ids
    hk_mapped={r['entity_id'] for k,r in all_records if k=='security_mapping' and r['exchange_mic']=='XHKG'}
    unresolved=[{'area':'historical_risk_eligibility','count':len(u['entities']),'state':'pending_verification','reason':'No issuer-by-quarter delisting compliance evidence set has been completed; absence of adverse evidence is not a pass.'},
      {'area':'source_attested_legal_names','unresolved_count':sum(x['legal_name_status']=='unresolved' for x in u['entities']),'state':'complete' if all(x['legal_name_status']=='resolved' for x in u['entities']) else 'unresolved','reason':'Source-attested full names only; PIT first-disclosure dates and cross-source canonical deduplication are separate measures.'},
      {'area':'unlisted_classification','count':sum(x['category']=='unlisted_key_companies' for x in u['entities']),'state':'unresolved','reason':'Private-sector ranking is not proof of exchange listing status.'},
      {'area':'supply_chain_coverage','state':'incomplete','reason':'Named operational supplier/customer history for the planned scope is not comprehensively collected.'},
      {'area':'political_and_state_ownership','state':'unresolved_contract_gap','reason':'Person/committee and distinct equity/voting/LP ledgers lack RC1 contracts; no political transaction or state-control inference admitted.'},
      {'area':'economy_relationships','state':'unresolved_contract_gap','reason':'RC1 lacks typed bilateral trade/policy relation contracts; no macro trade-flow panel admitted.'},
      {'area':'optional_full_lei_history_vintages','received_and_ingested':len(history),'expected':10,'state':'incomplete','alternative':'Official old/new field history processed independently; incomplete ZIPs not admitted.'},
      {'area':'official_field_history','retrieved_entities':len(field_history['entities']),'expected_entities':sum(bool(x.get('lei')) for x in u['entities']),'chain_mismatches':len(field_history['unresolved']),'tracked_fields':field_history.get('tracked_fields',{}),'state':'limited_fields_only'},
      {'area':'intraperiod_change_coverage','state':'incomplete','reason':'Official legal-field history does not cover all business profiles, exposures, securities and relationships.'},
      {'area':'hong_kong_listed_issuer_coverage','mapped_issuers':len(hk_mapped),'mapped_core_issuers':len(hk_mapped&core_ids),'state':'incomplete','reason':'Individual documented dual listings do not complete the HK population.'},
      {'area':'accounting_consolidation','raw_observations':consolidation_report['raw_source_observation_count'],'admitted_relationships':0,'state':'unresolved_contract_gap','reason':'Do not reinterpret accounting consolidation as registered equity or voting control.'},
      {'area':'expiration','explicit_valid_to_records':qa['expired_record_count'],'inactive_entity_revisions':qa['inactive_entity_revisions'],'state':'partial_documented_contract_terms','reason':'Documented half-open contract terms are retained; an observation date is not an economic expiration date.'},
      {'area':'cninfo_annual_summary_coverage','admitted_profiles':cn.get('admitted_profiles',0),'resolved_core_issuers':cn.get('resolved_core_issuers',0),'unresolved_reports':len(cn.get('unresolved_reports',[])),'risk_observations':len(cn.get('risk_observations',[])),'state':'partial','reason':'Catalog pagination was incomplete; targeted retrieval supplements it. Absence of a filing or warning is not a negative risk finding.'},
      {'area':'apple_supplier_refresh','admitted_rows':apple.get('supplier_rows',0),'fiscal_year':2023,'state':'later_years_unresolved','reason':'FY2023 observations become known only in April 2024; no continuity, removal, spending-share or parent-control inference.'}]
    unresolved.append({'area':'ordinary_shareholding_history','admitted_records':shareholder.get('admitted_records',0),'distinct_relationships':shareholder.get('distinct_relationships',0),'issuers':shareholder.get('issuer_count',0),'state':'partial_explicit_table_layout_only','reason':'Corporate ordinary-share observations only. Omitted holders are not assumed to divest. No nominee, fund-product, person, voting, LP or ultimate-state-control inference.'})
    unresolved.append({'area':'cross_source_canonical_deduplication','same_name_candidate_groups':len(duplicate_names),'state':'incomplete','details':'canonical_resolution_unresolved.json'})
    if (work/'mapping_lifecycle_admission.json').exists():
        lifecycle=read(work/'mapping_lifecycle_admission.json')
        unresolved.append({'area':'security_mapping_lifecycle','state':'incomplete','details':'mapping_lifecycle_admission.json',
                           'identified_unresolved_transitions':lifecycle['unresolved'],'reason':lifecycle['coverage']})
    qa.update(qa_generated_at=utc_now(),completion_status='incomplete',ready_for_03_production=False,core_candidates=len(u['entities']),verified_eligible_core_entities=0,unresolved=unresolved,history_vintages=history,completeness={'entity_candidates_vs_planned':len(u['entities'])/1500,'source_attested_legal_name_fraction':sum(x['legal_name_status']=='resolved' for x in u['entities'])/len(u['entities']),'historical_risk_verified_fraction':0,'security_mapped_core_fraction':len(mapped)/len(u['entities']),'economic_and_regulatory_exposure_coverage':'partial; issuer-disclosed FX exposures plus source-reported industry classes','relationship_business_coverage':'partial; named supplier observations and selected documented contracts'})
    qa['completeness']['canonical_deduplication_complete']=False
    write(output/'qa_report.json',qa);write(output/'unresolved.json',unresolved);write(output/'calendar_provenance.json',calendars)
    write(output/'field_history_ingestion.json',field_history)
    write(output/'universe.json',u)
    source_rows=[]
    used_hashes={ext['source_version'][7:] for _,r in store.records() for node in walk(r) for ext in node.get('external_sources',[])}
    used_hashes|={ext['source_version'][7:] for event in eligibility['events'] for ext in event['provenance']['external_sources']}
    catalog_keys={key for row in eligibility['catalogs'] for key in row['source_keys']}
    if (work/'cn_identity_review.json').exists():
        catalog_keys|={key for row in read(work/'cn_identity_review.json')['histories'] for key in row['source_keys']}
    if (work/'cn_identity_candidate_history.json').exists():
        catalog_keys|={key for row in read(work/'cn_identity_candidate_history.json')['histories'] for key in row['source_keys']}
    if (work/'full_annual_catalog_collection.json').exists():
        catalog_keys|={key for row in read(work/'full_annual_catalog_collection.json')['catalogs'] for key in row['catalog_keys']}
        catalog_keys|={r['source_key'] for r in read(work/'full_annual_download_results.json') if r['download_status']=='retained'}
    if (work/'disclosure_collection.json').exists():
        catalog_keys|={key for row in read(work/'disclosure_collection.json')['catalogs'] for key in row['catalog_keys']}
        catalog_keys|={r['source_key'] for row in read(work/'disclosure_collection.json')['catalogs'] for r in row['rows']}
    if (work/'mapping_lifecycle_admission.json').exists():
        catalog_keys|={key for row in read(work/'mapping_lifecycle_admission.json')['unresolved'] for key in row.get('source_keys',[])}
    if (work/'canonical_projection_report.json').exists():
        catalog_keys|={key for row in read(work/'canonical_projection_report.json')['unresolved'] for key in row['source_keys']}
        conflict=read(work/'canonical_projection_report.json').get('resolved_source_conflict',{})
        catalog_keys|=set(conflict.get('original_conflict_source_keys',[]))|set(conflict.get('resolving_source_keys',[]))
    if eligibility['catalogs']:catalog_keys.add('cninfo_history_js_20260923')
    for path in (BASE/'source_cache').glob('*.receipt.json'):
        receipt=read(path)
        if receipt['sha256'] in used_hashes or path.name.replace('.receipt.json','') in catalog_keys:
            source_rows.append({'source_key':path.name.replace('.receipt.json',''),**receipt})
    write(output/'source_manifest.json',source_rows)
    with (output/'eligibility_unknowns.jsonl').open('w',encoding='utf8',newline='\n') as f:
        for q in config['snapshot_policy']['quarters']:
            for item in u['entities']:
                observed=[r for r in risk_by_entity[item['entity_id']] if r['known_from']<=q['knowledge_cutoff']]
                decision=risk_state(risk_events[item['entity_id']],q['knowledge_cutoff'])
                eligibility_status=decision['eligibility'] if risk_events else ('excluded_observed_risk' if observed else 'pending_verification')
                name_status=item['legal_name_status'] if item.get('legal_name_resolved_known_from','2023-01-01T00:00:00Z')<=q['knowledge_cutoff'] else 'unresolved'
                f.write(encoded({'entity_id':item['entity_id'],'quarter':q['quarter'],'knowledge_cutoff':q['knowledge_cutoff'],'reviewed_at':qa['qa_generated_at'],'eligibility':eligibility_status,'reason':decision['coverage'],'risk_source_keys':[r['source_key'] for r in decision['visible_events']],'legal_name_status':name_status,'listing_status_resolution':'unresolved' if item['category']=='unlisted_key_companies' else 'source_dependent'})+'\n')
    from .completeness import build as build_completeness
    gate=build_completeness(store,u,config,qa,output,work)
    qa['completeness_gate']=gate;qa['ready_for_03_production']=gate['ready_for_03_production']
    write(output/'qa_report.json',qa)
    manifest={'release_id':RELEASE,'contract_version':VERSION,'contract_root':str(CONTRACT_ROOT),'availability_mode':'public_information_replay','records_sha256':sha,'completion_status':'complete' if gate['ready_for_03_production'] else 'incomplete','ready_for_03_production':gate['ready_for_03_production'],'completeness_gate':'completeness_gate.json','completeness_ledger':'completeness_ledger.jsonl','qa_report':'qa_report.json','universe':'universe.json','records':'records.jsonl','snapshot_count':40,'quarter_count':10,'snapshot_directory':'snapshots','admission_meaning':'Schema-valid, source-linked assertions; admission does not establish full universe eligibility or business coverage.'}
    write(output/'manifest.json',manifest)
    lines=['# 02A 正式记录与验证报告','', '**状态：未完成；禁止标记为可供 03 全量生产使用。**','',f"核心候选企业 {len(u['entities'])}；完成历史风险核验的核心企业 0。",'', 'RC1 兼容 schema、来源哈希、快照一致性和 PIT 时间检查通过，不代表数据完整性通过。','', '|季度|实体|关系|暴露|证券映射|','|---|---:|---:|---:|---:|']
    for q in qa['quarterly_coverage']:lines.append(f"|{q['quarter']}|{q['entity']}|{q['relationship']}|{q['exposure']}|{q['security_mapping']}|")
    lines+=['','正式 admitted 事实记录：'+str(qa['admitted_core_record_count'])+'；另有 40 份冻结快照清单。','', '记录数量：`'+json.dumps(qa['record_counts'],ensure_ascii=False)+'`。','', '独立身份数量：`'+json.dumps(qa['unique_counts'],ensure_ascii=False)+'`。','', f"修订 {qa['amendment_count']} 次；显式经济到期日期 {qa['expired_record_count']} 条；法人停用修订 {qa['inactive_entity_revisions']} 条。停用观察日不冒充经济到期日。",'', f"官方字段历史：{len(field_history['entities'])} 家；档案修订 {sum(x['admitted_profile_revisions'] for x in field_history['entities'])} 次；旧值链失配 {len(field_history['unresolved'])}。",'', '## 完整性与缺口','', '1500 个候选身份不等于已证明互不重复且通过历史风险筛选的 1500 家法律企业。逐企业及逐季度的全称、映射、关系、暴露覆盖以 JSON 统计为准。新增中国年度摘要为历史档案修订，苹果名单为 FY2023 具名供应商观察；均不代表十季度连续业务覆盖。新增定性汇率暴露没有假设数值敏感度。150 家民营候选的上市状态、跨市场法律去重及全体历史风险仍未完成。','', '国家/经济体关系、政治献金、表决权与基金穿透缺少对应 RC1 契约，未伪装成其他关系入库。逐季度完整交易所风险核验未完成；已披露 ST 的观察点起排除，其余 pending，未把缺少负面证据当作通过。','', '## 验证与接口','', 'RC1 兼容 schema/语义、原契约哈希、来源哈希、字段历史定位、父节点与关系端点闭包、无层级循环、十季度快照重放一致性和 no-future-information 均通过。operational replay 在历史时点返回空集，避免把 2026 年实际加工冒充过去的系统可用数据。','', '命令行及 Python 接口见 `entity_graph/README.md`；`GraphProduct` 默认拒绝将本不完整 release 用作 03 全量生产输入。','', '未解决项详见 `unresolved.json`；逐企业分母见 `entity_completeness.json`，各季度实体/关系/暴露/映射 JSONL 位于 `snapshots/`。','', '企业档案中的空字段表示未作断言；不能把空数组或缺失关系理解为不存在。原始 RC1 文件保持原样，官方来源兼容版本独立存放。']
    (output/'QA_REPORT.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
    store.close();print(json.dumps(qa,ensure_ascii=False),flush=True)


if __name__=='__main__':main()
