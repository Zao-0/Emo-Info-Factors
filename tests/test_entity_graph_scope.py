import unittest
import tempfile
from pathlib import Path
from entity_graph.operating_exposures import activity_statements, raw_material_statements
from entity_graph.completeness import evaluate_gate, validated_reviews, build
from entity_graph.eligibility import risk_state

class ScopeTests(unittest.TestCase):
    def test_named_subsidiary_is_not_issuer_business(self):
        self.assertEqual(activity_statements(['公司控股子公司厦门宏发电声股份有限公司主要从事继电器的生产和销售。']),[])
        self.assertEqual(activity_statements(['该公司主要从事铜材生产和销售。']),[])
        self.assertEqual(activity_statements(['母公司主要从事铜材生产和销售。']),[])

    def test_activity_requires_explicit_existing_business(self):
        self.assertEqual(len(activity_statements(['本公司主要从事锂盐生产和销售。'])),1)
        self.assertEqual(activity_statements(['公司主营业务为拟开发、生产和销售芯片。']),[])
        self.assertEqual(activity_statements(['公司主要从事芯片制造及']),[])

    def test_no_output_as_input_or_price_direction(self):
        self.assertEqual(raw_material_statements(['公司主要从事铜产品销售。']),[])
        rows=raw_material_statements(['公司主要原材料大豆、棕榈油的成本大幅增加。'])
        self.assertEqual({r['driver'] for r in rows},{'soybeans','palm_oil'})
        self.assertEqual(raw_material_statements(['子公司主要原材料为铜。']),[])

    def test_complete_gate_is_conjunction_not_truthy_status(self):
        self.assertFalse(evaluate_gate({'a':{'status':'PASS'},'b':{'status':'PENDING'}})['ready_for_03_production'])
        self.assertTrue(evaluate_gate({'a':{'status':'PASS'}})['ready_for_03_production'])
        with self.assertRaises(ValueError):evaluate_gate({})

    def test_unknown_cannot_be_closed_without_evidence(self):
        row={'entity_id':'e','quarter':'q','area':'security_mapping','state':'complete_publicly_unresolved'}
        with self.assertRaises(ValueError):validated_reviews([row],{'e'},{'q'},set())

    def test_review_cannot_use_future_or_unrelated_identity_evidence(self):
        row={'entity_id':'e','quarter':'q','area':'canonical_identity','state':'complete_supported',
             'reviewed_at':'2026-09-23T00:00:00Z','review_method':'audited source','coverage_boundary':'identity only',
             'evidence_record_ids':['r']}
        fact={'entity_id':'e','canonical_name':'Example','temporal':{'known_from':'2024-01-01T00:00:00Z'}}
        args={'facts_by_id':{'r':fact},'quarter_cutoffs':{'q':'2023-12-31T23:59:59Z'}}
        with self.assertRaisesRegex(ValueError,'Future evidence'):validated_reviews([row],{'e'},{'q'},{'r'},**args)
        fact['temporal']['known_from']='2023-01-01T00:00:00Z';fact['entity_id']='another'
        with self.assertRaisesRegex(ValueError,'different entity'):validated_reviews([row],{'e'},{'q'},{'r'},**args)
        fact['entity_id']='e'
        self.assertEqual(len(validated_reviews([row],{'e'},{'q'},{'r'},**args)),1)

    def test_registrar_collision_needs_explicit_retired_duplicate_status(self):
        import hashlib
        from entity_graph.identity_review import classify_authority,AUTH,lei_checksum
        from entity_graph.store import stable_id,encoded
        lei='HWUPKR0MPOU8FGXBT394';self.assertTrue(lei_checksum(lei));self.assertFalse(lei_checksum(lei[:-1]+'0'))
        raw={AUTH+'RegistrationAuthorityID':'RA000598',AUTH+'RegistrationAuthorityEntityID':'C0806592'}
        item={'lei':lei,'entity_id':stable_id('ent','LEI',lei),'gleif_row':raw}
        record={'LEI':lei,'Registration.RegistrationStatus':'ISSUED'}
        other={'LEI':'other','Registration.RegistrationStatus':'ISSUED'}
        audit={'matches':[{'lei':lei,'row_sha256':hashlib.sha256(encoded(raw).encode()).hexdigest()}],
               'registration_lookup':{'RA000598|C0806592':[record,other]}}
        self.assertEqual(classify_authority(item,audit),'registration_collision_requires_reconciliation')
        other['Registration.RegistrationStatus']='DUPLICATE'
        self.assertIsNone(classify_authority(item,audit))
        raw[AUTH+'RegistrationAuthorityEntityID']='N/A'
        audit['matches'][0]['row_sha256']=hashlib.sha256(encoded(raw).encode()).hexdigest()
        self.assertEqual(classify_authority(item,audit),'registration_authority_identifier_unresolved')

    def test_ledger_risk_decision_not_overwritten_by_review_state(self):
        class Store:
            def records(self,kind=None):return [] if kind else [('entity',{'entity_id':'e','record_id':'r'})]
            def state(self,**kwargs):return {'entity':[{'entity_id':'e','record_id':'r'}],'relationship':[],'exposure':[],'security_mapping':[]}
        import json
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            gate=build(Store(),{'entities':[{'entity_id':'e','category':'test','legal_name_status':'resolved'}]},
                       {'snapshot_policy':{'quarters':[{'quarter':'2024Q1','knowledge_cutoff':'2023-12-31T23:59:59Z'}]}},{},root,root)
            row=json.loads((root/'completeness_ledger.jsonl').read_text(encoding='utf8'))
            self.assertEqual(row['historical_eligibility'],'pending_verification')
            self.assertEqual(gate['ledger_rows'],1)
            self.assertEqual(gate['status'],'FAIL')

    def events(self):
        return [{'event_id':'impose','risk_kind':'ST','action':'impose','effective_from':'2024-05-21','known_from':'2024-05-18T15:59:59.999999Z','available_at':'2026-09-23T00:00:00Z'},
                {'event_id':'revoke','risk_kind':'ST','action':'revoke','effective_from':'2025-05-20','known_from':'2025-05-17T15:59:59.999999Z','available_at':'2026-09-23T00:00:00Z'}]

    def test_announced_warning_not_yet_effective(self):
        self.assertEqual(risk_state(self.events(),'2024-05-18T16:00:00Z')['eligibility'],'pending_verification')
        self.assertEqual(risk_state(self.events(),'2024-05-21T02:00:00Z')['eligibility'],'excluded_documented_adverse_state')

    def test_revocation_not_future_backfill_or_full_eligibility(self):
        self.assertEqual(risk_state(self.events(),'2025-05-16T23:00:00Z','2025-05-22T00:00:00Z')['eligibility'],'excluded_documented_adverse_state')
        self.assertEqual(risk_state(self.events(),'2025-05-18T00:00:00Z','2025-05-19T02:00:00Z')['eligibility'],'excluded_documented_adverse_state')
        self.assertEqual(risk_state(self.events(),'2025-05-18T00:00:00Z','2025-05-20T02:00:00Z')['eligibility'],'pending_verification')

    def test_historical_operational_mode_excludes_late_ingestion(self):
        self.assertEqual(risk_state(self.events(),'2024-05-21T02:00:00Z',mode='operational_replay')['visible_events'],[])

    def test_revoking_st_does_not_revoke_other_adverse_state(self):
        rows=self.events()+[dict(self.events()[0],event_id='delisting',risk_kind='delisted')]
        self.assertEqual(risk_state(rows,'2025-05-21T02:00:00Z')['eligibility'],'excluded_documented_adverse_state')

if __name__=='__main__':unittest.main()
