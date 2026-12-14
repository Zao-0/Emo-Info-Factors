import unittest
from datetime import datetime, timedelta

from tools.cnopendata.window_collect import assess_rows, request_plan, windows


class WindowCollectionTests(unittest.TestCase):
    def setUp(self):
        self.start = datetime.fromisoformat('2026-10-29T12:00:00+08:00')
        self.end = self.start + timedelta(minutes=61)

    def test_slices_cover_exact_end_and_share_only_boundary(self):
        parts = list(windows(self.start, self.end, 60))
        self.assertEqual(len(parts), 2)
        self.assertEqual(parts[0][0], self.start)
        self.assertEqual(parts[0][1], parts[1][0])
        self.assertEqual(parts[-1][1], self.end)

    def test_plan_uses_milliseconds_and_verified_pagination(self):
        plan = request_plan('replies', self.start, self.end, 2, 1000)
        params = plan['requests'][0]['params']
        self.assertEqual(params['reply_time_start'], int(self.start.timestamp()*1000))
        self.assertEqual(params['page'], 2)
        self.assertEqual(params['pageSize'], 1000)
        self.assertNotIn('post_time_start', params)

    def test_boundary_rows_allowed_but_outside_window_rejected(self):
        rows = [{'post_id': '1', 'post_time': self.start.isoformat()},
                {'post_id': '2', 'post_time': self.end.isoformat()}]
        self.assertEqual(assess_rows(rows, 'posts', self.start, self.end, 1000)['rows'], 2)
        rows[-1]['post_time'] = (self.end + timedelta(seconds=1)).isoformat()
        with self.assertRaisesRegex(ValueError, 'row_outside_requested_window'):
            assess_rows(rows, 'posts', self.start, self.end, 1000)

    def test_reply_identity_not_guessed_from_parent_post(self):
        rows = [{'post_id': 'parent', 'reply_time': self.start.isoformat()}]
        with self.assertRaisesRegex(ValueError, 'unverified_row_identity'):
            assess_rows(rows, 'replies', self.start, self.end, 1000)

    def test_full_page_not_treated_as_exhausted(self):
        rows = [{'post_id': str(i), 'post_time': self.start.isoformat()} for i in range(2)]
        self.assertFalse(assess_rows(rows, 'posts', self.start, self.end, 2)['short_page'])
        self.assertTrue(assess_rows([], 'posts', self.start, self.end, 2)['short_page'])

    def test_xueqiu_epoch_milliseconds_are_checked_against_window(self):
        value = int(self.start.timestamp() * 1000)
        rows = [{'id': 42, 'create_time': value}]
        self.assertEqual(assess_rows(rows, 'xueqiu_posts', self.start, self.end, 1000)['ids'], ['42'])
        rows[0]['create_time'] = value // 1000
        with self.assertRaisesRegex(ValueError, 'row_outside_requested_window'):
            assess_rows(rows, 'xueqiu_posts', self.start, self.end, 1000)

    def test_xueqiu_uses_own_parameters_and_identity(self):
        params = request_plan('xueqiu_posts', self.start, self.end, 2, 1000)['requests'][0]['params']
        self.assertEqual(params['create_time_end'], int(self.end.timestamp()*1000))
        self.assertNotIn('post_time_end', params)
        with self.assertRaisesRegex(ValueError, 'unverified_row_identity'):
            assess_rows([{'post_id': 42, 'create_time': self.start.isoformat()}],
                        'xueqiu_posts', self.start, self.end, 1000)


if __name__ == '__main__':
    unittest.main()
