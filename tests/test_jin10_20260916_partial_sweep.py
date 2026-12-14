"""Regressions for the full frozen partial cohort and recurring semantic bugs."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from jin10_20260916_store import read_json
from jin10_20260916_partial_sweep import TARGETS


class PartialSweep(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r=read_json('structured_event_20260916_v2.json')
        cls.audit=read_json('v2/partial_sweep_audit.json')

    def es(self,i):return self.r[i]['events']
    def measurements(self,i):return [m for e in self.es(i) for m in e['quantitative_evidence']]
    def value(self,i,metric):return next(m['measurement']['value'] for m in self.measurements(i) if m['metric']==metric)

    def test_all_423_sources_have_pinned_review_and_real_remaining_reasons(self):
        self.assertEqual(len(self.audit),423)
        self.assertEqual({x['source_index'] for x in self.audit},set(TARGETS))
        for x in self.audit:
            r=self.r[x['source_index']]
            self.assertTrue(x['whole_source_read'])
            self.assertEqual(x['current_coverage'],r['extraction_meta']['coverage'])
            self.assertEqual(x['structured_record_id'],r['record_id'])
            self.assertEqual(x['event_ids'],[e['event_id'] for e in r['events']])
            if x['current_coverage']=='partial':self.assertTrue(x.get('remaining_reason'))

    def test_departure_questions_and_denials_are_not_departures(self):
        for i in [4,873]:
            self.assertFalse(any(e['taxonomy']['event_subtype']=='executive_departure' for e in self.es(i)))
            self.assertEqual(self.r[i]['extraction_meta']['coverage'],'complete')
        self.assertEqual(self.es(873)[0]['event_status']['assertion_type'],'denial')

    def test_price_target_revision_institution_company_and_comparison(self):
        e=self.es(88)[0]
        self.assertEqual(e['taxonomy']['event_subtype'],'target_price_revision')
        self.assertEqual(e['event_status']['status'],'reported')
        current=next(m for m in e['quantitative_evidence'] if m.get('comparisons'))
        self.assertEqual(current['measurement']['value'],30.5)
        self.assertEqual(current['comparisons'][0]['reference']['value'],29.5)
        self.assertEqual(current['unit']['currency'],'EUR')

    def test_revision_not_mislabeled_as_current_data(self):
        e=self.es(973)[0]
        current=next(m for m in e['quantitative_evidence'] if m.get('comparisons'))
        self.assertEqual(current['measurement']['value'],28)
        self.assertEqual(self.value(973,'original_prior_goods_imports_yoy'),27.8)
        self.assertEqual(next(c for c in current['comparisons'] if c['comparison_type']=='prior_period')['reference']['value'],27.9)
        self.assertFalse(any(e['taxonomy']['event_subtype']=='inflation_release' for e in self.es(76)))

    def test_source_denials_do_not_create_business_actions(self):
        self.assertFalse(any(e['taxonomy']['event_subtype']=='share_buyback' for e in self.es(307)))
        self.assertFalse(any(e['taxonomy']['event_subtype']=='partnership_agreement' for e in self.es(331)))
        self.assertFalse(any(e['taxonomy']['event_subtype']=='executive_departure' for e in self.es(873)))
        self.assertFalse(any(e['taxonomy']['event_subtype']=='product_launch' for e in self.es(155)))

    def test_parallel_quotes_keep_directions_and_units(self):
        es=self.es(1008)
        self.assertEqual(len(es),2)
        self.assertEqual({e['semantic_channels'][0]['economic_direction'] for e in es},{'increase','decrease'})
        self.assertEqual({m['measurement']['value'] for m in self.measurements(1008) if m['metric']=='commodity_price'},{925.55,15546})
        self.assertEqual({m['unit']['denominator'] for m in self.measurements(1008) if m['metric']=='commodity_price'},{'gram','kg'})

    def test_stock_and_flow_and_valuation_are_not_interchanged(self):
        self.assertEqual(self.value(553,'client_assets'),13.41e12)
        self.assertEqual(self.value(553,'core_net_new_assets'),64.8e9)
        self.assertEqual(self.value(939,'target_valuation'),1.2e12)
        self.assertFalse(any('funding_amount'==m['metric'] for m in self.measurements(939)))
        self.assertIn('15%至10%',self.value(879,'ambiguous_growth_guidance'))

    def test_api_values_are_signed_changes_with_unfabricated_physical_units(self):
        gaps=read_json('v2/ontology_schema_fit_audit.json')
        x=next(x for x in gaps if x['source_index']==923 and x.get('metric')=='heating_oil_inventory_change_actual')
        self.assertEqual(x['numeric_value'],-28000)
        self.assertEqual(x['actual_unit'],'barrel')
        self.assertFalse(any(m['unit']['code']=='count' for m in self.measurements(923)))

    def test_related_buyback_cancellation_is_still_planned(self):
        self.assertEqual(self.r[484]['extraction_meta']['coverage'],'complete')
        self.assertEqual(self.value(484,'buyback_paid_amount'),70312900)
        self.assertEqual(self.value(484,'planned_cancellation'),'拟用于注销')

    def test_partial_rewrite_preserves_previously_reviewed_atomic_facts(self):
        self.assertTrue(any(e['taxonomy']['event_subtype']=='governance_policy' for e in self.es(1)))
        self.assertEqual(self.value(24,'interruption_threshold_lower'),5)
        self.assertEqual(self.value(24,'interruption_threshold_upper'),7)
        self.assertEqual(self.value(15,'treasury_10y_yield_forecast'),5.2)
        self.assertEqual(self.value(15,'treasury_10y_yield_forecast_2027q1'),5.3)


if __name__=='__main__':unittest.main()
