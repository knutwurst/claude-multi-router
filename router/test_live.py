import io
import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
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


class WorkerTests(unittest.TestCase):
    def test_sees_pool_workers_that_bypass_the_router(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            self.assertFalse(live.running_workers(root / 'missing', {}))
            (root / 'run.lock').touch()
            (root / f'pool-2.{os.getpid()}').touch()
            known = {}
            self.assertFalse(live.running_workers(root, known), 'another process took over the PID')
            worker = subprocess.Popen(['codex-pool', '30'], executable='/bin/sleep')
            try:
                (root / f'pool-3.{worker.pid}').touch()
                self.assertTrue(live.running_workers(root, known))
            finally:
                worker.kill()
                worker.wait()
            self.assertFalse(live.running_workers(root, known), 'a crashed worker leaves its file behind')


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

    def test_services_running_at_the_same_time_are_all_reported(self):
        together = threading.Barrier(2)

        def codex(*args, **kwargs):
            together.wait(5)
            return {'type': 'text', 'text': 'ok'}

        send = r.api_open.side_effect

        def kilo(*args):
            together.wait(5)
            return send(*args)

        with patch.object(r, 'codex_ready', return_value='codex'), patch.object(r, 'codex_request', side_effect=codex), patch.object(r.api_open, 'side_effect', kilo):
            chats = [threading.Thread(target=self.send, args=x) for x in (('kilo', 'k'), ('codex', 'c'))]
            for chat in chats:
                chat.start()
            for chat in chats:
                chat.join()
        self.assertIn({'kilo': ['k'], 'codex': ['c']}, self.lines())


if __name__ == '__main__':
    unittest.main()
