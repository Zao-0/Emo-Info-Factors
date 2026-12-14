"""Evidence-addressable completeness ledger, separate from fact validity.

Unknown values are valid data. They are not proof that the required review or
historical source search has been completed. Pattern scans remain partial.
"""
from collections import Counter, defaultdict
from .production import read, write, encoded, utc_now

OPERATING={'supplier_of','customer_of','cloud_provider_to','cloud_customer_of','licensor_to','licensee_of'}
OWNERSHIP={'owned_by','subsidiary_of','investor_in','parent_of','has_subsidiary'}
REVIEW_AREAS=('canonical_identity','historical_eligibility','security_mapping',
              'parent_control_children','named_operating_relationships','operating_exposures','intraperiod_changes')
ACCEPTED_REVIEW_STATES={'complete_supported','complete_publicly_unresolved','not_applicable_supported'}

def evaluate_gate(checks):
    if not checks:raise ValueError('Empty completion check set')
    failures=[name for name,row in checks.items() if row.get('status')!='PASS']
    return {'status':'FAIL' if failures else 'PASS','ready_for_03_production':not failures,
            'failed_checks':failures,'checks':checks}

def validated_reviews(rows,core_ids,quarters,record_ids,*,facts_by_id=None,quarter_cutoffs=None):
    """Review completion must have real scope and retained evidence locators."""
    result={}
    for row in rows:
        key=(row['entity_id'],row['quarter'],row['area'])
        if row['entity_id'] not in core_ids or row['quarter'] not in quarters or row['area'] not in REVIEW_AREAS:
            raise ValueError('Review outside the fixed core/quarter/area scope')
        if key in result:raise ValueError('Duplicate review decision')
        if row['state'] not in ACCEPTED_REVIEW_STATES:raise ValueError('Unsupported closed review state')
        if not row.get('reviewed_at') or not row.get('review_method') or not row.get('coverage_boundary'):
            raise ValueError('Closed review lacks audit method/time/scope')
        if not row.get('evidence_record_ids') or not set(row['evidence_record_ids'])<=record_ids:
            raise ValueError('Closed review lacks admitted evidence references')
        if facts_by_id is not None:
            from schema_validation.validate import instant
            if quarter_cutoffs is None:raise ValueError('Review evidence requires quarter cutoffs')
            cutoff=quarter_cutoffs[row['quarter']]
            if row.get('knowledge_cutoff',cutoff)!=cutoff:raise ValueError('Review cutoff disagrees with quarter')
            for rid in row['evidence_record_ids']:
                fact=facts_by_id[rid]
                if 'temporal' not in fact:raise ValueError('Review needs factual evidence, not a snapshot')
                if row['area']=='canonical_identity' and 'canonical_name' not in fact:raise ValueError('Canonical review needs entity evidence')
                if instant(fact['temporal']['known_from'])>instant(cutoff):raise ValueError('Future evidence cannot close historical review')
                if fact['temporal'].get('available_at') and instant(fact['temporal']['available_at'])>instant(row['reviewed_at']):
                    raise ValueError('Review precedes actual evidence availability')
                endpoints={fact.get('entity_id'),fact.get('source_entity_id'),fact.get('target_entity_id')}
                if row['entity_id'] not in endpoints:raise ValueError('Review evidence belongs to a different entity')
        if row['state']=='complete_publicly_unresolved' and not row.get('unresolved_reason'):
            raise ValueError('Unresolved is not a completion shortcut')
        result[key]=row
    return result


def verify_completion_evidence(core_ids,cutoffs,facts,reviews,ledger,checks):
    """Recompute review coverage from evidence, not a mutable PASS label."""
    decisions=validated_reviews(reviews,set(core_ids),set(cutoffs),set(facts),
        facts_by_id=facts,quarter_cutoffs=cutoffs)
    seen=set();counts=Counter()
    for row in ledger:
        cell=(row['entity_id'],row['quarter'])
        if cell in seen or cell[0] not in core_ids or cell[1] not in cutoffs:raise ValueError('Completeness ledger scope/duplicate mismatch')
        seen.add(cell)
        if row['knowledge_cutoff']!=cutoffs[cell[1]]:raise ValueError('Completeness ledger cutoff mismatch')
        if set(row['closed_reviews'])!=set(REVIEW_AREAS):raise ValueError('Completeness ledger missing review areas')
        for area in REVIEW_AREAS:
            expected=decisions.get((*cell,area),{'state':'pending_verification'})
            if row['closed_reviews'][area]!=expected:raise ValueError('Ledger completion is not backed by the review evidence')
            if expected['state'] in ACCEPTED_REVIEW_STATES:counts[area]+=1
    required=len(core_ids)*len(cutoffs)
    if len(seen)!=required:raise ValueError('Incomplete entity-quarter ledger')
    for area in REVIEW_AREAS:
        expected='PASS' if counts[area]==required else 'FAIL';actual=checks[area]
        if actual.get('status')!=expected or actual.get('reviewed_entity_quarters')!=counts[area] or actual.get('required_entity_quarters')!=required:
            raise ValueError('Completeness gate disagrees with evidence-derived review counts')
    return {'ledger_rows':len(seen),'closed_reviews_by_area':dict(counts),'status':'passed'}

