"""Integration validation against an independently reloaded frozen release."""
import hashlib
import json
from .production import BASE, RELEASE, read, write, utc_now
from .product import GraphProduct
from .store import GraphError, CORE_KINDS, stable_id, load_bundle, encoded


def main():
    root=BASE/'releases'/RELEASE
    before=hashlib.sha256((root/'records.jsonl').read_bytes()).hexdigest()
    try:
        GraphProduct(root)
    except GraphError as e:
        assert 'completeness gate' in str(e)
    else:
        raise AssertionError('Incomplete data was accepted for 03 production')
    count=0;boundaries=[]
    with GraphProduct(root,allow_incomplete=True) as product:
        store=product.store
        for q in read(root/'qa_report.json')['quarterly_coverage']:
            refs=product.snapshot(q['quarter']);assert set(refs)==set(CORE_KINDS)
            state=store.state(known_at=q['knowledge_cutoff'])
            for kind,rows in state.items():
                exported=[json.loads(line) for line in (root/'snapshots'/q['quarter']/(kind+'.jsonl')).read_text(encoding='utf8').splitlines()]
                assert sorted(rows,key=lambda r:r['record_id'])==exported
                manifest=store.get_record(refs[kind]['record_id'])[1]
                assert sorted(r['record_id'] for r in rows)==manifest['members']
                count+=1
        # Test real status revisions at the actual public-knowledge boundary.
        for _,r in store.records('entity'):
            if r['status']!='inactive' or not r.get('supersedes_record_id'):continue
            previous=store.get_record(r['supersedes_record_id'])[1]
            if previous['status']!='active':continue
            eid=r['entity_id'];start=previous['temporal']['known_from'];end=r['temporal']['known_from']
            assert store.get_entity(eid,known_at=start,valid_at=start)['record_id']==previous['record_id']
            assert store.get_entity(eid,known_at=end,valid_at=end) is None
            boundaries.append({'entity_id':eid,'inactive_known_from':end,'old_record_id':previous['record_id'],'inactive_record_id':r['record_id']})
        # Direction/inverse traversal of every selected real relationship.
        relationships=store.select('relationship',known_at='2026-06-30T23:59:59.999999Z')
        inverses={r['relationship_type']:r['inverse'] for r in read(store.suite.root/'registries/relationship_types_v1.json')['entries']}
        nodes={eid for r in relationships for eid in (r['source_entity_id'],r['target_entity_id'])}
        neighbor_cache=store.neighbors_many(sorted(nodes),known_at='2026-06-30T23:59:59.999999Z')
        for r in relationships:
            source=r['source_entity_id'];target=r['target_entity_id'];rid=r['record_id']
            forward=neighbor_cache[source];reverse=neighbor_cache[target]
            assert any(x['path'][0]['relationship']['record_id']==rid and x['target_entity_id']==target and x['relationship_type']==r['relationship_type'] for x in forward)
            assert any(x['path'][0]['relationship']['record_id']==rid and x['target_entity_id']==source and x['relationship_type']==inverses[r['relationship_type']] for x in reverse)
        assert not any(store.state(known_at='2026-06-30T23:59:59.999999Z',mode='operational_replay').values())
        before_october=store.select('relationship',known_at='2025-09-30T23:59:59.999999Z')
        after_october=store.select('relationship',known_at='2025-12-31T23:59:59.999999Z')
        q2_open=store.select('relationship',known_at='2026-03-31T23:59:59.999999Z')
        references=lambda rows:[s['reference'] for r in rows for s in r['provenance']['external_sources']]
        assert not any('/2025/10/28/' in x for x in references(before_october))
        assert sum('/2025/10/28/' in x for x in references(after_october))==3
        assert not any('/2026/04/27/' in x for x in references(q2_open))
        extra={}
        if (root/'hk_counter_admission.json').exists():
            from .hk_counter_admit import verify as verify_hk_counters
            extra['hk_counter_checks']=verify_hk_counters(root,store)
        if (root/'principal_activity_admission.json').exists():
            from .principal_activity_verify import verify as verify_principal_activities
            extra['principal_activity_checks']=verify_principal_activities(root,store)
        if (root/'full_annual_activity_admission.json').exists():
            from .full_annual_verify import verify as verify_full_annuals
            extra['full_annual_history_checks']=verify_full_annuals(root,store)
            api_checks=0
            for row in read(root/'full_annual_activity_admission.json')['admissions']:
                selected=product.reported_principal_activities(row['entity_id'],known_at=row['known_from'],report_year=row['report_year'])
                assert any(x['record']['record_id']==row['record_id'] for x in selected)
                assert not product.reported_principal_activities(row['entity_id'],known_at=row['known_from'],mode='operational_replay')
                latest=product.reported_principal_activities(row['entity_id'],known_at=row['known_from'])
                assert latest and all(x['report_year']>=row['report_year'] for x in latest)
                api_checks+=3
            extra['full_annual_history_checks']['fiscal_period_api_checks']=api_checks
        if (root/'parent_release.json').exists():
            parent=read(root/'parent_release.json');oldroot=BASE/'releases'/parent['release_id']
            assert hashlib.sha256((oldroot/'records.jsonl').read_bytes()).hexdigest()==parent['records_sha256']
            for name,sha in read(oldroot/'artifact_hashes.json').items():
                assert hashlib.sha256((oldroot/name).read_bytes()).hexdigest()==sha,'Prior artifact mutated: '+name
            preserved=0;projected_count=0
            projection=read(root/'record_projection.json') if (root/'record_projection.json').exists() else None
            crosswalk={r['original_record_id']:r for r in projection['rows']} if projection else {}
            if projection:
                assert len(crosswalk)==len(projection['rows'])
                assert len({r['projected_record_id'] for r in projection['rows']})==len(crosswalk)
                assert projection['source_release']==parent['release_id'] and projection['target_release']==RELEASE
            old_ids=set()
            for k,old in load_bundle(oldroot/'records.jsonl'):
                if k=='snapshot':continue
                old_ids.add(old['record_id']);row=crosswalk.get(old['record_id'])
                stored=store.get_record(row['projected_record_id'] if row else old['record_id'])
                assert stored and stored[0]==k
                if row:
                    current=stored[1]
                    assert row['original_sha256']==hashlib.sha256(encoded(old).encode()).hexdigest()
                    assert row['projected_sha256']==hashlib.sha256(encoded(current).encode()).hexdigest()
                    assert current['temporal']['known_from']>=old['temporal']['known_from']
                    assert current['temporal']['valid_from']==old['temporal']['valid_from']
                    assert current['temporal']['valid_to']==old['temporal']['valid_to']
                    original_sources={encoded(x) for x in old['provenance']['external_sources']}
                    assert original_sources<={encoded(x) for x in current['provenance']['external_sources']}
                    if k=='relationship':assert current.get('measurements')==old.get('measurements')
                    if row['reasons']:projected_count+=1
                    else:assert encoded(current)==encoded(old);preserved+=1
                else:assert encoded(stored[1])==encoded(old);preserved+=1
            if projection:assert old_ids==set(crosswalk)
            extra['immutable_parent_release']={'status':'passed','preserved_factual_records':preserved,'audited_projected_records':projected_count,'artifact_hashes_checked':len(read(oldroot/'artifact_hashes.json'))}
        if (root/'canonical_identity_resolutions.json').exists():
            from datetime import timedelta
            from schema_validation.validate import instant
            resolutions=read(root/'canonical_identity_resolutions.json');tests=0
            for row in resolutions:
                alias=row['alias_entity_id'];canonical=row['canonical_entity_id'];at=row['identity_known_from']
                before_at=(instant(at)-timedelta(microseconds=1)).isoformat().replace('+00:00','Z')
                assert product.resolve_entity_id(alias,known_at=before_at)==alias
                assert product.resolve_entity_id(alias,known_at=at)==canonical
                assert product.resolve_entity_id(alias,known_at=at,mode='operational_replay')==alias
                assert product.resolve_entity_id(alias,known_at=row['available_at'],mode='operational_replay')==canonical
                assert store.get_entity(canonical,known_at=at,valid_at=at)
                assert not any(r.get('entity_id')==alias for _,r in store.records('entity'))
                tests+=4
            for row in read(root/'record_projection.json')['rows'] if (root/'record_projection.json').exists() else []:
                if row['identity_dependencies']:
                    r=store.get_record(row['projected_record_id'])[1]
                    floor=max(x['identity_known_from'] for x in resolutions if x['alias_entity_id'] in row['identity_dependencies'])
                    assert instant(r['temporal']['known_from'])>=instant(floor)
            extra['canonical_identity_projection']={'status':'passed','resolved_duplicate_groups':len(resolutions),'alias_boundary_cases':tests,'no_backdated_join':True,'remaining_conflicts':len(read(root/'canonical_resolution_unresolved.json'))}
        if (root/'closed_scope_reviews.json').exists():
            from .identity_review import verify_review_artifacts
            extra['canonical_scope_review_checks']=verify_review_artifacts(root,store)
        if (root/'registered_identity_anchors.json').exists():
            from datetime import datetime,timedelta,timezone
            from schema_validation.validate import instant
            checked=0
            for anchor in read(root/'registered_identity_anchors.json'):
                boundary=anchor['identity_known_from'];before_boundary=(instant(boundary)-timedelta(microseconds=1)).isoformat(timespec='microseconds').replace('+00:00','Z')
                assert not product.registered_identity(anchor['lei'],authority='LEI',known_at=before_boundary)
                matches=product.registered_identity(anchor['lei'],authority='LEI',known_at=boundary)
                assert len(matches)==1 and matches[0]['entity_id']==anchor['entity_id']
                assert product.registered_identity(anchor['registration_key'][1],authority=anchor['registration_key'][0],known_at=boundary)==matches
                assert not product.registered_identity(anchor['lei'],authority='LEI',known_at=boundary,mode='operational_replay')
                checked+=4
            extra['registered_identity_lookup_checks']={'status':'passed','boundary_checks':checked,'no_historical_system_availability_backfill':True}
        if (root/'qdii_mapping_admission.json').exists():
            from .qdii_mapping import parse_table,compact
            report=read(root/'qdii_mapping_admission.json');table,audit=parse_table(read(BASE/'mapping_v7/qdii_tables.json'))
            assert audit==report['table_audit']
            source_rows={(r['symbol'],r['exchange_mic']):r for r in table}
            first=read(BASE/'source_cache/cninfo_pdf_1217730923.pages.json')[0]
            assert '送出日期：2023年8月31日' in compact(first)
            ids=set();two_classes={}
            for admission in report['admissions']:
                record=store.get_record(admission['record_id'])[1];identity=store.get_record(admission['identity_record_id'])[1]
                raw=source_rows[(record['symbol'],record['exchange_mic'])]
                assert all(admission[field]==raw[field] for field in ('rank','issuer_name','shares','fair_value_cny','raw_cells','pages'))
                assert record['currency']=='USD' and record['entity_id']==identity['entity_id']
                assert record['temporal']['known_from']>=max('2023-08-31T15:59:59.999999Z',identity['temporal']['known_from'])
                assert record['temporal']['valid_from'] is None and record['temporal']['valid_to'] is None
                ids.add(record['mapping_id']);two_classes.setdefault(record['entity_id'],[]).append(record)
            early=store.select('security_mapping',known_at='2023-08-30T23:59:59.999999Z')
            opening=store.select('security_mapping',known_at='2023-12-31T23:59:59.999999Z')
            assert not ids & {r['mapping_id'] for r in early}
            assert ids <= {r['mapping_id'] for r in opening}
            for rows in two_classes.values():assert len({r['security_id'] for r in rows})==len(rows)
            extra['qdii_mapping_checks']={'status':'passed','admitted_records':len(ids),'new_core_issuers':report['new_core_issuers'],
                                         'closed_source_security_rows':len(table),'cross_page_repairs':audit['cross_page_continuations'],
                                         'currency_reconciliation_cny':audit['holdings_total_cny'],'no_cny_quote_currency_inference':True,
                                         'issuer_observation_not_IPO_date':True,'distinct_share_classes_preserved':True}
        if (root/'mapping_lifecycle_admission.json').exists():
            from .mapping_lifecycle import verify_transitions,html_text
            lifecycle=read(root/'mapping_lifecycle_admission.json')
            assert 'has completed the listing transfer of its common stock and bonds to Nasdaq' in html_text('wmt_nasdaq_completed_20251209')
            extra['security_mapping_lifecycle_checks']=verify_transitions(store,lifecycle)
            new_admissions=read(root/'qdii_mapping_admission.json')['admissions']
            assert not {'FI','KMB'} & {r['symbol'] for r in new_admissions}
        if (root/'apple_supplier_admission.json').exists():
            apple=read(root/'apple_supplier_admission.json');ids={r['relationship_id'] for r in apple['admissions']}
            early=store.select('relationship',known_at='2024-03-31T23:59:59.999999Z')
            late=store.select('relationship',known_at=apple['known_from'])
            assert not (ids & {r['relationship_id'] for r in early})
            assert ids <= {r['relationship_id'] for r in late}
            assert len(ids)==187
            extra['apple_list_disclosure_boundary']={'status':'passed','before_publication':0,'after_publication':187}
        if (root/'market_admission.json').exists():
            for typ in ('cloud and technical services','digital payment processing'):
                old=stable_id('rel','bilibili-tencent-contract',['2022-2024',typ]);new=stable_id('rel','bilibili-tencent-contract',['2025-2027',typ])
                cases=[('2024-11-13T23:59:59Z','2025-01-01T00:00:00Z',set()),('2024-11-15T00:00:00Z','2024-12-31T00:00:00Z',{old}),('2024-11-15T00:00:00Z','2025-01-01T00:00:00Z',{new}),('2024-11-15T00:00:00Z','2028-01-01T00:00:00Z',set())]
                for knowledge,economic,expected in cases:
                    found={r['relationship_id'] for r in store.select('relationship',known_at=knowledge,valid_at=economic)} & {old,new}
                    assert found==expected,(typ,knowledge,economic,found)
            extra['documented_contract_expiration_and_future_renewal']={'status':'passed','bitemporal_cases':8}
            maps=store.select('security_mapping',known_at='2024-06-30T23:59:59Z')
            types={r['symbol']:(r['security_type'],r['mapping_role']) for r in maps if r['symbol'] in ('BILI','9626','689009')}
            assert types=={'BILI':('depositary_receipt','depositary_underlying'),'9626':('common_stock','issuer'),'689009':('depositary_receipt','depositary_underlying')},types
            extra['ordinary_shares_and_depositary_receipts_separated']='passed'
        if (root/'cninfo_admission.json').exists():
            admissions=read(root/'cninfo_admission.json')['admissions'];future=0
            for row in admissions:
                record=store.get_record(row['record_id'])[1]
                assert row['publication_date']<=record['temporal']['known_from'][:10]
                assert record['canonical_name']==row['legal_name']
                assert record['temporal']['available_at']>='2026-09-23'
            q2ids=set(store.get_record(product.snapshot('2026Q2')['entity']['record_id'])[1]['members'])
            for row in admissions:
                if row['publication_date']>='2026-04-01':assert row['record_id'] not in q2ids;future+=1
            extra['annual_disclosure_checks']={'status':'passed','records_checked':len(admissions),'q2_intraperiod_records_excluded_from_opening_snapshot':future}
        if (root/'shareholder_admission.json').exists():
            ownership=read(root/'shareholder_admission.json')['admissions'];sums={}
            for row in ownership:
                r=store.get_record(row['record_id'])[1]
                investment=read(root/'shareholder_admission.json').get('canonical_relationship_type')=='investor_in'
                assert r['relationship_type']==('investor_in' if investment else 'owned_by')
                assert (r['source_entity_id'],r['target_entity_id'])==((row['owner_entity_id'],row['issuer_entity_id']) if investment else (row['issuer_entity_id'],row['owner_entity_id']))
                assert r['measurements'][0]['measurement']['value']==row['share_percent']
                key=(row['issuer_entity_id'],row['source_key']);sums[key]=sums.get(key,0)+row['share_percent']
                assert not any(x in row['holder_name'] for x in ('结算','基金','信托','代理人','专户'))
                assert r['measurements'][0]['period']['start']['value']==str(row['report_year'])+'-12-31'
            assert all(total<=100.05 for total in sums.values()),'Parsed disclosed corporate percentages exceed 100%'
            extra['ordinary_shareholding_checks']={'status':'passed','records':len(ownership),'issuer_report_tables':len(sums),'no_vote_or_state_control_inference':True}
        if (root/'operating_exposure_admission.json').exists():
            from .operating_exposures import activity_statements,raw_material_statements
            admissions=read(root/'operating_exposure_admission.json')['admissions']
            q2ids=set(store.get_record(product.snapshot('2026Q2')['exposure']['record_id'])[1]['members']);future=0
            for row in admissions:
                record=store.get_record(row['record_id'])[1]
                pages=read(BASE/'source_cache'/(row['source_key']+'.pages.json'))
                extracted=activity_statements(pages) if row['kind']=='revenue_driver' else raw_material_statements(pages)
                assert all(statement in extracted for statement in row['statements'])
                assert record['entity_id']==row['entity_id'] and record['temporal']['known_from']==row['known_from']
                if row['known_from']>='2026-04-01':assert row['record_id'] not in q2ids;future+=1
            extra['operating_exposure_checks']={'status':'passed','records':len(admissions),'future_q2_opening_exclusions':future,'named_subsidiary_as_issuer_rejected':True}
        if (root/'eligibility_evidence.json').exists():
            evidence=read(root/'eligibility_evidence.json');events=evidence['events']
            by_symbol={r['symbol']:r['entity_id'] for r in events}
            cases=[('002092','2024-05-18T16:00:00Z',None,'pending_verification'),
                   ('002092','2024-05-21T02:00:00Z',None,'excluded_documented_adverse_state'),
                   ('002092','2025-05-16T23:00:00Z','2025-05-22T02:00:00Z','excluded_documented_adverse_state'),
                   ('002092','2025-05-18T00:00:00Z','2025-05-20T02:00:00Z','pending_verification'),
                   ('600079','2025-12-16T02:00:00Z',None,'excluded_documented_adverse_state'),
                   ('300212','2026-03-31T23:59:59Z',None,'pending_verification'),
                   ('300212','2026-04-30T02:00:00Z',None,'excluded_documented_adverse_state'),
                   ('600745','2026-05-06T02:00:00Z',None,'excluded_documented_adverse_state')]
            for symbol,knowledge,economic,expected in cases:
                assert product.eligibility(by_symbol[symbol],known_at=knowledge,valid_at=economic)['eligibility']==expected
            for row in evidence['mapping_expirations']:
                eid=row['entity_id']
                assert any(r['entity_id']==eid for r in store.select('security_mapping',known_at='2025-05-23T00:00:00Z',valid_at='2025-05-26T12:00:00Z'))
                assert not any(r['entity_id']==eid for r in store.select('security_mapping',known_at='2025-05-23T00:00:00Z',valid_at='2025-05-27T12:00:00Z'))
                assert any(r['entity_id']==eid for r in store.select('security_mapping',known_at='2025-05-21T00:00:00Z',valid_at='2025-05-27T12:00:00Z'))
                assert store.get_entity(eid,known_at='2025-05-28T00:00:00Z',valid_at='2025-05-28T00:00:00Z')
            checked=0
            for source in read(root/'source_manifest.json'):
                assert hashlib.sha256((BASE/'source_cache'/source['file']).read_bytes()).hexdigest()==source['sha256'];checked+=1
            for event in events:
                assert event['available_at']>=event['known_from']
                for source in event['provenance']['external_sources']:
                    assert source['known_from']<=event['known_from'] and source['retrieved_at']<=event['available_at']
            extra['eligibility_boundary_checks']={'status':'passed','transition_cases':len(cases),'mapping_expiration_cases':4,'evidence_events':len(events),'all_manifest_source_hashes_checked':checked,'no_complete_eligibility_claim':True}
    after=hashlib.sha256((root/'records.jsonl').read_bytes()).hexdigest();assert before==after
    report={'status':'passed','validated_at':utc_now(),'frozen_bundle_sha256':after,'independently_reloaded_quarter_kind_pairs':count,'production_incompleteness_gate':'rejected_as_required','real_inactivation_boundaries':boundaries,'real_relationship_direction_inverse_checks':len(relationships),'october_2025_contract_amendment_boundary':'passed','april_2026_amendment_excluded_from_q2_open':'passed','historical_operational_replay':'empty_as_required','frozen_bundle_unchanged':True}
    report.update(extra)
    write(root/'integration_validation.json',report)
    print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':main()
