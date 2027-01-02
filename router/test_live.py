import io
import json
import time
import unittest
from unittest.mock import patch

import isolated_home
import live
import router as r
from test_provider_requests import KEY, ProviderRequestTests


class LiveTests(unittest.TestCase):
    def test_reports_each_change_once(self):
        state = live.Live()
        state.out = io.StringIO()
        state.set(1, 'kilo', 'a')
        state.set(1, 'kilo', 'a')
        state.set(2, 'kilo', 'b')
        state.set(3, 'claude')
        for request in (1, 2, 3, 3):
            state.clear(request)
        self.assertEqual([json.loads(x) for x in state.out.getvalue().splitlines()],
                         [{'kilo': ['a']}, {'kilo': ['a', 'b']}, {'kilo': ['a', 'b'], 'claude': []}, {'kilo': ['b'], 'claude': []}, {'claude': []}, {}])

    def test_closed_app_does_not_break_requests(self):
        state = live.Live()
        with patch.object(state, 'out') as out:
            out.write.side_effect = BrokenPipeError
            state.set(1, 'kilo', 'a')
        state.clear(1)
        self.assertEqual(state.snapshot(), {})


class RequestReportTests(ProviderRequestTests):
    def lines(self):
        # The Router clears the request just after it sent the answer.
        deadline = time.monotonic() + 5
        while r.LIVE.snapshot() and time.monotonic() < deadline:
            time.sleep(0.01)
        return [json.loads(x) for x in r.LIVE.out.getvalue().splitlines()]

    def setUp(self):
        super().setUp()
        patcher = patch.object(r, 'LIVE', live.Live())
        patcher.start()
        self.addCleanup(patcher.stop)
        r.LIVE.out = io.StringIO()

    def test_request_names_its_service_and_model(self):
        self.send('deepseek')
        self.assertEqual([list(x) for x in self.lines()], [['deepseek'], []])
        self.assertTrue(self.lines()[0]['deepseek'][0])

    def test_fallback_moves_to_the_other_service(self):
        r.set_failover({'enabled': True, 'chain': [['nvidia', 'n']]})
        self.answers = [(429, {}, {'Retry-After': '60'})]
        self.assertEqual(self.send('vaaya', 'paid')[0], 200)
        self.assertEqual(self.lines(), [{'vaaya': ['paid']}, {'nvidia': ['n']}, {}])


if __name__ == '__main__':
    unittest.main()
