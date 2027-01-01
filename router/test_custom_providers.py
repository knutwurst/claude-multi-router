import json
import unittest
import urllib.error
from unittest.mock import patch

import isolated_home
import router as r
import provider_paths
from api_providers import API_PROVIDERS
from test_api_providers import Reply, StateTests

LAB = {'label': 'Lab', 'base_url': 'https://lab.example/api/v1/', 'adapter': 'openai_chat', 'models': ['m-1', 'm-2']}


class CustomProviderTests(StateTests):
    def save(self, **changes):
        return r.save_custom_provider(dict(LAB, **changes))['id']

    def test_presets_build_the_documented_urls(self):
        urls = {name: API_PROVIDERS[name].endpoint + API_PROVIDERS[name].messages_path
                for name in ('nvidia', 'orcarouter', 'openrouter', 'munito', 'vaaya', 'kilo', 'tokenrouter')}
        self.assertEqual(urls, {
            'nvidia': 'https://integrate.api.nvidia.com/v1/chat/completions',
            'orcarouter': 'https://api.orcarouter.ai/v1/chat/completions',
            'openrouter': 'https://openrouter.ai/api/v1/messages',
            'munito': 'https://api.eu.munito.ai/inference/v1/messages',
            'vaaya': 'https://vaaya.ai/api/llm/v1/messages',
            'kilo': 'https://ai-gateway.kilo.ai/api/v1/messages',
            'tokenrouter': 'https://api.tokenrouter.com/v1/messages'})
        self.assertEqual(API_PROVIDERS['kimi'].messages_path, '/anthropic/v1/messages')

    def test_custom_provider_appears_everywhere(self):
        name = self.save()
        self.assertRegex(name, r'^custom-[0-9a-f]{8}$')
        spec = API_PROVIDERS[name]
        self.assertEqual((spec.endpoint, spec.models_path, spec.messages_path), ('https://lab.example', '/api/v1/models', '/api/v1/chat/completions'))
        self.assertIn(name, r.card_ids())
        self.assertIn((name, 'Lab'), r.catalog_providers())
        self.assertIn('Lab', r.service_names())
        self.assertIn(name, [x['id'] for x in r.model_options()['providers']])
        self.assertIn(name, [x['id'] for x in r.list_providers()])

    def test_running_gateway_sees_a_new_provider(self):
        name = self.save()
        r.API_PROVIDERS.sync({})
        self.assertNotIn(name, API_PROVIDERS)
        r.config()
        self.assertIn(name, API_PROVIDERS)

    def test_edit_keeps_the_id(self):
        name = self.save()
        self.assertEqual(self.save(id=name, label='Lab 2'), name)
        self.assertEqual(API_PROVIDERS[name].label, 'Lab 2')
        self.assertEqual(len(r.config()['custom_providers']), 1)

    def test_cost_choice_is_saved(self):
        name = self.save(free_only=False)
        self.assertFalse(r.free_only_on(name, r.config()))
        self.save(id=name, free_only=True)
        self.assertTrue(r.free_only_on(name, r.config()))
        with self.assertRaises(ValueError):
            self.save(free_only='no')

    def test_rejects_unsafe_base_urls(self):
        for url in ('http://x.example/v1', 'https://u:p@x.example/v1', 'https://x.example/v1?k=1', 'https://x.example/v1#a',
                    'https://x.example/../v1', 'https://x.example/%2e%2e/v1', 'https://x.example/a b', '', None):
            with self.subTest(url=url), self.assertRaises(ValueError):
                self.save(base_url=url)
        self.assertEqual(provider_paths.base_url('https://x.example:8443/v1/'), ('https://x.example:8443', '/v1'))
        self.assertEqual(provider_paths.base_url('https://x.example'), ('https://x.example', ''))

    def test_rejects_invalid_names_and_values(self):
        for change in ({'label': ''}, {'label': 'x' * 41}, {'label': 'kimi'}, {'label': 'Claude'}, {'label': 'a · b'}, {'label': 'a\nb'},
                       {'adapter': 'other'}, {'models': 'm'}, {'models': ['a b']}, {'id': 'kimi'}, {'id': 'custom-00000000'}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.save(**change)

    def test_removing_keeps_other_providers(self):
        name = self.save()
        r.update_config(lambda c: c.update({name + '_model': 'm-1', name + '_models': ['m-1'], 'kimi_key': 'k',
            'cards': {'order': [name, 'kimi'], 'shown': {name: True, 'kimi': True}},
            'visibility': {'hidden_providers': [name, 'kimi'], 'hidden_models': [name + ':m-2', 'kimi:x']}}))
        r.remove_custom_provider(name)
        c = r.config()
        self.assertNotIn(name, json.dumps(c))
        self.assertEqual((c['kimi_key'], c['cards']['order'], c['visibility']['hidden_providers']), ('k', ['kimi'], ['kimi']))
        self.assertNotIn(name, API_PROVIDERS)
        with self.assertRaises(ValueError):
            r.remove_custom_provider('kimi')

    def test_manual_models_work_without_discovery(self):
        name = self.save()
        r.update_config(lambda c: c.update(free_only={name: False}))
        missing = urllib.error.HTTPError('https://lab.example', 404, 'no', {}, None)
        with patch.object(r, 'api_target', return_value=('https://lab.example', 'k')), patch.object(r, 'api_open', side_effect=missing):
            self.assertEqual(r.api_models(name), ['m-1', 'm-2'])

    def test_default_model_is_used_only_if_listed(self):
        for ids, expected in ((['a', 'openrouter/free'], 'openrouter/free'), (['a', 'b'], 'a')):
            rows = [{'id': x, 'pricing': {'prompt': '0', 'completion': '0'}} for x in ids]
            r.update_config(lambda c: c.pop('openrouter_model', None))
            with patch.object(r, 'api_target', return_value=('https://openrouter.ai', 'k')), \
                 patch.object(r, 'api_open', return_value=Reply(json.dumps({'data': rows}).encode())):
                r.api_models('openrouter')
            self.assertEqual(r.selected_model('openrouter'), expected)


if __name__ == '__main__':
    unittest.main()
