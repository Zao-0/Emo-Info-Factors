"""Recall, semantic boundaries, lossless migration and all-event pass coverage."""
from workspace_paths import workspace_path
from collections import Counter
from copy import deepcopy
import hashlib,json,sys,unittest
from pathlib import Path
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'tools'))
from jin10_20260916_store import read_json,read_bytes
from jin10_20260916_v3 import read_v3,contract_hashes,MAIN
from jin10_20260916_v3_passes import evaluate

class V3Regression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r=json.loads(MAIN.read_text(encoding='utf8'));cls.old=read_json('structured_event_20260916_v2.json')
        cls.audit=read_v3('semantic_completion_audit.json');cls.gate=read_v3('event_gate_audit.json')
    def es(self,i):return self.r[i]['events']
    def effects(self,i):return [f for e in self.es(i) for f in e['semantic_channels']]
    def ms(self,i):return [m for e in self.es(i) for m in e['quantitative_evidence']]
    def test_frozen_input_v2_and_contracts(self):
        p=read_v3('release_provenance.json')
        # Contract payloads remain frozen. Runtime Python received an audited
        # layout adapter, so its old source hash is not an immutable data gate.
        frozen = lambda rows: {k: v for k, v in rows.items() if not k.endswith('.py')}
        self.assertEqual(frozen(p['contract_hashes']), frozen(contract_hashes()))
        self.assertEqual(p['v2_sha256'],hashlib.sha256((MAIN.parent/'structured_event_20260916_v2.json').read_bytes()).hexdigest())
        self.assertEqual(p['input_manifest_sha256'],hashlib.sha256(read_bytes('input_manifest.json')).hexdigest())
        self.assertEqual(len(self.r),1157)
    def test_no_events_never_uses_silent_default(self):
        self.assertEqual(len(self.gate),1157)
        for i,x in enumerate(self.gate):
            self.assertTrue(x['economic_content_check_executed'])
            self.assertEqual(x['no_events'],not bool(self.es(i)))
            if x['no_events']:
                self.assertTrue(x['final_rejection_reason'])
                self.assertIn('event_candidates_considered',x)
                self.assertFalse(x['gold_negative'])
        # The old short-comment rejection must not survive for factual outcomes.
        for i in [168,215,990,999,975,976,1000]:self.assertTrue(self.es(i),i)
    def test_every_event_evaluates_exactly_all_eligible_channels(self):
        maps=json.loads((workspace_path('registries/taxonomy_channel_mappings_v1.json', root=ROOT)).read_text(encoding='utf8'))['entries']
        events={e['event_id']:e for r in self.r for e in r['events']}
        self.assertEqual(set(events),{x['event_id'] for x in self.audit})
        for row in self.audit:
            e=events[row['event_id']];t=e['taxonomy']
            expected={m['channel_id'] for m in maps if m['event_type']==t['event_type'] and t['event_subtype'] in m['event_subtypes']}
            self.assertEqual(set(row['candidate_channels_considered']),expected)
            self.assertEqual({x['channel_id'] for x in row['evaluations']},expected)
            self.assertTrue(row['completion_pass_executed'])
            self.assertEqual(set(row['emitted_channels']),{f['channel_id'] for f in e['semantic_channels']})
            self.assertTrue(all(x['reason'] and x['evidence_quote'] for x in row['evaluations']))
            if not e['semantic_channels']:self.assertTrue(row['rejection_reason'])
    def test_meta_deployment_cost_and_claim_are_not_realized_outcomes(self):
        es=self.es(661);self.assertGreaterEqual(len(es),4)
        self.assertTrue(any(e['taxonomy']['event_subtype']=='product_launch' and e['event_status']['status']=='planned' for e in es))
        cost=next(f for f in self.effects(661) if f['channel_id']=='cost')
        self.assertEqual((cost['economic_direction'],cost['state']),('decrease','expected'))
        self.assertTrue(any('Jiun Song'==p['mention'] for e in es for p in e['participants']))
        self.assertTrue(all(f['perspective']=='source' for f in self.effects(661)))
    def test_digest_oracle_layoff_and_anthropic_launch(self):
        oracle=next(e for e in self.es(1) if e['taxonomy']['event_subtype']=='layoffs')
        self.assertEqual(oracle['action']['verb'],'reduces_workforce')
        self.assertTrue(any(f['channel_id']=='workforce' and f['economic_direction']=='decrease' for f in oracle['semantic_channels']))
        launch=next(e for e in self.es(1) if e['taxonomy']['event_subtype']=='product_launch' and any(p['mention']=='Anthropic' and p['role']=='subject' for p in e['participants']))
        self.assertTrue(any(f['channel_id']=='product_portfolio' and f['economic_direction']=='not_applicable' for f in launch['semantic_channels']))
        self.assertFalse(any(f['channel_id']=='technology_capability' for f in launch['semantic_channels']))
    def test_dollar_index_and_level_survive(self):
        es=self.es(895)
        dollar=next(e for e in es if any(p['mention']=='美元指数' and p['role']=='subject' for p in e['participants']))
        self.assertTrue(any(f['channel_id']=='fx_rate' and f['economic_direction']=='increase' for f in dollar['semantic_channels']))
        vals=[m['measurement']['value'] for m in dollar['quantitative_evidence']]
        self.assertIn(.23,vals);self.assertIn(99.616,vals)
    def test_buyback_measures_and_planned_cancellation(self):
        ms=self.ms(484);names={m['metric'] for m in ms}
        self.assertTrue({'share_count','share_buyback_amount','share_buyback_ratio','share_buyback_price'}<=names)
        self.assertIn(70312900,[m['measurement']['value'] for m in ms])
        self.assertIn('拟用于注销',[m['measurement']['value'] for m in ms])
        self.assertFalse(any(f['channel_id']=='equity_share_count' for f in self.effects(484)))
    def test_long_macro_atoms_keep_series_and_attribution(self):
        self.assertEqual(len(self.es(296)),4)
        self.assertEqual(len(self.ms(296)),16)
        self.assertTrue(all(e['taxonomy']['event_subtype']=='activity_release' for e in self.es(296)))
        self.assertGreaterEqual(len(self.es(568)),10)
        self.assertTrue(any(e['taxonomy']['event_subtype']=='recommendation_publication' for e in self.es(568)))
    def test_measurement_pins_and_economic_subject_not_publisher(self):
        entities={e['entity_id']:e['canonical_name'] for e in read_v3('entities.json')}
        for e in self.es(568):
            if e['scope']['description'].startswith('北京新建商品住宅价格环比'):
                self.assertEqual(e['quantitative_evidence'][0]['raw_value_text'],'北京下降0.2%')
                self.assertEqual(entities[e['semantic_channels'][0]['entity_id']],'北京')
        self.assertTrue(all(not e['semantic_channels'] for e in self.es(296)))
        self.assertEqual(entities[next(f for f in self.effects(851) if f['channel_id']=='cost')['entity_id']],'美国')
    def test_mixed_is_internal_same_axis_not_document_complexity(self):
        f=next(f for f in self.effects(388) if f['channel_id']=='capacity')
        self.assertEqual(f['economic_direction'],'mixed')
        self.assertEqual({x['direction'] for x in f['components']},{'increase','decrease'})
        self.assertIn(3.61,[m['measurement']['value'] for m in self.ms(388)])
    def test_prior_numeric_information_and_participants_not_lost(self):
        for i,(old,new) in enumerate(zip(self.old,self.r)):
            def sig(m):return json.dumps([m['measurement'],m['unit'],m['value_type'],m.get('raw_value_text')],sort_keys=True,ensure_ascii=False)
            before=Counter(sig(m) for e in old['events'] for m in e['quantitative_evidence'])
            after=Counter(sig(m) for e in new['events'] for m in e['quantitative_evidence'])
            self.assertFalse(before-after,i)
            prior={p['mention'] for e in old['events'] for p in e['participants']}
            current={p['mention'] for e in new['events'] for p in e['participants']}
            self.assertTrue(prior<=current,(i,prior-current))
    def test_publication_and_real_processing_times(self):
        for old,new in zip(self.old,self.r):
            self.assertEqual(new['availability']['known_from'],old['availability']['known_from'])
            self.assertEqual(new['availability']['known_from'],new['document_meta']['published_at'])
            self.assertGreater(new['availability']['available_at'],old['availability']['available_at'])
    def test_joint_participants_and_unresolved_speaker(self):
        self.assertTrue({'Blykalla','微软'}<={p['mention'] for e in self.es(488) for p in e['participants']})
        self.assertTrue({'波音','大韩航空'}<={p['mention'] for e in self.es(999) for p in e['participants']})
        self.assertTrue(any(p['resolution_status']=='unresolved' for e in self.es(91) for p in e['participants'] if p['mention']=='Bilal Chughtai'))

    def test_pending_no_events_cohort_fully_adjudicated(self):
        policy=read_v3('residual_review_policy.json');review=read_v3('residual_no_events_review.json')
        self.assertEqual(len(review),125)
        self.assertEqual({x['document_id'] for x in policy['cohort']},{x['document_id'] for x in review})
        self.assertEqual(sum(x['decision']=='restore_event' for x in review),13)
        gates={x['source_index']:x for x in self.gate}
        for row in review:
            self.assertTrue(row['whole_source_read'])
            self.assertTrue(row['reason'])
            self.assertEqual(bool(self.es(row['source_index'])),row['decision']=='restore_event')
            self.assertFalse(gates[row['source_index']]['residual_review_required'])
        for i in [465,225,461,246,1003]:self.assertFalse(self.es(i))

    def test_cross_flash_views_are_pinned_and_not_backdated(self):
        episodes={e['event_episode_id']:e for e in read_v3('event_episodes.json')}
        dossiers=read_v3('cross_flash_dossiers.json')
        self.assertEqual(len(dossiers),6)
        for d in dossiers:
            ep=episodes[d['event_episode_id']]
            self.assertEqual(ep['availability'],d['availability'])
            self.assertGreaterEqual(ep['availability']['known_from'],max(x['known_from'] for x in d['source_fragments']))
            for pin in d['atomic_events']:
                r=self.r[pin['source_index']]
                self.assertEqual(pin['record_id'],r['record_id'])
                event=next(e for e in r['events'] if e['event_id']==pin['event_id'])
                self.assertEqual(event['event_episode_id'],ep['event_episode_id'])
                self.assertIn(event['economic_action_id'],ep['economic_action_ids'])
                self.assertEqual(event['time']['known_from'],r['document_meta']['published_at'])
            self.assertTrue(all(t['relation']=='related_to' for t in ep['transitions']))

    def test_user_selected_equity_and_payment_claims_keep_limits(self):
        h=self.es(190)[0]
        self.assertEqual(h['event_status']['status'],'planned')
        self.assertTrue({'一汽','广汽'}<={p['mention'] for p in h['participants']})
        self.assertEqual(h['quantitative_evidence'][0]['measurement']['value'],'第二大股东')
        proposal=next(e for e in self.es(126) if e['action']['verb']=='proposes_conditional_payment')
        self.assertTrue(proposal['event_status']['conditional'])
        self.assertIn('共和党',proposal['conditions'][0]['text'])
        self.assertIn(5000,[m['measurement']['value'] for m in proposal['quantitative_evidence']])
        self.assertFalse(any(f['channel_id'] in ['monetary_stance','policy_rate'] for i in [126,744,746] for f in self.effects(i)))
        self.assertEqual(self.es(417)[0]['action']['verb'],'states_no_nato_consultation_plan')

