"""Source-grounded semantic and PIT regression gates for the corrective sample."""
from workspace_paths import workspace_path
from collections import Counter
from copy import deepcopy
from datetime import datetime
import json
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from jin10_v2_replay import replay
from jin10_day_store import read_json
from schema_validation.validate import validate_bundle, ContractError, SchemaSuite
from schema_validation.rc1 import validate_event
P=ROOT/'data/structured_events/jin10/20260915'
def read(name):return read_json(name)

class Jin10V2(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records=read('structured_event_20260915_v2.json');cls.raw=read('input_manifest.json')
        cls.bundle=read('v2/rc1_bundle.json');cls.audit=read('v2/channel_evaluation_audit.json')
        cls.events=[e for r in cls.records for e in r['events']]
    def es(self,i,sub=None):return [e for e in self.records[i]['events'] if sub is None or e['taxonomy']['event_subtype']==sub]
    def effect(self,e,ch):return next(f for f in e['semantic_channels'] if f['channel_id']==ch)
    def metric(self,e,name):return next(m for m in e['quantitative_evidence'] if m['metric']==name)

    def test_A_dollar_index_change(self):
        e=next(e for e in self.es(166) if any(p['mention']=='美元指数' and p['role']=='subject' for p in e['participants']))
        self.assertEqual(self.effect(e,'fx_rate')['economic_direction'],'increase')
        self.assertTrue(any(m['measurement']['value']==.27 and m['unit']['code']=='percent' for m in e['quantitative_evidence']))

    def test_B_level_only_keeps_unknown_dimension(self):
        # Reduced-evidence fixture; actual source 166 DOES contain a prior value.
        import jin10_v2_semantics as s
        n=len(s.C)
        try:
            c=s.fx(166,'欧元','1欧元兑换1.1557美元','USD','EUR',1.1557,'1.1557')
            self.assertEqual(c['effects'][0]['channel'],'fx_rate');self.assertEqual(c['effects'][0]['direction'],'unknown')
            self.assertEqual(c['measurements'][0]['unit'],{'code':'currency_per_unit','currency':'USD','denominator':'EUR'})
            self.assertFalse(any(m['comparison'] for m in c['measurements']))
        finally:del s.C[n:]
        e=next(e for e in self.es(166) if any(p['mention']=='欧元' and p['role']=='subject' for p in e['participants']))
        self.assertEqual(self.effect(e,'fx_rate')['economic_direction'],'decrease')

    def test_C_SPR_unit_gap_is_lossless(self):
        e=self.es(45)[0];self.assertEqual(self.effect(e,'inventory')['economic_direction'],'decrease')
        self.assertIn('360万桶',self.metric(e,'inventory_change_approx')['measurement']['value'])
        self.assertIn('2.85亿桶',self.metric(e,'inventory_level')['measurement']['value'])
        self.assertIn('1982',self.metric(e,'inventory_historical_comparison')['measurement']['value'])
        gap=next(x for x in read('v2/ontology_schema_fit_audit.json') if x['source_index']==45 and x.get('metric')=='inventory_change_approx')
        self.assertEqual(gap['numeric_value'],-3600000);self.assertEqual(gap['physical_unit'],'barrel')

    def test_D_waymo_same_action_preserves_separate_documents(self):
        es=[self.es(i,'market_entry')[0] for i in [54,55,119]]
        self.assertEqual(len({e['economic_action_id'] for e in es}),1);self.assertEqual(len({e['event_id'] for e in es}),3)
        self.assertTrue(all(self.effect(e,'market_access')['economic_direction']=='increase' for e in es))
        self.assertFalse(any('Moove' in ev['quote'] or '4000' in ev['quote'] for ev in es[0]['evidence']))

    def test_E_fleet_current_lower_bound_and_future_growth(self):
        current=self.es(56,'capacity_measurement')[0];future=self.es(56,'capacity_guidance')[0]
        self.assertEqual(self.metric(current,'commercial_fleet_count_lower_bound')['measurement']['value'],4000)
        self.assertEqual(self.effect(future,'capacity')['economic_direction'],'increase')
        self.assertEqual(self.effect(future,'capacity')['state'],'expected');self.assertEqual(future['event_status']['status'],'planned')

    def test_F_loan_is_borrowing_not_net_debt_assumption(self):
        e=self.es(27)[0];self.assertIn(e['action']['verb'],['borrows','obtains','secures_financing'])
        self.assertEqual(self.metric(e,'loan_principal')['measurement']['value'],505000000)
        self.assertEqual(self.metric(e,'loan_principal')['unit'],{'code':'currency','currency':'USD'})
        self.assertFalse(any(f['channel_id'] in ['debt','liquidity'] and f['economic_direction']=='increase' for f in e['semantic_channels']))

    def test_G_agreement_participants(self):
        self.assertTrue({'加拿大','西班牙','英国'}<={p['mention'] for e in self.es(28) for p in e['participants']})

    def test_H_cloud_integration_participants(self):
        self.assertTrue({'谷歌云','英伟达','RTX PRO 6000 Blackwell GPU'}<={p['mention'] for e in self.es(64) for p in e['participants']})

    def test_I_financial_product_partners(self):
        self.assertTrue({'Anthropic','Claude for Financial Advisors','贝莱德','Vanguard','嘉信理财','iCapital'}<={p['mention'] for e in self.es(68) for p in e['participants']})

    def test_J_sentiment_and_attention_are_separate(self):
        e=self.es(225)[0];self.assertEqual(self.effect(e,'narrative_sentiment')['economic_direction'],'decrease')
        self.assertFalse(any(f['channel_id']=='narrative_intensity' for f in e['semantic_channels']))
        intense=self.es(453,'narrative_emergence')[0];self.assertEqual(self.effect(intense,'narrative_intensity')['economic_direction'],'increase')

    def test_K_conditional_ceasefire_not_agreement(self):
        e=self.es(65)[0];self.assertNotEqual(e['taxonomy']['event_subtype'],'ceasefire_agreement')
        self.assertTrue(e['event_status']['conditional']);self.assertEqual(e['event_status']['status'],'planned');self.assertTrue(e['conditions'])

    def test_L_carbon_request_not_adoption(self):
        e=self.es(51)[0];self.assertNotEqual(e['taxonomy']['event_subtype'],'rule_adoption');self.assertEqual(e['event_status']['status'],'planned')

    def test_document_revision_consolidation_and_public_times(self):
        self.assertEqual(len(self.records),671);self.assertEqual(len({r['source_document']['record_id'] for r in self.records}),671)
        audit=read('v2/document_audit.json')
        for i,r in enumerate(self.records):
            if r['extraction_meta']['coverage']=='complete':self.assertTrue(audit[i]['whole_document_reviewed'])
            self.assertEqual(r['document_id'],self.raw[i]['raw']['document_id'])
            self.assertEqual(r['availability']['known_from'],self.raw[i]['raw']['published_at_utc'])
            self.assertEqual(r['extraction_meta']['mode'],'source_grounded')
            self.assertEqual(r['extraction_meta']['coverage']=='no_events',not r['events'])
            for e in r['events']:
                self.assertEqual(e['time']['known_from'],r['availability']['known_from'])
                self.assertGreater(e['time']['available_at'],'2026-09-15T04:00:00Z')
                self.assertTrue(all(ev['document']==r['source_document'] for ev in e['evidence']))

    def test_macro_atomic_series_and_comparisons(self):
        es=[self.es(i)[0] for i in [348,349,350,351]];self.assertEqual(len({e['economic_action_id'] for e in es}),4)
        self.assertFalse(any(f['economic_direction']=='mixed' for e in es for f in e['semantic_channels']))
        for i,metric,delta in [(348,'fixed_asset_investment_yoy',0),(349,'industrial_value_added_yoy',.4),(350,'retail_sales_yoy',-.4)]:
            m=next(m for m in self.es(i)[0]['quantitative_evidence'] if m['metric']==metric and m.get('comparisons'))
            comp=next(x for x in m['comparisons'] if x['comparison_type']=='consensus')
            self.assertAlmostEqual(comp['difference']['value'],delta);self.assertEqual(comp['difference']['unit']['code'],'percentage_point')
        self.assertEqual(self.effect(es[3],'employment')['economic_direction'],'decrease')

    def test_each_eligible_channel_was_evaluated(self):
        mappings=json.loads((workspace_path('registries/taxonomy_channel_mappings_v1.json', root=ROOT)).read_text(encoding='utf-8'))['entries']
        for e in self.events:
            expected={m['channel_id'] for m in mappings if m['event_type']==e['taxonomy']['event_type'] and e['taxonomy']['event_subtype'] in m['event_subtypes']}
            rows=[r for r in self.audit if r.get('event_id')==e['event_id']]
            self.assertEqual({r['channel_id'] for r in rows},expected)
            self.assertEqual({r['channel_id'] for r in rows if r['decision']=='emitted'},{f['channel_id'] for f in e['semantic_channels']})
            self.assertTrue(all(r['reason'] for r in rows))

    def test_PIT_four_waymo_cutoffs_are_closed_valid_views(self):
        ids={self.records[i]['document_id'] for i in [54,55,56,119]}
        originals={x['record']['record_id']:x['record'] for x in self.bundle}
        for cutoff,count in [('2026-09-14T16:00:00Z',0),('2026-09-14T16:01:00Z',2),('2026-09-14T17:00:00Z',4),('2026-09-14T18:00:00Z',11)]:
            b=replay(cutoff,bundle=self.bundle,document_ids=ids)
            for _,r in b:
                if r['record_id'] in originals:self.assertEqual(r,originals[r['record_id']])
            es=[e for k,r in b if k=='structured_event' for e in r['events']]
            self.assertEqual(len(es),count)
            if b:self.assertEqual(validate_bundle(b)['status'],'passed')
            if cutoff<'2026-09-14T17:51:31Z':self.assertFalse(any('Moove' in v['quote'] for e in es for v in e['evidence']))
            self.assertTrue(all(e['time']['known_from']<=cutoff for e in es))
        self.assertEqual(replay('2026-09-15T04:00:00Z',mode='operational',bundle=self.bundle),[])

    def test_named_people_not_invented_to_satisfy_contract(self):
        q=read('v2/quarantined_candidates.json');self.assertTrue(q)
        for row in q:
            subjects=[p for p in row['participants'] if p['role']=='subject']
            self.assertTrue(subjects);self.assertTrue(all(p['resolution_status']=='unresolved' and 'entity_id' not in p for p in subjects))
        entities=read('v2/entities.json');self.assertFalse(any(e['entity_type']=='person' for e in entities))

    def test_memory_units_and_buyback_bounds(self):
        e=self.es(404)[0];self.assertEqual(self.metric(e,'dram_contract_price_approx')['unit'],{'code':'currency_per_unit','currency':'USD','denominator':'Gb'})
        e=self.es(630)[0];self.assertEqual(self.metric(e,'buyback_budget_lower')['measurement']['value'],30000000);self.assertEqual(self.metric(e,'buyback_budget_upper')['measurement']['value'],60000000)
        e=next(e for e in self.es(642) if e['action']['verb']=='repurchases');self.assertEqual(self.metric(e,'buyback_share_count')['measurement']['value'],500000)

    def test_negative_direction_and_false_mixed_rejected(self):
        e=deepcopy(self.es(56,'capacity_guidance')[0]);e['semantic_channels'][0]['economic_direction']='not_applicable'
        with self.assertRaises(ContractError):validate_event(e,ROOT)
        e=deepcopy(self.es(428)[0]);f=next(f for f in e['semantic_channels'] if f['economic_direction']=='mixed');f['economic_direction']='unchanged';f['direction_basis']='explicit_stability'
        with self.assertRaises(ContractError):validate_event(e,ROOT)

    def test_actual_complete_bundle(self):
        result=validate_bundle([(x['schema'],x['record']) for x in self.bundle]);self.assertEqual(result['status'],'passed')

if __name__=='__main__':unittest.main()
