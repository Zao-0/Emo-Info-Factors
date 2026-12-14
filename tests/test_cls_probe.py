"""Offline contract tests; synthetic signatures do not verify the live website."""
import unittest
from urllib.parse import urlencode
from tools.cls_probe import ENDPOINT, candidate_sign, verify_sample, extract_items


class ProbeTests(unittest.TestCase):
    def test_missing_or_wrong_signature_stops(self):
        for suffix in ('?rn=20', '?rn=20&sign=wrong'):
            with self.assertRaises(ValueError):
                verify_sample({'method': 'GET', 'url': ENDPOINT + suffix})

    def test_synthetic_signature_roundtrip(self):
        params = {'rn': '20', 'last_time': '1789430000'}
        url = ENDPOINT + '?' + urlencode({**params, 'sign': candidate_sign(params, 'plain-hex')})
        parsed, modes = verify_sample({'method': 'GET', 'url': url})
        self.assertEqual(parsed, params)
        self.assertIn('plain-hex', modes)

    def test_business_error_or_schema_change_stops(self):
        for value in ({'errno': 403}, {'data': []}, {'data': {'roll_data': [{'id': 1, 'ctime': 1789430000000}]}}):
            with self.assertRaises(ValueError):
                extract_items(value)

    def test_seconds_and_id_accepted(self):
        items = [{'id': 1, 'ctime': 1789430000}]
        self.assertEqual(extract_items({'errno': 0, 'data': {'roll_data': items}}), items)
