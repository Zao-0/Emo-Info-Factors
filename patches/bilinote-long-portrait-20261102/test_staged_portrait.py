import importlib.util
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch
from PIL import Image

ROOT = Path(__file__).resolve().parent
APPLIED = '--applied' in sys.argv
PREPARATION = json.loads((ROOT / 'preparation.json').read_text(encoding='utf-8'))
logger = types.ModuleType('app.utils.logger')
logger.get_logger = lambda name: types.SimpleNamespace(info=lambda *a, **k: None,
    warning=lambda *a, **k: None, error=lambda *a, **k: None)
paths = types.ModuleType('app.utils.path_helper')
paths.get_app_dir = lambda name: name
SOURCE = Path(PREPARATION['runtime_source_path']) if APPLIED else ROOT / 'staged/video_reader.py'
spec = importlib.util.spec_from_file_location('staged_portrait_reader', SOURCE)
module = importlib.util.module_from_spec(spec)
with patch.dict(sys.modules, {'app.utils.logger': logger, 'app.utils.path_helper': paths}):
    spec.loader.exec_module(module)

class PortraitTests(unittest.TestCase):
    def reader(self, directory, window=None):
        return module.VideoReader('dummy.mp4', frame_interval=6, grid_size=(2, 2),
            frame_dir=str(Path(directory) / 'frames'), grid_dir=str(Path(directory) / 'grids'),
            grid_window_seconds=window)

    def probe_and_extract(self, reader, width, height):
        probe = {'format': {'duration': '1'}, 'streams': [{'codec_type': 'video', 'width': width, 'height': height}]}
        def frame(timestamp):
            path = Path(reader.frame_dir) / 'frame_00_00.jpg'
            Image.new('RGB', (width, height), 'red').save(path)
            return str(path)
        with patch.object(module.ffmpeg, 'probe', return_value=probe), \
                patch.object(reader, '_extract_single_frame', side_effect=frame):
            return reader.extract_frames()

    def test_long_portrait_swaps_cell_dimensions_with_same_pixel_budget(self):
        with tempfile.TemporaryDirectory() as directory:
            reader = self.reader(directory, 600)
            self.probe_and_extract(reader, 1080, 1920)
            self.assertEqual((reader.unit_width, reader.unit_height), (540, 960))
            self.assertEqual(reader.unit_width * reader.unit_height, 960 * 540)
            self.assertTrue(reader.preserve_aspect_ratio)
            self.assertEqual(reader.source_video_size, [1080, 1920])

    def test_non_opted_in_portrait_keeps_existing_behavior(self):
        with tempfile.TemporaryDirectory() as directory:
            reader = self.reader(directory)
            self.probe_and_extract(reader, 1080, 1920)
            self.assertEqual((reader.unit_width, reader.unit_height), (960, 540))
            self.assertFalse(reader.preserve_aspect_ratio)

    def test_long_landscape_keeps_existing_dimensions(self):
        with tempfile.TemporaryDirectory() as directory:
            reader = self.reader(directory, 600)
            self.probe_and_extract(reader, 1920, 1080)
            self.assertEqual((reader.unit_width, reader.unit_height), (960, 540))
            self.assertFalse(reader.preserve_aspect_ratio)

    def test_portrait_uniform_fit_letterbox_and_white_tail_cells(self):
        with tempfile.TemporaryDirectory() as directory:
            reader = self.reader(directory, 600)
            frame_paths = self.probe_and_extract(reader, 1080, 1920)
            Image.new('RGB', (60, 120), 'red').save(frame_paths[0])
            output = reader.concat_images(frame_paths, 'grid_1')
            with Image.open(output) as image:
                self.assertEqual(image.size, (1080, 1920))
                # 60:120 input fits to 480:960 centered in a 540:960 cell.
                self.assertTrue(all(c < 10 for c in image.getpixel((15, 500))))
                self.assertTrue(all(c < 10 for c in image.getpixel((525, 500))))
                self.assertGreater(image.getpixel((270, 500))[0], 240)
                self.assertTrue(all(c > 245 for c in image.getpixel((810, 1440))))

    def test_source_files_match_selected_application_phase(self):
        preparation = json.loads((ROOT / 'preparation.json').read_text(encoding='utf-8'))
        actual = hashlib.sha256(Path(preparation['runtime_source_path']).read_bytes()).hexdigest()
        expected = preparation['staged_sha256'] if APPLIED else preparation['runtime_source_sha256']
        self.assertEqual(actual, expected)

if __name__ == '__main__':
    output = io.StringIO()
    result = unittest.TextTestRunner(stream=output, verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(PortraitTests))
    prefix = 'offline_tests_applied' if APPLIED else 'offline_tests'
    (ROOT / (prefix + '.log')).write_text(output.getvalue(), encoding='utf-8')
    record = {'tests': result.testsRun, 'failed': len(result.failures), 'errors': len(result.errors),
              'successful': result.wasSuccessful(), 'source_under_test': str(SOURCE),
              'scope': 'offline only; no model calls or service restart'}
    (ROOT / (prefix + '.json')).write_text(json.dumps(record, indent=2), encoding='utf-8')
    print(output.getvalue())
    raise SystemExit(0 if result.wasSuccessful() else 1)
