import io
import json
import subprocess
import unittest
from unittest.mock import patch

import isolated_home
import credentials
import router as r
from test_api_providers import StateTests

KEY = 'sk-secret-123'


class CommandTests(unittest.TestCase):
    def run_with(self, code=0, out='', err=''):
        return patch.object(credentials.subprocess, 'run', return_value=subprocess.CompletedProcess([], code, out, err))

    def test_key_is_not_an_argument(self):
        with self.run_with() as run:
            credentials.save('munito:a1:https://api.example', KEY)
        args, text = run.call_args.args[0], run.call_args.kwargs['input']
        self.assertEqual(args, ['/usr/bin/security', '-i'])
        self.assertIn(KEY.encode().hex(), text)
        self.assertIn('"munito:a1:https://api.example"', text)

    def test_errors_do_not_contain_the_key(self):
        with self.run_with(1, KEY, KEY + KEY.encode().hex()):
            for call in (lambda: credentials.save('a:b:c', KEY), lambda: credentials.load('a:b:c')):
                with self.assertRaises(ValueError) as caught:
                    call()
                self.assertNotIn('secret', str(caught.exception))
                self.assertNotIn(KEY.encode().hex(), str(caught.exception))

    def test_rejects_unsafe_input(self):
        with self.run_with() as run:
            for name, key in (('a"b', KEY), ('a\nb', KEY), ('a', 'two\nlines'), ('a', 'ä'), ('a', ''), ('a', 'x' * 1001)):
                with self.assertRaises(ValueError):
                    credentials.save(name, key)
        run.assert_not_called()

    def test_missing_key_is_empty(self):
        with self.run_with(44):
            self.assertEqual(credentials.load('a:b:c'), '')
            credentials.delete('a:b:c')


