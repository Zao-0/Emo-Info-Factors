import unittest
from copy import deepcopy
from entity_graph.canonical import project,rewrite

def entity(eid,rid,known,name,status='active'):
    return {'entity_id':eid,'record_id':rid,'recorded_at':'2026-09-01T00:00:00Z','canonical_name':name,
            'temporal':{'known_from':known,'available_at':'2026-09-01T00:00:00Z','valid_from':None,'valid_to':None},
            'provenance':{'source_type':'enriched','external_sources':[]},'status':status,
            'entity_type':'organization','aliases':[],'listing_status':'listed','parent_entity_ids':[],
            'business_scope':{'description':'original core scope'},'profile':{'industry':['core industry']}}

class CanonicalProjectionTests(unittest.TestCase):
    def resolution(self):
        return {'alias_entity_id':'ent_alias','canonical_entity_id':'ent_core','identity_known_from':'2024-05-01T00:00:00Z',
                'provenance':{'source_type':'enriched','external_sources':[]}}

    def records(self):
        return [('entity',entity('ent_core','rec_core','2023-01-01T00:00:00Z','Core')),
                ('entity',entity('ent_alias','rec_alias','2023-02-01T00:00:00Z','Legal name'))]

    def test_identity_does_not_leak_before_proof_and_preserves_core_fields(self):
        original=self.records();saved=deepcopy(original)
        rows,crosswalk=project(original,[self.resolution()],set(),'vnext')
        self.assertEqual(original,saved)
        self.assertEqual([r['entity_id'] for _,r in rows],['ent_core','ent_core'])
        self.assertEqual(rows[0][1]['temporal']['known_from'],'2023-01-01T00:00:00Z')
        successor=rows[1][1]
        self.assertEqual(successor['temporal']['known_from'],'2024-05-01T00:00:00Z')
        self.assertEqual(successor['profile']['industry'],['core industry'])
        self.assertEqual(successor['canonical_name'],'Legal name')
        self.assertEqual(successor['supersedes_record_id'],rows[0][1]['record_id'])
        self.assertEqual(len(crosswalk),2)

    def test_investment_direction_preserves_measurements_and_economic_interval(self):
        r=entity('x','rec_rel','2023-02-01T00:00:00Z','unused')
        for field in ('entity_id','canonical_name'):r.pop(field)
        r.update(relationship_id='rel_one',relationship_type='owned_by',source_entity_id='ent_issuer',target_entity_id='ent_alias',
                 measurements=[{'value':1.25,'period':'2022-12-31','scope':'ordinary shares not voting'}])
        r['temporal']['valid_from']={'precision':'date','value':'2022-12-31'}
        rows,crosswalk=project(self.records()+[('relationship',r)],[self.resolution()],{'rec_rel'},'vnext')
        result=next(row for kind,row in rows if kind=='relationship')
        self.assertEqual((result['relationship_type'],result['source_entity_id'],result['target_entity_id']),('investor_in','ent_core','ent_issuer'))
        self.assertEqual(result['measurements'],r['measurements'])
        self.assertEqual(result['temporal']['valid_from'],r['temporal']['valid_from'])
        self.assertEqual(result['temporal']['known_from'],'2024-05-01T00:00:00Z')

    def test_unaffected_records_are_byte_equivalent(self):
        record=entity('ent_other','rec_other','2023-01-01T00:00:00Z','Other')
        rows,crosswalk=project([('entity',record)],[],set(),'vnext')
        self.assertEqual(rows,[('entity',record)])
        self.assertEqual(crosswalk[0]['reasons'],[])

    def test_relinearization_preserves_later_inactivation(self):
        records=self.records();later=entity('ent_core','rec_later','2025-01-01T00:00:00Z','Core','inactive')
        later['supersedes_record_id']='rec_core';records.append(('entity',later))
        rows,_=project(records,[self.resolution()],set(),'vnext')
        self.assertEqual(rows[-1][1]['status'],'inactive')
        self.assertEqual(rows[-1][1]['supersedes_record_id'],rows[-2][1]['record_id'])

    def test_cycles_and_multi_alias_decisions_require_explicit_reconciliation(self):
        r=self.resolution();second=dict(r,alias_entity_id='ent_core',canonical_entity_id='ent_alias')
        with self.assertRaises(ValueError):project(self.records(),[r,second],set(),'vnext')

    def test_replace_exact_identifier_values_only(self):
        self.assertEqual(rewrite({'id':'ent_alias','url':'https://x/#ent_alias','items':['ent_alias']},{'ent_alias':'ent_core'}),
                         {'id':'ent_core','url':'https://x/#ent_alias','items':['ent_core']})

    def test_sanhua_registration_join_waits_for_archive_identity_proof(self):
        from entity_graph.canonical_v8 import resolution,PREVIOUS
        from entity_graph.store import load_bundle
        row=resolution([(k,r) for k,r in load_bundle(PREVIOUS/'records.jsonl') if k!='snapshot'])
        self.assertEqual(row['identity_known_from'],'2023-12-31T23:59:59.999999Z')
        self.assertTrue(any(x['source_id']=='gleif' and '#LEI=3003001C9H6RY5I2CK61' in x['reference'] for x in row['provenance']['external_sources']))
        self.assertEqual(row['registration_or_security_identifier'],'91330624720002522J')

if __name__=='__main__':unittest.main()
