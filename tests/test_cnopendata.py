import unittest
import json
import tempfile
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import URLError

from tools.cnopendata.__main__ import main, window_plan
from tools.cnopendata.client import APIError, CnOpenDataClient, HTTPResponse, load_token, sanitize
from tools.cnopendata.store import run_plan, validate_plan, run_lock

class Capture:

    def __init__(self):
        self.out, self.err = (StringIO(), StringIO())

    def readouterr(self):
        result = SimpleNamespace(out=self.out.getvalue(), err=self.err.getvalue())
        self.out.seek(0)
        self.out.truncate(0)
        self.err.seek(0)
        self.err.truncate(0)
        return result
SECRET = 'TEST_ONLY_SECRET_123'

def response(payload, status=200, headers=None):
    return HTTPResponse(status, json.dumps(payload, ensure_ascii=False).encode(), headers or {})

class QueueTransport:

    def __init__(self, items):
        self.items = list(items)
        self.calls = []

    def __call__(self, url, headers, timeout, max_bytes):
        self.calls.append((url, headers, timeout, max_bytes))
        item = self.items.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

def plan(requests=None):
    return {'endpoint': 'posts', 'scope': {'start_date': '2026-10-01', 'end_date': '2026-10-02', 'timezone': 'Asia/Shanghai'}, 'requests': requests or [{'params': {'documented_example': 'first'}}], 'records_path': 'data'}

