"""Check the collector output against the separately published v2 contract."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from jsonschema import Draft202012Validator, FormatChecker, ValidationError

from tools.cnopendata.client import CnOpenDataClient, HTTPResponse
from tools.cnopendata.store import run_plan


class ProviderContractTests(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).resolve().parents[1]
        schema = json.loads((root / "contracts/information-v2.1/provider_response.schema.json").read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        self.validator = Draft202012Validator(schema, format_checker=FormatChecker())

    def envelope(self):
        def transport(*args):
            return HTTPResponse(200, b'{"success":true,"data":[],"errorMessage":null,"errorId":null}')
        client = CnOpenDataClient("synthetic-test-credential", transport=transport)
        plan = {"endpoint": "posts", "scope": {}, "requests": [{"params": {"post_time_start": 1, "post_time_end": 2}}], "records_path": "data"}
        with tempfile.TemporaryDirectory() as folder:
            run_plan(client, plan, folder, "contract-test", max_requests=1, probe=True)
            return json.loads(next((Path(folder) / "contract-test/responses").glob("*.json")).read_text(encoding="utf-8"))

    def test_real_collector_shape_is_contract_compatible(self):
        record = self.envelope()
        self.validator.validate(record)
        self.assertEqual(record["record_count"], 0)
        self.assertEqual(record["source_coverage"], "unknown")

    def test_envelope_cannot_claim_historical_publication_or_complete_coverage(self):
        record = self.envelope()
        for field, value in (("known_from", "2020-01-01T00:00:00Z"), ("source_coverage", "complete")):
            changed = copy.deepcopy(record)
            changed[field] = value
            with self.subTest(field=field), self.assertRaises(ValidationError):
                self.validator.validate(changed)

    def test_xueqiu_platform_is_bound_to_endpoint(self):
        def transport(url, *args):
            self.assertIn('/api/xueqiu_posts?', url)
            return HTTPResponse(200, b'{"success":true,"data":[]}')
        client = CnOpenDataClient('synthetic-test-credential', transport=transport)
        plan = {'endpoint': 'xueqiu_posts', 'scope': {}, 'records_path': 'data',
                'requests': [{'params': {'create_time_start': 1, 'create_time_end': 2}}]}
        with tempfile.TemporaryDirectory() as folder:
            run_plan(client, plan, folder, 'xueqiu-test', max_requests=1, probe=True)
            record = json.loads(next((Path(folder)/'xueqiu-test/responses').glob('*.json')).read_text())
        self.validator.validate(record)
        self.assertEqual(record['upstream_platform'], 'xueqiu')
        record['upstream_platform'] = 'eastmoney_guba'
        with self.assertRaises(ValidationError):
            self.validator.validate(record)


if __name__ == "__main__":
    unittest.main()
