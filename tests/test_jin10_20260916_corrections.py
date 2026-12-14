"""Source-specific semantic regressions for the reviewed 20260916 overlay."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from jin10_20260916_store import read_json


class CorrectedJin10Day(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records=read_json('structured_event_20260916_v2.json')
        cls.audit=read_json('v2/document_audit.json')
        cls.quarantine=read_json('v2/quarantined_candidates.json')

    def events(self,i,sub=None):
        return [e for e in self.records[i]['events'] if sub is None or e['taxonomy']['event_subtype']==sub]

    def measures(self,e):
        return {m['metric']:m for m in e['quantitative_evidence']}

    def test_ipo_is_not_loan_and_later_conditions_do_not_leak(self):
        for i in [9,10]:
            self.assertEqual({e['taxonomy']['event_subtype'] for e in self.events(i)},{'listing','equity_issuance'})
            self.assertEqual(self.events(i,'equity_issuance')[0]['event_status']['status'],'planned')
            self.assertEqual(self.measures(self.events(i,'equity_issuance')[0])['ipo_proceeds_target']['measurement']['value'],5e9)
        early=self.events(9,'equity_issuance')[0];late=self.events(10,'equity_issuance')[0]
        self.assertEqual(early['economic_action_id'],late['economic_action_id'])
        self.assertFalse(early['event_status']['conditional'])
        self.assertTrue(late['event_status']['conditional'])
        self.assertNotIn('明年',early['action']['description'])
        self.assertLess(early['time']['known_from'],late['time']['known_from'])

    def test_loan_amendment_preserves_existing_principal(self):
        e=self.events(12)[0]
        self.assertEqual(e['action']['verb'],'seeks_loan_amendment')
        self.assertEqual(self.measures(e)['existing_loan_principal']['measurement']['value'],2e8)
        self.assertFalse(e['semantic_channels'])
        self.assertTrue({'亚航集团','Ares Management Corp.','Indies Capital Partners'} <= {p['mention'] for p in e['participants']})

    def test_electricity_quote_is_not_fx(self):
        es=self.events(146)
        self.assertEqual(len(es),1)
        self.assertEqual(es[0]['taxonomy']['event_subtype'],'commodity_price_measurement')
        ms=self.measures(es[0])
        self.assertEqual(ms['electricity_price']['unit'],{'code':'currency_per_unit','currency':'EUR','denominator':'MWh'})
        self.assertEqual(ms['electricity_price']['measurement']['value'],187)
        self.assertEqual(ms['commodity_price_change']['value_type'],'relative_change')
        for i in [69,92,163,169,231,275,391,405,951,996]:self.assertFalse(self.events(i,'fx_measurement'))

    def test_payroll_actual_revised_prior_and_consensus(self):
        e=next(e for e in self.events(132) if e['action']['verb']=='discloses_payroll_change')
        actual=next(m for m in e['quantitative_evidence'] if 'comparisons' in m)
        self.assertEqual(actual['measurement']['value'],-26000)
        comps={x['comparison_type']:x for x in actual['comparisons']}
        self.assertEqual(comps['prior_period']['reference']['value'],-19000)
        self.assertEqual(comps['prior_period']['difference']['value'],-7000)
        self.assertEqual(comps['consensus']['reference']['value'],-5000)
        self.assertEqual(comps['consensus']['difference']['value'],-21000)
        rate=next(e for e in self.events(132) if e['action']['verb']=='discloses_unemployment_rate')
        self.assertEqual(self.measures(rate)['unemployment_rate']['measurement']['value'],4.9)

    def test_standards_and_rail_disruption(self):
        self.assertEqual(self.events(151)[0]['taxonomy']['event_subtype'],'rule_adoption')
        self.assertEqual(self.events(165)[0]['taxonomy']['event_subtype'],'logistics_disruption')
        self.assertNotIn(165,{q['source_index'] for q in self.quarantine})

    def test_user_calibration_pcb_requoting_is_not_realized_increase(self):
        self.assertFalse(self.events(185))
        self.assertEqual(self.audit[185]['disposition']['kind'],'low_information_excluded')
        e=self.events(167,'pricing_review')[0]
        self.assertEqual(e['semantic_channels'][0]['economic_direction'],'unknown')
        outlook=self.events(167,'industry_outlook_revision')[0]
        self.assertEqual(outlook['event_status']['assertion_type'],'expectation')
        self.assertFalse(self.events(167,'utilization_measurement'))

    def test_arms_sale_government_resolved_but_approval_pending(self):
        e=self.events(1055)[0]
        self.assertTrue(any(p['mention']=='特朗普政府' and p['resolution_status']=='resolved' for p in e['participants']))
        self.assertTrue(e['event_status']['conditional'])
        self.assertEqual(e['event_status']['status'],'planned')
        ms=self.measures(e)
        self.assertEqual(ms['proposed_arms_sale_value']['measurement']['value'],2.8e9)
        self.assertEqual(ms['bomb_count']['measurement']['value'],40000)
        self.assertEqual(ms['individual_bomb_weight']['unit']['code'],'category')
        self.assertFalse(self.events(1055,'investment_program'))

    def test_margin_ranges_and_adjusted_actual_are_distinct(self):
        es=self.events(1106)
        self.assertEqual(len(es),3)
        long=next(e for e in es if e['action']['verb']=='guides_long_term_margin')
        ms=self.measures(long)
        self.assertEqual(ms['net_margin_target_lower']['measurement']['value'],5)
        self.assertEqual(ms['net_margin_target_upper']['measurement']['value'],8)
        self.assertFalse(any(m.get('comparisons') for m in long['quantitative_evidence']))
        self.assertNotIn(1106,{q['source_index'] for q in self.quarantine})

    def test_denied_investment_not_affirmed(self):
        self.assertFalse(self.events(1131,'investment_program'))
        e=next(e for e in self.events(1131) if e['action']['verb']=='denies_investment_claim')
        self.assertEqual(e['event_status']['assertion_type'],'denial')
        self.assertTrue(all(m['value_type']=='categorical' for m in e['quantitative_evidence']))
        self.assertEqual(self.events(1131,'acquisition')[0]['event_status']['status'],'planned')

    def test_forecasts_and_budget_drafts_not_realized_actions(self):
        for i in [896,899,932,933,934]:
            self.assertEqual({e['taxonomy']['event_subtype'] for e in self.events(i)},{'budget_adoption'})
            self.assertTrue(all(e['event_status']['status']=='planned' for e in self.events(i)))
        self.assertFalse(self.events(93,'policy_rate_setting'))
        self.assertFalse(self.events(1087,'policy_rate_setting'))
        self.assertFalse(self.events(1087,'inflation_release'))
        self.assertEqual(len(self.events(1087,'recommendation_publication')),19)

    def test_fx_pairs_do_not_mix_opposite_quote_directions(self):
        es=self.events(895,'fx_measurement')
        self.assertEqual(len(es),7)
        self.assertFalse(any(e['semantic_channels'][0]['economic_direction']=='mixed' for e in es))
        self.assertEqual(len(self.events(1046,'fx_measurement')),3)
        e=self.events(125,'fx_measurement')[0]
        self.assertEqual(self.measures(e)['fx_quote']['unit']['currency'],'TWD')
        self.assertEqual(e['semantic_channels'][0]['economic_direction'],'increase')

    def test_huawei_related_flashes_keep_separate_evidence(self):
        a=self.events(38,'partnership_agreement')[0];b=self.events(164,'partnership_agreement')[0]
        self.assertEqual(a['economic_action_id'],b['economic_action_id'])
        self.assertNotIn('将在本周',b['action']['description'])
        self.assertNotEqual(a['time']['known_from'],b['time']['known_from'])

    def test_mechanism_explanation_not_an_inflation_release(self):
        self.assertFalse(self.events(1027,'policy_rate_setting'))
        self.assertFalse(self.events(1027,'rule_adoption'))
        e=self.events(1027,'inflation_release')[0]
        self.assertNotIn('传统模型',e['action']['description'])
        self.assertEqual(set(self.measures(e)),{'cpi_mom','cpi_yoy','core_cpi_mom','expectation_comparison'})
        self.assertEqual(self.records[1027]['extraction_meta']['coverage'],'partial')

    def test_completeness_is_never_inferred_from_length(self):
        self.assertEqual(self.records[15]['extraction_meta']['coverage'],'partial')
        self.assertTrue(self.audit[15]['whole_document_reviewed'])
        self.assertFalse(self.audit[15]['extraction_complete'])
        for i,r in enumerate(self.records):
            if r['extraction_meta']['coverage']=='complete':
                self.assertTrue(self.audit[i]['reviewed_in_correction'])
                self.assertTrue(self.audit[i]['whole_document_reviewed'])
        self.assertTrue(all(q['semantic_review_status'] in {'reviewed','not_certified'} for q in self.quarantine))

    def test_equity_round_amount_and_future_flight_are_not_conflated(self):
        c=self.events(1093,'equity_issuance')[0]
        self.assertEqual(c['event_status']['status'],'reported')
        self.assertEqual(c['lifecycle']['stage'],'implementation')
        self.assertTrue(all(m['value_type']=='categorical' for m in c['quantitative_evidence']))
        self.assertIn('累计融资总额超23亿元',self.measures(c)['six_month_funding_lower_bound']['measurement']['value'])
        self.assertEqual(self.events(1093,'production_plan')[0]['event_status']['status'],'planned')

    def test_nickel_ore_grade_is_not_negative_price_change(self):
        c=self.events(1124,'price_measurement')[0]
        grade=self.measures(c)['nickel_ore_grade']
        self.assertEqual(grade['measurement']['value'],1.2)
        self.assertEqual(grade['value_type'],'share')
        self.assertEqual(c['semantic_channels'][0]['economic_direction'],'decrease')

    def test_second_calibration_promotional_estimate_is_attributed(self):
        es=self.events(892)
        self.assertFalse(self.events(892,'partnership_agreement'))
        c=next(e for e in es if e['action']['verb']=='promotes_enterprise_ai_potential')
        self.assertEqual(self.measures(c)['speaker_estimate']['value_type'],'categorical')
        self.assertFalse(c['semantic_channels'])

    def test_individual_rate_guidance_is_conditional_not_a_decision(self):
        c=self.events(194,'forward_guidance')[0]
        self.assertEqual(c['event_status']['certainty'],'possible')
        self.assertTrue(c['event_status']['conditional'])
        self.assertEqual(c['semantic_channels'][0]['state'],'conditional')
        self.assertIn('一位委员',c['scope']['description'])
        self.assertFalse(self.events(194,'policy_rate_setting'))

    def test_usd_issuance_does_not_imply_net_debt_or_reserves(self):
        c=self.events(19,'debt_issuance')[0]
        self.assertEqual(c['action']['verb'],'considers_dollar_sovereign_issuance')
        self.assertEqual(c['event_status']['certainty'],'uncertain')
        self.assertFalse(c['semantic_channels'])
        self.assertEqual(set(self.measures(c)),{'issuance_currency','historical_issuance_context'})

    def test_proposed_summit_total_not_double_counted(self):
        es=self.events(143)
        self.assertEqual(len(es),1)
        self.assertEqual(es[0]['event_status']['status'],'planned')
        self.assertEqual(self.measures(es[0])['proposed_mixed_contract_and_investment_amount']['measurement']['value'],5.54e9)

    def test_buyback_claim_and_yield_observation_not_conflated(self):
        c=self.events(787,'coverage_update')[0]
        ms=self.measures(c)
        self.assertIn('成功',ms['official_success_claim']['measurement']['value'])
        self.assertIn('仍出现上涨',ms['reported_market_observation']['measurement']['value'])
        entities={e['entity_id']:e for e in read_json('v2/entities.json')}
        p=next(p for p in c['participants'] if p['role']=='subject')
        self.assertEqual(p['mention'],'财政部')
        self.assertEqual(entities[p['entity_id']]['canonical_name'],'美国财政部')
        self.assertEqual(p['provenance']['source_type'],'inferred')
        self.assertFalse(self.events(787,'cost_measurement'))
        self.assertFalse(c['semantic_channels'])

    def test_fraud_case_amount_is_not_booked_loss_or_dividend_cut(self):
        es=self.events(1117)
        self.assertFalse(self.events(1117,'order_contract'))
        self.assertFalse(self.events(1117,'impairment'))
        c=next(e for e in es if e['action']['verb']=='discloses_subsidiary_contract_fraud')
        ms=self.measures(c)
        self.assertEqual(ms['fraud_case_amount']['measurement']['value'],26950000)
        self.assertEqual(ms['headline_profit_scale_comparison']['value_type'],'categorical')
        self.assertFalse(any(m['metric'] in {'net_loss','dividend_cut','prior_year_profit'} for e in es for m in e['quantitative_evidence']))
        self.assertTrue(any(e['action']['verb']=='reports_fund_recovery_and_accountability' for e in es))

    def test_short_price_revisions_are_actual_revisions_not_future_prices(self):
        for i,new,old,difference,company in [(48,325,350,-25,'麦当劳'),(33,1400,1220,180,'礼来')]:
            e=self.events(i,'target_price_revision')[0]
            self.assertEqual(e['event_status']['status'],'reported')
            self.assertEqual(e['event_status']['assertion_type'],'statement')
            current=next(m for m in e['quantitative_evidence'] if m.get('comparisons'))
            self.assertEqual(current['measurement']['value'],new)
            comparison=current['comparisons'][0]
            self.assertEqual(comparison['reference']['value'],old)
            self.assertEqual(comparison['difference']['value'],difference)
            self.assertEqual(current['unit'],{'code':'currency_per_unit','currency':'USD','denominator':'share'})
            target=next(p for p in e['participants'] if p['mention']==company)
            self.assertEqual(target['role'],'object')
            self.assertEqual(e['semantic_channels'][0]['entity_id'],target['entity_id'])
            self.assertEqual(self.records[i]['extraction_meta']['coverage'],'complete')
        rating=self.events(33,'rating_upgrade')[0]
        self.assertEqual(self.measures(rating)['previous_equity_rating']['measurement']['value'],'持有')
        self.assertEqual(self.measures(rating)['new_equity_rating']['measurement']['value'],'买入')

    def test_claimant_release_keeps_original_and_revised_prior_distinct(self):
        e=self.events(99,'employment_release')[0]
        current=next(m for m in e['quantitative_evidence'] if m.get('comparisons'))
        self.assertEqual(current['measurement']['value'],27800)
        self.assertEqual(current['value_type'],'absolute_change')
        comparison=current['comparisons'][0]
        self.assertEqual(comparison['reference']['value'],-11800)
        self.assertEqual(comparison['difference']['value'],39600)
        self.assertEqual(self.measures(e)['original_prior_claimant_count_change']['measurement']['value'],-11000)
        self.assertEqual(self.records[99]['extraction_meta']['coverage'],'complete')

    def test_localized_risk_notice_is_complete_without_unreported_loss(self):
        e=self.events(63,'facility_suspension')[0]
        ms=self.measures(e)
        self.assertIn('致命事故',ms['fatal_incident']['measurement']['value'])
        self.assertEqual(ms['work_suspension_scope']['measurement']['value'],'受影响地区的工作已暂停')
        self.assertEqual(ms['investigation_status']['measurement']['value'],'等待调查结果')
        self.assertNotIn('全矿',e['action']['description'])
        self.assertEqual(self.records[63]['extraction_meta']['coverage'],'complete')

    def test_market_implied_hike_probability_is_not_policy_decision(self):
        e=self.events(1046,'coverage_update')[0]
        self.assertFalse(self.events(1046,'policy_rate_setting'))
        self.assertEqual(e['event_status']['assertion_type'],'expectation')
        ms=self.measures(e)
        self.assertEqual(ms['market_implied_hike_probability']['measurement']['value'],92)
        self.assertIn('约',ms['market_implied_hike_probability']['raw_value_text'])
        self.assertEqual(ms['expected_hike_size']['measurement']['value'],25)
        self.assertNotIn('LSEG',{p['mention'] for p in e['participants']})
        self.assertEqual(self.records[1046]['extraction_meta']['coverage'],'complete')

    def test_anonymous_view_retained_without_false_identity_or_official_attribution(self):
        e=self.events(1087,'coverage_update')[0]
        entities={x['entity_id']:x for x in read_json('v2/entities.json')}
        subjects=[p for p in e['participants'] if p['role']=='subject']
        self.assertEqual(len(subjects),1)
        self.assertEqual(entities[subjects[0]['entity_id']]['canonical_name'],'金十数据')
        original=next(p for p in e['participants'] if p['mention']=='“美联储传声筒”')
        self.assertEqual(original['resolution_status'],'unresolved')
        self.assertNotIn('entity_id',original)
        fed=next(p for p in e['participants'] if p['mention']=='美联储')
        self.assertEqual(fed['role'],'related')
        self.assertIn('单次加息25个基点',self.measures(e)['attributed_single_hike_insufficiency']['measurement']['value'])
        self.assertNotIn('追认',e['action']['description'])
        self.assertTrue(any('【金十整理：' in x['quote'] for x in e['evidence']))
        self.assertEqual(len(self.events(1087)),20)
        self.assertEqual(self.records[1087]['extraction_meta']['coverage'],'complete')
        self.assertNotIn(1087,{x['source_index'] for x in self.quarantine})


if __name__=='__main__':unittest.main()
