import json
import time
import unittest
import urllib.error
from unittest.mock import patch

import isolated_home
import failover
import router as r
from test_provider_requests import KEY, ProviderRequestTests, STREAM

LIMIT = (429, {'error': {'message': 'first'}}, {'Retry-After': '30'})


class AffinityTests(unittest.TestCase):
    def test_expires_and_is_bounded(self):
        affinity = failover.Affinity()
        affinity.set('chat', ('a', 'm'), ('b', 'n'), 0)
        self.assertEqual(affinity.get('chat', ('a', 'm'), 3599), ('b', 'n'))
        self.assertEqual(affinity.get('chat', ('a', 'm'), 3599 + 3599), ('b', 'n'))
        self.assertIsNone(affinity.get('chat', ('a', 'm'), 3599 * 2 + 3602))
        for index in range(300):
            affinity.set(str(index), ('a', 'm'), ('b', 'n'), 10000)
        self.assertIsNone(affinity.get('0', ('a', 'm'), 10000))
        self.assertEqual(affinity.get('299', ('a', 'm'), 10000), ('b', 'n'))

    def test_candidates(self):
        chain = [['b', 'x'], ['a', 'm'], ['b', 'x'], ['c', 'y']]
        self.assertEqual(failover.candidates(chain, ('a', 'm')), [('b', 'x'), ('c', 'y')])


