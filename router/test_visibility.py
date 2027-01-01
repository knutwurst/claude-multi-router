import json
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import isolated_home
import router as r


class VisibilityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.state = root / 'state'
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.multiple(r, STATE=self.state, CONFIG=self.state / 'config.json', DESKTOP_DIR=root / 'desktop', GATEWAY_DIR=root / 'gateway'))
        for path in r.profile_files()[:3]:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('{}')
        r.update_config(lambda c: c.update(deepseek_key='dummy', deepseek_models=['deepseek-flash'], all_routes={'claude-old-1': ['claude', 'claude-old-1']}))
        stack.enter_context(patch.object(r, 'codex_ready', return_value='/codex'))
        stack.enter_context(patch.object(r, 'pool_ready', return_value='/pool'))
        self.claude = stack.enter_context(patch.object(r, 'claude_ready', return_value='pro'))
        stack.enter_context(patch.object(r, 'hybrid_models', return_value={'models': ['gpt-a-sol', 'gpt-b-luna'], 'selected': 'gpt-a-sol'}))
        stack.enter_context(patch.object(r, '_claude_cached_models', return_value=['claude-opus-9', 'claude-haiku-9']))
        stack.enter_context(patch.object(r, 'api_models', return_value=['deepseek-flash']))

    def routes(self):
        c = r.config()
        return [c['all_routes'][name] for name in c['all_models']]

    def hide(self, providers=(), models=()):
        return r.set_visibility({'hidden_providers': list(providers), 'hidden_models': list(models)})

    def test_hidden_claude_is_not_listed_routed_or_probed(self):
        self.hide(['claude'])
        self.claude.assert_not_called()
        self.assertNotIn('claude', [provider for provider, _ in r.config()['all_routes'].values()])
        self.assertEqual({provider for provider, _ in self.routes()}, {'deepseek', 'codex', 'pool', 'pool-only'})

    def test_only_pool_and_reenable(self):
        self.hide(['claude', 'codex', 'deepseek', 'pool-only'])
        self.assertEqual(self.routes(), [['pool', 'gpt-a-sol'], ['pool', 'gpt-b-luna']])
        self.hide()
        self.assertEqual({provider for provider, _ in self.routes()}, {'deepseek', 'codex', 'pool', 'pool-only', 'claude'})

    def test_pool_only_lists_luna_models(self):
        self.hide(['claude', 'codex', 'deepseek', 'pool'])
        self.assertEqual(self.routes(), [['pool-only', 'gpt-b-luna']])

    def test_single_model_is_hidden_for_one_provider_only(self):
        self.hide(models=['codex:gpt-b-luna', 'claude:claude-old-1'])
        self.assertNotIn(['codex', 'gpt-b-luna'], self.routes())
        self.assertIn(['pool', 'gpt-b-luna'], self.routes())
        self.assertNotIn('claude-old-1', r.config()['all_routes'])

    def test_hiding_everything_is_rejected_without_changes(self):
        self.hide(['claude'])
        before = r.config()
        with self.assertRaisesRegex(ValueError, 'at least one'):
            self.hide(['claude', 'codex', 'pool', 'pool-only', 'deepseek'])
        self.assertEqual(r.config(), before)

    def test_invalid_selection_is_rejected(self):
        for value in ({}, [], {'hidden_providers': ['other'], 'hidden_models': []}, {'hidden_providers': [], 'hidden_models': ['gpt']}, {'hidden_providers': 'claude', 'hidden_models': []}):
            with self.assertRaises(ValueError):
                r.set_visibility(value)

    def test_ollama_switch_reaches_plugin_settings(self):
        self.hide(['ollama'])
        self.assertIs(json.loads((self.state / 'plugin.json').read_text())['ollama'], False)
        self.hide()
        self.assertIs(json.loads((self.state / 'plugin.json').read_text())['ollama'], True)

    def test_options_include_disabled_entries(self):
        self.hide(['claude'], ['codex:gpt-b-luna'])
        rows = {row['id']: row for row in r.model_options()['providers']}
        self.assertEqual((rows['claude']['enabled'], rows['claude']['available']), (False, True))
        self.assertEqual(rows['codex']['models'], [{'id': 'gpt-a-sol', 'enabled': True}, {'id': 'gpt-b-luna', 'enabled': False}])

    def test_active_router_profile_is_rewritten(self):
        with patch('urllib.request.urlopen') as urlopen:
            urlopen.return_value.read.return_value = b'OK'
            r.switch('all')
            self.assertTrue(self.hide(['claude', 'deepseek'])['active'])
        labels = [row['labelOverride'] for row in r.read(r.profile_files()[3])['inferenceModels']]
        self.assertEqual(len(labels), 5)
        self.assertFalse(any('Claude' in label or 'DeepSeek' in label for label in labels))

    def test_refresh_keeps_hidden_models_hidden(self):
        self.hide(['claude'])
        r.refresh_catalog()
        self.assertNotIn('claude', [provider for provider, _ in self.routes()])

    def test_provider_switch_hides_models_and_card_but_keeps_the_key(self):
        self.hide([], ['deepseek:other'])
        r.set_cards({'order': [], 'shown': {'deepseek': True, 'kimi': True}})
        r.set_provider_enabled('deepseek', False)
        c = r.config()
        self.assertNotIn('deepseek', [provider for provider, _ in self.routes()])
        self.assertEqual(c['deepseek_key'], 'dummy')
        self.assertEqual(c['visibility'], {'hidden_providers': ['deepseek'], 'hidden_models': ['deepseek:other']})
        self.assertEqual(c['cards']['shown'], {'deepseek': False, 'kimi': True})
        self.assertFalse(next(x for x in r.list_providers() if x['id'] == 'deepseek')['enabled'])
        r.set_provider_enabled('deepseek', True)
        self.assertIn('deepseek', [provider for provider, _ in self.routes()])
        self.assertEqual(r.config()['cards']['shown'], {'kimi': True})
        self.assertRaises(ValueError, r.set_provider_enabled, 'claude', False)

    def test_removing_the_key_also_removes_models_and_routes(self):
        self.hide()
        r.update_config(lambda c: c.update(deepseek_endpoint_keys={'https://example.com': 'second'}))
        r.remove_key('deepseek')
        c = r.config()
        self.assertEqual([x for x in c if x.startswith('deepseek') and c[x]], [])
        self.assertFalse(r.has_key('deepseek'))
        self.assertNotIn('deepseek', [provider for provider, _ in self.routes()])
        self.assertEqual(len(c['all_models']), len(c['all_labels']))
        self.assertRaises(ValueError, r.remove_key, 'openrouter')


if __name__ == '__main__':
    unittest.main()
