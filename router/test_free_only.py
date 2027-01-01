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
    def test_request_filter_preserves_client_tools_and_source(self):
        body = {'tools': [{'type': 'web_search_20250305', 'name': 'web_search'}, {'name': 'Read', 'input_schema': {}}],
                'tool_choice': {'type': 'any'}, 'messages': [{'role': 'user', 'content': 'find'}]}
        original = json.loads(json.dumps(body))
        filtered = free_only.filter_provider_tools(body, True, 'openai_chat')
        self.assertEqual([x['name'] for x in filtered['tools']], ['Read'])
        self.assertEqual(filtered['tool_choice'], {'type': 'any'})
        self.assertEqual(body, original)

    def test_native_route_policy_and_explicit_provider_choice(self):
        tools = [{'type': 'web_search_20250305', 'name': 'web_search'}, {'name': 'Read'}]
        body = {'tools': tools, 'tool_choice': {'type': 'tool', 'name': 'web_search'}}
        self.assertEqual(free_only.filter_provider_tools(body, False, 'anthropic'), body)
        with self.assertRaisesRegex(ValueError, 'web_search.*unavailable'):
            free_only.filter_provider_tools(body, True, 'anthropic')

    def test_native_history_markers_and_client_tool_history(self):
        for marker in ('server_tool_use', 'mcp_tool_use', 'web_fetch_tool_result', 'mcp_tool_result', 'code_execution_tool_result'):
            with self.subTest(marker=marker), self.assertRaisesRegex(ValueError, marker):
                free_only.filter_provider_tools({'messages': [{'role': 'assistant', 'content': [{'type': marker}]}]}, True, 'anthropic')
        client = {'tools': [{'name': 'Read'}], 'messages': [{'role': 'assistant', 'content': [{'type': 'tool_use', 'name': 'Read'}]}, {'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': 'x'}]}]}
        self.assertEqual(free_only.filter_provider_tools(client, True, 'anthropic'), client)
        undeclared_client_history = {'messages': [{'role': 'assistant', 'content': [{'type': 'tool_use', 'name': 'Read'}]}, {'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': 'x'}]}]}
        self.assertEqual(free_only.filter_provider_tools(undeclared_client_history, True, 'anthropic'), undeclared_client_history)

    def test_unsupported_unguarded_route_rejects_native_history_and_forced_removed_tool(self):
        body = {'tools': [{'name': 'Read'}, {'type': 'web_search_20250305', 'name': 'web_search'}],
                'tool_choice': {'type': 'tool', 'name': 'web_search'},
                'messages': [{'role': 'assistant', 'content': [{'type': 'tool_use', 'id': 'native-1', 'name': 'web_search'}]}]}
        original = json.loads(json.dumps(body))
        with self.assertRaisesRegex(ValueError, 'web_search.*unavailable'):
            free_only.filter_provider_tools(body, False, 'anthropic', provider_tools_supported=False)
        self.assertEqual(body, original)
        with self.assertRaisesRegex(ValueError, 'web_search.*unavailable'):
            free_only.filter_provider_tools({'tools': [{'name': 'Read'}, {'type': 'web_search_20250305', 'name': 'web_search'}],
                                             'tool_choice': {'type': 'tool', 'name': 'web_search'}},
                                            False, 'anthropic', provider_tools_supported=False)
        for marker in ('server_tool_use', 'mcp_tool_use', 'web_fetch_tool_result', 'mcp_tool_result'):
            with self.subTest(marker=marker), self.assertRaisesRegex(ValueError, marker):
                free_only.filter_provider_tools({'messages': [{'role': 'assistant', 'content': [{'type': marker}]}]}, False, 'anthropic', provider_tools_supported=False)
        client_history = {'messages': [{'role': 'assistant', 'content': [{'type': 'tool_use', 'id': 'client-1', 'name': 'Read'}]},
                                       {'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': 'client-1', 'content': 'ok'}]}]}
        self.assertEqual(free_only.filter_provider_tools(client_history, False, 'anthropic', provider_tools_supported=False), client_history)
        free_only.filter_provider_tools({'tools': [None, [], {}], 'tool_choice': {'type': 'tool', 'name': []},
                                         'messages': [{'content': [None, [], {'type': []}]}]}, False, 'anthropic', provider_tools_supported=False)

    def test_native_search_result_without_declaration_is_rejected(self):
        body = {'messages': [{'role': 'assistant', 'content': [{'type': 'tool_search_tool_result'}]}]}
        for guarded, supported in ((False, False), (True, True)):
            with self.subTest(guarded=guarded, supported=supported), self.assertRaisesRegex(ValueError, 'tool_search_tool_result'):
                free_only.filter_provider_tools(body, guarded, 'anthropic', provider_tools_supported=supported)

    def test_remote_mcp_servers_are_removed(self):
        body = {'mcp_servers': [{'type': 'url', 'name': 'x', 'url': 'https://example.invalid'}], 'tools': [{'type': 'mcp_toolset', 'mcp_server_name': 'x'}, {'name': 'Read'}]}
        self.assertEqual(free_only.filter_provider_tools(body, True, 'anthropic'), {'tools': [{'name': 'Read'}]})
        self.assertIn('mcp_servers', body)
        self.assertEqual(free_only.filter_provider_tools(body, False, 'anthropic'), body)

    def test_client_tool_may_share_a_name_with_a_provider_tool(self):
        client = {'name': 'web_search', 'input_schema': {}}
        body = {'tools': [{'type': 'web_search_20250305', 'name': 'web_search'}, client], 'tool_choice': {'type': 'tool', 'name': 'web_search'},
                'messages': [{'role': 'assistant', 'content': [{'type': 'tool_use', 'id': '1', 'name': 'web_search', 'input': {}}]}]}
        self.assertEqual(free_only.filter_provider_tools(body, True, 'anthropic')['tools'], [client])

    def test_nameless_noncustom_tool_is_removed(self):
        body = {'tools': [{'type': 'function', 'parameters': {'type': 'object'}}]}
        filtered = free_only.filter_provider_tools(body, True, 'anthropic')
        self.assertNotIn('tools', filtered)

    def test_any_choice_and_malformed_values(self):
        with self.assertRaisesRegex(ValueError, 'tool_choice'):
            free_only.filter_provider_tools({'tools': [{'type': 'web_search_20250305'}], 'tool_choice': {'type': 'any'}}, True, 'anthropic')
        filtered = free_only.filter_provider_tools({'tools': [{'type': 'web_search_20250305'}], 'tool_choice': {'type': 'auto'}}, True, 'anthropic')
        self.assertNotIn('tools', filtered)
        self.assertNotIn('tool_choice', filtered)
        free_only.filter_provider_tools({'tools': [None, []], 'tool_choice': {'type': 'tool', 'name': []}}, True, 'anthropic')


