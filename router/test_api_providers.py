import io
import json
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import isolated_home
import router as r
from api_providers import API_PROVIDERS


class Reply(io.BytesIO):
    headers = {'Content-Type': 'application/json'}


class StateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name).resolve() / 'state'
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.multiple(r, STATE=self.state, CONFIG=self.state / 'config.json'))
        self.pool = stack.enter_context(patch.object(r, 'pool_installed', return_value=False))
        stack.enter_context(patch.object(r.ollama, 'status', return_value={'running': False, 'keep': 30, 'models': []}))
        self.binary = stack.enter_context(patch.object(r.ollama, 'binary_path', return_value=None))


class KimiTests(StateTests):
    def setUp(self):
        super().setUp()
        r.update_config(lambda c: c.update(kimi_key='kimi-only'))

    def test_lists_kimi_models_and_prefers_flash(self):
        body = b'{"data":[{"id":"moonshot-v1-8k"},{"id":"kimi-k3.1-pro"},{"id":"kimi-k3.2-flash"}]}'
        with patch.object(r.urllib.request, 'urlopen', return_value=Reply(body)) as urlopen:
            self.assertEqual(r.api_models('kimi'), ['kimi-k3.1-pro', 'kimi-k3.2-flash'])
        self.assertEqual(urlopen.call_args.args[0].full_url, 'https://api.moonshot.ai/v1/models')
        self.assertEqual(r.selected_model('kimi'), 'kimi-k3.2-flash')

    def test_reads_the_balance(self):
        body = b'{"code":0,"data":{"available_balance":49.58894},"status":true}'
        with patch.object(r.urllib.request, 'urlopen', return_value=Reply(body)) as urlopen, patch.object(r, 'refresh_limits', side_effect=lambda manual: r.usage_data()):
            data = r.refresh_usage()
        self.assertEqual(urlopen.call_count, 1)
        self.assertEqual(urlopen.call_args.args[0].full_url, 'https://api.moonshot.ai/v1/users/me/balance')
        self.assertEqual(next(x for x in data['services'] if x['name'] == 'Kimi')['quota'], '49.59 USD')

    def test_one_failed_balance_does_not_stop_the_other(self):
        r.update_config(lambda c: c.update(deepseek_key='deepseek-only'))
        def answer(request, timeout):
            if 'deepseek' in request.full_url:
                raise OSError('offline')
            return Reply(b'{"data":{"available_balance":3}}')
        with patch.object(r.urllib.request, 'urlopen', side_effect=answer), patch.object(r, 'refresh_limits') as limits:
            with self.assertRaisesRegex(ValueError, 'DeepSeek balance'):
                r.refresh_usage()
        limits.assert_called_once()
        self.assertEqual(r.config()['usage']['Kimi']['quota'], '3.00 USD')

    def test_keys_and_addresses_stay_separate(self):
        r.update_config(lambda c: c.update(deepseek_key='deepseek-only'))
        r.save_provider_paths({'kimi_endpoint': 'https://proxy.example'})
        self.assertEqual(r.api_target('kimi', r.config()), ('https://proxy.example', ''))
        self.assertEqual(r.api_target('deepseek', r.config()), ('https://api.deepseek.com', 'deepseek-only'))
        with self.assertRaisesRegex(ValueError, 'kimi_endpoint.*moonshot'):
            r.save_provider_paths({'kimi_endpoint': 'http://plain.example'})

    def test_effort_levels(self):
        spec = API_PROVIDERS['kimi']
        body = {'thinking': {'type': 'enabled'}}
        spec.prepare(body, 'kimi-k3.2-flash', 'medium')
        self.assertEqual(body, {'output_config': {'effort': 'medium'}})
        for given, sent in (('low', 'low'), ('medium', 'high'), ('xhigh', 'max')):
            body = {'output_config': {'effort': given, 'format': 'x'}}
            spec.prepare(body, 'kimi-k3.1-pro')
            self.assertEqual(body['output_config'], {'effort': sent, 'format': 'x'})
        self.assertNotIn('off', r.model_reasoning_efforts('kimi', 'kimi-k3.2-flash'))


class CardTests(StateTests):
    def visible(self):
        return [x['id'] for x in r.cards(r.config()) if x['visible']]

    def test_only_usable_services_appear_by_default(self):
        self.assertEqual(self.visible(), ['claude', 'codex'])
        r.update_config(lambda c: c.update(kimi_key='k', signed_in={'claude': False, 'codex': True}))
        self.pool.return_value = True
        self.binary.return_value = '/ollama'
        self.assertEqual(self.visible(), ['codex', 'pool', 'kimi', 'ollama'])

    def test_a_choice_wins_over_detection(self):
        data = r.set_cards({'order': ['kimi', 'codex'], 'shown': {'kimi': True, 'codex': False}})
        kimi = next(x for x in data['cards'] if x['id'] == 'kimi')
        self.assertEqual((kimi['visible'], kimi['ready'], kimi['automatic']), (True, False, False))
        self.assertNotIn('codex', self.visible())
        self.assertEqual(set(x['id'] for x in data['cards']), set(r.card_ids()))

    def test_order_is_kept_and_new_cards_join_their_neighbour(self):
        r.set_cards({'order': ['ollama', 'deepseek', 'codex', 'claude', 'pool'], 'shown': {}})
        new = [x for x, spec in API_PROVIDERS.items() if spec.keychain]
        self.assertEqual([x['id'] for x in r.cards(r.config())], ['ollama', 'deepseek', 'kimi', *new, 'codex', 'claude', 'pool'])

    def test_invalid_settings_are_rejected(self):
        for value in ({}, {'order': ['other'], 'shown': {}}, {'order': ['kimi', 'kimi'], 'shown': {}}, {'order': [], 'shown': {'kimi': 1}}):
            with self.assertRaises(ValueError):
                r.set_cards(value)

    def test_sign_in_state(self):
        def refresh(answer):
            with patch.object(r, '_account_status', side_effect=ValueError('no')), patch.object(r, '_signed_in', return_value=answer):
                r.refresh_limits(include_pool=False)
            return self.visible()
        self.assertEqual(refresh(None), ['claude', 'codex'])
        self.assertEqual(refresh(False), [])
        self.assertEqual(refresh(None), [])
        self.assertEqual(refresh(True), ['claude', 'codex'])


class MachineTests(unittest.TestCase):
    def test_reads_gpu_and_ollama_cpu(self):
        answers = {'/usr/sbin/ioreg': '"Device Utilization %"=43,"Device Utilization %"=7', '/bin/ps': ' 80.0 /Applications/Ollama.app/Contents/Resources/ollama\n 90,0 /usr/bin/other\n'}
        with patch.object(r.ollama, '_output', side_effect=lambda command: answers[command[0]]), patch.object(r.ollama.os, 'cpu_count', return_value=8):
            state = r.ollama.machine()
        self.assertEqual((state['gpu'], state['cpu']), (43, 10.0))


if __name__ == '__main__':
    unittest.main()