class CnOpenDataTests(unittest.TestCase):

    def test_explicit_window_conversion_and_evidence_status(self):
        candidate = window_plan('posts', '2026-10-28T14:00:00+08:00', '2026-10-28T14:01:00+08:00', 'milliseconds')
        self.assertEqual(candidate['requests'][0]['params'], {'post_time_start': 1793167200000, 'post_time_end': 1793167260000})
        self.assertEqual(candidate['scope']['parameter_evidence'], 'bounded_success_response_2026-10-29')
        second = window_plan('posts', '2026-10-28T14:00:00+08:00', '2026-10-28T14:01:00+08:00', 'seconds')
        self.assertEqual(second['requests'][0]['params']['post_time_start'], 1793167200)
        for endpoint, start, end in [('unknown', '2026-10-28T14:00:00+08:00', '2026-10-28T14:01:00+08:00'), ('posts', '2026-10-28T14:00:00', '2026-10-28T14:01:00'), ('posts', '2026-10-28T14:01:00+08:00', '2026-10-28T14:00:00+08:00')]:
            with self.assertRaises(ValueError):
                window_plan(endpoint, start, end, 'milliseconds')

    def test_replies_window_uses_verified_parameter_names_without_inventing_fields(self):
        candidate = window_plan('replies', '2026-10-28T14:00:00+08:00', '2026-10-28T14:00:01+08:00', 'milliseconds')
        self.assertEqual(candidate['requests'][0]['params'], {'reply_time_start': 1793167200000, 'reply_time_end': 1793167201000})
        self.assertEqual(candidate['scope']['filter_boundaries'], 'unverified')
        self.assertEqual(candidate['scope']['response_sample'], 'empty_replies_no_row_schema_validation')
        self.assertEqual(candidate['records_path'], 'data')
        transport = QueueTransport([response({'success': True, 'data': []})])
        result = run_plan(CnOpenDataClient(SECRET, transport=transport), candidate, self.tmp_path, 'replies', max_requests=1)
        self.assertEqual(result['status'], 'bounded_requests_complete')
        self.assertEqual(result['pagination_completeness'], 'unknown')
        self.assertEqual(result['source_coverage'], 'unknown')
        self.assertIn('empty_response', result['auth_documentation_status'])

    def test_nonfinite_provider_numbers_fail_without_leaving_pending_checkpoint(self):
        for index, number in enumerate(('NaN', 'Infinity', '-Infinity', '1e999')):
            with self.subTest(number=number):
                body = ('{"success":true,"data":[{"number":' + number + '}]}').encode()
                transport = QueueTransport([HTTPResponse(200, body)])
                run_id = 'nonfinite-' + str(index)
                with self.assertRaises(APIError) as caught:
                    run_plan(CnOpenDataClient(SECRET, transport=transport), plan(), self.tmp_path, run_id, max_requests=1)
                self.assertEqual(caught.exception.kind, 'invalid_json_response')
                manifest = json.loads((self.tmp_path / run_id / 'manifest.json').read_text())
                self.assertEqual(manifest['status'], 'failed')
                self.assertEqual([entry['status'] for entry in manifest['requests'].values()], ['failed'])
                self.assertFalse((self.tmp_path / run_id / 'responses').exists())

    def test_busy_run_is_not_modified(self):
        target = self.tmp_path / 'busy'
        client = CnOpenDataClient(SECRET, transport=QueueTransport([]))
        with run_lock(target):
            with self.assertRaises(ValueError):
                run_plan(client, plan(), self.tmp_path, 'busy', max_requests=1)
        self.assertFalse((target / 'manifest.json').exists())

    def test_invalid_run_path_cannot_escape_output(self):
        client = CnOpenDataClient(SECRET, transport=QueueTransport([]))
        for name in ('../escape', '..', 'C:\\escape', 'CON', 'LPT1.txt'):
            with self.assertRaises(ValueError):
                run_plan(client, plan(), self.tmp_path, name, max_requests=1)

    def test_response_size_limit_and_key_redaction(self):
        transport = QueueTransport([HTTPResponse(200, b'x' * 11)])
        with self.assertRaises(APIError) as caught:
            CnOpenDataClient(SECRET, transport=transport, max_response_bytes=10).fetch('posts')
        self.assertEqual(caught.exception.kind, 'response_too_large')
        value, count = sanitize({SECRET: 'echo'}, SECRET)
        self.assertNotIn(SECRET, json.dumps(value))
        self.assertEqual(count, 1)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.tmp_path = Path(self.temp.name)
        self.capsys = Capture()

    def test_credential_formats_without_exposure(self):
        for text in [SECRET, '\ufeff' + SECRET + '\n', 'token=' + SECRET, 'API Key: ' + SECRET, 'Bearer ' + SECRET, "token='" + SECRET + "'"]:
            with self.subTest(text=text):
                path = self.tmp_path / 'credential.txt'
                path.write_text(text, encoding='utf-8')
                assert load_token(path) == SECRET
                assert SECRET not in repr(CnOpenDataClient(load_token(path)))

    def test_credential_errors_do_not_echo_text(self):
        for text in ['', 'a\nb', 'token=bad value', '\n']:
            with self.subTest(text=text):
                path = self.tmp_path / 'bad.txt'
                path.write_text(text, encoding='utf-8')
                with self.assertRaises(APIError) as caught:
                    load_token(path)
                assert 'credential_file_invalid' in str(caught.exception)

    def test_https_allowlist_and_auth_location(self):
        transport = QueueTransport([response({'code': 0, 'data': []})])
        client = CnOpenDataClient(SECRET, transport=transport)
        result = client.fetch('posts', {'word': '测试', 'explicit': [1, 2]})
        url, headers, timeout, byte_limit = transport.calls[0]
        assert url.startswith('https://apiopendata.com/api/guba_posts?')
        assert SECRET not in url
        assert headers['Authorization'] == 'Bearer ' + SECRET
        assert result.application_status == 'api_success'
        with self.assertRaises(ValueError):
            client.fetch('https://example.com/steal')
        with self.assertRaises(ValueError):
            client.fetch('posts', {'token': 'not_allowed'})
        with self.assertRaises(ValueError):
            client.fetch('posts', {'query': SECRET})

    def test_http200_success_false_is_failure_not_empty(self):
        transport = QueueTransport([response({'success': False, 'data': None, 'errorMessage': '参数post_time_start不能为空', 'errorId': None})])
        with self.assertRaises(APIError) as caught:
            CnOpenDataClient(SECRET, transport=transport).fetch('posts')
        assert caught.exception.kind == 'api_error'
        assert caught.exception.provider_message == '参数post_time_start不能为空'
        assert len(transport.calls) == 1

    def test_success_true_and_unknown_envelope_are_distinct(self):
        transport = QueueTransport([response({'success': True, 'data': []}), response({'data': []})])
        client = CnOpenDataClient(SECRET, transport=transport)
        assert client.fetch('posts').application_status == 'api_success'
        assert client.fetch('posts').application_status == 'http_success_unverified_envelope'

    def test_auth_denials_are_not_retried(self):
        for item in [response({'code': 40001}), response({'code': '40002'}), response({}, status=401), response({}, status=403)]:
            with self.subTest(item=item):
                transport = QueueTransport([item])
                delays = []
                with self.assertRaises(APIError) as caught:
                    CnOpenDataClient(SECRET, transport=transport, sleep=delays.append).fetch('posts')
                assert caught.exception.kind == 'authentication_or_permission_denied'
                assert len(transport.calls) == 1 and (not delays)

    def test_rate_limit_retry_is_bounded_and_uses_retry_after(self):
        transport = QueueTransport([response({}, status=429, headers={'Retry-After': '2'}), response({'code': 50001}), response({'code': 0, 'data': []})])
        delays = []
        result = CnOpenDataClient(SECRET, transport=transport, sleep=delays.append).fetch('posts')
        assert result.attempts == 3
        assert delays == [2.0, 2.0]

    def test_long_retry_after_stops_without_retrying_early(self):
        transport = QueueTransport([response({}, status=429, headers={'Retry-After': '999'})])
        delays = []
        with self.assertRaises(APIError) as caught:
            CnOpenDataClient(SECRET, transport=transport, sleep=delays.append).fetch('posts')
        self.assertEqual(caught.exception.kind, 'retry_deferred')
        self.assertEqual(caught.exception.retry_after_seconds, 999.0)
        self.assertIsNotNone(caught.exception.retry_not_before)
        self.assertEqual(len(transport.calls), 1)
        self.assertEqual(delays, [])

    def test_network_exceptions_never_leak_url_or_credential(self):
        transport = QueueTransport([URLError('https://host/?token=' + SECRET)] * 2)
        with self.assertRaises(APIError) as caught:
            CnOpenDataClient(SECRET, transport=transport, max_retries=1, sleep=lambda _: None).fetch('posts')
        assert SECRET not in str(caught.exception)
        assert caught.exception.kind == 'network_error' and caught.exception.attempts == 2

    def test_redirect_and_parse_fail_closed(self):
        for item, kind in [(response({}, status=302, headers={'Location': 'https://untrusted.example/'}), 'redirect_rejected'), (HTTPResponse(200, b'<html>error</html>'), 'invalid_json_response'), (HTTPResponse(200, b'123'), 'unexpected_json_shape')]:
            with self.subTest(item=item, kind=kind):
                transport = QueueTransport([item])
                with self.assertRaises(APIError) as caught:
                    CnOpenDataClient(SECRET, transport=transport).fetch('posts')
                assert caught.exception.kind == kind
                assert len(transport.calls) == 1

    def test_secret_redaction_in_payload_and_provider_error(self):
        clean, count = sanitize({'token': SECRET, 'data': [{'text': 'echo ' + SECRET}]}, SECRET)
        assert SECRET not in json.dumps(clean)
        assert count >= 2
        transport = QueueTransport([response({'success': False, 'errorMessage': 'echo ' + SECRET})])
        with self.assertRaises(APIError) as caught:
            CnOpenDataClient(SECRET, transport=transport).fetch('posts')
        assert SECRET not in json.dumps(caught.exception.as_dict())

    def test_resumable_failure_does_not_advance_or_erase_prior_observation(self):
        query_plan = plan([{'params': {'sample': 1}}, {'params': {'sample': 2}}])
        first = QueueTransport([response({'success': True, 'data': [{'id': 1}]}), response({'success': False, 'errorMessage': 'bad parameter'})])
        with self.assertRaises(APIError):
            run_plan(CnOpenDataClient(SECRET, transport=first), query_plan, self.tmp_path, 'resume', max_requests=2)
        manifest_path = self.tmp_path / 'resume' / 'manifest.json'
        before = json.loads(manifest_path.read_text())
        assert before['status'] == 'failed'
        assert sorted((x['status'] for x in before['requests'].values())) == ['failed', 'saved']
        first_file = next((self.tmp_path / 'resume' / 'responses').glob('*.json'))
        immutable_bytes = first_file.read_bytes()
        second = QueueTransport([response({'success': True, 'data': []})])
        done = run_plan(CnOpenDataClient(SECRET, transport=second), query_plan, self.tmp_path, 'resume', max_requests=2)
        assert len(second.calls) == 1
        assert done['status'] == 'bounded_requests_complete'
        assert done['source_coverage'] == 'unknown'
        assert done['pagination_completeness'] == 'unknown'
        assert first_file.read_bytes() == immutable_bytes
        again = QueueTransport([])
        run_plan(CnOpenDataClient(SECRET, transport=again), query_plan, self.tmp_path, 'resume', max_requests=2)
        assert not again.calls

    def test_stored_payload_is_redacted_and_not_historical_proof(self):
        transport = QueueTransport([response({'code': 0, 'data': [{'text': SECRET, 'token': SECRET}]})])
        result = run_plan(CnOpenDataClient(SECRET, transport=transport), plan(), self.tmp_path, 'safe', max_requests=1)
        assert result['status'] == 'bounded_requests_complete'
        for path in self.tmp_path.rglob('*.json'):
            assert SECRET not in path.read_text()
        envelope = json.loads(next((self.tmp_path / 'safe' / 'responses').glob('*.json')).read_text())
        assert envelope['published_at'] is None
        assert envelope['historical_content_version'] == 'unverified'
        assert envelope['observed_at'] == envelope['first_seen_at']
        assert envelope['redactions_applied'] > 0

    def test_plan_limits_and_no_implicit_pagination(self):
        with self.assertRaises(ValueError):
            validate_plan(plan([{'params': {'p': 1}}, {'params': {'p': 2}}]), max_requests=1)
        with self.assertRaises(ValueError):
            validate_plan({'endpoint': 'posts', 'requests': [{'params': {}}], 'scope': {}}, max_requests=1)
        checked = validate_plan(plan([{'params': {'p': 1}}, {'params': {'p': 1}}]), max_requests=2)
        assert checked['unique_request_count'] == 1
        assert checked['pagination_completeness'] == 'unknown'

    def test_same_run_rejects_changed_plan_or_damaged_response(self):
        client = CnOpenDataClient(SECRET, transport=QueueTransport([response({'code': 0, 'data': []})]))
        run_plan(client, plan(), self.tmp_path, 'fixed', max_requests=1)
        changed = plan([{'params': {'another': 1}}])
        with self.assertRaises(ValueError):
            run_plan(client, changed, self.tmp_path, 'fixed', max_requests=1)
        path = next((self.tmp_path / 'fixed' / 'responses').glob('*.json'))
        envelope = json.loads(path.read_text())
        envelope['payload'] = {'changed': True}
        path.write_text(json.dumps(envelope))
        with self.assertRaises(ValueError):
            run_plan(client, plan(), self.tmp_path, 'fixed', max_requests=1)

    def test_orphan_response_recovery_avoids_network(self):
        client = CnOpenDataClient(SECRET, transport=QueueTransport([response({'code': 0, 'data': []})]))
        run_plan(client, plan(), self.tmp_path, 'orphan', max_requests=1)
        path = self.tmp_path / 'orphan' / 'manifest.json'
        manifest = json.loads(path.read_text())
        manifest['requests'] = {}
        manifest['status'] = 'pending'
        path.write_text(json.dumps(manifest))
        offline = QueueTransport([])
        result = run_plan(CnOpenDataClient(SECRET, transport=offline), plan(), self.tmp_path, 'orphan', max_requests=1)
        assert result['status'] == 'bounded_requests_complete' and (not offline.calls)

    def test_resume_detects_metadata_tampering(self):
        client = CnOpenDataClient(SECRET, transport=QueueTransport([response({'code': 0, 'data': []})]))
        run_plan(client, plan(), self.tmp_path, 'metadata', max_requests=1)
        path = next((self.tmp_path / 'metadata' / 'responses').glob('*.json'))
        original = path.read_text()
        for field, changed in [('observed_at', '2000-01-01T00:00:00Z'), ('public_query_params', {'different': 1}), ('application_status', 'different')]:
            with self.subTest(field=field):
                envelope = json.loads(original)
                envelope[field] = changed
                path.write_text(json.dumps(envelope))
                with self.assertRaises(ValueError):
                    run_plan(client, plan(), self.tmp_path, 'metadata', max_requests=1)
        path.write_text(original)

    def test_orphan_invalid_timeline_is_not_admitted(self):
        client = CnOpenDataClient(SECRET, transport=QueueTransport([response({'code': 0, 'data': []})]))
        run_plan(client, plan(), self.tmp_path, 'bad-orphan', max_requests=1)
        root = self.tmp_path / 'bad-orphan'
        manifest_path = root / 'manifest.json'
        manifest = json.loads(manifest_path.read_text())
        manifest['requests'] = {}
        manifest_path.write_text(json.dumps(manifest))
        path = next((root / 'responses').glob('*.json'))
        envelope = json.loads(path.read_text())
        envelope['available_at'] = '2000-01-01T00:00:00Z'
        path.write_text(json.dumps(envelope))
        with self.assertRaises(ValueError):
            run_plan(client, plan(), self.tmp_path, 'bad-orphan', max_requests=1)

    def test_dry_run_does_not_read_credential_or_write_or_connect(self):
        with redirect_stdout(self.capsys.out), redirect_stderr(self.capsys.err):
            target = self.tmp_path / 'not-created'
            with patch('tools.cnopendata.__main__.load_token', side_effect=AssertionError('must not load')):
                assert main(['probe', '--dry-run', '--output', str(target)]) == 0
            result = json.loads(self.capsys.readouterr().out)
            assert result['credentials_read'] is False
            assert not target.exists()

    def test_cli_error_is_safe(self):
        with redirect_stdout(self.capsys.out), redirect_stderr(self.capsys.err):
            token_file = self.tmp_path / 'token.txt'
            token_file.write_text(SECRET + ' second line')
            assert main(['probe', '--token-file', str(token_file), '--output', str(self.tmp_path / 'out')]) == 1
            assert SECRET not in self.capsys.readouterr().err
if __name__ == '__main__':
    unittest.main()
