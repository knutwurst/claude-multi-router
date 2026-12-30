import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import isolated_home
import router as r


class HybridModelTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        home = Path(self.tmp.name).resolve()
        self.codex_home = home / 'codex-home'
        self.codex_home.mkdir()
        self.root = home / 'state-root'
        self.state = self.root / 'RouterState'
        self.state.mkdir(parents=True)
        self.config = self.state / 'config.json'
        self.config.write_text(json.dumps({'gateway_token': 'token', 'profile': 'pro', 'settings': {'port': r.PORT}}))
        self.patches = patch.multiple(r, DESKTOP_DIR=self.root/'desktop',GATEWAY_DIR=self.root/'gateway', STATE=self.state, CONFIG=self.config)
        self.patches.start()
        self.addCleanup(self.patches.stop)
        self.env = patch.dict(os.environ, {'CODEX_HOME': str(self.codex_home), 'HOME': str(home)})
        self.env.start()
        self.addCleanup(self.env.stop)

    def write_cache(self, models):
        (self.codex_home / 'models_cache.json').write_text(json.dumps({'models': models}))

    def test_lists_only_visible_model_ids_and_saved_selection(self):
        self.write_cache([
            {'id': 'visible-a', 'visibility': 'list'},
            {'id': 'hidden', 'visibility': 'hide'},
            {'id': 'visible-b', 'visibility': 'list'},
        ])
        r.set_hybrid_model('visible-b')
        self.assertEqual(r.hybrid_models(), {'models': ['visible-a', 'visible-b'], 'selected': 'visible-b'})
        saved = json.loads(self.config.read_text())
        self.assertEqual(saved['hybrid_model'], 'visible-b')

    def test_invalid_or_unlisted_selection_is_rejected(self):
        self.write_cache([{'id': 'private', 'visibility': 'hide'}])
        with self.assertRaisesRegex(ValueError, 'Invalid hybrid model'):
            r.set_hybrid_model('private')
        with self.assertRaisesRegex(ValueError, 'Invalid hybrid model'):
            r.set_hybrid_model('unknown')

    def test_selected_model_single_call_without_delegation(self):
        self.write_cache([{'id': 'visible-a', 'visibility': 'list'}])
        r.set_hybrid_model('visible-a')
        calls = []

        def run(args, **kwargs):
            calls.append(args)
            out = Path(args[args.index('--output-last-message') + 1])
            out.write_text(json.dumps({'delegate': [], 'text': 'initial'}))
            return type('Proc', (), {'returncode': 0})(), None

        with patch.object(r, 'codex_ready', return_value='/codex'), \
             patch.object(r, '_run_json_usage', side_effect=run), \
             patch.object(r, 'codex_call', return_value={'type': 'text', 'text': 'done'}) as final:
            answer = r.hybrid({'messages': [{'role': 'user', 'content': 'hello'}]})
        self.assertEqual(answer['text'], 'initial')
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][calls[0].index('-m') + 1], 'visible-a')
        final.assert_not_called()

    def test_normal_codex_call_does_not_add_model_override(self):
        captured = {}

        def run(args, **kwargs):
            captured['args'] = args
            Path(args[args.index('--output-last-message') + 1]).write_text(json.dumps({'text': 'ok', 'tool': '', 'arguments': '{}'}))
            return type('Proc', (), {'returncode': 0})(), None

        with patch.object(r, '_run_json_usage', side_effect=run):
            result = r.codex_call({'messages': [{'role': 'user', 'content': 'hello'}]}, '/codex')
        self.assertEqual(result['text'], 'ok')
        self.assertNotIn('-m', captured['args'])

    def test_slug_only_cache_is_supported_and_selection_resets_to_default(self):
        self.write_cache([{'slug': 'codex-visible', 'visibility': 'list'}])
        self.assertEqual(r.hybrid_models(), {'models': ['codex-visible'], 'selected': 'codex-visible'})
        r.set_hybrid_model('codex-visible')
        self.write_cache([{'slug': 'next-visible', 'visibility': 'list'}])
        self.assertEqual(r.hybrid_models(), {'models': ['next-visible'], 'selected': 'next-visible'})


if __name__ == '__main__':
    unittest.main()