class CompletionUnitCases(unittest.TestCase):
    def run_case(self,sub,quote,measurements=(),status='reported'):
        # Isolated extractor candidate tests; never added to production raw news.
        taxonomy=json.loads((workspace_path('registries/event_taxonomy_v1.json', root=ROOT)).read_text(encoding='utf8'))['families']
        tax={s:(f,t) for f,ts in taxonomy.items() for t,ss in ts.items() for s in ss}
        maps=json.loads((workspace_path('registries/taxonomy_channel_mappings_v1.json', root=ROOT)).read_text(encoding='utf8'))['entries']
        a=SimpleNamespace(TAX=tax,MAPS=maps,REJECTION_REASONS={})
        s=SimpleNamespace(ef=lambda ch,d,**kw:dict(channel=ch,direction=d,**kw))
        c=dict(subtype=sub,quote=quote,effects=[],scope=quote,measurements=list(measurements),assertion='statement',status=status)
        decisions=evaluate(c,a,s);return c,decisions
    def test_fx_level_unknown_not_no_channel(self):
        c,d=self.run_case('fx_measurement','EUR/USD = 1.1557',[dict(metric='fx_rate_level',value=1.1557,value_type='level')])
        self.assertEqual(next(f for f in c['effects'] if f['channel']=='fx_rate')['direction'],'unknown')
        self.assertTrue(any(x['channel_id']=='monetary_stance' and x['decision']=='reject' for x in d))
    def test_pricing_review_unknown(self):
        c,_=self.run_case('pricing_review','公司正在重新评估产品定价')
        self.assertEqual(c['effects'][0]['direction'],'unknown')
    def test_waymo_historical_case_does_not_contaminate_new_window(self):
        prior=json.loads((ROOT/'data/structured_events/jin10/20260915/structured_event_20260915_v2.json').read_text(encoding='utf8'))
        es=prior[119]['events'];fleet=next(e for e in es if e['taxonomy']['event_subtype']=='capacity_measurement')
        self.assertIn('超过4000',fleet['action']['description'])
        plan=next(e for e in es if e['taxonomy']['event_subtype']=='capacity_plan')
        q=plan['action']['description'].split('证据：',1)[1]
        c,_=self.run_case('capacity_plan',q,status='planned')
        effect=next(f for f in c['effects'] if f['channel']=='capacity')
        self.assertEqual((effect['direction'],effect['state']),('increase','expected'))
