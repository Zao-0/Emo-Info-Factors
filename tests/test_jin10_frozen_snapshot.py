"""Frozen extraction stays pinned while live collection continues."""
import copy
import sys
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import jin10_batch as batch


class FrozenSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.queue = batch.read_queue()
        self.job = batch.find_job(self.queue, 'jin10_20260918_00066')

    def test_no_reads_of_evolving_collector_files(self):
        original = Path.read_bytes
        def guarded(path):
            if 'raw_news' in path.parts:
                raise AssertionError('Live collector is not the frozen input')
            return original(path)
        with patch.object(Path, 'read_bytes', guarded):
            raw, bindings = batch._verify_frozen_inputs(self.queue, self.job)
        self.assertEqual(len(raw), 25)
        self.assertEqual(bindings['verified_original_files'], 36)

    def test_altered_snapshot_manifest_rejected(self):
        q = copy.deepcopy(self.queue)
        q['input_snapshot_sha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'snapshot hash changed'):
            batch._verify_frozen_inputs(q, self.job)

    def test_revision_only_job_is_complete_and_not_double_counted(self):
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)
            for relative in ['batch_revisions/only_revision/v2/receipt.json',
                             'batches/both/receipt.json',
                             'batch_revisions/both/v3/receipt.json']:
                p = work / relative
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text('{}')
            queue = {'jobs': [{'job_id': 'only_revision'}, {'job_id': 'both'}]}
            with patch.object(batch, 'WORK', work), patch.object(batch, '_verified_receipt', side_effect=lambda p,q: p):
                paths = batch.completed_receipts(queue)
            self.assertEqual(len(paths), 2)
            self.assertEqual({p.parent.name for p in paths}, {'v2', 'v3'})

    def test_altered_archived_original_manifest_rejected(self):
        q = copy.deepcopy(self.queue)
        q['original_files'][next(iter(q['original_files']))] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'Frozen original source hash changed'):
            batch._verify_frozen_inputs(q, self.job)

    def test_daily_envelope_hash_still_required(self):
        q = copy.deepcopy(self.queue)
        q['raw_sha256'][self.job['date']] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'Frozen daily raw changed'):
            batch._verify_frozen_inputs(q, self.job)


if __name__ == '__main__':
    unittest.main()
