"""Archive migration must retain data and preserve reproducible dependencies."""
import sys
import unittest
import zipfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from jin10_day_store import DAY, BASELINE, CURRENT, read_json, read_bytes

class Jin10DayStore(unittest.TestCase):
    def test_archives_are_readable_and_original_input_is_unchanged(self):
        for archive in [BASELINE,CURRENT]:
            with zipfile.ZipFile(archive) as z:self.assertIsNone(z.testzip())
        with zipfile.ZipFile(BASELINE) as z:
            self.assertEqual(read_bytes('input_manifest.json'),z.read('input_manifest.json'))
        self.assertEqual(len(read_json('input_manifest.json')),671)

    def test_bundle_has_one_canonical_copy_of_latest_records(self):
        with zipfile.ZipFile(CURRENT) as z:self.assertNotIn('rc1_bundle.json',z.namelist())
        self.assertFalse((DAY/'v2/rc1_bundle.json').exists())
        b=read_json('v2/rc1_bundle.json')
        self.assertEqual([x['record'] for x in b if x['schema']=='structured_event'],read_json('structured_event_20260915_v2.json'))
        self.assertEqual(len({x['record']['record_id'] for x in b}),len(b))

    def test_baseline_and_audits_remain_available(self):
        self.assertEqual(len(read_json('structured_event_20260915.json')),647)
        self.assertEqual(len(read_json('v2/document_audit.json')),671)
        quarantined=read_json('v2/quarantined_candidates.json')
        self.assertTrue(quarantined)
        for q in quarantined:
            self.assertTrue(q['reason'])
            self.assertTrue(q['candidate']['quote'])
            self.assertFalse(any(p['role']=='subject' and p['resolution_status']=='resolved' for p in q['participants']))

if __name__=='__main__':unittest.main()
