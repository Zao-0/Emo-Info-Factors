"""Focused frozen-RC1 checks for the reusable Jin10 review adapter."""
import copy
import hashlib
import sys
import unittest
from pathlib import Path


ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'));sys.path.insert(0,str(ROOT))

from jin10_review_core import assemble,build_information,publication_time_reconstruction,validate,partition


RV={
    'vocabulary':'1.0.0-rc1','event_taxonomy':'1.0.0-rc1','sources':'1.0.0-rc1',
    'semantic_channels':'1.0.0-rc1','economic_directions':'1.0.0-rc1',
    'relationship_types':'1.0.0-rc1','linkage_methods':'1.0.0-rc1',
    'taxonomy_channel_mappings':'1.0.0-rc1'
}
BUILD='2026-09-30T04:00:00Z'
REVISION='jin10-through-20260929-review-rc1'


def raw_fixture(n,body):
    published=f'2026-09-29T0{n}:00:00Z';received=f'2026-09-29T0{n}:05:00Z'
    return dict(schema_version='1.0.0-rc1',record_id=f'rec_jin10_saved_{n}',recorded_at=received,
        document_id=f'doc_jin10_fixture_{n}',registry_versions=copy.deepcopy(RV),source='jin10',publisher='金十数据',
        source_reference=f'fixture-{n}',source_url=f'https://example.com/jin10/{n}',headline=body,body=body,
        language='zh-CN',full_text_status='retained',retention_basis='synthetic reviewed fixture',
        published_at_original=f'2026-09-29T{8+n:02d}:00:00+08:00',original_timezone='Asia/Shanghai',
        published_at_utc=published,published_at_et=f'2026-09-28T{20+n:02d}:00:00-04:00',
        published_at_bjt=f'2026-09-29T{8+n:02d}:00:00+08:00',retrieved_at_utc=received,first_received_at=received,
        availability=dict(known_from=received,available_at=received),keywords=[],mentioned_entities_raw=[],
        market_day_labels=[dict(market='cn',calendar_id='XSHG',calendar_version='fixture-v1',
            timezone='Asia/Shanghai',local_date='2026-09-29',day_type='trading_day')],
        content_hash=dict(algorithm='sha256',value=hashlib.sha256(body.encode()).hexdigest(),basis='body_utf8'),
        collection_metadata=dict(collector_version='fixture-v1',collection_rule_version='fixture-v1',
            scope_type='systematic_scope',scope_topics=['macro'],scope_selected_at=received,
            dataset_version='fixture-v1',collection_phase='live'))


def retained(raw):
    body=raw['body']
    return dict(source_record_id=raw['record_id'],content_hash=raw['content_hash']['value'],whole_source_read=True,
        decision='retain',reason='A named company made a concrete source-grounded announcement.',coverage='complete',
        review_meta=dict(model='GPT-5.6 Sol',model_version='high-current-session'),events=[dict(
            subtype='coverage_update',verb='reports_plan',summary=body,quote=body,
            participants=[dict(mention='甲公司',entity_type='organization',role='subject')],
            channel_decisions=[dict(channel_id='narrative_intensity',decision='reject',reason='No intensity change is stated.')],
            measurements=[],assertion='fact',status='reported',certainty='confirmed',stage='formal_announcement',conditions=[])])


def excluded(raw):
    return dict(source_record_id=raw['record_id'],content_hash=raw['content_hash']['value'],whole_source_read=True,
        decision='exclude',reason='Whole source contains no retained economic event.',events=[],
        review_meta=dict(model='GPT-5.6 Sol',model_version='high-current-session'))


def manual(raw,label):
    text=raw['body']
    return dict(whole_source_read=True,communication_functions=[label],
        evidence=[dict(field='body',quote=text,start_char=0,end_char=len(text))],attributions=[],
        incrementality=dict(status='context_missing',reason='No earlier source was independently reviewed.',prior_context=[]),
        review_meta=dict(model='GPT-5.6 Sol',model_version='high-current-session'))


