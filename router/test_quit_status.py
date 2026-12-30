import json
import tempfile
import threading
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
        item = patch.multiple(r, STATE=state, CONFIG=state / 'config.json')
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
            release.set()
            sender.join(10)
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


if __name__ == '__main__':
    unittest.main()
