import io
import time
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import isolated_home
import router as r


class ProviderPathTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        for name, value in [('STATE', self.root), ('CONFIG', self.root / 'config.json')]:
            override = patch.object(r, name, value)
            override.start()
            self.addCleanup(override.stop)

    def test_executable_and_temporary_base_can_be_overridden(self):
        binary = self.root / 'codex-cli'
        binary.touch(mode=0o700)
        apply = r.save_provider_paths
        apply({'codex_binary': str(binary), 'codex_temp_dir': str(self.root)})
        self.assertEqual(r.codex_binary(), str(binary))
        with r.resolved_tempdir(dir=r.provider_temp('codex')) as first:
            with r.resolved_tempdir(dir=r.provider_temp('codex')) as second:
                self.assertEqual(Path(first).parent, self.root)
                self.assertNotEqual(first, second)
            self.assertTrue(Path(first).exists())
        self.assertFalse(Path(first).exists())
        apply({'codex_binary': None, 'codex_temp_dir': None})
        self.assertIsNone(r.provider_temp('codex'))

    def test_invalid_batch_keeps_existing_configuration(self):
        r.update_config(lambda c: c.update(unrelated='keep'))
        apply = r.save_provider_paths
        with self.assertRaisesRegex(ValueError, 'codex_binary'):
            apply({'codex_temp_dir': str(self.root), 'codex_binary': '/missing/codex'})
        self.assertEqual(r.config()['unrelated'], 'keep')
        self.assertNotIn('provider_paths', r.config()['settings'])

    def test_custom_deepseek_never_inherits_default_key(self):
        r.update_config(lambda c: c.update(deepseek_key='official-only'))
        r.save_provider_paths({'deepseek_endpoint': 'https://proxy.example:9443'})
        active = lambda c: r.api_target('deepseek', c)
        self.assertEqual(active(r.config()), ('https://proxy.example:9443', ''))
        r.save_provider_paths({'deepseek_endpoint': None})
        self.assertEqual(active(r.config()), ('https://api.deepseek.com', 'official-only'))

    def test_ollama_address_must_be_loopback(self):
        apply = r.save_provider_paths
        for invalid in ('http://example.test:11434', 'http://127.0.0.1:11434/extra'):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, 'ollama_endpoint'):
                apply({'ollama_endpoint': invalid})
        apply({'ollama_endpoint': 'http://127.0.0.1:11834'})
        self.assertEqual(r.ollama.base_url(), 'http://127.0.0.1:11834')

    def test_deepseek_key_is_only_available_to_the_address_it_was_saved_for(self):
        r.update_config(lambda c: c.update(deepseek_key='official-only'))
        r.save_provider_paths({'deepseek_endpoint': 'https://proxy.example'})
        with patch.object(r.sys, 'stdin', io.TextIOWrapper(io.BytesIO(b'official-only'))):
            with self.assertRaisesRegex(ValueError, 'separate key'):
                r.set_key()
        with patch.object(r.sys, 'stdin', io.TextIOWrapper(io.BytesIO(b'proxy-only'))):
            r.set_key()
        self.assertEqual(r.api_target('deepseek', r.config()), ('https://proxy.example', 'proxy-only'))
        r.save_provider_paths({'deepseek_endpoint': 'https://second.example'})
        self.assertEqual(r.api_target('deepseek', r.config()), ('https://second.example', ''))

    def test_usage_reset_keeps_quota_limits_and_history(self):
        limit = {'label': 'Week', 'usedPercent': 24, 'resetAt': int(time.time()) + 600}
        activity = {'service': 'Codex', 'requested_model': 'fixture'}
        r._record_usage('Codex', usage={'input': 80, 'output': 40}, limits=[limit], activity=activity)
        r.update_config(lambda c: c.update(usage_since='2000-01-01'))
        old = r.usage_data()
        data = r.reset_usage()
        codex = next(row for row in data['services'] if row['name'] == 'Codex')
        self.assertEqual((codex['requests'], codex['input'], codex['output']), (0, None, None))
        self.assertEqual(codex['limits'], [limit])
        self.assertEqual(old['activity'], data['activity'])
        self.assertNotEqual(data['since'], old['since'])
