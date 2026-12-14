import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

from PIL import Image


def load_reader():
    logger_module = types.ModuleType("app.utils.logger")
    logger_module.get_logger = lambda _name: types.SimpleNamespace(
        info=lambda *_a, **_kw: None, warning=lambda *_a, **_kw: None,
        error=lambda *_a, **_kw: None)
    path_module = types.ModuleType("app.utils.path_helper")
    path_module.get_app_dir = lambda name: name
    source = Path(__file__).resolve().parents[1] / "app/utils/video_reader.py"
    spec = importlib.util.spec_from_file_location("reader_under_test", source)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"app.utils.logger": logger_module,
                                 "app.utils.path_helper": path_module}):
        spec.loader.exec_module(module)
    return module


reader_module = load_reader()


class LongVideoReaderTests(unittest.TestCase):
    def make_reader(self, directory, **kwargs):
        return reader_module.VideoReader(
            "offline.mp4", frame_interval=6, grid_size=(2, 2),
            frame_dir=str(Path(directory) / "frames"),
            grid_dir=str(Path(directory) / "grids"), **kwargs)

    @staticmethod
    def fake_frame(reader, timestamp):
        path = Path(reader.frame_dir) / f"frame_{reader.format_time(timestamp)}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(f"unique frame {timestamp}".encode())
        return str(path)

    def test_authorized_long_videos_cover_all_six_second_samples(self):
        for duration, count, last in ((10212, 1702, 10206), (7944, 1324, 7938)):
            with self.subTest(duration=duration), tempfile.TemporaryDirectory() as directory:
                reader = self.make_reader(directory)
                with patch.object(reader_module.ffmpeg, "probe", return_value={"format": {"duration": str(duration)}}), \
                        patch.object(reader, "_extract_single_frame", side_effect=lambda ts: self.fake_frame(reader, ts)):
                    paths = reader.extract_frames()
                self.assertEqual(len(paths), count)
                self.assertEqual(reader.sampling_timestamps, list(range(0, duration, 6)))
                self.assertEqual(reader.extract_time_from_filename(Path(paths[-1]).name), last)
                self.assertEqual(reader.deduplicated_timestamps, [])

    def test_explicit_insufficient_budget_fails_before_extraction(self):
        with tempfile.TemporaryDirectory() as directory:
            reader = self.make_reader(directory)
            with patch.object(reader_module.ffmpeg, "probe", return_value={"format": {"duration": "10212"}}), \
                    patch.object(reader, "_extract_single_frame") as extract:
                with self.assertRaises(ValueError):
                    reader.extract_frames(max_frames=1000)
                extract.assert_not_called()

    def test_fractional_duration_keeps_last_eligible_sample(self):
        with tempfile.TemporaryDirectory() as directory:
            reader = self.make_reader(directory)
            with patch.object(reader_module.ffmpeg, "probe", return_value={"format": {"duration": "6.1"}}), \
                    patch.object(reader, "_extract_single_frame", side_effect=lambda ts: self.fake_frame(reader, ts)):
                paths = reader.extract_frames()
            self.assertEqual(len(paths), 2)
            self.assertEqual(reader.sampling_timestamps, [0, 6])

    def test_missing_frame_is_not_silently_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            reader = self.make_reader(directory)
            with patch.object(reader_module.ffmpeg, "probe", return_value={"format": {"duration": "12"}}), \
                    patch.object(reader, "_extract_single_frame", side_effect=lambda ts: None if ts == 6 else self.fake_frame(reader, ts)):
                with self.assertRaises(ValueError):
                    reader.extract_frames()

    def test_long_minute_names_sort_by_actual_time(self):
        with tempfile.TemporaryDirectory() as directory:
            reader = self.make_reader(directory)
            for ts in (10206, 6000, 5994, 7938):
                self.fake_frame(reader, ts)
            times = [reader.extract_time_from_filename(Path(path).name)
                     for group in reader.group_images() for path in group]
            self.assertEqual(times, [5994, 6000, 7938, 10206])

    def test_grid_windows_do_not_mix_frames_across_deduplicated_gap(self):
        with tempfile.TemporaryDirectory() as directory:
            reader = self.make_reader(directory, grid_window_seconds=600)
            for ts in (0, 594, 600, 1800, 1806, 1812):
                self.fake_frame(reader, ts)
            groups = [[reader.extract_time_from_filename(Path(path).name) for path in group]
                      for group in reader.group_images()]
            self.assertEqual(groups, [[0, 594], [600], [1800, 1806, 1812]])
            for group in groups:
                self.assertEqual(len({int(ts // 600) for ts in group}), 1)

    def test_short_video_grouping_remains_default_without_window(self):
        with tempfile.TemporaryDirectory() as directory:
            reader = self.make_reader(directory)
            for ts in (0, 594, 600, 606, 612):
                self.fake_frame(reader, ts)
            groups = [[reader.extract_time_from_filename(Path(path).name) for path in group]
                      for group in reader.group_images()]
            self.assertEqual(groups, [[0, 594, 600, 606], [612]])

    def test_long_minute_overlay_and_incomplete_grid_white_cells(self):
        with tempfile.TemporaryDirectory() as directory:
            reader = self.make_reader(directory, unit_width=80, unit_height=60)
            path = Path(reader.frame_dir) / "frame_170_06.jpg"
            path.parent.mkdir()
            Image.new("RGB", (80, 60), "red").save(path)
            with patch.object(reader_module.ImageDraw.ImageDraw, "text") as draw:
                output = reader.concat_images([str(path)], "grid_1")
            self.assertEqual(draw.call_args.args[1], "170:06")
            with Image.open(output) as grid:
                self.assertEqual(grid.size, (160, 120))
                self.assertTrue(all(value >= 250 for value in grid.getpixel((120, 90))))
                self.assertGreater(grid.getpixel((40, 30))[0], 200)

    def test_run_preserves_tail_and_manifest_matches_returned_urls(self):
        with tempfile.TemporaryDirectory() as directory:
            reader = self.make_reader(directory, unit_width=80, unit_height=60)
            def fake_extract():
                reader.duration_seconds = 30
                reader.sampling_timestamps = [0, 6, 12, 18, 24]
                for ts in reader.sampling_timestamps:
                    path = Path(reader.frame_dir) / f"frame_{reader.format_time(ts)}.jpg"
                    Image.new("RGB", (80, 60), (100 + ts, 0, 0)).save(path)
                return []
            reader.grid_time_ranges = [{"stale": True}]
            with patch.object(reader, "extract_frames", side_effect=fake_extract):
                urls = reader.run()
            manifest = json.loads((Path(reader.grid_dir) / "grid_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(len(urls), 2)
            self.assertEqual(manifest["status"], "complete")
            self.assertEqual(reader.grid_time_ranges, [
                {"start": 0, "end": 18, "frame_timestamps": [0, 6, 12, 18]},
                {"start": 24, "end": 24, "frame_timestamps": [24]}])
            self.assertEqual([grid["filename"] for grid in manifest["grids"]], ["grid_1.jpg", "grid_2.jpg"])
            for index, url in enumerate(urls):
                self.assertEqual(reader_module.base64.b64decode(url.split(",", 1)[1]),
                                 (Path(reader.grid_dir) / manifest["grids"][index]["filename"]).read_bytes())

    def test_failed_run_removes_stale_complete_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            reader = self.make_reader(directory)
            manifest_path = Path(reader.grid_dir) / "grid_manifest.json"
            manifest_path.parent.mkdir()
            manifest_path.write_text('{"status":"complete"}')
            with patch.object(reader, "extract_frames", side_effect=ValueError("test failure")):
                with self.assertRaises(ValueError):
                    reader.run()
            self.assertFalse(manifest_path.exists())


if __name__ == "__main__":
    unittest.main()
