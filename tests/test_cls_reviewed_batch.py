import copy
import sys
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from cls_event_batch import Assembly,sources,validate_bundle
from cls_initial_review import annotations,ROWS

class CLSReviewedBatchTests(unittest.TestCase):
    def make(self,ids):
        raw=[ROWS[x] for x in ids];a=Assembly(raw)
        records=[a.record(r,annotations[r['document_id'].rsplit('_',1)[-1]]) for r in raw]
        a.finalize_actions(records)
        validate_bundle([('raw_news',r) for r in raw]+[('entity',r) for r in a.entities.values()]+[('structured_event',r) for r in records]+[('economic_action',r) for r in a.actions]+[('event_cluster',r) for r in a.clusters])
        return a,records

    def test_split_sanctions_preserve_information_cutoffs(self):
        a,early=self.make(['2245978'])
        self.assertEqual(a.actions[0]['identity_status'],'provisional')
        self.assertEqual(early[0]['events'][0]['quantitative_evidence'],[])
        b,both=self.make(['2245978','2245990'])
        self.assertEqual(len(b.actions),1)
        self.assertEqual(b.actions[0]['identity_status'],'resolved')
        self.assertEqual(b.clusters[0]['counts']['report_count'],2)
        self.assertEqual(b.actions[0]['availability']['known_from'],ROWS['2245990']['published_at_utc'])
        self.assertEqual(both[0]['events'][0]['quantitative_evidence'],[])
        self.assertEqual(both[0]['events'][0]['time']['known_from'],ROWS['2245978']['published_at_utc'])

    def test_distinct_military_subjects_not_merged(self):
        a,records=self.make(['2245965','2245973'])
        self.assertEqual(len(a.actions),2)
        self.assertEqual(records[0]['events'][0]['event_status']['assertion_type'],'denial')

    def test_nonregistered_physical_unit_not_disguised_as_count(self):
        _,records=self.make(['2245963'])
        values=records[0]['events'][0]['quantitative_evidence']
        self.assertEqual(len(values),3)
        self.assertTrue(all(m['unit']=={'code':'category'} for m in values))
        self.assertIn('consensus',values[1]['metric'])
        self.assertEqual(annotations['2245963']['unit_gaps'][0]['numeric_candidates'],[-380,-500,-1660])

    def test_empty_retention_cannot_be_silently_negative(self):
        raw=ROWS['2245959'];c=copy.deepcopy(annotations['2245959']);c['events']=[]
        with self.assertRaises(AssertionError):Assembly([raw]).record(raw,c)

    def test_missing_channel_review_rejected(self):
        raw=ROWS['2245959'];c=copy.deepcopy(annotations['2245959']);c['events'][0]['channel_decisions'].pop()
        with self.assertRaises(ValueError):Assembly([raw]).record(raw,c)

    def test_changed_source_hash_not_accepted(self):
        raw=ROWS['2245959'];c=copy.deepcopy(annotations['2245959']);c['content_hash']='0'*64
        with self.assertRaises(AssertionError):Assembly([raw]).record(raw,c)

    def test_unreadable_body_does_not_hide_supplied_headline_evidence(self):
        raw=next(r for r in sources('20260102') if r['document_id']=='doc_cls_detail_2246294')
        proof=Assembly([raw]).proof(raw,raw['headline'])
        self.assertEqual(proof['locator']['reference'],'headline')
        self.assertEqual(proof['quote'],'百度：昆仑芯赴港独立IPO')
        self.assertEqual(proof['content_sha256'],raw['content_hash']['value'])
        self.assertEqual(raw['body'],'aaad163805964ddd681250caa8176be7')

    def test_low_information_cannot_be_used_as_partial(self):
        raw=ROWS['2245959'];c=copy.deepcopy(annotations['2245959']);c['coverage']='partial';c['missing_reason']='not_reported'
        with self.assertRaises(AssertionError):Assembly([raw]).record(raw,c)

    def test_explicit_publisher_metadata_carrier_is_source_bound(self):
        from cls_candidate_helpers import event,part,reject
        raw=next(r for r in sources('20260104') if r['document_id']=='doc_cls_detail_2247293')
        actor=dict(part('财联社'),evidence_field='publisher')
        c=event('coverage_update','reports_schedule','来源明确列出补贴申领日程。',
            '2026年育儿补贴即将于1月5日起全面开放申领。',[actor],
            [reject('narrative_intensity','没有强度变化证据。')])
        a=Assembly([raw]);result,_=a.event(raw,c)
        proof=next(e for e in result['evidence'] if e['locator']['reference']=='publisher')
        self.assertEqual(proof['quote'],raw['publisher'])
        self.assertEqual(proof['known_from'],raw['published_at_utc'])
        self.assertEqual(raw['body'].find('财联社'),-1)
        with self.assertRaises(ValueError):a.proof(raw,'另一媒体',field='publisher')
        with self.assertRaises(ValueError):a.proof(raw,'财联社')
        with self.assertRaises(ValueError):a.proof(raw,'财联社',field='source')
        bad=copy.deepcopy(c);bad['subtype']='acquisition'
        with self.assertRaises(ValueError):a.event(raw,bad)

if __name__=='__main__':unittest.main()
