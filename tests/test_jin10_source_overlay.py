"""Integrity tests for the frozen saved-cache recovery overlay."""
import copy,json,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'tools'))
import jin10_batch as batch
import jin10_source_overlay as overlay
from jin10_review_core import publication_time_reconstruction,validate

class SourceOverlayTests(unittest.TestCase):
    def test_one_to_one_coverage_and_frozen_sources(self):
        q=batch.read_queue();raw=[r for d in q['raw_sha256'] for r in batch.load(batch.WORK/'raw'/f'{d}.json')]
        original=copy.deepcopy(raw);effective,channels,bindings=overlay.resolve(raw,q['origins'])
        self.assertEqual(raw,original)
        self.assertEqual(len(effective),9996)
        self.assertEqual(len({r['record_id'] for r in effective}),9996)
        self.assertEqual({r['document_id'] for r in raw},{r['document_id'] for r in effective})
        self.assertEqual(len(bindings),19)
        self.assertEqual(set(channels),{r['record_id'] for r in effective})

    def test_cache_contents_and_public_graph_are_closed(self):
        o=overlay.read_overlay()
        import zipfile,hashlib
        with zipfile.ZipFile(overlay.WORK/'recovery/source_cache_snapshot.zip') as z:
            for e in o['entries']:
                b,r=e['binding'],e['raw']
                if b.get('cache_member'):
                    data=z.read(b['cache_member'])
                    self.assertEqual(hashlib.sha256(data).hexdigest(),b['evidence_file_sha256'])
                    self.assertEqual(json.loads(data)['structuredContent']['data']['content'],r['body'])
        views,audit=publication_time_reconstruction([e['raw'] for e in o['entries']],build_time=o['materialized_at'],revision='test-overlay-public-view')
        self.assertTrue(all('revision_of' not in r and 'supersedes_record_id' not in r for r in views))
        self.assertTrue(all(a['saved_revision_of'] for a in audit))
        self.assertEqual(validate({'raw_news':views})['status'],'passed')

    def test_old_id_and_missing_gap_fail_closed(self):
        q=batch.read_queue()
        for source_ref in ['230458','230466']:
            entry=next(e for e in overlay.read_overlay()['entries'] if e['raw']['source_reference']==source_ref)
            r=entry['raw'];b=entry['binding'];job=batch.find_job(q,b['job_id'])
            # These are deliberate invalid test inputs, never saved candidates.
            old={'source_record_id':b['queued_record_id']}
            with self.assertRaisesRegex(ValueError,'Every assigned source'):
                batch.validate_candidates(q,job,[r],[old])
            missing={'source_record_id':r['record_id'],'content_hash':r['content_hash']['value']}
            with self.assertRaisesRegex(ValueError,'source_content_gap'):
                batch.validate_candidates(q,job,[r],[missing])

if __name__=='__main__':unittest.main()
