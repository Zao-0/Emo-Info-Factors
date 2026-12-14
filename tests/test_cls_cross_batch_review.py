import copy,json,sys,unittest,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'tools'))
from cls_event_batch import BASE,load,validate_bundle
from cls_cross_batch_review import apply_reviews

class CrossBatchReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.groups={k:[] for k in ['raw_news','entity','structured_event','economic_action','event_cluster']};cls.candidates={}
        for job in ['cls_20260101_00000','cls_20260101_00006']:
            folder=BASE/'work'/job
            cls.groups['structured_event'].extend(load(folder/'structured_event.json'))
            with zipfile.ZipFile(folder/'support.zip') as z:
                for k in cls.groups:
                    if k!='structured_event':cls.groups[k].extend(json.loads(z.read(k+'.json')))
                cls.candidates.update({x['source_record_id']:x for x in json.loads(z.read('candidates.json'))})
        cls.reviews=load(BASE/'support/cross_batch_reviews.json')[:2]
        # This test is the two-source early/late cutoff, even when the reviewed
        # full-day identity later admits additional intermediate reports.
        cls.reviews[0]['members']=[m for m in cls.reviews[0]['members'] if m['document_id'] in {'doc_cls_detail_2245964','doc_cls_detail_2246202'}]

    def test_late_digest_cannot_add_numbers_to_earlier_or_digest_source(self):
        before=copy.deepcopy(self.groups)
        result,audit=apply_reviews(self.groups,self.candidates,self.reviews)
        validate_bundle([(k,r) for k,rows in result.items() for r in rows])
        self.assertEqual(before,self.groups)
        old={e['event_id']:e for r in self.groups['structured_event'] for e in r['events']}
        for r in result['structured_event']:
            for e in r['events']:
                previous=old[e['event_id']]
                self.assertEqual(e['time']['known_from'],previous['time']['known_from'])
                self.assertEqual([(m['metric'],m['measurement']) for m in e['quantitative_evidence']],[(m['metric'],m['measurement']) for m in previous['quantitative_evidence']])
        review=next(x for x in audit if x['kind']=='same_action')
        aid=review['current_events'][0]['economic_action_id']
        action=next(a for a in result['economic_action'] if a['economic_action_id']==aid)
        self.assertEqual(action['availability']['known_from'],'2026-01-01T14:07:50Z')

    def test_permission_and_conditional_restart_remain_two_actions(self):
        result,audit=apply_reviews(self.groups,self.candidates,self.reviews)
        episode=result['event_episode'][0]
        self.assertEqual(len(episode['economic_action_ids']),2)
        records=[r for r in result['structured_event'] if r['document_id']=='doc_cls_detail_2245980']
        restart=next(e for e in records[0]['events'] if e['taxonomy']['event_subtype']=='facility_restart')
        self.assertEqual(restart['event_status']['status'],'planned')
        self.assertTrue(restart['event_status']['conditional'])

    def test_stale_revision_is_rejected(self):
        reviews=copy.deepcopy(self.reviews);reviews[0]['members'][0]['content_hash']='0'*64
        with self.assertRaises(AssertionError):apply_reviews(self.groups,self.candidates,reviews)

    def test_unread_document_is_not_silently_added(self):
        reviews=copy.deepcopy(self.reviews);reviews[0]['members'][1]['document_id']='doc_cls_not_reviewed'
        result,audit=apply_reviews(self.groups,self.candidates,reviews[:1])
        self.assertIs(result,self.groups)
        self.assertEqual(audit[0]['status'],'pending_missing_source')

    def test_effect_owner_override_refreshes_published_channel_audit(self):
        groups={k:[] for k in self.groups};candidates={};channels=[]
        for job in ['cls_20260101_00002','cls_20260101_00003','cls_20260101_00004']:
            folder=BASE/'work'/job
            groups['structured_event'].extend(load(folder/'structured_event.json'))
            channels.extend(load(folder/'channel_audit.json'))
            with zipfile.ZipFile(folder/'support.zip') as z:
                for k in groups:
                    if k!='structured_event':groups[k].extend(json.loads(z.read(k+'.json')))
                candidates.update({x['source_record_id']:x for x in json.loads(z.read('candidates.json'))})
        reviews=[r for r in load(BASE/'support/cross_batch_reviews.json') if r['group']=='three_gorges_navigation_2025_activity_release']
        result,audit=apply_reviews(groups,candidates,reviews,channel_audits=channels)
        validate_bundle([(k,r) for k,rows in result.items() for r in rows])
        event_ids={m['event_id'] for m in reviews[0]['members']}
        checked=[c for c in channels if c['event_id'] in event_ids]
        self.assertEqual(len(checked),3)
        for c in checked:
            emitted=next(d for d in c['candidate_channels'] if d['channel_id']=='macro_activity')
            self.assertEqual(emitted['entity'],'三峡枢纽')
        self.assertEqual(len({x['economic_action_id'] for x in audit[0]['current_events']}),1)

if __name__=='__main__':unittest.main()
