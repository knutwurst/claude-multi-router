import datetime
import json
import tempfile
import unittest
import zoneinfo
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import isolated_home
import router as r


class AccountTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name).resolve() / 'state'
        stack = patch.multiple(r, STATE=self.state, CONFIG=self.state / 'config.json')
        stack.start()
        self.addCleanup(stack.stop)
        r.update_config(lambda c: c.update(gateway_token='t'))
        self.status = {'email': 'a@example.com', 'plan': 'team', 'workspace': 'Example'}, [{'label': '5-hour limit', 'usedPercent': 10, 'resetAt': 4102444800}]

    def add(self, provider='codex', code=0):
        with patch.object(r, 'codex_binary', return_value='/codex'), patch.object(r, 'claude_binary', return_value='/claude'), \
             patch.object(r.subprocess, 'run', return_value=SimpleNamespace(returncode=code)) as run, \
             patch.object(r, '_account_status', return_value=self.status):
            return r.add_account(provider), run

    def limits(self, name):
        return next(x for x in r.usage_data()['services'] if x['name'] == name)['limits']

    def test_default_uses_the_existing_login(self):
        self.assertEqual(r.accounts('codex'), {'selected': 'default', 'items': [{'id': 'default'}]})
        self.assertNotIn('CODEX_HOME', r._codex_env())

    def test_new_account_gets_its_own_home_and_is_selected(self):
        data, run = self.add()
        account = data['accounts']['codex']['selected']
        self.assertNotEqual(account, 'default')
        self.assertEqual(run.call_args.args[0], ['/codex', 'login'])
        home = str(self.state / 'accounts/codex' / account)
        self.assertEqual(run.call_args.kwargs['env']['CODEX_HOME'], home)
        self.assertEqual(r._codex_env()['CODEX_HOME'], home)
        self.assertNotIn('CODEX_HOME', r._codex_env('default'))
        self.assertEqual(data['accounts']['codex']['items'][1]['title'], 'Team · Example · a@example.com')
        self.assertEqual(self.limits('Codex')[0]['usedPercent'], 10)

    def test_claude_account_does_not_move_the_plugin_profile(self):
        data, _ = self.add('claude')
        account = data['accounts']['claude']['selected']
        self.assertTrue(r._claude_env()['CLAUDE_CONFIG_DIR'].endswith(account))
        self.assertNotIn('CLAUDE_CONFIG_DIR', r._claude_env('default'))

    def test_failed_login_leaves_nothing_behind(self):
        with self.assertRaisesRegex(ValueError, 'Sign-in'):
            self.add(code=1)
        self.assertEqual(list((self.state / 'accounts/codex').iterdir()), [])
        self.assertEqual(r.accounts('codex')['selected'], 'default')

    def test_select_and_remove(self):
        account = self.add()[0]['accounts']['codex']['selected']
        with patch.object(r, '_account_status', return_value=self.status), patch.object(r, 'codex_binary', return_value='/codex'), \
             patch.object(r.subprocess, 'run'):
            r.select_account('codex', 'default')
            self.assertEqual(r.accounts('codex')['selected'], 'default')
            with self.assertRaises(ValueError):
                r.select_account('codex', 'missing')
            with self.assertRaises(ValueError):
                r.remove_account('codex', 'default')
            r.select_account('codex', account)
            r.remove_account('codex', account)
        self.assertEqual(r.accounts('codex')['selected'], 'default')
        self.assertFalse((self.state / 'accounts/codex' / account).exists())

    def test_new_account_falls_back_to_the_known_models(self):
        home = Path(isolated_home.HOME) / '.codex'
        home.mkdir(exist_ok=True)
        cache = home / 'models_cache.json'
        cache.write_text(json.dumps({'models': [{'slug': 'x', 'visibility': 'list'}]}))
        self.addCleanup(cache.unlink)
        self.add()
        self.assertEqual(r.hybrid_models()['models'], ['x'])

    def test_failed_refresh_keeps_the_last_limits(self):
        self.add()
        with patch.object(r, '_account_status', side_effect=ValueError('offline')):
            r.refresh_limits()
        self.assertEqual(self.limits('Codex')[0]['usedPercent'], 10)


class LimitTests(unittest.TestCase):
    def test_codex_windows(self):
        limits = r._codex_limits({'rateLimits': {
            'primary': {'usedPercent': 100, 'windowDurationMins': 300, 'resetsAt': 5},
            'secondary': {'usedPercent': 31, 'windowDurationMins': 10080, 'resetsAt': 6}}})
        self.assertEqual([(x['label'], x['usedPercent'], x['resetAt']) for x in limits], [('5-hour limit', 100, 5), ('7-day limit', 31, 6)])
        self.assertEqual(r._codex_limits(None), [])
        self.assertEqual(r._codex_limits({'rateLimits': {'primary': None}}), [])

    def test_claude_usage_text(self):
        zone = zoneinfo.ZoneInfo('Europe/Berlin')
        now = datetime.datetime(2026, 12, 30, 14, 0, tzinfo=zone)
        text = ('Current session: 35% used · 4h 22m of 5h · resets Dec 30 at 3:20pm (Europe/Berlin)\n'
                'Current week (all models): 87% used · day 6 of 7 · resets Jan 2 at 5pm (Europe/Berlin)\n')
        limits = r._claude_limits(text, now)
        self.assertEqual([(x['label'], x['usedPercent']) for x in limits], [('5-hour limit', 35.0), ('7-day limit', 87.0)])
        self.assertEqual(limits[0]['resetAt'], datetime.datetime(2026, 12, 30, 15, 20, tzinfo=zone).timestamp())
        self.assertEqual(limits[1]['resetAt'], datetime.datetime(2027, 1, 2, 17, 0, tzinfo=zone).timestamp())
        # Claude Code adds the year once the reset is in another year.
        text = ('Current session: 30% used · 1h 47m of 5h · resets Jan 1, 2027 at 2:40am (Europe/Berlin)\n'
                'Current week (all models): 5% used · day 1 of 7 · resets Jan 7, 2027 at 5pm (Europe/Berlin)\n')
        limits = r._claude_limits(text, datetime.datetime(2026, 12, 31, 23, 30, tzinfo=zone))
        self.assertEqual([x['resetAt'] for x in limits], [datetime.datetime(2027, 1, 1, 2, 40, tzinfo=zone).timestamp(), datetime.datetime(2027, 1, 7, 17, 0, tzinfo=zone).timestamp()])
        self.assertFalse(any('resetUnknown' in x for x in limits))
        self.assertTrue(r._claude_limits('Current session: 0% used', now)[0]['resetUnknown'])
        self.assertEqual(r._claude_limits('No data', now), [])


class WorkerLimitTests(unittest.TestCase):
    def test_limit_follows_the_enabled_pool_accounts(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'pool.json'
            with patch.object(r, 'POOL_CONFIG', path):
                self.assertEqual(r.worker_limit(), 2)
                path.write_text(json.dumps({'accounts': [{'enabled': True}] * 13 + [{'enabled': False}]}))
                self.assertEqual(r.worker_limit(), 13)
                path.write_text(json.dumps({'accounts': [{'enabled': True}] * 40}))
                self.assertEqual(r.worker_limit(), r.MAX_WORKERS)


if __name__ == '__main__':
    unittest.main()
