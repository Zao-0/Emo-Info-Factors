"""Regressions for the user's calibrated information-value decisions."""
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from jin10_day_store import read_json


class HumanRepair(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rs=read_json('structured_event_20260915_v2.json')
        cls.curation={x['source_index']:x for x in read_json('v2/curation_audit.json')}
        cls.context=read_json('v2/review_context.json')
    def es(self,i):return self.rs[i]['events']
    def ms(self,i):return [m for e in self.es(i) for m in e['quantitative_evidence']]

    def test_low_information_is_not_actor_failure_or_gold_negative(self):
        audit=read_json('v2/document_audit.json')
        for i in [26,50]:
            self.assertFalse(self.es(i))
            self.assertEqual(audit[i]['disposition']['kind'],'low_information_excluded')
            self.assertTrue(audit[i]['exclude_from_gold_negatives'])
            self.assertEqual(self.curation[i]['retention'],'exclude')

    def test_A_C_remain_brief_and_conditional(self):
        self.assertEqual(self.curation[225]['priority'],'low')
        self.assertEqual(self.curation[65]['priority'],'low')
        self.assertTrue(any(p['mention']=='乔治·库尔茨' for e in self.es(225) for p in e['participants']))
        self.assertTrue(all(e['event_status']['conditional'] for e in self.es(65)))

    def test_D_unconfirmed_does_not_remove_reported_price_rise(self):
        e=self.es(404)[0]
        self.assertEqual(self.curation[404]['priority'],'high')
        self.assertEqual(e['event_status']['certainty'],'uncertain')
        self.assertTrue(any(f['channel_id']=='pricing' and f['economic_direction']=='increase' for f in e['semantic_channels']))
        self.assertEqual(sorted(m['measurement']['value'] for m in self.ms(404)),[.33,2,30,40])

    def test_E_progress_is_not_completed_restart(self):
        es=self.es(638)
        restart=next(e for e in es if e['taxonomy']['event_subtype']=='facility_restart')
        self.assertEqual(restart['event_status']['status'],'planned')
        self.assertNotEqual(restart['action']['verb'],'restarts')
        self.assertTrue(any(e['taxonomy']['event_subtype']=='technology_milestone' for e in es))
        self.assertTrue(any(m['measurement']['value']=='尚未形成销售' for m in self.ms(638)))
        self.assertTrue(any(x['source_index']==638 and x['quote']=='5天4板' for x in self.context))
        funding=next(e for e in es if e['taxonomy']['event_subtype']=='cash_flow_measurement')
        self.assertIn('资金到位',funding['action']['description'])

    def test_F_forecasts_and_market_pricing_have_distinct_attribution(self):
        es=self.es(669)
        self.assertEqual(len(es),4)
        self.assertTrue(all(e['event_status']['assertion_type']=='expectation' for e in es))
        self.assertTrue(all(e['event_status']['status']=='planned' for e in es))
        expected={'forecast_rate_change':25,'prior_forecast_rate_change':0,'forecast_policy_rate':3.75,'market_implied_cumulative_rate_change':47}
        self.assertEqual({m['metric']:m['measurement']['value'] for m in self.ms(669)},expected)
        market=next(e for e in es if e['action']['verb']=='discloses_market_pricing')
        self.assertTrue(any(p['role']=='subject' and p['mention']=='LSEG' for p in market['participants']))

    def test_buyback_complete_text_and_term_are_not_missing_raw(self):
        self.assertEqual(self.rs[630]['extraction_meta']['coverage'],'complete')
        self.assertIn('6个月内',[m['measurement']['value'] for m in self.ms(630)])
        self.assertIn('员工持股计划或股权激励',[m['measurement']['value'] for m in self.ms(630)])

    def test_quantitative_counterexamples(self):
        self.assertTrue(all(m['unit']['code']=='currency' for m in self.ms(479)))
        self.assertEqual([m['measurement']['value'] for m in self.ms(590)],[4,5])
        self.assertTrue(all(m['measurement']['value']<0 for m in self.ms(263) if m['unit']['code']=='percent'))
        self.assertEqual(sorted(m['measurement']['value'] for m in self.ms(661) if m['metric']=='annual_capex_guidance'),[5e9,6e9])
        self.assertEqual(len(self.es(171)),2)
        self.assertTrue(all(len(e['quantitative_evidence'])==3 for e in self.es(171)))

    def test_repeated_flashes_share_action_but_not_evidence(self):
        self.assertEqual(self.es(130)[0]['economic_action_id'],self.es(132)[0]['economic_action_id'])
        self.assertNotEqual(self.rs[130]['source_document'],self.rs[132]['source_document'])

    def test_complete_still_requires_review_and_no_quarantined_actor(self):
        audit=read_json('v2/document_audit.json')
        quarantined={x['source_index'] for x in read_json('v2/quarantined_candidates.json')}
        for i,r in enumerate(self.rs):
            if r['extraction_meta']['coverage']=='complete':
                self.assertTrue(audit[i]['whole_document_reviewed'])
                self.assertNotIn(i,quarantined)

    def test_fx_table_contains_all_twelve_pairs(self):
        self.assertEqual(len(self.es(283)),12)
        self.assertEqual(len({e['scope']['description'] for e in self.es(283)}),12)
        self.assertTrue(any(m['unit'].get('denominator')=='100 JPY' for m in self.ms(283)))

    def test_certifications_and_revocations_are_distinct_actions(self):
        self.assertEqual({e['action']['verb'] for e in self.es(654)},{'adopts','certifies','revokes_pilot_qualification'})
        self.assertTrue(any(m['measurement']['value']==-23 for m in self.ms(667)))
        self.assertEqual([m['measurement']['value'] for m in self.ms(616)],[-92])

    def test_digest_repeats_preserve_progress_and_source_local_evidence(self):
        es=[e for e in self.es(18) if any(p['role']=='subject' and p['mention']=='众泰汽车' for p in e['participants'])]
        self.assertEqual(len(es),4)
        self.assertEqual({e['economic_action_id'] for e in es},{e['economic_action_id'] for e in self.es(638)})
        self.assertTrue(all(ev['document']==self.rs[18]['source_document'] for e in es for ev in e['evidence']))
        self.assertFalse(any(m['unit']['code']=='calendar_day' for e in self.es(269) if any(p['mention']=='众泰汽车' for p in e['participants']) for m in e['quantitative_evidence']))

    def test_pipeline_supply_loss_is_not_spr_inventory(self):
        spr=[e for e in self.es(461) if any(p['role']=='subject' and p['mention']=='美国战略石油储备' for p in e['participants'])]
        self.assertTrue(spr)
        self.assertFalse(any('250万' in m.get('raw_value_text','') for e in spr for m in e['quantitative_evidence']))
        supply=[e for e in self.es(461) if e['taxonomy']['event_subtype']=='supply_disruption']
        self.assertTrue(any('250万' in m.get('raw_value_text','') for e in supply for m in e['quantitative_evidence']))

    def test_airport_parallel_series_do_not_share_subject(self):
        es=self.es(657)
        self.assertEqual(len(es),4)
        for e in es:
            subject=next(p['mention'] for p in e['participants'] if p['role']=='subject')
            changes=[m['measurement']['value'] for m in e['quantitative_evidence'] if m['value_type']=='relative_change']
            self.assertEqual(len(changes),1)
            self.assertEqual(changes[0]>0,subject=='浦东国际机场')

    def test_crop_actual_and_consensus_remain_distinct_levels(self):
        ms={m['metric']:m for m in self.ms(239)}
        self.assertEqual(ms['soybean_harvest_progress']['measurement']['value'],6)
        self.assertEqual(ms['soybean_harvest_consensus']['measurement']['value'],4)
        self.assertEqual(ms['soybean_harvest_progress']['value_type'],'level')
        self.assertEqual(ms['soybean_good_excellent_consensus']['measurement']['value'],58)

    def test_short_memory_digest_does_not_inherit_later_quote_values(self):
        es=[e for e in self.es(450) if e['action']['verb']=='accepts_prices']
        self.assertEqual(len(es),1)
        self.assertFalse(es[0]['quantitative_evidence'])

if __name__=='__main__':unittest.main()
