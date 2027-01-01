import json
import time
import unittest
from unittest.mock import patch

import isolated_home
import free_only
import router as r
from api_providers import API_PROVIDERS
from test_provider_requests import ProviderRequestTests

ZERO = {'prompt': '0', 'completion': '0'}


def free(provider, pricing, **row):
    return free_only.free_models(API_PROVIDERS[provider], [dict(id='m', pricing=pricing, **row)]) == ['m']


class ProofTests(unittest.TestCase):
    def test_requires_every_listed_price_to_be_zero(self):
        self.assertTrue(free('openrouter', ZERO))
        self.assertTrue(free('openrouter', {'prompt': 0, 'completion': 0.0, 'request': '0.000'}))
        self.assertTrue(free('orcarouter', {'request': '0.000000'}))
        for pricing in (dict(ZERO, request='0.01'), {'prompt': '0'}, {}, None, 'free', dict(ZERO, prompt=None), dict(ZERO, prompt='free'),
                        dict(ZERO, prompt='NaN'), dict(ZERO, prompt='-1'), dict(ZERO, prompt=False), dict(ZERO, tiers=[{'prompt': '0.1'}])):
            with self.subTest(pricing=pricing):
                self.assertFalse(free('openrouter', pricing))
        self.assertFalse(free('orcarouter', ZERO))

    def test_kilo_also_needs_its_own_flag(self):
        self.assertTrue(free('kilo', ZERO, isFree=True))
        for row in ({}, {'isFree': False}, {'isFree': 'true'}):
            self.assertFalse(free('kilo', ZERO, **row))

    def test_free_suffix_is_no_proof(self):
        rows = [{'id': 'deepseek/deepseek-v4.1-flash-1214-free', 'pricing': ZERO}]
        self.assertEqual(free_only.free_models(API_PROVIDERS['tokenrouter'], rows), [])

    def test_paid_options_are_removed(self):
        body = {'model': 'm', 'models': ['paid'], 'plugins': [], 'provider': {}, 'route': 'fallback', 'service_tier': 'auto', 'tools': [{'name': 'Read'}, {'type': 'custom', 'name': 'x'}]}
        free_only.strip_paid_options(body)
        self.assertEqual(set(body), {'model', 'tools'})
        with self.assertRaises(ValueError):
            free_only.strip_paid_options({'tools': [{'type': 'web_search_20250305', 'name': 'web_search'}]})


