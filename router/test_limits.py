import datetime
import email.utils
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import isolated_home
import limits
import router as r
from api_providers import API_PROVIDERS
from test_provider_requests import ProviderRequestTests

NOON = datetime.datetime(2027, 1, 1, 12, tzinfo=datetime.timezone.utc).timestamp()
MIDNIGHT = NOON + 12 * 3600


class LedgerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'limits.json'
        self.ledger = limits.Ledger(self.path)

    def rows(self, provider, now=NOON):
        return {x['label']: x for x in self.ledger.snapshot(provider, 'm', API_PROVIDERS[provider].limits, now)}

    def refused(self, headers=None, error=None, status=429, now=NOON, provider='vaaya'):
        return self.ledger.refused(provider, 'm', status, headers or {}, json.dumps({'error': error or {}}).encode(), API_PROVIDERS[provider].limits, now) - now

    def test_cooldown_sources(self):
        cases = [({'Retry-After': '30'}, None, 429, 30), ({'retry-after': email.utils.formatdate(NOON + 90, usegmt=True)}, None, 429, 90),
                 ({}, {'metadata': {'retry_after_seconds': 45}}, 429, 45), ({}, {'retry_after_seconds': 46}, 429, 46),
                 ({'X-RateLimit-Reset': str(int((NOON + 20) * 1000))}, None, 429, 20), ({'X-RateLimit-Reset': str(int(NOON + 25))}, None, 429, 25),
                 ({}, None, 429, 60), ({}, None, 503, 15), ({'Retry-After': '999999999'}, None, 429, 25 * 3600), ({'Retry-After': 'nonsense'}, None, 429, 60),
                 ({'Retry-After': '-5'}, None, 429, 60)]
        for headers, error, status, expected in cases:
            with self.subTest(headers=headers, error=error):
                self.assertAlmostEqual(self.refused(headers, error, status), expected, delta=1)
        self.assertAlmostEqual(self.refused(error={'code': 'free_daily_limit_exceeded'}, provider='munito'), 12 * 3600, delta=1)
        self.assertAlmostEqual(self.refused(error={'type': 'free_daily_limit'}), 6.5 * 3600, delta=1)

    def test_daily_refusal_corrects_the_count(self):
        self.ledger.finish('vaaya', 'm', {'input': 60000, 'output': 3000}, {}, NOON)
        used = lambda now=NOON: self.rows('vaaya', now)['Tokens per day']['used']
        message = "This request needs about 57,000 tokens plus room for the answer, and 54,511 of today's free tokens are left. A shorter request may still fit."
        self.assertAlmostEqual(self.refused({'Retry-After': '82692'}, {'code': 'free_daily_limit', 'message': message}), 82692, delta=1)
        self.assertEqual(used(), 145489)
        self.assertFalse(self.rows('vaaya')['Tokens per day']['counted'])
        self.assertIsNone(self.ledger.cooldown('vaaya', 'm', NOON), 'a shorter request may pass')
        self.ledger.finish('vaaya', 'other', {'input': 400, 'output': 11}, {}, NOON)
        self.assertEqual(used(), 145900)
        self.refused(error={'code': 'free_daily_limit'})
        self.assertEqual(used(), 200000)
        self.assertIsNotNone(self.ledger.cooldown('vaaya', 'm', NOON))
        self.assertEqual(used(NOON + 86400), 0)
        self.assertTrue(self.rows('vaaya', NOON + 86400)['Tokens per day']['counted'], 'the Router counts again after the reset')

    def test_a_reported_limit_without_use_stays_counted(self):
        self.ledger.report('orcarouter', 'm', [{'kind': 'requests', 'window': 'day', 'limit': 50, 'resetAt': NOON + 9}], NOON)
        row = self.rows('orcarouter')['Requests per day']
        self.assertEqual((row['source'], row['counted']), ('reported', True))

    def test_cooldown_ends(self):
        self.refused({'Retry-After': '30'})
        self.assertEqual(self.ledger.cooldown('vaaya', 'm', NOON + 29), NOON + 30)
        self.assertIsNone(self.ledger.cooldown('vaaya', 'm', NOON + 31))
        self.assertIsNone(self.ledger.cooldown('vaaya', 'other', NOON))

    def test_daily_reset_in_kolkata(self):
        day = datetime.datetime(2027, 1, 1, 18, 29, tzinfo=datetime.timezone.utc).timestamp()
        self.ledger.start('vaaya', 'm', day)
        self.ledger.finish('vaaya', 'm', {'input': 100, 'output': 5}, {}, day)
        self.assertEqual(self.rows('vaaya', day)['Tokens per day']['used'], 105)
        self.assertEqual(self.rows('vaaya', day)['Tokens per day']['resetAt'], day + 60)
        self.assertEqual(self.rows('vaaya', day + 120)['Tokens per day']['used'], 0)

    def test_cache_reads_count_for_munito(self):
        self.ledger.finish('munito', 'm', {'input': 1000, 'output': 10, 'cached': 900}, {}, NOON)
        rows = self.rows('munito')
        self.assertEqual((rows['Tokens per day']['used'], rows['Tokens per day']['limit'], rows['Tokens per day']['resetAt']), (1010, 1000000, MIDNIGHT))
        self.assertEqual((rows['Output tokens per minute']['used'], rows['Requests per minute']['limit']), (10, 2.5))

    def test_minute_window(self):
        for offset in (0, 30):
            self.ledger.start('openrouter', 'm', NOON + offset)
        self.assertEqual(self.rows('openrouter', NOON + 40)['Requests per minute']['used'], 2)
        self.assertEqual(self.rows('openrouter', NOON + 65)['Requests per minute']['used'], 1)
        self.assertEqual(self.rows('openrouter', NOON + 65)['Requests per day']['used'], 2)

    def test_hour_window_and_quota_reset(self):
        for offset in (-60, 60, 1900):
            self.ledger.start('kilo', 'm', NOON + offset)
        self.assertEqual((self.rows('kilo', NOON + 2000)['Requests per hour']['used'], self.rows('kilo', NOON + 3700)['Requests per hour']['used']), (2, 0))
        self.assertIsNone(self.ledger.quota_reset('kilo', NOON))
        self.ledger.quota_used_up('kilo', NOON + 2400)
        self.ledger.quota_used_up('kilo', NOON + 2500)
        self.assertEqual(self.ledger.quota_reset('kilo', NOON + 2500), (NOON + 3600, NOON + 6000))
        self.assertEqual(self.ledger.quota_reset('kilo', NOON + 3700), (None, NOON + 6000))
        self.assertIsNone(self.ledger.quota_reset('kilo', NOON + 6000))
        self.ledger.finish('kilo', 'm', {'input': 1, 'output': 1}, {}, NOON + 3800)
        self.assertIsNone(self.ledger.quota_reset('kilo', NOON + 3900))

    def test_live_limit_replaces_the_default(self):
        self.ledger.start('openrouter', 'm', NOON)
        self.assertEqual((self.rows('openrouter')['Requests per day']['limit'], self.rows('openrouter')['Requests per day']['source']), (50, 'documented'))
        self.ledger.report('openrouter', '*', [{'kind': 'requests', 'window': 'day', 'limit': 1000, 'used': 12, 'resetAt': MIDNIGHT}], NOON)
        row = self.rows('openrouter')['Requests per day']
        self.assertEqual((row['limit'], row['used'], row['source']), (1000, 12, 'reported'))
        self.ledger.start('openrouter', 'm', NOON + 1)
        self.assertEqual(self.rows('openrouter', NOON + 2)['Requests per day']['used'], 13)
        self.assertEqual(self.rows('openrouter', MIDNIGHT + 1)['Requests per day']['used'], 0)

    def test_munito_headers(self):
        headers = {'x-ratelimit-limit-output-tokens': '2000', 'x-ratelimit-remaining-output-tokens': '500', 'x-ratelimit-reset-output-tokens': '30'}
        self.ledger.finish('munito', 'm', {'input': 1, 'output': 1}, headers, NOON)
        row = self.rows('munito')['Output tokens per minute']
        self.assertEqual((row['used'], row['source'], row['limit']), (1500, 'reported', 2000))

    def test_unknown_limits_have_no_rows(self):
        self.ledger.start('nvidia', 'm', NOON)
        self.assertEqual(self.rows('nvidia'), {})

    def test_parallel_requests_are_all_counted(self):
        threads = [threading.Thread(target=self.ledger.start, args=('openrouter', 'm', NOON)) for _ in range(20)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(self.rows('openrouter')['Requests per day']['used'], 20)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_broken_limits_file_starts_empty(self):
        for text in ('{', '[]', '{"vaaya":3}', '{"vaaya":{"m":{"days":4,"minute":"x"}}}'):
            self.path.write_text(text)
            self.assertEqual(self.rows('vaaya')['Tokens per day']['used'], 0)
            self.ledger.start('vaaya', 'm', NOON)
            self.assertEqual(self.rows('vaaya')['Requests per minute']['used'], 1)

    def test_old_days_are_removed(self):
        for day in range(6):
            self.ledger.start('openrouter', 'm', NOON + day * 86400)
        self.assertLessEqual(len(json.loads(self.path.read_text())['openrouter']['m']['buckets']), 3)


class GatewayTests(ProviderRequestTests):
    def test_cooldown_answers_429_without_upstream_call(self):
        self.answers = [(429, {'error': {'message': 'slow'}}, {'Retry-After': '30'})]
        status, _ = self.send()
        self.assertEqual((status, self.headers.get('Retry-After')), (429, '30'))
        status, data = self.send()
        self.assertEqual((status, len(self.requests)), (429, 1))
        self.assertIn(int(self.headers['Retry-After']), (29, 30))
        self.assertIn('Vaaya', json.loads(data)['error']['message'])

    def two_accounts(self):
        items = [{'id': x, 'title': x, 'origin': r.API_PROVIDERS['vaaya'].endpoint} for x in ('a', 'b')]
        r.update_config(lambda c: c.update(provider_accounts={'vaaya': {'selected': 'a', 'items': items}}))

    def select(self, account):
        r.update_config(lambda c: c['provider_accounts']['vaaya'].update(selected=account))

    def test_each_account_has_its_own_limits(self):
        self.two_accounts()
        self.answers = [(429, {}, {'Retry-After': '30'})]
        self.assertEqual(self.send()[0], 429)
        self.select('b')
        self.assertEqual(self.send()[0], 200)
        service = next(x for x in r.usage_data()['services'] if x['name'] == 'Vaaya')
        self.assertIsNone(service['cooldown_until'])
        self.assertEqual(next(x['used'] for x in service['free_limits'] if x['label'] == 'Requests per minute'), 1)
        self.select('a')
        self.assertEqual((self.send()[0], len(self.requests)), (429, 2))

    def test_removed_account_and_provider_lose_their_limits(self):
        self.two_accounts()
        for account in ('a', 'b'):
            self.select(account)
            self.send()
        with patch.object(r.credentials, 'delete'):
            r.remove_provider_account('vaaya', 'a')
        self.assertEqual(list(json.loads((r.STATE / 'limits.json').read_text())), ['vaaya/b'])
        r.ledger().forget('vaaya')
        self.assertEqual(json.loads((r.STATE / 'limits.json').read_text()), {})

    def test_local_count_never_blocks(self):
        for _ in range(60):
            r.ledger().start('openrouter', 'm', time.time())
        self.assertEqual(self.send('openrouter')[0], 200)

    def test_counts_requests_and_tokens(self):
        r.update_config(lambda c: c.update(munito_model='m', munito_free={'checked': 0, 'models': ['m']}))
        self.send('munito')
        service = next(x for x in r.usage_data()['services'] if x['name'] == 'Munito AI')
        rows = {x['label']: x for x in service['free_limits']}
        self.assertEqual((rows['Requests per minute']['used'], rows['Tokens per day']['used']), (1, 30002))
        self.assertIsNone(service['cooldown_until'])

    def test_cap_and_context_are_separate(self):
        r.update_config(lambda c: c.update(munito_model='deepseek-ai/deepseek-v4.1-flash-1214', free_only={}))
        service = next(x for x in r.usage_data()['services'] if x['name'] == 'Munito AI')
        self.assertEqual((service['request_cap'], service['context']), (256000, 1048576))

    def test_context_from_the_catalog(self):
        self.catalog['/api/llm/v1/models'] = {'data': [{'id': 'm', 'context_length': 5000}, {'id': 'n', 'context_window': 'x'}]}
        r.api_models('vaaya')
        self.assertEqual(r.model_context('vaaya', 'm'), 5000)
        self.assertEqual(r.model_context('vaaya', 'n'), 0)

    def test_live_sources(self):
        self.catalog['/api/v1/key'] = {'data': {'free_model_daily_requests': {'used': 3, 'limit': 1000, 'remaining': 997}}}
        self.catalog['/api/free-package/public'] = {'data': {'models': [{'free_alias': 'x', 'tiers': [{'min_paid_usd': 0, 'rpm': 7, 'rpd': 70}]}]}}
        r.update_config(lambda c: c.update(openrouter_model='a', orcarouter_model='x', free_only={}))
        for provider in ('openrouter', 'orcarouter'):
            r.refresh_live_limits(provider)
        services = {x['name']: {y['label']: y for y in x['free_limits']} for x in r.usage_data()['services'] if x.get('free_limits')}
        self.assertEqual((services['OpenRouter']['Requests per day']['limit'], services['OpenRouter']['Requests per day']['used']), (1000, 3))
        self.assertEqual((services['OrcaRouter']['Requests per day']['limit'], services['OrcaRouter']['Requests per minute']['limit']), (70, 7))

    def test_broken_live_source_is_ignored(self):
        self.catalog['/api/v1/key'] = {'data': {'free_model_daily_requests': 'x'}}
        r.refresh_live_limits('openrouter')
        self.catalog['/api/v1/key'] = []
        r.refresh_live_limits('openrouter')


if __name__ == '__main__':
    unittest.main()