class AccountTests(StateTests):
    def setUp(self):
        super().setUp()
        self.keys = {}
        for name, function in (('save', self.keys.__setitem__), ('load', lambda x: self.keys.get(x, '')), ('delete', lambda x: self.keys.pop(x, None))):
            patcher = patch.object(credentials, name, side_effect=function)
            patcher.start()
            self.addCleanup(patcher.stop)

    def add(self, title, key, provider='munito'):
        return r.add_provider_account(provider, {'title': title, 'key': key})['id']

    def test_accounts_are_selected_by_the_user(self):
        first, second = self.add('One', 'k1'), self.add('Two', 'k2')
        self.assertEqual(r.api_target('munito', r.config()), ('https://api.eu.munito.ai', 'k1'))
        r.select_provider_account('munito', second)
        self.assertEqual(r.api_target('munito', r.config())[1], 'k2')
        r.select_provider_account('munito', first)
        r.remove_provider_account('munito', first)
        self.assertEqual(r.api_target('munito', r.config())[1], 'k2')
        r.remove_provider_account('munito', second)
        self.assertFalse(r.has_key('munito'))
        self.assertEqual(self.keys, {})
        with self.assertRaises(ValueError):
            r.select_provider_account('munito', 'nope')
        with self.assertRaises(ValueError):
            self.add('x', 'k', 'unknown')

    def test_removing_the_last_account_removes_its_models(self):
        first, second = self.add('One', 'k1'), self.add('Two', 'k2')
        r.update_config(lambda c: c.update(munito_models=['m'], all_models=['a', 'b'], all_labels={'a': 'A', 'b': 'B'},
            all_routes={'a': ['munito', 'm'], 'b': ['codex', 'x']}, cards={'order': [], 'shown': {'munito': True}}))
        r.remove_provider_account('munito', first)
        self.assertEqual(r.config()['all_models'], ['a', 'b'])
        r.remove_provider_account('munito', second)
        c = r.config()
        self.assertEqual((c['all_models'], c['all_labels'], list(c['all_routes'])), (['b'], {'b': 'B'}, ['b']))
        self.assertNotIn('munito_models', c)
        self.assertFalse(next(x for x in r.cards(c) if x['id'] == 'munito')['visible'])

    def test_hints_show_part_of_the_saved_key_and_duplicates(self):
        long = 'sk-test-' + 'x' * 30 + 'abcd'
        first = self.add('One', long)
        second = self.add('Two', 'short', 'vaaya')
        third = self.add('Three', long, 'kilo')
        r.update_config(lambda c: c.update(deepseek_key='sk-123456789'))
        rows = {(x['provider'], x['account']): (x['hint'], x['also']) for x in r.key_hints()}
        self.assertEqual(rows, {('munito', first): ('sk-test-…abcd', [r.API_PROVIDERS['kilo'].label]), ('kilo', third): ('sk-test-…abcd', [r.API_PROVIDERS['munito'].label]),
            ('vaaya', second): ('…', []), ('deepseek', 'main'): ('…6789', [])})

    def test_keys_are_not_in_the_state(self):
        self.add('One', KEY)
        self.assertNotIn(KEY, r.CONFIG.read_text())
        self.assertNotIn(KEY, json.dumps(r.usage_data()))
        self.assertNotIn(KEY, json.dumps(r.list_providers()))
        self.assertTrue(r.has_key('munito'))

    def test_status_does_not_open_the_keychain(self):
        self.add('One', KEY)
        credentials.load.reset_mock()
        r.usage_data()
        r.list_providers()
        credentials.load.assert_not_called()

    def test_another_address_needs_another_key(self):
        self.add('One', KEY)
        r.save_provider_paths({'munito_endpoint': 'https://proxy.example'})
        self.assertFalse(r.has_key('munito'))
        self.assertEqual(r.api_target('munito', r.config()), ('https://proxy.example', ''))

    def test_save_key_replaces_the_selected_account(self):
        for key in (b'k1', b'k2'):
            with patch.object(r.sys, 'stdin', type('In', (), {'buffer': io.BytesIO(key)})()):
                r.set_key('vaaya')
        self.assertEqual(list(self.keys.values()), ['k2'])
        self.assertEqual(r.config()['provider_accounts']['vaaya']['items'][0]['title'], 'Default')

    def test_new_account_takes_over_only_without_a_usable_one(self):
        first = self.add('One', 'k1')
        r.save_provider_paths({'munito_endpoint': 'https://proxy.example'})
        second = self.add('Two', 'k2')
        self.assertEqual(r.config()['provider_accounts']['munito']['selected'], second)
        r.update_config(lambda c: c.update(deepseek_key='main-key'))
        self.add('Two', 'k3', 'deepseek')
        self.assertEqual(r.api_target('deepseek', r.config())[1], 'main-key')
        self.add('Only', 'k4', 'kimi')
        self.assertEqual(r.api_target('kimi', r.config())[1], 'k4')

    def test_every_service_can_rename_its_accounts(self):
        r.update_config(lambda c: c.update(deepseek_key='main-key', kimi_key='main-key'))
        for provider in r.API_PROVIDERS:
            with self.subTest(provider=provider):
                first, second = self.add('One', 'k1', provider), self.add('Two', 'k2', provider)
                before, keys = r.api_target(provider, r.config()), dict(self.keys)
                ids = [x['id'] for x in r._account_list(provider, r.config())['items']]
                self.assertEqual(ids[-2:], [first, second])
                for account in ids:
                    r.rename_provider_account(provider, account, {'title': ' New ' + account + ' '})
                self.assertEqual([x['title'] for x in r._account_list(provider, r.config())['items']], ['New ' + x for x in ids])
                self.assertEqual((r.api_target(provider, r.config()), self.keys), (before, keys))
                for account, title in (('nope', 'x'), (first, ' '), (first, 'x' * 41), (first, None)):
                    self.assertRaises(ValueError, r.rename_provider_account, provider, account, {'title': title})
        r.remove_key('deepseek')
        r.update_config(lambda c: c.update(deepseek_key='other'))
        self.assertEqual(r._account_list('deepseek', r.config())['items'][0]['title'], 'Default')

    def test_change_key_of_one_account(self):
        first = self.add('One', 'k1', 'vaaya')
        second = self.add('Two', 'k2', 'vaaya')
        r.update_config(lambda c: c.setdefault('unfunded', {}).update(vaaya=[first, second]))
        with patch.object(r, 'ledger') as ledger:
            r.set_account_key('vaaya', first, {'key': ' k3 '})
        self.assertEqual(sorted(self.keys.values()), ['k2', 'k3'])
        rows = r.config()['provider_accounts']['vaaya']
        self.assertEqual(([x['title'] for x in rows['items']], rows['selected']), (['One', 'Two'], first))
        # The new key can belong to another account with other limits and a balance.
        self.assertEqual(r.config()['unfunded']['vaaya'], [second])
        ledger.return_value.forget.assert_called_once_with('vaaya/' + first)

    def test_change_key_rejects_bad_input(self):
        account = self.add('One', 'k1', 'vaaya')
        for name, data in ((account, {'key': ' '}), (account, []), ('missing', {'key': 'k2'})):
            with self.subTest(name=name, data=data), self.assertRaises(ValueError):
                r.set_account_key('vaaya', name, data)
        self.assertEqual(list(self.keys.values()), ['k1'])

    def test_removing_a_custom_provider_deletes_its_keys(self):
        name = r.save_custom_provider({'label': 'Lab', 'base_url': 'https://lab.example/v1', 'adapter': 'anthropic'})['id']
        self.add('One', KEY, name)
        r.remove_custom_provider(name)
        self.assertEqual(self.keys, {})

    def test_kimi_keeps_its_key_in_the_config(self):
        with patch.object(r.sys, 'stdin', type('In', (), {'buffer': io.BytesIO(b'kk')})()):
            r.set_key('kimi')
        self.assertEqual((r.config()['kimi_key'], self.keys), ('kk', {}))


if __name__ == '__main__':
    unittest.main()