class FailoverTests(ProviderRequestTests):
    def setUp(self):
        super().setUp()
        patcher = patch.object(r, 'AFFINITY', failover.Affinity())
        patcher.start()
        self.addCleanup(patcher.stop)

    def chain(self, *routes, enabled=True):
        r.set_failover({'enabled': enabled, 'chain': [list(x) for x in routes]})

    def paths(self):
        return [x[0].split('/')[1:3] for x in self.requests]

    def test_off_by_default(self):
        self.assertEqual(r.failover_settings(r.config()), {'enabled': False, 'chain': []})
        self.chain(('nvidia', 'n'), enabled=False)
        self.answers = [LIMIT]
        self.assertEqual((self.send()[0], len(self.requests)), (429, 1))

    def test_429_and_503_before_the_answer_switch(self):
        self.chain(('nvidia', 'n'))
        for status in (429, 503):
            r.ledger().forget('vaaya')
            self.answers = [(status, {'error': {'message': 'x'}})]
            code, data = self.send(messages=[{'role': 'user', 'content': str(status)}])
            self.assertEqual((code, json.loads(data)['model']), (200, 'real'))
            self.assertEqual((self.headers['X-Router-Provider'], self.headers['X-Router-Model']), ('nvidia', 'n'))
        event = r.config()['activity'][0]
        self.assertEqual((event['service'], event['requested_model'], event['error']), ('NVIDIA NIM', 'n', False))

    def test_other_errors_do_not_switch(self):
        self.chain(('nvidia', 'n'))
        for status in (400, 401, 403, 404, 500, 502):
            self.answers = [(status, {'error': {'message': 'x'}})] * (2 if status == 404 else 1)
            self.assertEqual(self.send()[0], status)
        # A 404 also tries Chat Completions at the same service.
        self.assertEqual(len(self.requests), 7)
        self.assertNotIn('n', [x[2]['model'] for x in self.requests])
        with patch.object(r, 'api_open', side_effect=TimeoutError()) as opened:
            self.assertEqual(self.send()[0], 502)
        self.assertEqual(opened.call_count, 1)

    def test_another_account_returns_the_chat_to_its_model(self):
        items = [{'id': x, 'title': x, 'origin': r.API_PROVIDERS['vaaya'].endpoint} for x in ('a', 'b')]
        r.update_config(lambda c: c.update(provider_accounts={'vaaya': {'selected': 'a', 'items': items}}))
        self.chain(('nvidia', 'n'))
        self.answers = [LIMIT]
        self.send()
        self.assertEqual(self.headers['X-Router-Provider'], 'nvidia')
        r.update_config(lambda c: c['provider_accounts']['vaaya'].update(selected='b'))
        self.assertEqual(self.send()[0], 200)
        self.assertNotIn('X-Router-Provider', self.headers)

    def test_no_switch_after_the_first_byte(self):
        self.chain(('nvidia', 'n'))
        self.answers = [(200, STREAM[:60], {'Content-Type': 'text/event-stream'})]
        self.send(stream=True)
        self.assertEqual(len(self.requests), 1)
        self.assertTrue(r.config()['activity'][0]['error'])

    def test_keys_stay_with_their_service(self):
        self.chain(('nvidia', 'n'))
        self.answers = [LIMIT]
        with patch.object(r, 'api_target', side_effect=lambda p, c: (r.api_origin(p, c), 'key-' + p)):
            self.send()
        self.assertEqual([x[1]['Authorization'] for x in self.requests], ['Bearer key-vaaya', 'Bearer key-nvidia'])

    def test_free_origin_never_falls_back_to_paid(self):
        zero = {'prompt': '0', 'completion': '0'}
        self.catalog['/api/llm/v1/models'] = {'data': [{'id': 'm', 'pricing': zero}]}
        self.catalog['/api/v1/models'] = {'data': [{'id': 'free', 'pricing': zero}, {'id': 'paid', 'pricing': {'prompt': '1', 'completion': '1'}}]}
        r.update_config(lambda c: c.update(free_only={'nvidia': False}))
        self.chain(('kimi', 'k'), ('nvidia', 'n'), ('openrouter', 'paid'), ('openrouter', 'free'))
        self.answers = [LIMIT]
        self.assertEqual(self.send()[0], 200)
        self.assertEqual([x[2]['model'] for x in self.requests], ['m', 'free'])

    def test_chat_stays_with_the_new_provider(self):
        self.chain(('nvidia', 'n'))
        self.answers = [LIMIT]
        first = [{'role': 'user', 'content': 'hi'}]
        self.send(messages=first)
        r.ledger().forget('vaaya')
        self.send(messages=first + [{'role': 'assistant', 'content': 'a'}, {'role': 'user', 'content': 'b'}])
        self.assertEqual(self.requests[-1][2]['model'], 'n')
        self.send(messages=[{'role': 'user', 'content': 'new chat'}])
        self.assertEqual(self.requests[-1][2]['model'], 'm')

    def test_cooldown_switches_without_a_call(self):
        self.chain(('nvidia', 'n'))
        self.answers = [LIMIT]
        self.send()
        self.send(messages=[{'role': 'user', 'content': 'other chat'}])
        self.assertEqual([x[2]['model'] for x in self.requests], ['m', 'n', 'n'])

    def test_all_exhausted_returns_the_first_429(self):
        self.chain(('nvidia', 'n'), ('tokenrouter', 't'))
        self.answers = [LIMIT, (429, {'error': {'message': 'second'}}), (401, {'error': {'message': 'third'}})]
        status, data = self.send()
        self.assertEqual((status, json.loads(data)['error']['message'], self.headers['Retry-After']), (429, 'Vaaya: first. Try again in 30 seconds.', '30'))
        self.assertEqual(len(self.requests), 3)

    def test_hidden_and_missing_services_are_skipped(self):
        r.update_config(lambda c: c.update(visibility={'hidden_providers': ['tokenrouter'], 'hidden_models': ['nvidia:n']}))
        self.chain(('nvidia', 'n'), ('tokenrouter', 't'), ('kimi', 'k'), ('munito', 'x'))
        self.answers = [LIMIT]
        with patch.object(r, 'has_key', side_effect=lambda provider='': provider != 'kimi'):
            self.assertEqual(self.send()[0], 200)
        self.assertEqual([x[2]['model'] for x in self.requests], ['m', 'x'])

    def test_too_large_fallback_is_skipped(self):
        self.chain(('vaaya', 'm'), ('openrouter', 'o'))
        self.answers = [LIMIT]
        status, _ = self.send('nvidia', messages=[{'role': 'user', 'content': 'x' * 600000}])
        self.assertEqual((status, self.requests[-1][2]['model']), (200, 'o'))

    def test_effort_is_dropped_if_unknown(self):
        self.chain(('nvidia', 'other'))
        self.answers = [LIMIT]
        self.send('munito', 'deepseek-ai/deepseek-v4.1-flash-1214', router_effort='max')
        self.assertNotIn('reasoning_effort', self.requests[-1][2])

    def test_deepseek_can_use_failover(self):
        self.chain(('nvidia', 'n'))
        self.answers = [LIMIT]
        self.assertEqual(self.send('kimi')[0], 200)

    def test_invalid_settings_are_rejected(self):
        for value in ({}, {'enabled': 1, 'chain': []}, {'enabled': True, 'chain': [['claude', 'x']]}, {'enabled': True, 'chain': [['kimi']]},
                      {'enabled': True, 'chain': [['kimi', 'a b']]}, {'enabled': True, 'chain': [['kimi', f'm{i}'] for i in range(11)]}):
            with self.assertRaises(ValueError):
                r.set_failover(value)


