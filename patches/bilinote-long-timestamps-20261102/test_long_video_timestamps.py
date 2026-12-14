"""Regression coverage for long source timestamps and final playback links."""
import importlib.util
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


def load(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


helper = load('long_note_helper', 'app/utils/note_helper.py')
screenshot = load('long_screenshot_marker', 'app/utils/screenshot_marker.py')
# Existing isolated loader prevents dependencies and cloud requests in tests.
stubbed = load('long_universal_test_loader', 'tests/test_universal_gpt_content_format.py')


class LongTimestamps(unittest.TestCase):
    def test_source_hours_are_not_lost(self):
        gpt = stubbed.UniversalGPT.__new__(stubbed.UniversalGPT)
        for seconds, expected in [(0, '00:00'), (195, '03:15'), (3599, '59:59'),
                                  (3600, '60:00'), (6006, '100:06'),
                                  (7944, '132:24'), (10212, '170:12'), (86401, '1440:01')]:
            with self.subTest(seconds=seconds):
                self.assertEqual(gpt._format_time(seconds), expected)

    def test_full_long_bilibili_links(self):
        for stamp, seconds in [('100:06', 6006), ('170:12', 10212), ('2:50:12', 10212)]:
            for marker in [f'*Content-[{stamp}]', f'Content-{stamp}']:
                result = helper.replace_content_markers(marker, 'BV1Saxb6PEvs')
                self.assertEqual(result, f'[原片 @ {stamp}](https://www.bilibili.com/video/BV1Saxb6PEvs?t={seconds})')

    def test_short_and_multipart_links_remain_correct(self):
        self.assertIn('BV1Saxb6PEvs?p=2&t=195', helper.replace_content_markers('Content-[03:15]', 'BV1Saxb6PEvs_p2'))
        self.assertIn('watch?v=abc&t=195s', helper.replace_content_markers('Content-[03:15]', 'abc', 'youtube'))
        self.assertIn('douyin.com/video/abc', helper.replace_content_markers('Content-[03:15]', 'abc', 'douyin'))

    def test_screenshot_long_minutes_and_hours(self):
        self.assertEqual(screenshot.extract_screenshot_timestamps('*Screenshot-[100:06] Screenshot-2:50:12'),
                         [('*Screenshot-[100:06]', 6006), ('Screenshot-2:50:12', 10212)])

    def test_invalid_seconds_not_partially_matched(self):
        for marker in ['Content-[170:99]', 'Content-170:999', 'Content-2:50:123']:
            self.assertEqual(helper.replace_content_markers(marker, 'BV1Saxb6PEvs'), marker)


if __name__ == '__main__':
    unittest.main()
