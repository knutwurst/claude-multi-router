import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import isolated_home
import router


class PluginConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        home = Path(self.tmp.name).resolve()
        self.state = home / 'state-root' / 'RouterState'
        self.state.mkdir(parents=True)
        self.config_path = self.state / 'config.json'
        self.config_path.write_text(json.dumps({
            'gateway_token': 'test-token-never-print',
            'settings': {'port': 19123},
        }))
        self.config_path.chmod(0o600)
        self.patches = [
            patch.object(router, 'STATE', self.state),
            patch.object(router, 'CONFIG', self.config_path),
        ]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)

    def test_sync_writes_only_port_and_gateway_token_with_private_mode(self):
        router.sync_plugin_config()

        target = self.state / 'plugin.json'
        data = json.loads(target.read_text())
        self.assertRegex(data.pop('catalog'), '^[0-9a-f]{16}$')
        self.assertEqual(data, {
            'port': 19123,
            'gateway_token': 'test-token-never-print',
            'ollama': True, 'ollama_keep': 30,
        })
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)

    def test_catalog_value_changes_with_the_model_list(self):
        def saved(*names):
            router._save_all_catalog(([{'name': x, 'labelOverride': x.upper()} for x in names], {x: ['vaaya', x] for x in names}))
            return json.loads((self.state / 'plugin.json').read_text())['catalog']
        first = saved('a')
        self.assertEqual(saved('a'), first)
        self.assertNotEqual(saved('a', 'b'), first)

    def test_models_follow_the_cards(self):
        routes = {'v2': ['vaaya', 'b-1'], 'v1': ['vaaya', 'A-9'], 'd1': ['deepseek', 'z'], 'd2': ['deepseek', 'a'], 'po': ['pool-only', 'x'], 'p': ['pool', 'x']}
        before = router._save_all_catalog(([{'name': x, 'labelOverride': x} for x in routes], routes)) or json.loads((self.state / 'plugin.json').read_text())['catalog']
        router.set_cards({'order': ['vaaya', 'ollama', 'pool', 'deepseek'], 'shown': {}})
        c = router.config()
        self.assertEqual(router.in_card_order(c['all_models'], c['all_routes'], c), ['v1', 'v2', 'p', 'po', 'd1', 'd2'])
        self.assertNotEqual(json.loads((self.state / 'plugin.json').read_text())['catalog'], before)
        ranks = router.card_rank(c)
        self.assertEqual([ranks[x] > ranks['ollama'] for x in ('vaaya', 'pool-only', 'deepseek')], [False, True, True])

    def test_invalid_port_does_not_replace_existing_plugin_config(self):
        target = self.state / 'plugin.json'
        target.write_text('{"port":1234}')
        target.chmod(0o600)
        original = target.read_bytes()
        self.config_path.write_text(json.dumps({
            'gateway_token': 'test-token-never-print',
            'settings': {'port': True},
        }))

        with self.assertRaises(ValueError):
            router.sync_plugin_config()

        self.assertEqual(target.read_bytes(), original)

    def test_write_failure_leaves_router_config_available(self):
        with patch.object(router, 'dump', side_effect=OSError('disk error')):
            with self.assertRaises(OSError):
                router.sync_plugin_config()

        self.assertEqual(router.config()['settings']['port'], 19123)


if __name__ == '__main__':
    unittest.main()