class AccountSwitchTests(ProviderRequestTests):
    def setUp(self):
        super().setUp()
        self.keys = {'a': 'key-a', 'b': 'key-b', 'c': 'key-c'}
        items = [{'id': x, 'title': 'Abo ' + x, 'origin': r.API_PROVIDERS['vaaya'].endpoint} for x in 'abc']
        r.update_config(lambda c: c.update(provider_accounts={'vaaya': {'selected': 'a', 'items': items}}))
        for patcher in (patch.object(r, 'AFFINITY', failover.Affinity()),
                        patch.object(r, 'api_target', side_effect=lambda provider, c: (r.api_origin(provider, c), self.keys.get((r.provider_account(provider, c) or {}).get('id'), KEY)))):
            patcher.start()
            self.addCleanup(patcher.stop)
        r.set_account_switch('vaaya', True)

    def used(self):
        return [x[1]['Authorization'][-1] for x in self.requests]

    def test_off_by_default_and_listed(self):
        r.set_account_switch('vaaya', False)
        self.answers = [LIMIT]
        self.assertEqual((self.send('vaaya', 'paid')[0], self.used()), (429, ['a']))
        self.assertEqual({x['id']: x['account_switch'] for x in r.list_providers()}['vaaya'], False)
        with self.assertRaises(ValueError):
            r.set_account_switch('unknown', True)

    def test_switches_on_a_limit_and_keeps_the_chat_there(self):
        self.answers = [LIMIT]
        self.assertEqual(self.send('vaaya', 'paid')[0], 200)
        self.assertEqual(self.headers['X-Router-Account'], 'Abo b')
        r.ledger().forget('vaaya')
        self.assertEqual(self.send('vaaya', 'paid')[0], 200)
        self.assertEqual(self.used(), ['a', 'b', 'b'])
        self.send('vaaya', 'paid', messages=[{'role': 'user', 'content': 'new chat'}])
        self.assertEqual(self.used()[-1], 'a')
        self.assertNotIn('X-Router-Account', self.headers)
        self.assertEqual(r.config()['provider_accounts']['vaaya']['selected'], 'a')

    def test_free_use_switches_too(self):
        r.update_config(lambda c: c.update(free_only={}))
        self.answers = [LIMIT]
        self.assertEqual((self.send('vaaya', 'm')[0], self.used()), (200, ['a', 'b']))
        self.assertEqual((self.send('vaaya', 'paid')[0], self.used()), (403, ['a', 'b']))

    def test_free_only_checks_each_account(self):
        items = [{'id': x, 'title': x, 'origin': r.API_PROVIDERS['munito'].endpoint} for x in 'abc']
        r.update_config(lambda c: c.update(free_only={}, provider_accounts={'munito': {'selected': 'a', 'items': items}}, unfunded={'munito': ['a', 'c']}))
        r.set_account_switch('munito', True)
        self.answers = [LIMIT]
        self.assertEqual((self.send('munito')[0], self.used()), (200, ['a', 'c']))

    def test_free_fallback_uses_its_next_account(self):
        r.update_config(lambda c: c.update(free_only={}, openrouter_free={'checked': time.time(), 'models': ['o']}))
        r.set_failover({'enabled': True, 'chain': [['vaaya', 'm']]})
        self.answers = [LIMIT, LIMIT]
        self.assertEqual(self.send('openrouter', 'o')[0], 200)
        self.assertEqual(self.used()[1:], ['a', 'b'])

    def test_other_errors_stay_on_the_selected_account(self):
        for status in (400, 401, 403, 500, 503):
            r.ledger().forget('vaaya')
            self.requests.clear()
            self.answers = [(status, {'error': {'message': 'x'}})]
            self.assertEqual((self.send('vaaya', 'paid')[0], self.used()), (status, ['a']))

    def test_broken_account_is_skipped_and_the_shortest_wait_is_reported(self):
        self.answers = [(429, {}, {'Retry-After': '300'}), (401, {}), (429, {}, {'Retry-After': '30'})]
        self.assertEqual((self.send('vaaya', 'paid')[0], self.used()), (429, ['a', 'b', 'c']))
        self.assertIn(int(self.headers['Retry-After']), (29, 30))

    def paid(self, *ids):
        items = [{'id': x, 'title': 'Key ' + x, 'origin': r.API_PROVIDERS['deepseek'].endpoint} for x in ids]
        r.update_config(lambda c: (c.update(deepseek_key=KEY), c['provider_accounts'].update(deepseek={'items': items})))
        r.set_account_switch('deepseek', True)

    def test_deepseek_switches_at_a_limit_and_with_an_empty_balance(self):
        self.paid('a', 'b')
        for status in (402, 429):
            with self.subTest(status=status):
                self.requests.clear()
                self.answers = [(status, {}), (status, {})]
                chat = [{'role': 'user', 'content': str(status)}]
                self.assertEqual((self.send('deepseek', messages=chat)[0], self.used()), (200, [KEY[-1], 'a', 'b']))
                self.assertEqual(self.headers['X-Router-Account'], 'Key b')
                self.send('deepseek', messages=chat)
                self.assertEqual(self.used()[-1], 'b')
        self.requests.clear()
        self.answers = [(401, {})]
        self.assertEqual((self.send('deepseek', messages=[{'role': 'user', 'content': 'x'}])[0], len(self.requests)), (401, 1))
        self.answers = [(402, {'error': {'message': 'Insufficient Balance'}})] * 3
        status, data = self.send('deepseek', messages=[{'role': 'user', 'content': 'y'}])
        self.assertEqual((status, json.loads(data)['error']['message']), (402, 'Insufficient Balance'))

    def test_deepseek_switches_back_to_its_first_key(self):
        self.paid('a')
        r.select_provider_account('deepseek', 'a')
        r.rename_provider_account('deepseek', 'main', {'title': 'Private'})
        self.answers = [(429, {})]
        self.assertEqual((self.send('deepseek')[0], self.used()), (200, ['a', KEY[-1]]))
        self.assertEqual(self.headers['X-Router-Account'], 'Private')

    def test_deepseek_accounts_can_be_selected_and_removed(self):
        self.paid('a')
        accounts = lambda: next(x for x in r.list_providers() if x['id'] == 'deepseek')['accounts']
        self.assertEqual(accounts(), {'selected': 'main', 'items': [{'id': 'main', 'title': 'Default'}, {'id': 'a', 'title': 'Key a'}]})
        r.select_provider_account('deepseek', 'a')
        self.send('deepseek')
        self.assertEqual(self.used()[-1], 'a')
        r.select_provider_account('deepseek', 'main')
        self.send('deepseek', messages=[{'role': 'user', 'content': 'new'}])
        self.assertEqual(self.used()[-1], KEY[-1])
        r.remove_key('deepseek')
        self.assertEqual(accounts(), {'selected': 'a', 'items': [{'id': 'a', 'title': 'Key a'}]})

    def test_overload_on_several_accounts_shares_one_time_limit(self):
        begun = []
        build = r.Retries
        with patch.object(r, 'Retries', side_effect=lambda delays, begin=None: begun.append(begin) or build(delays, begin)):
            self.answers = [LIMIT]
            self.send('vaaya', 'paid')
        self.assertEqual(len(begun), 2)
        self.assertTrue(begun[0] and begun[0] == begun[1])

    def test_accounts_come_before_another_company(self):
        r.set_failover({'enabled': True, 'chain': [['nvidia', 'n']]})
        self.answers = [LIMIT]
        self.send('vaaya', 'paid')
        self.assertNotIn('X-Router-Provider', self.headers)
        self.answers = [LIMIT, LIMIT]
        self.assertEqual(self.send('vaaya', 'paid')[0], 200)
        self.assertEqual(self.headers['X-Router-Provider'], 'nvidia')
        self.assertNotIn('X-Router-Account', self.headers)


if __name__ == '__main__':
    unittest.main()
