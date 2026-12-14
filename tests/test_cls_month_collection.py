"""Publication boundaries: no stale candidates or incomplete days can pass."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import collect_cls_month as collector


class MonthCollectionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.work=Path(self.temp.name)/'work'
        self.folder=self.work/'batches'/'job1'
        self.folder.mkdir(parents=True)
        self.job=dict(job_id='job1',date='20260106',record_ids=['source1'])
        self.candidate=self.folder/'candidates.jsonl'
        self.candidate.write_text('{}\n',encoding='utf8')
        self.receipt=dict(job_id='job1',sources=1,processed_record_ids=['source1'],events=2,
                          validation={'status':'passed'},candidate_sha256=collector.digest(self.candidate),
                          artifacts={'candidates.jsonl':collector.digest(self.candidate)})
        self.save_receipt()
        for patcher in [patch.object(collector,'WORK',self.work),patch.object(collector,'jobs',return_value=[self.job]),patch.object(collector,'OUT',Path(self.temp.name)/'out')]:
            patcher.start();self.addCleanup(patcher.stop)

    def save_receipt(self):
        (self.folder/'receipt.json').write_text(json.dumps(self.receipt),encoding='utf8')

    def test_snapshot_remains_valid_when_working_candidate_changes(self):
        external=self.work/'candidates'/'job1.jsonl';external.parent.mkdir()
        external.write_text('edited working draft',encoding='utf8')
        self.assertEqual(len(collector.verified_batches()),1)

    def test_modified_published_snapshot_rejected(self):
        self.candidate.write_text('tampered',encoding='utf8')
        with self.assertRaises(AssertionError):collector.verified_batches()

    def test_wrong_source_set_rejected_even_same_count(self):
        self.receipt['processed_record_ids']=['wrong'];self.save_receipt()
        with self.assertRaises(AssertionError):collector.verified_batches()

    def test_missing_accepted_revision_does_not_silently_skip(self):
        (self.work/'accepted_revisions.json').write_text(json.dumps({'job1':{'relative_folder':'batch_revisions/job1/v2','receipt_sha256':'x'}}),encoding='utf8')
        with self.assertRaisesRegex(AssertionError,'missing its receipt'):collector.verified_batches()

    def test_revision_path_cannot_escape_workspace(self):
        (self.work/'accepted_revisions.json').write_text(json.dumps({'job1':{'relative_folder':'../escape','receipt_sha256':'x'}}),encoding='utf8')
        with self.assertRaises(AssertionError):collector.verified_batches()

    def test_pending_day_is_not_published_or_marked_no_events(self):
        raw=self.work/'raw'/'20260106.json';raw.parent.mkdir()
        raw.write_text(json.dumps([{'record_id':'source1'},{'record_id':'source2'}]),encoding='utf8')
        with self.assertRaisesRegex(AssertionError,'incomplete day'):collector.publish_day('20260106',collector.verified_batches())
        with patch.object(collector,'jobs',return_value=[self.job,dict(job_id='job2',date='20260106',record_ids=['source2'])]):
            state=collector.status(collector.verified_batches())
        self.assertEqual(state['pending_sources'],1)
        self.assertEqual(state['completed_source_days'],[])

    def test_duplicate_source_across_receipts_rejected(self):
        with patch.object(collector,'jobs',return_value=[self.job,self.job]):
            with self.assertRaises(AssertionError):collector.verified_batches()


if __name__=='__main__':unittest.main()