class Jin10ReviewCoreTests(unittest.TestCase):
    def test_partition_rebuilds_episode_count_and_keeps_only_local_transition_evidence(self):
        raw=[raw_fixture(i,'甲公司宣布继续执行现行计划。') for i in [1,2,3]]
        annotations=[retained(r) for r in raw]
        for annotation in annotations[:2]:
            annotation['events'][0].update(same_action_group='plan',same_action_reason='Two reports of the same reviewed action.')
        channels={r['record_id']:'flash' for r in raw}
        groups,_,_,mapping=assemble(raw,annotations,channels,build_time=BUILD,revision=REVISION)
        records=groups['structured_event']
        aid=records[0]['events'][0]['economic_action_id'];bid=records[2]['events'][0]['economic_action_id']
        episode=dict(schema_version='1.0.0-rc1',record_id='rec_episode_fixture',recorded_at=BUILD,
            registry_versions=copy.deepcopy(RV),event_episode_id='epi_fixture',title='Reviewed plan and follow-up',
            economic_action_ids=[aid,bid],independent_action_count=1,
            availability=dict(known_from=raw[2]['published_at_utc'],available_at=BUILD),transitions=[dict(
                from_action_id=aid,to_action_id=bid,relation='related_to',known_from=raw[2]['published_at_utc'],
                evidence=[dict(record_id=records[i]['record_id'],event_id=records[i]['events'][0]['event_id']) for i in [0,2]])])
        groups['event_episode']=[episode]
        for record in records:record['events'][0]['event_episode_id']='epi_fixture'
        self.assertEqual(validate(groups)['status'],'passed')
        before=copy.deepcopy(groups)
        public_channels={m['public_view_record_id']:'flash' for m in mapping}
        result=partition(groups,{raw[0]['document_id']},public_channels,build_time=BUILD,revision=REVISION)
        self.assertEqual(result['event_episode'][0]['independent_action_count'],0)
        self.assertEqual(result['event_episode'][0]['transitions'],[])
        self.assertNotEqual(result['event_episode'][0]['record_id'],episode['record_id'])
        self.assertEqual(groups,before)
        self.assertEqual(validate(result)['status'],'passed')
        retained_transition=partition(groups,{raw[1]['document_id']},public_channels,build_time=BUILD,revision=REVISION)
        self.assertEqual(retained_transition['event_episode'][0]['transitions'],episode['transitions'])
        self.assertEqual(validate(retained_transition)['status'],'passed')

    def setUp(self):
        self.flash=raw_fixture(1,'甲公司宣布继续执行现行计划。')
        self.news=raw_fixture(2,'市场背景资料，不构成独立经济事件。')
        self.raw=[self.flash,self.news]
        self.channels={self.flash['record_id']:'flash',self.news['record_id']:'news'}
        self.annotations=[retained(self.flash),excluded(self.news)]

    def test_tiny_hand_reviewed_fixture_passes_full_frozen_rc1(self):
        before=copy.deepcopy(self.raw)
        groups,gate,channels,reconstruction=assemble(self.raw,self.annotations,self.channels,
            build_time=BUILD,revision=REVISION)
        result=validate(groups)
        self.assertEqual(result['status'],'passed')
        self.assertEqual(self.raw,before)
        self.assertEqual([r['document_meta']['document_type'] for r in groups['structured_event']],['flash_news','news'])
        self.assertEqual(groups['structured_event'][0]['extraction_meta']['model'],'GPT-5.6 Sol')
        self.assertEqual(groups['event_cluster'][0]['reports'][0]['outlet_id'],'jin10')
        self.assertEqual(groups['entity'][0]['snapshot_version'],'jin10-source-local-'+REVISION)
        self.assertNotEqual(groups['raw_news'][0]['record_id'],self.flash['record_id'])
        self.assertEqual(reconstruction[0]['original_record_id'],self.flash['record_id'])
        self.assertEqual(groups['raw_news'][0]['availability']['known_from'],self.flash['published_at_utc'])
        self.assertEqual(len(gate),2);self.assertEqual(len(channels),1)
        self.assertEqual(gate[0]['original_source_record_id'],self.flash['record_id'])
        self.assertEqual(channels[0]['original_source_record_id'],self.flash['record_id'])

    def test_publication_view_is_stable_and_never_mutates_saved_raw(self):
        before=copy.deepcopy(self.raw)
        first,mapping=publication_time_reconstruction(self.raw,build_time=BUILD,revision=REVISION)
        second,_=publication_time_reconstruction(self.raw,build_time=BUILD,revision=REVISION)
        self.assertEqual([r['record_id'] for r in first],[r['record_id'] for r in second])
        self.assertEqual(self.raw,before)
        self.assertEqual(mapping[0]['content_sha256'],self.flash['content_hash']['value'])

    def test_stream_origin_is_required_and_not_guessed_from_scope_topics(self):
        bad=dict(self.channels);bad.pop(self.news['record_id'])
        with self.assertRaisesRegex(AssertionError,'stream map'):
            assemble(self.raw,self.annotations,bad,build_time=BUILD,revision=REVISION)

    def test_all_mapped_channels_still_require_explicit_decisions(self):
        annotations=copy.deepcopy(self.annotations)
        annotations[0]['events'][0]['channel_decisions']=[]
        with self.assertRaisesRegex(ValueError,'explicit decisions'):
            assemble(self.raw,annotations,self.channels,build_time=BUILD,revision=REVISION)

    def test_information_sidecar_requires_independent_exact_span_reviews(self):
        groups,_,_,reconstruction=assemble(self.raw,self.annotations,self.channels,
            build_time=BUILD,revision=REVISION)
        reviews={self.flash['record_id']:manual(self.flash,'fact_update'),
            self.news['record_id']:manual(self.news,'historical_context')}
        sidecar=build_information(self.raw,self.annotations,groups['structured_event'],reviews,
            self.channels,reconstruction)
        self.assertEqual({x['source_channel'] for x in sidecar},{'flash','news'})
        self.assertTrue(all(x['review_schema_version']=='jin10-information-review/1.0.0' for x in sidecar))
        self.assertEqual(sidecar[0]['event_reviews'][0]['communication_functions'],[])
        self.assertEqual(sidecar[0]['event_reviews'][0]['labels_basis'],
            'document-level review only; event-specific function not separately annotated')
        prior=raw_fixture(0,'更早的独立上下文。')
        reviews_with_context=copy.deepcopy(reviews)
        reviews_with_context[self.flash['record_id']]['incrementality']['prior_context']=[dict(
            source_record_id=prior['record_id'],field='body',quote=prior['body'],
            start_char=0,end_char=len(prior['body']),known_from=prior['published_at_utc'])]
        contextual=build_information(self.raw,self.annotations,groups['structured_event'],reviews_with_context,
            self.channels,reconstruction,context_raw=[prior])
        self.assertEqual(contextual[0]['incrementality']['prior_context'][0]['source_record_id'],prior['record_id'])
        missing=dict(reviews);missing.pop(self.news['record_id'])
        with self.assertRaisesRegex(AssertionError,'Every Jin10 source'):
            build_information(self.raw,self.annotations,groups['structured_event'],missing,self.channels,reconstruction)
        stale=copy.deepcopy(reviews);stale[self.flash['record_id']]['evidence'][0]['end_char']-=1
        with self.assertRaises(AssertionError):
            build_information(self.raw,self.annotations,groups['structured_event'],stale,self.channels,reconstruction)

    def test_information_sidecar_uses_only_explicit_event_functions(self):
        annotations=copy.deepcopy(self.annotations)
        annotations[0]['events'][0]['information_functions']=['fact_update']
        groups,_,_,reconstruction=assemble(self.raw,annotations,self.channels,
            build_time=BUILD,revision=REVISION)
        reviews={self.flash['record_id']:manual(self.flash,'fact_update'),
            self.news['record_id']:manual(self.news,'historical_context')}
        sidecar=build_information(self.raw,annotations,groups['structured_event'],reviews,
            self.channels,reconstruction)
        self.assertEqual(sidecar[0]['event_reviews'][0]['communication_functions'],['fact_update'])
        annotations[0]['events'][0]['information_functions']=['not_registered']
        with self.assertRaises(AssertionError):
            build_information(self.raw,annotations,groups['structured_event'],reviews,
                self.channels,reconstruction)


if __name__=='__main__':unittest.main()