class GatewayTests(ProviderRequestTests):
    def allow(self):
        pass

    def message(self, data):
        return json.loads(data)['error']['message']

    def prices(self, provider, rows):
        self.catalog[API_PROVIDERS[provider].models_path] = {'data': rows}

    def test_is_on_for_new_services_only(self):
        c = r.config()
        self.assertTrue(all(r.free_only_on(x, c) for x, spec in API_PROVIDERS.items() if spec.keychain))
        self.assertFalse(r.free_only_on('kimi', c) or r.free_only_on('deepseek', c))
        name = r.save_custom_provider({'label': 'Lab', 'base_url': 'https://lab.example/v1', 'adapter': 'anthropic'})['id']
        self.assertTrue(r.free_only_on(name, r.config()))
        with self.assertRaises(ValueError):
            r.set_free_only('kimi', True)

    def test_free_model_passes_and_paid_model_is_blocked(self):
        self.prices('vaaya', [{'id': 'm', 'pricing': ZERO}, {'id': 'paid', 'pricing': {'prompt': '1', 'completion': '1'}}])
        self.assertEqual(self.send('vaaya', 'm')[0], 200)
        status, data = self.send('vaaya', 'paid')
        self.assertEqual((status, len(self.requests)), (403, 1))
        self.assertIn('Free Only blocked this request', self.message(data))

    def test_nvidia_and_tokenrouter_are_blocked_with_a_reason(self):
        for provider, text in (('nvidia', 'trial credits'), ('tokenrouter', 'no published proof')):
            status, data = self.send(provider)
            self.assertEqual(status, 403)
            self.assertIn(text, self.message(data).lower())
        self.assertEqual(self.requests, [])
        r.set_free_only('nvidia', False)
        self.assertEqual(self.send('nvidia')[0], 200)

    def test_munito_needs_confirmation_per_account(self):
        items = [{'id': x, 'title': x, 'origin': 'https://api.eu.munito.ai'} for x in ('a', 'b')]
        r.update_config(lambda c: c.update(provider_accounts={'munito': {'selected': 'a', 'items': items}}))
        self.assertEqual(self.send('munito')[0], 403)
        r.confirm_unfunded('munito', 'a', True)
        self.assertEqual(self.send('munito')[0], 200)
        r.select_provider_account('munito', 'b')
        self.assertEqual(self.send('munito')[0], 403)
        r.select_provider_account('munito', 'a')
        r.confirm_unfunded('munito', 'a', False)
        self.assertEqual(self.send('munito')[0], 403)
        with self.assertRaises(ValueError):
            r.confirm_unfunded('munito', 'nope', True)

    def test_price_change_blocks_the_next_request(self):
        self.prices('vaaya', [{'id': 'm', 'pricing': ZERO}])
        self.assertEqual(self.send()[0], 200)
        self.prices('vaaya', [{'id': 'm', 'pricing': dict(ZERO, prompt='0.1')}])
        later = time.time() + free_only.PRICE_AGE + 1
        with patch.object(r.time, 'time', return_value=later):
            self.assertEqual(self.send()[0], 403)
        self.assertEqual(len(self.requests), 1)

    def test_unreachable_price_list_blocks(self):
        self.prices('vaaya', [{'id': 'm', 'pricing': ZERO}])
        self.assertEqual(self.send()[0], 200)
        later = time.time() + free_only.PRICE_AGE + 1
        with patch.object(r.time, 'time', return_value=later), patch.object(r, 'api_models', side_effect=ValueError('offline')):
            status, data = self.send()
        self.assertEqual(status, 403)
        self.assertIn('current price', self.message(data))

    def test_custom_address_removes_the_proof(self):
        self.prices('vaaya', [{'id': 'm', 'pricing': ZERO}])
        r.save_provider_paths({'vaaya_endpoint': 'https://proxy.example'})
        status, data = self.send()
        self.assertEqual((status, self.requests), (403, []))
        self.assertIn('address', self.message(data))

    def test_server_tools_are_rejected(self):
        self.prices('vaaya', [{'id': 'm', 'pricing': ZERO}])
        status, _ = self.send(tools=[{'type': 'web_search_20250305', 'name': 'web_search'}])
        self.assertEqual((status, self.requests), (400, []))
        self.assertEqual(self.send(tools=[{'type': 'custom', 'name': 'x', 'input_schema': {}}])[0], 200)

    def test_picker_lists_only_free_models(self):
        rows = [{'id': f'm{i}', 'pricing': {'prompt': '1', 'completion': '1'}} for i in range(298)] + [{'id': x, 'pricing': ZERO} for x in ('f1', 'f2')]
        self.prices('vaaya', rows)
        self.assertEqual(r.api_models('vaaya'), ['f1', 'f2'])
        r.set_free_only('vaaya', False)
        self.assertEqual(len(r.config()['vaaya_models']), 300)
        r.set_free_only('vaaya', True)
        self.assertEqual(r.config()['vaaya_models'], ['f1', 'f2'])

    def test_no_free_model_empties_the_picker(self):
        r.update_config(lambda c: c.update(nvidia_models=['m'], nvidia_model='m'))
        self.prices('nvidia', [{'id': 'm'}])
        with self.assertRaisesRegex(ValueError, 'Free Only'):
            r.api_models('nvidia')
        self.assertEqual(r.config()['nvidia_models'], [])

    def test_kimi_is_not_affected(self):
        self.assertEqual(self.send('kimi')[0], 200)


if __name__ == '__main__':
    unittest.main()
