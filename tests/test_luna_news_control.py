import unittest

from tools.luna_news_control import classify


class LunaStatusTests(unittest.TestCase):
    def test_process_alive_is_not_proof_of_health(self):
        self.assertEqual(classify({}, [], None, True), 'starting_or_unverified')

    def test_failed_process_overrides_claimed_success(self):
        self.assertEqual(classify({'exit_code': 1}, [{'type': 'turn.completed'}], {'outcome': 'completed'}, False), 'failed')

    def test_cli_exit_zero_does_not_prove_round_complete(self):
        self.assertEqual(classify({'exit_code': 0}, [], {'outcome': 'completed'}, False), 'incomplete')
        self.assertEqual(classify({'exit_code': 0}, [{'type': 'turn.completed'}], None, False), 'incomplete')

    def test_partial_and_blocked_are_preserved(self):
        for outcome in ('partial', 'blocked', 'completed'):
            self.assertEqual(classify({'exit_code': 0}, [{'type': 'turn.completed'}], {'outcome': outcome}, False), outcome)

    def test_dead_worker_is_interrupted(self):
        self.assertEqual(classify({}, [{'type': 'item.started'}], None, False), 'interrupted')


if __name__ == '__main__':
    unittest.main()