class SendFilterTests(unittest.TestCase):
    def test_kilo_switch_positions_and_paid_openai_chat_filter_at_send_boundary(self):
        class Reply:
            headers = {'Content-Type': 'application/json'}
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self): return json.dumps({'model': 'm', 'choices': [{'message': {'content': 'ok'}, 'finish_reason': 'stop'}]}).encode()

        calls = []
        def capture(provider, origin, request, timeout):
            payload = json.loads(request.data)
            calls.append((provider, payload))
            return Reply()
        class Handler:
            reply = lambda *args: None

        tools = [{'type': 'web_search_20250305', 'name': 'web_search'}, {'name': 'Read', 'input_schema': {'type': 'object'}}]
        cfg = {'free_only': {'kilo': True, 'nvidia': False}, 'kilo_free': {'checked': time.time(), 'models': ['m']}}
        with patch.object(r, 'api_target', return_value=('https://example.invalid', 'key')), \
             patch.object(r, 'api_open', side_effect=capture), \
             patch.object(r, 'ledger', return_value=type('Ledger', (), {'cooldown': lambda *a: None, 'start': lambda *a: None, 'finish': lambda *a: None})()), \
             patch.object(r, 'free_block', return_value=''), patch.object(r, 'free_row', return_value={'models': []}), patch.object(r, 'refreshed_free_row', return_value={'models': []}):
            r.Handler._send(Handler(), 'kilo', 'm', {'messages': [], 'tools': tools}, None, [], False, cfg)
            cfg['free_only']['kilo'] = False
            r.Handler._send(Handler(), 'kilo', 'm', {'messages': [], 'tools': tools}, None, [], False, cfg)
            r.Handler._send(Handler(), 'nvidia', 'm', {'messages': [], 'tools': tools}, None, [], False, cfg)
        self.assertEqual([x['name'] for x in calls[0][1]['tools']], ['Read'])
        self.assertEqual([x['name'] for x in calls[1][1]['tools']], ['Read'])
        self.assertEqual(len(calls), 3)
        self.assertEqual([x['function']['name'] for x in calls[2][1]['tools']], ['Read'])

    def test_provider_tool_history_without_declaration_rejects_before_upstream(self):
        class Handler:
            reply = lambda *args: None
        cfg = {'free_only': {'vaaya': True}, 'vaaya_free': {'checked': time.time(), 'models': ['m']}}
        body = {'messages': [{'role': 'assistant', 'content': [{'type': 'code_execution_tool_result'}]}]}
        with patch.object(r, 'api_target', return_value=('https://example.invalid', 'key')), patch.object(r, 'free_block', return_value=''), patch.object(r, 'api_open') as upstream:
            with self.assertRaises(r.ProviderRefusal):
                r.Handler._send(Handler(), 'vaaya', 'm', body, None, [], False, cfg)
            upstream.assert_not_called()

    def test_unguarded_kilo_rejects_provider_history_and_preserves_input(self):
        class Handler:
            reply = lambda *args: None
        cfg = {'free_only': {'kilo': False}, 'kilo_free': {'checked': time.time(), 'models': ['m']}}
        body = {'tools': [{'name': 'Read'}, {'type': 'web_search_20250305', 'name': 'web_search'}],
                'tool_choice': {'type': 'tool', 'name': 'web_search'},
                'messages': [{'role': 'assistant', 'content': [{'type': 'server_tool_use', 'name': 'web_search'}]}]}
        original = json.loads(json.dumps(body))
        with patch.object(r, 'api_target', return_value=('https://example.invalid', 'key')), patch.object(r, 'api_open') as upstream:
            with self.assertRaises(r.ProviderRefusal) as caught:
                r.Handler._send(Handler(), 'kilo', 'm', body, None, [], False, cfg)
            self.assertEqual(caught.exception.status, 400)
            self.assertIn('web_search', str(caught.exception.body))
            upstream.assert_not_called()
        self.assertEqual(body, original)

    def test_guarded_optional_declaration_is_filtered_and_any_requires_available_tool(self):
        class Reply:
            headers = {'Content-Type': 'application/json'}
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self): return json.dumps({'id': 'm', 'content': [], 'usage': {}}).encode()
        class Handler:
            reply = lambda *args: None
        calls = []
        def capture(provider, origin, request, timeout):
            calls.append(json.loads(request.data))
            return Reply()
        cfg = {'free_only': {'vaaya': True}, 'vaaya_free': {'checked': time.time(), 'models': ['m']}}
        with patch.object(r, 'api_target', return_value=('https://example.invalid', 'key')), patch.object(r, 'free_block', return_value=''), patch.object(r, 'api_open', side_effect=capture), patch.object(r, 'ledger', return_value=type('Ledger', (), {'cooldown': lambda *a: None, 'start': lambda *a: None, 'finish': lambda *a: None})()):
            r.Handler._send(Handler(), 'vaaya', 'm', {'tools': [{'type': 'web_search_20250305'}, {'name': 'Read'}], 'messages': [{'role': 'assistant', 'content': [{'type': 'tool_use', 'name': 'Read'}]}]}, None, [], False, cfg)
            self.assertEqual([x.get('name') for x in calls[0]['tools']], ['Read'])
            with self.assertRaises(r.ProviderRefusal):
                r.Handler._send(Handler(), 'vaaya', 'm', {'tools': [{'type': 'web_search_20250305'}], 'tool_choice': {'type': 'any'}}, None, [], False, cfg)
        with self.assertRaisesRegex(ValueError, 'web_search.*unavailable'):
            free_only.filter_provider_tools({'tool_choice': {'type': 'tool', 'name': 'web_search'}}, True, 'anthropic')

    def test_send_rejects_explicit_removed_tool_before_upstream(self):
        class Handler:
            reply = lambda *args: None
        cfg = {'free_only': {'vaaya': True}, 'vaaya_free': {'checked': time.time(), 'models': ['m']}}
        with patch.object(r, 'api_target', return_value=('https://example.invalid', 'key')), patch.object(r, 'free_block', return_value=''), patch.object(r, 'api_open') as upstream:
            with self.assertRaises(r.ProviderRefusal) as caught:
                r.Handler._send(Handler(), 'vaaya', 'm', {'tools': [{'type': 'web_search_20250305', 'name': 'web_search'}], 'tool_choice': {'type': 'tool', 'name': 'web_search'}}, None, [], False, cfg)
            self.assertIn('web_search', str(caught.exception.body))
            upstream.assert_not_called()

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

    def test_unguarded_anthropic_keeps_native_provider_tools(self):
        tools = [{'type': 'web_search_20250305', 'name': 'web_search'}]
        r.set_free_only('vaaya', False)
        self.assertEqual(self.send('vaaya', body={'tools': tools})[0], 200)
        self.assertEqual(self.requests[-1][2]['tools'], tools)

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
