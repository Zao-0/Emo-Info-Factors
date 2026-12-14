"""Use the real chunker with fake completions; never contact a provider."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def load(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


loader = load('temporal_loader', 'tests/test_universal_gpt_content_format.py')
chunker = load('temporal_real_chunker', 'app/gpt/request_chunker.py')
GPT = loader.UniversalGPT


class TemporalChunks(unittest.TestCase):
    def make_gpt(self):
        gpt = GPT.__new__(GPT)
        gpt.max_request_bytes = 45 * 1024 * 1024
        return gpt

    def make_source(self, seconds=10212):
        segments = [SimpleNamespace(start=t, end=t+1, text=f'text-{t}') for t in range(0, seconds, 6)]
        image_times = list(range(0, seconds, 24))
        return SimpleNamespace(segment=segments, video_img_urls=[f'image-{t}' for t in image_times],
                               video_img_ranges=[{'start': t, 'end': min(t+18,seconds-1)} for t in image_times],
                               long_video_chunk_seconds=600, title='test', tags=[], _format=[], style='minimal', extras='fixed')

    def build(self, gpt, source):
        with patch.dict(GPT.build_source_chunks.__globals__, RequestChunker=chunker.RequestChunker):
            return gpt.build_source_chunks(source)

    def test_full_inputs_preserved_and_temporally_aligned(self):
        for duration, count in [(10212,18),(7944,14)]:
            source = self.make_source(duration)
            chunks = self.build(self.make_gpt(),source)
            self.assertEqual(len(chunks),count)
            self.assertEqual([s for c in chunks for s in c.segments],source.segment)
            self.assertEqual([u for c in chunks for u in c.image_urls],source.video_img_urls)
            for c in chunks:
                bins = {int(s.start//600) for s in c.segments} | {int(int(u[6:])//600) for u in c.image_urls}
                self.assertEqual(len(bins),1)
                self.assertLessEqual(len(c.image_urls),25)

    def test_actual_image_times_survive_deduplication_gaps(self):
        source = self.make_source(1200)
        source.video_img_urls = ['early','late']
        source.video_img_ranges = [{'start':0,'end':18},{'start':900,'end':918}]
        chunks = self.build(self.make_gpt(),source)
        self.assertEqual([c.image_urls for c in chunks],[['early'],['late']])

    def test_missing_ranges_fails_before_any_call(self):
        source = self.make_source(); source.video_img_ranges=[]
        with self.assertRaisesRegex(ValueError,'matching source time'):
            self.build(self.make_gpt(),source)

    def test_image_size_error_does_not_strip_images(self):
        source = self.make_source(24); source.long_video_chunk_seconds=None
        source.video_img_urls=['x'*10000]
        gpt=self.make_gpt();gpt.max_request_bytes=1000
        with self.assertRaisesRegex(ValueError,'single image'):
            self.build(gpt,source)

    def test_non_opted_in_short_video_keeps_single_chunk(self):
        source=self.make_source(120);source.long_video_chunk_seconds=None
        self.assertEqual(len(self.build(self.make_gpt(),source)),1)


if __name__ == '__main__':
    unittest.main()
