"""Finalization prompt regressions, including storage/ontology alignment."""
from workspace_paths import workspace_path
from copy import deepcopy
import json
from pathlib import Path
import unittest
from jsonschema import Draft202012Validator
from ontology.validate import Ontology, OntologyError
from schema_validation.validate import SchemaSuite, ContractError, ROOT, load_examples, validate_bundle
from schema_validation.rc1 import validate_event


class Finalization(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.o=Ontology();cls.s=SchemaSuite();cls.records,cls.calendars=load_examples()
        cls.cases={p.stem:json.loads(p.read_text(encoding='utf-8')) for p in (workspace_path('ontology/v1/examples', root=ROOT)).glob('*.json')}

    def case(self,name):return deepcopy(self.cases[name])
    def reject(self,c,regex):
        with self.assertRaisesRegex(OntologyError,regex):self.o.validate(c)

    def test_registry_alignment(self):
        for name,data in self.o.registries.items():
            root=json.loads((workspace_path('registries', root=ROOT)/f'{name}_v1.json').read_text(encoding='utf-8'))
            self.assertEqual(data['entries'],root['entries'])
            self.assertEqual(root['registry_version'],'1.0.0-rc1')
        v=self.s.vocab['1.0.0-rc1']
        self.assertEqual(set(v['semantic_channels']),set(self.o.channels))
        self.assertEqual(set(v['relationship_types']),set(self.o.relations))
        self.assertEqual(set(v['link_types']),set(self.o.methods))
        self.assertFalse({'capacity_positive','demand_deterioration','conditional_tightening'}&set(v['semantic_channels']))

    def test_every_ontology_event_projects_to_storage_contract(self):
        from schema_validation.projection import project_event
        template=next(r for k,r in self.records if k=='structured_event')
        for case in self.cases.values():
            for e in case['events']:
                with self.subTest(case=case['case_id'],event=e['event_id']):
                    event=project_event(e,[f for f in case['effects'] if f['event_id']==e['event_id']],case['evidence'])
                    r=deepcopy(template);r['events']=[event];r['recorded_at']=e['available_at'];r['availability']={'known_from':e['known_from'],'available_at':e['available_at']}
                    r['document_meta']['published_at']=e['known_from'];r['extraction_meta']['generated_at']=e['available_at'];r['extraction_meta']['mode']='enrichment_enabled'
                    self.s.validate('structured_event',r);self.s.semantic('structured_event',r)

    def test_storage_mixed_rule_rejects_unchanged(self):
        from schema_validation.projection import project_event
        c=self.case('mixed_regional_demand');e=c['events'][1]
        event=project_event(e,[c['effects'][1]],c['evidence'])
        event['semantic_channels'][0].update(economic_direction='unchanged',direction_basis='explicit_stability')
        with self.assertRaisesRegex(ContractError,'opposing components require mixed'):validate_event(event,ROOT)

    def test_stable_and_small_growth_totals_remain_mixed(self):
        c=self.case('mixed_regional_demand');self.o.validate(c)
        self.assertEqual([e['economic_direction'] for e in c['effects']],['mixed','mixed','mixed','unchanged'])
        self.assertEqual([e['measurements'][0]['value'] for e in c['events'][1:3]],[0,1])
        for index,direction,basis in [(1,'unchanged','explicit_stability'),(2,'increase','explicit_change')]:
            bad=deepcopy(c);bad['effects'][index].update(economic_direction=direction,direction_basis=basis)
            self.reject(bad,'opposing components require mixed')

    def test_narrative_tone_is_not_attention_or_formal_rating(self):
        c=self.case('narrative_tone_and_intensity');self.o.validate(c)
        self.assertEqual([e['channel_id'] for e in c['effects']],['narrative_sentiment','narrative_intensity'])
        c['effects'][0]['channel_id']='narrative_intensity';self.reject(c,'no eligible')
        self.assertEqual(self.o.channels['narrative_sentiment']['direction_mode'],'ordinal')
        c=self.case('analyst_research_actions');c['effects'][0]['channel_id']='narrative_sentiment'
        c['effects'][0].update(economic_direction='increase',direction_basis='explicit_change',direction_evidence_status='supported')
        self.reject(c,'no eligible')

    def test_cpi_prior_decrease_and_consensus_surprise_coexist(self):
        c=self.case('comparisons_and_surprise');self.o.validate(c)
        m=c['events'][0]['measurements'];self.assertEqual(m[0]['value'],3.2)
        self.assertEqual(m[2]['provenance']['source_type'],'enriched')
        self.assertEqual(m[3]['provenance']['source_type'],'derived')
        self.assertAlmostEqual(m[3]['value'],-0.2);self.assertAlmostEqual(m[4]['value'],0.2)
        self.assertEqual(c['effects'][0]['economic_direction'],'decrease')
        yoy=c['events'][1]['measurements'][0]
        self.assertEqual(yoy['reference_period_type'],'prior_year_same_period');self.assertNotIn('comparisons',yoy)
        self.assertEqual(yoy['provenance']['source_type'],'observed')

    def test_derived_values_cannot_be_fabricated(self):
        c=self.case('comparisons_and_surprise');c['events'][0]['measurements'][4]['value']=0.3
        self.reject(c,'difference payload mismatch|derived value')

    def test_derived_references_and_cycles_rejected_cleanly(self):
        for ids,pattern in [(['msr_absent','msr_cpi_consensus'],'missing'),(['msr_cpi_consensus_difference','msr_cpi_consensus'],'cyclic')]:
            c=self.case('comparisons_and_surprise');c['events'][0]['measurements'][4]['provenance']['derivation']['input_measurement_ids']=ids
            self.reject(c,'inputs do not match|'+pattern)

    def test_external_consensus_cannot_masquerade_as_observed(self):
        c=self.case('comparisons_and_surprise');c['events'][0]['measurements'][2]['provenance']['source_type']='observed'
        self.reject(c,'external fact mislabeled')

    def test_future_consensus_vintage_rejected(self):
        c=self.case('comparisons_and_surprise');e=next(e for e in c['evidence'] if e['source_role']=='external_source')
        e['known_from']=e['available_at']='2024-04-03T00:00:00Z';self.reject(c,'future evidence')

    def test_comparison_unit_and_source_provenance_checked(self):
        c=self.case('comparisons_and_surprise');c['events'][0]['measurements'][0]['comparisons'][1]['reference']['unit']={'code':'ratio'}
        self.reject(c,'differs from pinned measurement')
        c=self.case('comparisons_and_surprise');c['events'][0]['measurements'][4]['unit']={'code':'percent'}
        self.reject(c,'difference payload mismatch|difference unit')

    def test_all_comparison_kinds_are_structurally_supported(self):
        schema=self.s.schemas['common']['$defs']['comparison']
        self.assertEqual(set(schema['properties']['comparison_type']['enum']),{'prior_period','prior_year_same_period','previous_quarter','consensus','company_guidance','analyst_estimate','policy_target','explicit_other_reference'})

    def test_analyst_action_coverage_and_forecast_state(self):
        c=self.case('analyst_research_actions');self.o.validate(c)
        self.assertEqual(len(c['events']),8)
        for e in c['events']:
            if e['taxonomy']['event_type']=='analyst_estimate_action':self.assertEqual(e['state'],'expected')
        c['effects'][3]['channel_id']='revenue';self.reject(c,'no eligible')

    def test_credit_and_st_status_are_categorical_actions(self):
        c=self.case('credit_and_exchange_status');self.o.validate(c)
        self.assertEqual(len(c['events']),12)
        self.assertFalse(any(e['channel_id']=='narrative_sentiment' for e in c['effects']))
        self.assertTrue(any(e['channel_id']=='credit_risk' and e['economic_direction']=='decrease' for e in c['effects']))
        c['effects'][-1].update(economic_direction='decrease',direction_basis='explicit_change');self.reject(c,'invalid for channel axis')

    def test_routine_allegation_violation_and_remediation(self):
        c=self.case('esg_review_evidence_gates');self.o.validate(c)
        self.assertEqual([e['review_trigger'] for e in c['events']],['routine_policy','concrete_allegation','confirmed_violation','remediation'])
        self.assertEqual([e['economic_direction'] for e in c['effects']],['not_applicable','increase','increase','decrease'])
        c['events'][1]['review_trigger']='routine_policy';self.reject(c,'routine review')

    def test_esg_mappings_are_subtype_scoped_and_never_auto_emit(self):
        def candidates(sub):return {m['channel_id'] for m in self.o.mappings.values() if sub in m['event_subtypes']}
        self.assertEqual(candidates('environmental_allegation'),{'environmental_impact','legal_risk'})
        self.assertEqual(candidates('governance_allegation'),{'governance_risk','legal_risk'})
        self.assertEqual(candidates('routine_supplier_review'),{'strategic_relationship'})
        self.assertTrue(all(m['default_emission'] is False for m in self.o.mappings.values()))

    def test_object_direct_link_and_both_acquisition_sides(self):
        c=self.case('object_and_participant_links');self.o.validate(c)
        self.assertEqual(len(c['links']),3)
        for link in c['links']:self.assertNotIn('path',link);self.assertNotIn('max_graph_hops',link)

    def test_related_participant_direct_link_supported(self):
        c=self.case('object_and_participant_links');e=c['events'][0]
        e['related_entity_ids']=['ent_company'];e['object_entity_ids']=[]
        from ontology.validate import digest
        a=next(a for a in c['actions'] if a['economic_action_id']==e['economic_action_id']);old=a['economic_action_id']
        a['identity']['object_entity_ids']=[];a['identity_fingerprint']=digest(a['identity']);a['economic_action_id']='act_'+a['identity_fingerprint'][:24]
        e['economic_action_id']=a['economic_action_id']
        for cluster in c['clusters']:
            if cluster['economic_action_id']==old:cluster['economic_action_id']=a['economic_action_id']
        self.o.validate(c)

    def test_exposure_links_need_no_fake_graph_fields(self):
        for name in ['commodity_cost_exposure','industry_inventory','regulatory_scope','policy_guidance_decision']:
            c=self.case(name);self.o.validate(c)
            for link in c['links']:self.assertNotIn('path',link);self.assertNotIn('max_graph_hops',link)

    def test_non_graph_rejects_artificial_graph_even_empty(self):
        c=self.case('commodity_cost_exposure');c['links'][0]['path']=[];self.reject(c,'schema')

    def test_graph_requires_real_edge_and_support(self):
        c=self.case('private_technology_link');self.o.validate(c)
        c['links'][0]['path']=[];self.reject(c,'schema')

    def test_horizon_targets_accept_all_sessions_1_to_20(self):
        target=deepcopy(next(r for k,r in self.records if k=='quant_dataset' and r['record_type']=='manifest')['target_definition'])
        wrapper={'$ref':self.s.schemas['common']['$id']+'#/$defs/target'}
        v=Draft202012Validator(wrapper,registry=self.s.registry)
        for horizons in [[1],[2],[3],[10],[20],[1,2,3,5,10],list(range(1,21))]:
            target['horizons']=horizons;self.assertFalse(list(v.iter_errors(target)))
        for horizons in [[0],[21],[1,1],[2.5],[True],[]]:
            target['horizons']=horizons;self.assertTrue(list(v.iter_errors(target)))

    def test_prediction_horizons_structural_bounds_and_uniqueness(self):
        record=deepcopy(next(r for k,r in self.records if k=='impact_output' and r['learned_predictions']))
        for h in [1,2,3,10,20]:
            r=deepcopy(record);r['learned_predictions']=r['learned_predictions'][:1];r['learned_predictions'][0]['horizon_sessions']=h;r['target_definition']['horizons']=[h]
            self.s.validate('impact_output',r)
        for h in [0,21]:
            r=deepcopy(record);r['learned_predictions'][0]['horizon_sessions']=h
            with self.assertRaises(ContractError):self.s.validate('impact_output',r)
        record['learned_predictions'][1]['horizon_sessions']=1
        with self.assertRaises(ContractError):self.s.validate('impact_output',record)

    def test_label_horizon_subsets_and_bounds(self):
        records=deepcopy(self.records)
        row=next(r for k,r in records if k=='quant_dataset' and r['record_type']=='row')
        manifest=next(r for k,r in records if k=='quant_dataset' and r['record_type']=='manifest')
        manifest['target_definition']['horizons']=[1,2,3,10,20]
        row['labels']=[{'horizon_sessions':h,'measurement':{'status':'missing','reason':'not_yet_observed'}} for h in [2,10,20]]
        validate_bundle(records,self.calendars,self.s)
        for h in [0,21]:
            row['labels'][0]['horizon_sessions']=h
            with self.assertRaises(ContractError):self.s.validate('quant_dataset',row)
        row['labels'][0]['horizon_sessions']=10
        with self.assertRaises(ContractError):self.s.validate('quant_dataset',row)

    def test_invalid_inputs_clean_errors(self):
        for payload in [None,[],{},42,{'events':None}]:
            with self.assertRaises(OntologyError):self.o.validate(payload)
            with self.assertRaises(ContractError):validate_bundle([('structured_event',payload)],suite=self.s)
        c=self.case('commodity_cost_exposure');c['links'][0]['support_record_ids'].append('rec_absent')
        self.reject(c,'support not in pinned')

    def test_frozen_pre_rc_archive_preserved(self):
        import zipfile
        with zipfile.ZipFile(workspace_path('releases/pre_rc1_contracts.zip', root=ROOT)) as z:
            self.assertEqual(json.loads(z.read('schemas/common.schema.json'))['$id'],'https://schemas.finlm.example/1.0.0/common.schema.json')

    def test_provisional_identity_does_not_inflate_resolved_action_count(self):
        c=self.case('brands_facilities_hiring');c['actions'][0]['identity_status']='provisional'
        c['clusters'][0]['counts']['independent_action_count']=0;c['episodes'][0]['independent_action_count']=3
        self.o.validate(c)
        c['episodes'][0]['independent_action_count']=4;self.reject(c,'episode action count')

    def storage_exposure_bundle(self):
        from schema_validation.validate import canonical_hash
        records=deepcopy(self.records)
        def rec(rid):return next(r for k,r in records if r['record_id']==rid)
        event=rec('rec_extraction_technology')['events'][0];event['driver_ids']=['accelerator_product']
        exposure={'schema_version':'1.0.0-rc1','record_id':'rec_exposure_product','recorded_at':'2024-03-20T08:00:00Z',
            'exposure_id':'exp_product','entity_id':'ent_supplier','exposure_kind':'revenue_driver','driver_id':'accelerator_product',
            'driver_channel_id':'technology_capability','target_channel_id':'revenue','sensitivity':'same_direction',
            'scope':{'description':'Synthetic accelerator revenue exposure'},'temporal':deepcopy(rec('rec_entity_supplier')['temporal']),
            'provenance':deepcopy(rec('rec_entity_supplier')['provenance']),'evidence':[],'registry_versions':rec('rec_entity_supplier')['registry_versions']}
        records.append(('exposure',exposure))
        snapshot=deepcopy(rec('rec_snapshot_relationship'));snapshot.update(record_id='rec_snapshot_exposure',snapshot_id='snp_exposure',kind='exposure',members=[exposure['record_id']],members_sha256=canonical_hash([exposure['record_id']]))
        records.append(('snapshot',snapshot))
        link=deepcopy(rec('rec_link_technology'));link.update(record_id='rec_link_exposure',event_asset_id='lnk_exposure',linkage_method='profile_exposure',event_role='exposure',driver_id='accelerator_product')
        for key in ['graph_path','graph_distance','max_graph_distance']:link.pop(key)
        link['snapshots'].pop('relationship');link['snapshots']['exposure']={'record_id':snapshot['record_id'],'snapshot_id':snapshot['snapshot_id'],'snapshot_version':snapshot['snapshot_version']}
        link['support_record_ids']=['rec_entity_supplier','rec_mapping_supplier',exposure['record_id']]
        records.append(('event_asset',link))
        return records,exposure,link

    def test_storage_exposure_without_relationship_snapshot(self):
        records,exposure,link=self.storage_exposure_bundle()
        validate_bundle(records,self.calendars,self.s)
        self.assertNotIn('relationship',link['snapshots']);self.assertNotIn('graph_path',link)
        link['driver_id']='wrong_driver'
        with self.assertRaisesRegex(ContractError,'exposure driver mismatch'):validate_bundle(records,self.calendars,self.s)

    def test_storage_exposure_support_must_be_available_and_matched(self):
        records,exposure,link=self.storage_exposure_bundle();link['support_record_ids'].remove(exposure['record_id'])
        with self.assertRaisesRegex(ContractError,'no matching exposure'):validate_bundle(records,self.calendars,self.s)
        records,exposure,link=self.storage_exposure_bundle();exposure['temporal']['known_from']=exposure['temporal']['available_at']=exposure['recorded_at']='2024-04-03T08:00:00Z'
        with self.assertRaisesRegex(ContractError,'future knowledge'):validate_bundle(records,self.calendars,self.s)


if __name__=='__main__':unittest.main()
