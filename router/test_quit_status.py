import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

import isolated_home
import router as r


class QuitStatusTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        state = Path(tmp.name).resolve() / 'state'
        item = patch.multiple(r, STATE=state, CONFIG=state / 'config.json', LIVE=r.live.Live())
        item.start()
        self.addCleanup(item.stop)
        self.server = r.ThreadingHTTPServer(('127.0.0.1', 0), r.Handler)
        self.server.token = r.config()['gateway_token']
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f'http://127.0.0.1:{self.server.server_port}'
        r.update_config(lambda c: c.update(settings={'port': self.server.server_port}))

    def test_counts_running_requests(self):
        started, release = threading.Event(), threading.Event()

        def slow(request, *args, **kwargs):
            started.set()
            release.wait(10)
            raise ValueError('done')

        def send():
            request = urllib.request.Request(self.base + '/claude/v1/messages', json.dumps({'messages': [{'role': 'user', 'content': 'hi'}]}).encode(), {'Authorization': 'Bearer ' + self.server.token})
            try:
                urllib.request.urlopen(request, timeout=10).read()
            except urllib.error.HTTPError as error:
                error.close()

        self.assertEqual(r.quit_status(), {'active': 0, 'models': []})
        with patch.object(r, 'claude_request', side_effect=slow):
            sender = threading.Thread(target=send)
            sender.start()
            self.assertTrue(started.wait(10))
            self.assertEqual(r.quit_status()['active'], 1)
            self.assertEqual(r.LIVE.snapshot(), {'claude': []})
            release.set()
            sender.join(10)
        # The Router clears the request just after it sent the answer.
        deadline = time.monotonic() + 5
        while r.LIVE.snapshot() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(r.LIVE.snapshot(), {})
        self.assertEqual(r.quit_status()['active'], 0)

    def test_stopped_gateway_and_loaded_model(self):
        state = {'running': True, 'models': [{'name': 'one', 'loaded': True}, {'name': 'two', 'loaded': False}]}
        r.update_config(lambda c: c.update(settings={'port': 9}))
        with patch.object(r.ollama, 'managed_pid', return_value=5), patch.object(r.ollama, 'status', return_value=state):
            self.assertEqual(r.quit_status(), {'active': 0, 'models': ['one']})

    def test_activity_needs_the_token(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(self.base + '/activity', timeout=5)
        self.assertEqual(caught.exception.code, 401)
        caught.exception.close()

    def report(self, data):
        request = urllib.request.Request(self.base + '/ollama/usage', json.dumps(data).encode(), {'Authorization': 'Bearer ' + self.server.token})
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status
        except urllib.error.HTTPError as error:
            error.close()
            return error.code

    def test_ollama_reports_reach_the_statistics(self):
        self.assertEqual(self.report({'model': 'a:1b', 'error': False, 'duration_ms': 900, 'input': 5000, 'output': 7, 'cached': 4000, 'cache': 'hit'}), 200)
        self.assertEqual(self.report({'model': 'a:1b', 'error': True, 'duration_ms': 5}), 200)
        for bad in ([], {}, {'model': 'a:1b'}, {'model': 3, 'error': False}):
            self.assertEqual(self.report(bad), 400)
        data = r.usage_data()
        row = next(x for x in data['services'] if x['name'] == 'Ollama')
        self.assertEqual([row[key] for key in ('requests', 'errors', 'input', 'output', 'cached', 'cache_input')], [2, 1, 5000, 7, 4000, 5000])
        self.assertEqual([(x['service'], x['requested_model'], x['error']) for x in data['activity']], [('Ollama', 'a:1b', True), ('Ollama', 'a:1b', False)])


if __name__ == '__main__':
    unittest.main()
