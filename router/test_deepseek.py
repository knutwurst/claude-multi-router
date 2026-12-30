import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import isolated_home
import router as r


class DeepSeekModelTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve() / 'state-root'
        self.state = self.root / 'RouterState'
        self.state.mkdir(parents=True)
        self.config = self.state / 'config.json'
        self.config.write_text(json.dumps({'gateway_token': 'token', 'deepseek_key': 'test-key', 'deepseek_model': 'old-placeholder', 'profile': 'pro', 'settings': {'port': r.PORT}}))
        p = patch.multiple(r, DESKTOP_DIR=self.root/'desktop',GATEWAY_DIR=self.root/'gateway', STATE=self.state, CONFIG=self.config)
        p.start()
        self.addCleanup(p.stop)

    def test_discovers_and_migrates_stale_selection_to_first_live_id(self):
        response = type('Response', (), {'read': lambda self: json.dumps({'data': [{'id': 'deepseek-flash'}, {'id': 'deepseek-v4-pro'}]}).encode(), '__enter__': lambda self: self, '__exit__': lambda *args: None})()
        with patch.object(r.urllib.request, 'urlopen', return_value=response) as urlopen:
            self.assertEqual(r.deepseek_models(), ['deepseek-flash', 'deepseek-v4-pro'])
        self.assertEqual(urlopen.call_count, 1)
        saved = json.loads(self.config.read_text())
        self.assertEqual(saved['deepseek_model'], 'deepseek-flash')
        self.assertEqual(saved['deepseek_models'], ['deepseek-flash', 'deepseek-v4-pro'])

    def test_keeps_live_selected_model_and_choose_persists_id(self):
        self.config.write_text(json.dumps({'gateway_token': 'token', 'deepseek_key': 'test-key', 'deepseek_model': 'deepseek-v4-pro', 'profile': 'pro', 'settings': {'port': r.PORT}}))
        response = type('Response', (), {'read': lambda self: json.dumps({'data': [{'id': 'deepseek-flash'}, {'id': 'deepseek-v4-pro'}]}).encode(), '__enter__': lambda self: self, '__exit__': lambda *args: None})()
        with patch.object(r.urllib.request, 'urlopen', return_value=response):
            self.assertEqual(r.deepseek_models(), ['deepseek-flash', 'deepseek-v4-pro'])
        self.assertEqual(r.selected_model(), 'deepseek-v4-pro')


if __name__ == '__main__':
    unittest.main()
