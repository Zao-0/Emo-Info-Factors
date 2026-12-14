"""Supplement extends the cutoff without invalidating base receipt bindings."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT))
import jin10_batch as batch
from prepare_jin10_sept30 import WORK, VERSION
from schema_validation.validate import SchemaSuite
from jin10_delivery_inputs import window_inputs, scope

class Sept30ScopeTests(unittest.TestCase):
    def setUp(self):
        self.q = json.loads((WORK / 'queue.json').read_text(encoding='utf8'))

    def test_extension_has_exact_calendar_day_and_no_base_id_collision(self):
        ids = []
        for job in self.q['jobs']: ids.extend(job['record_ids'])
        old = batch.read_queue()
        self.assertEqual(len(ids), 1162)
        self.assertFalse(set(ids) & set(old['origins']))
        for day in self.q['raw_sha256']:
            for r in batch.load(WORK / 'raw' / f'{day}.json'):
                self.assertTrue(r['published_at_bjt'].startswith('2026-09-30T'))

    def test_supplement_verifies_against_its_own_snapshot(self):
        with patch.object(batch, 'WORK', WORK), patch.object(batch, 'VERSION', VERSION):
            q = batch.read_queue()
            for job in [q['jobs'][0], q['jobs'][-1]]:
                raw, bindings = batch._verify_frozen_inputs(q, job)
                self.assertEqual(len(raw), len(job['record_ids']))
                self.assertEqual(bindings['cutoff_exclusive'], '2026-10-01T00:00:00+08:00')
                self.assertEqual(bindings['verified_original_files'], 2)

    def test_reused_id_preserves_original_envelope_and_text(self):
        binding, = self.q['source_envelope_revisions']
        with zipfile.ZipFile(WORK / 'input_snapshot.zip') as z:
            original = next(r for r in json.loads(z.read('data/raw_news/jin10/news_20260930.json'))
                            if r['document_id'] == binding['document_id'])
        effective = next(r for day in self.q['raw_sha256']
                         for r in batch.load(WORK / 'raw' / f'{day}.json')
                         if r['record_id'] == binding['effective_record_id'])
        self.assertEqual(effective['headline'], original['headline'])
        self.assertEqual(effective['content_hash'], original['content_hash'])
        self.assertEqual(effective['published_at_bjt'], original['published_at_bjt'])
        self.assertEqual(effective['revision_of']['record_id'], original['record_id'])
        self.assertNotEqual(effective['record_id'], original['record_id'])
        SchemaSuite().validate('raw_news', effective)
        digest = hashlib.sha256(json.dumps(original, sort_keys=True, ensure_ascii=False).encode('utf8')).hexdigest()
        self.assertEqual(binding['original_envelope_sha256'], digest)

    def test_delivery_combines_both_parts_of_sept30(self):
        data = window_inputs('20260930', require_accepted=False)
        self.assertEqual(len(data['raw']), 1273)
        self.assertEqual(len(data['jobs']), 53)
        self.assertEqual(len(data['scopes']), 2)
        self.assertEqual(data['window']['records'], 1273)
        self.assertEqual(data['cutoff_exclusive'], '2026-10-01T00:00:00+08:00')
        self.assertEqual(len(data['channels']), len(data['raw']))

    def test_oct1_label_contains_only_sept30_afternoon_and_original_revision(self):
        data = window_inputs('20261001', require_accepted=False)
        self.assertEqual(len(data['raw']), 701)
        self.assertTrue(all(r['published_at_bjt'].startswith('2026-09-30T') for r in data['raw']))
        self.assertEqual(len(data['source_envelope_revisions']), 1)
        self.assertEqual(len(data['original_revision_envelopes']), 1)

    def test_unaccepted_extension_cannot_be_published(self):
        real_load = batch.load
        def missing_acceptance(path):
            return {'jobs': {}} if path.name == 'coordinator_acceptance.json' else real_load(path)
        with patch.object(batch, 'load', side_effect=missing_acceptance):
            with self.assertRaisesRegex(AssertionError, 'semantic review incomplete'):
                window_inputs('20261001')

    def test_scope_restores_batch_globals_on_error(self):
        previous = batch.WORK, batch.VERSION
        with self.assertRaises(ValueError):
            with scope(WORK, VERSION):
                raise ValueError('test')
        self.assertEqual((batch.WORK, batch.VERSION), previous)

    def test_delta_status_does_not_inherit_base_recovery_counts(self):
        with scope(WORK, VERSION):
            status = batch.status()
        self.assertEqual(status['source_revisions'], 1)
        self.assertEqual(status['cached_body_recovery']['usable'], 0)
        self.assertEqual(status['cached_body_recovery']['corrupt'], 0)
        self.assertEqual(status['cached_body_recovery']['still_missing'], 3)

if __name__ == '__main__': unittest.main()
