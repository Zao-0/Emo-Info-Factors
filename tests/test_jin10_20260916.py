"""Release gates for the 20260916 Jin10 structured-event smoke test."""
from collections import Counter
import json
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
DAY=ROOT/'data/structured_events/jin10/20260916'
sys.path.insert(0,str(ROOT/'tools'))
from jin10_20260916_store import read_json
def read(name):return read_json(name)

class Jin10Day20260916(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records=read('structured_event_20260916_v2.json')
        cls.inputs=read('input_manifest.json')
        cls.bundle=read('v2/rc1_bundle.json')
    def es(self,i,sub=None):
        return [e for e in self.records[i]['events'] if sub is None or e['taxonomy']['event_subtype']==sub]

    def test_fixed_window_and_one_record_per_source(self):
        self.assertEqual(len(self.records),1157)
        self.assertEqual(len({r['document_id'] for r in self.records}),1157)
        ts=[x['raw']['published_at_bjt'] for x in self.inputs]
        self.assertGreaterEqual(min(ts),'2026-09-15T12:00:00+08:00')
        self.assertLess(max(ts),'2026-09-16T12:00:00+08:00')

    def test_source_pins_and_point_in_time(self):
        for i,r in enumerate(self.records):
            raw=self.inputs[i]['raw']
            self.assertEqual(r['document_id'],raw['document_id'])
            self.assertEqual(r['availability']['known_from'],raw['published_at_utc'])
            self.assertEqual(r['extraction_meta']['coverage']=='no_events',not r['events'])
            for e in r['events']:
                self.assertEqual(e['time']['known_from'],raw['published_at_utc'])
                self.assertTrue(all(x['document']==r['source_document'] for x in e['evidence']))

    def test_bundle_validates(self):
        from schema_validation.validate import validate_bundle
        self.assertEqual(validate_bundle([(x['schema'],x['record']) for x in self.bundle])['status'],'passed')

    def test_complex_financing_flash_is_atomic(self):
        # B++ funding is equity financing; a historical assertion requiring a
        # loan here would preserve the extraction error.
        self.assertTrue(self.es(1093,'equity_issuance'))
        self.assertFalse(self.es(1093,'credit_facility'))
        self.assertTrue(self.es(1093,'production_plan'))

    def test_parallel_memory_prices_are_mixed(self):
        e=self.es(1103,'price_measurement')[0]
        effect=next(x for x in e['semantic_channels'] if x['channel_id']=='pricing')
        self.assertEqual(effect['economic_direction'],'mixed')
        self.assertGreaterEqual(len(effect['components']),2)
        self.assertTrue(any(m['measurement']['value']==0.18 for m in e['quantitative_evidence']))
        self.assertTrue(any(m['measurement']['value']==-0.28 for m in e['quantitative_evidence']))

    def test_shipping_flow_and_nickel_capacity_retained(self):
        self.assertTrue(self.es(1111,'commodity_supply_update'))
        self.assertTrue(self.es(1124,'price_measurement'))
        self.assertTrue(self.es(1124,'capacity_plan'))

    def test_institutional_rate_research_retained(self):
        self.assertTrue(any(p['mention']=='伦敦标准银行' for p in self.es(15,'recommendation_publication')[0]['participants']))
        self.assertTrue(any(p['mention']=='摩根士丹利' for e in self.es(391,'recommendation_publication') for p in e['participants']))

    def test_denials_are_source_specific(self):
        es=self.es(476,'coverage_update')
        self.assertEqual(len(es),4)
        self.assertEqual({e['event_status']['assertion_type'] for e in es},{'denial'})
        self.assertEqual({p['mention'] for e in es for p in e['participants'] if p['role']=='subject'},
                         {'支付宝','美团金融','抖音月付','京东白条'})

    def test_repeated_flash_information_is_linked_not_copied(self):
        actions=[x['record'] for x in self.bundle if x['schema']=='economic_action']
        linked=[a for a in actions if len(a['events'])>1]
        self.assertTrue(linked)
        for a in linked:
            self.assertEqual(a['identity_status'],'resolved')
            self.assertEqual(len({x['record_id'] for x in a['events']}),len(a['events']))

    def test_people_and_ambiguous_subjects_stay_quarantined(self):
        entities=read('v2/entities.json')
        self.assertFalse(any(e['entity_type']=='person' for e in entities))
        q=read('v2/quarantined_candidates.json')
        self.assertTrue(q)
        self.assertTrue(all(any(p['role']=='subject' and p['resolution_status']=='unresolved' for p in x['participants']) for x in q))

if __name__=='__main__':unittest.main()