def build(store,universe,config,qa,output,work):
    from .eligibility import risk_state
    core={x['entity_id']:x for x in universe['entities']};quarters=config['snapshot_policy']['quarters']
    all_records=list(store.records());record_ids={r['record_id'] for _,r in all_records}
    reviews=validated_reviews(read(work/'closed_scope_reviews.json') if (work/'closed_scope_reviews.json').exists() else [],
                              set(core),{q['quarter'] for q in quarters},record_ids,
                              facts_by_id={r['record_id']:r for _,r in all_records},
                              quarter_cutoffs={q['quarter']:q['knowledge_cutoff'] for q in quarters})
    annual=read(work/'cninfo_admission.json') if (work/'cninfo_admission.json').exists() else {}
    by_issuer=defaultdict(list)
    for row in annual.get('admissions',[]):by_issuer[row['entity_id']].append(row)
    risk=read(work/'eligibility_evidence.json') if (work/'eligibility_evidence.json').exists() else {'events':[],'catalogs':[]}
    risk_events=defaultdict(list)
    for row in risk['events']:risk_events[row['entity_id']].append(row)
    catalogs={r['entity_id']:r for r in risk['catalogs']}
    counters=Counter();quarter_stats=[];generated=utc_now()
    with (output/'completeness_ledger.jsonl').open('w',encoding='utf8',newline='\n') as f:
        for quarter in quarters:
            q=quarter['quarter'];cutoff=quarter['knowledge_cutoff'];state=store.state(known_at=cutoff)
            entities={r['entity_id']:r for r in state['entity']};mapping=defaultdict(list);exposure=defaultdict(list);rels=defaultdict(list)
            for r in state['security_mapping']:mapping[r['entity_id']].append(r['record_id'])
            for r in state['exposure']:exposure[r['entity_id']].append(r)
            for r in state['relationship']:
                for eid in {r['source_entity_id'],r['target_entity_id']}:rels[eid].append(r)
            qc=Counter()
            for eid,item in core.items():
                reports=[r for r in by_issuer[eid] if r['known_from']<=cutoff]
                decision=risk_state(risk_events[eid],cutoff);events=decision['visible_events']
                area_reviews={area:reviews.get((eid,q,area),{'state':'pending_verification'}) for area in REVIEW_AREAS}
                for area,review_decision in area_reviews.items():
                    if review_decision['state'] in ACCEPTED_REVIEW_STATES:counters[area]+=1
                current=entities.get(eid);exp=exposure[eid]
                row={'entity_id':eid,'quarter':q,'knowledge_cutoff':cutoff,'reviewed_at':generated,'category':item['category'],
                     'active_entity_record_id':current['record_id'] if current else None,
                     'legal_name_status':item['legal_name_status'] if item.get('legal_name_resolved_known_from','2023-01-01T00:00:00Z')<=cutoff else 'unresolved',
                     'security_mapping_record_ids':mapping[eid],
                     'exposure_record_ids_by_kind':{k:[r['record_id'] for r in exp if r['exposure_kind']==k] for k in ('industry','revenue_driver','input_commodity','macro','regulatory')},
                     'operating_relationship_record_ids':[r['record_id'] for r in rels[eid] if r['relationship_type'] in OPERATING],
                     'ownership_relationship_record_ids':[r['record_id'] for r in rels[eid] if r['relationship_type'] in OWNERSHIP],
                     'annual_reports_known':len(reports),'annual_source_keys':[r['source_key'] for r in reports],
                     'historical_eligibility':decision['eligibility'],
                     'risk_event_ids':[r['event_id'] for r in events],
                     'adverse_category_catalog':catalogs.get(eid,{'state':'not_collected'}),
                     'closed_reviews':area_reviews,'missing_values_mean':'unknown; counts and catalog absence do not establish complete coverage'}
                f.write(encoded(row)+'\n');qc[row['historical_eligibility']]+=1
                for field in ('security_mapping_record_ids','operating_relationship_record_ids','ownership_relationship_record_ids'):
                    qc[field.replace('_record_ids','_entities')]+=bool(row[field])
                qc['revenue_driver_entities']+=bool(row['exposure_record_ids_by_kind']['revenue_driver'])
            quarter_stats.append({'quarter':q,'core_entities':len(core),**dict(qc)})
    required=len(core)*len(quarters)
    checks={'core_population':{'status':'PASS' if len(core)==1500 else 'FAIL','actual':len(core),'required':1500},
            'quarter_snapshots':{'status':'PASS' if len(list(store.records('snapshot')))==4*len(quarters) and len(quarters)==10 else 'FAIL','actual':len(list(store.records('snapshot'))),'required':40},
            'schema_and_pit':{'status':'PASS' if all(qa.get(k)=='passed' for k in ('schema_validation','no_future_information','snapshot_replay_equality')) else 'FAIL'},
            'integration_and_tests':{'status':'PASS' if qa.get('integration_validation',{}).get('status')=='passed' and qa.get('unit_tests',{}).get('status')=='passed' else 'PENDING'}}
    for area in REVIEW_AREAS:checks[area]={'status':'PASS' if counters[area]==required else 'FAIL','reviewed_entity_quarters':counters[area],'required_entity_quarters':required}
    # Source-only contract compatibility must not conceal semantic scope gaps.
    for area in ('political_and_state_ownership','economy_relationships'):
        gaps=[x for x in qa.get('unresolved',[]) if x['area']==area]
        checks[area]={'status':'FAIL' if gaps else 'PASS','unresolved':gaps}
    gate=evaluate_gate(checks);gate.update(generated_at=generated,ledger='completeness_ledger.jsonl',ledger_rows=required,
                                         rule='Full fixed scope; unknown factual fields are permitted only after an evidence-addressable closed review. No count threshold replaces source review.',quarterly_coverage=quarter_stats)
    write(output/'completeness_gate.json',gate)
    return gate
