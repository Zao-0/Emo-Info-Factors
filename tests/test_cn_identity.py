import unittest
import tempfile,json
from pathlib import Path
from copy import deepcopy
from entity_graph.cn_identity_proofs import registration_witnesses,usci_checksum
from entity_graph.historical_insert import insert
from tests.test_entity_graph_canonical import entity
from entity_graph.product import GraphProduct
from entity_graph.store import GraphError

class RegisteredIdentityTests(unittest.TestCase):
    name='宁德时代新能源科技股份有限公司'
    number='91350900587527783P'

    def pages(self,body):return [self.name+'2022年年度报告 股票代码：300750',body]

    def test_exact_issuer_note_and_checksum(self):
        self.assertTrue(usci_checksum(self.number))
        self.assertFalse(usci_checksum(self.number[:-1]+'1'))
        proofs,reason=registration_witnesses(self.pages('三、公司基本情况'+self.name+'（以下简称本公司）统一社会信用代码为'+self.number+'。'),self.name,self.number,'300750')
        self.assertIsNone(reason);self.assertEqual(proofs[0]['page'],2)

    def test_subsidiary_code_header_name_is_not_an_issuer_proof(self):
        body=self.name+'年报 子公司基本情况 示例子公司 统一社会信用代码：'+self.number
        self.assertFalse(registration_witnesses(self.pages(body),self.name,self.number,'300750')[0])

    def test_invalid_nineteen_character_source_is_not_silently_corrected(self):
        body='三、公司基本情况'+self.name+'统一社会信用代码为9'+self.number
        self.assertFalse(registration_witnesses(self.pages(body),self.name,self.number,'300750')[0])

    def test_registration_section_cannot_join_wrong_security(self):
        body='四、注册变更情况统一社会信用代码'+self.number
        self.assertFalse(registration_witnesses(self.pages(body),self.name,self.number,'600000')[0])

    def test_recovered_fact_preserves_old_knowledge_and_later_inactivation(self):
        old=[('entity',entity('e','a','2023-01-01T00:00:00Z','Company')),
             ('entity',entity('e','c','2025-01-01T00:00:00Z','Company','inactive')),
             ('entity',entity('other','d','2024-01-01T00:00:00Z','Other'))]
        addition=[('entity',entity('e','b','2024-01-01T00:00:00Z','Company'))]
        saved=deepcopy(old);rows,crosswalk,added=insert(old,addition,'vnext')
        self.assertEqual(old,saved);self.assertEqual(len(crosswalk),3);self.assertEqual(len(added),1)
        affected=[r for k,r in rows if r['entity_id']=='e']
        self.assertEqual([r['temporal']['known_from'] for r in affected],[x[1]['temporal']['known_from'] for x in [old[0],addition[0],old[1]]])
        self.assertEqual(affected[-1]['status'],'inactive')
        self.assertEqual(affected[-1]['supersedes_record_id'],affected[-2]['record_id'])
        self.assertEqual(next(r for k,r in rows if r['entity_id']=='other'),old[2][1])
        self.assertTrue(all(r['temporal']['available_at']>='2026-09-01T00:00:00Z' for r in affected))

    def test_registered_lookup_has_two_availability_boundaries_and_checks_proof(self):
        with tempfile.TemporaryDirectory() as directory:
            record=entity('e','proof','2023-12-31T23:59:59.999999Z','Issuer')
            record['profile']['description']={'text':'Registered legal identity: RA000092/'+self.number+'; LEI ABC.'}
            anchor={'entity_id':'e','record_id':'proof','lei':'ABC','registration_key':['RA000092',self.number],
                'identity_known_from':record['temporal']['known_from'],'available_at':record['temporal']['available_at']}
            path=Path(directory)/'registered_identity_anchors.json';path.write_text(json.dumps([anchor]),encoding='utf8')
            product=object.__new__(GraphProduct);product.root=Path(directory)
            class Store:
                def get_record(self,rid):return ('entity',record) if rid=='proof' else None
            product.store=Store()
            self.assertFalse(product.registered_identity('ABC',authority='LEI',known_at='2023-12-31T23:59:59.999998Z'))
            self.assertEqual(product.registered_identity('ABC',authority='LEI',known_at='2024-01-01T00:00:00Z')[0]['entity_id'],'e')
            self.assertFalse(product.registered_identity('ABC',authority='LEI',known_at='2024-01-01T00:00:00Z',mode='operational_replay'))
            self.assertTrue(product.registered_identity(self.number,authority='RA000092',known_at='2026-09-01T00:00:00Z',mode='operational_replay'))
            anchor['identity_known_from']='2020-01-01T00:00:00Z';path.write_text(json.dumps([anchor]),encoding='utf8')
            del product._registered_identity_index
            with self.assertRaises(GraphError):product.registered_identity('ABC',authority='LEI',known_at='2024-01-01T00:00:00Z')

    def test_legal_id_change_is_quarantined_but_renewal_is_not_identity_change(self):
        from entity_graph.cn_identity_review import identity_changes,PREFIX,REG_PREFIX
        def event(field,old,new):return {'attributes':{'field':field,'valueOld':old,'valueNew':new}}
        renamed=event(PREFIX+'LegalName','Old','New')
        duplicate=event(REG_PREFIX+'RegistrationStatus','ISSUED','DUPLICATE')
        renewal=event(REG_PREFIX+'NextRenewalDate','2024','2025')
        self.assertEqual(identity_changes({'events':[renamed,duplicate,renewal]}),[renamed,duplicate])

    def test_gate_cannot_pass_by_changing_labels_or_forging_ledger_reviews(self):
        from entity_graph.completeness import REVIEW_AREAS,verify_completion_evidence
        cutoff='2023-12-31T23:59:59.999999Z'
        ledger=[{'entity_id':'e','quarter':'2024Q1','knowledge_cutoff':cutoff,
                 'closed_reviews':{a:{'state':'pending_verification'} for a in REVIEW_AREAS}}]
        checks={a:{'status':'FAIL','reviewed_entity_quarters':0,'required_entity_quarters':1} for a in REVIEW_AREAS}
        self.assertEqual(verify_completion_evidence({'e'},{'2024Q1':cutoff},{},[],ledger,checks)['status'],'passed')
        forged=deepcopy(checks);forged['canonical_identity']['status']='PASS'
        with self.assertRaisesRegex(ValueError,'evidence-derived'):verify_completion_evidence({'e'},{'2024Q1':cutoff},{},[],ledger,forged)
        ledger[0]['closed_reviews']['canonical_identity']={'state':'complete_supported'}
        with self.assertRaisesRegex(ValueError,'not backed'):verify_completion_evidence({'e'},{'2024Q1':cutoff},{},[],ledger,checks)

if __name__=='__main__':unittest.main()
