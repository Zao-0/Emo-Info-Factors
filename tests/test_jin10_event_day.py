"""Regression checks for the 20260915 real-document extraction test artifact."""
import json
from pathlib import Path
import unittest
import sys
from datetime import datetime

P=Path(__file__).resolve().parents[1]/'data/structured_events/jin10/20260915'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from jin10_day_store import read_json
def read(name):return read_json(name)

class Jin10EventDay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records=read('structured_event_20260915.json')
        cls.events={e['event_id']:e for r in cls.records for e in r['events']}
        cls.merges=read('merge_audit.json')
        cls.docs=read('document_audit.json')

    def by_source(self,index):
        return [self.events[eid] for d in self.docs if d['source_index']==index for eid in d['event_ids']]

    def test_adjacent_macro_flashes_are_one_event_with_all_comparisons(self):
        events=[self.by_source(i)[0] for i in [348,349,350]]
        self.assertEqual(len({e['event_id'] for e in events}),1)
        actuals={m['metric']:m for m in events[0]['quantitative_evidence'] if m.get('comparisons')}
        for metric,value,surprise in [('industrial_value_added_yoy',5.2,.4),('retail_sales_yoy',.4,-.4),('fixed_asset_investment_yoy',-7.2,0)]:
            self.assertEqual(actuals[metric]['measurement']['value'],value)
            comparison=next(c for c in actuals[metric]['comparisons'] if c['comparison_type']=='consensus')
            self.assertAlmostEqual(comparison['difference']['value'],surprise)
            self.assertEqual(comparison['difference']['unit']['code'],'percentage_point')
        self.assertNotEqual(events[0]['event_id'],self.by_source(351)[0]['event_id'])

    def test_opposing_housing_components_do_not_become_unchanged(self):
        e=self.by_source(428)[0]
        effect=next(x for x in e['semantic_channels'] if '房地产成交' in x['scope']['description'])
        self.assertEqual(effect['economic_direction'],'mixed')
        self.assertEqual({x['direction'] for x in effect['components']},{'increase','decrease'})

    def test_different_products_and_actions_are_not_time_bucketed(self):
        siri=self.by_source(99)[0]
        self.assertEqual(siri['event_id'],self.by_source(100)[0]['event_id'])
        self.assertNotEqual(siri['event_id'],self.by_source(98)[0]['event_id'])
        self.assertNotEqual(self.by_source(143)[0]['event_id'],self.by_source(101)[0]['event_id'])

    def test_forecasts_remain_forecasts_and_no_historical_availability_fabricated(self):
        e=self.by_source(104)[0]
        self.assertEqual(e['event_status']['status'],'planned')
        self.assertTrue(all(x['state']=='expected' for x in e['semantic_channels']))
        cutoff=datetime.fromisoformat('2026-09-15T04:00:00+00:00')
        for r in self.records:
            self.assertGreater(datetime.fromisoformat(r['availability']['available_at']),cutoff)

    def test_currency_target_revision_is_not_percentage_point_difference(self):
        e=self.by_source(469)[0]
        delta=next(m for m in e['quantitative_evidence'] if m['provenance']['source_type']=='derived')
        self.assertEqual(delta['measurement']['value'],-5)
        self.assertEqual(delta['unit'],{'code':'currency','currency':'USD'})

if __name__=='__main__':unittest.main()
