import json
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import isolated_home
import router as r


class PoolLimitTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.pool_root = self.root / 'pool'
        self.pool_root.mkdir()
        for name, value in [('STATE', self.root), ('CONFIG', self.root / 'config.json'), ('POOL_ROOT', self.pool_root), ('POOL_CONFIG', self.pool_root / 'pool.json')]:
            override = patch.object(r, name, value)
            override.start()
            self.addCleanup(override.stop)
        self.write_pool([{'enabled': True}, {'enabled': True}, {'enabled': False}])
        account_patch = patch.object(r, '_account_status', side_effect=lambda provider, account: ({}, []))
        account_patch.start()
        self.addCleanup(account_patch.stop)
        self.binary = self.root / 'codex-pool'
        self.binary.touch(mode=0o700)
        override = patch.object(r, 'pool_binary', return_value=str(self.binary))
        override.start()
        self.addCleanup(override.stop)
        self.now = 2_000_000_000
        override = patch.object(r.time, 'time', return_value=self.now)
        override.start()
        self.addCleanup(override.stop)

    def test_usage_reports_a_missing_pool_command(self):
        self.assertIs(r.usage_data()['pool_installed'], True)
        with patch.object(r, 'pool_binary', side_effect=ValueError('missing')):
            self.assertIs(r.usage_data()['pool_installed'], False)

    def test_other_services_work_without_the_pool_command(self):
        with patch.object(r, 'pool_binary', side_effect=ValueError('missing')), \
                patch.object(r, 'codex_ready'), patch.object(r, 'hybrid_models', return_value={'models': ['gpt-6-luna']}):
            found, _ = r._discover_models(('deepseek', 'claude'))
            data = r.refresh_limits(manual=True)
        self.assertEqual(found['codex'], ['gpt-6-luna'])
        self.assertEqual(found['pool'], [])
        self.assertEqual(found['pool-only'], [])
        self.assertIsNone(data['pool_limits'])

    def write_pool(self, accounts, **extra):
        self.pool_root.joinpath('pool.json').write_text(json.dumps({'startOnMain': False, 'accounts': accounts, **extra}))

    def result(self, accounts):
        return {'version': 1, 'generatedAt': self.now, 'accounts': accounts}

    def account(self, *windows, state='ready', label='secret-label', plan='secret-plan'):
        return {'label': label, 'plan': plan, 'state': state, 'windows': list(windows)}

    def window(self, minutes, used, reset=None):
        return {'minutes': minutes, 'usedPercent': used, 'resetsAt': reset}

    def run_pool(self, result=None, error=None):
        def run(command, **kwargs):
            self.assertEqual(command, [str(self.binary), 'status', '--json'])
            self.assertEqual(kwargs['timeout'], 60)
            if error: raise error
            return subprocess.CompletedProcess(command, 0, json.dumps(result), '')
        return patch.object(r.subprocess, 'run', side_effect=run)

    def test_aggregates_mixed_windows_and_staggered_resets(self):
        payload = self.result([
            self.account(self.window(1440, 60, self.now + 600), self.window(10080, 80, self.now + 900)),
            self.account(self.window(1440, 100, self.now + 300), self.window(43200, 40, self.now + 1200)),
        ])
        with self.run_pool(payload): data = r.refresh_limits(manual=True)
        groups = data['pool_limits']['groups']
        self.assertEqual([(x['label'], x['usedPercent'], x['accounts'], x['nextReset']) for x in groups], [
            ('24-hour limit', 80, 2, self.now + 300), ('30-day limit', 40, 1, self.now + 1200), ('7-day limit', 80, 1, self.now + 900)])

    def test_counts_only_enabled_workers_and_drops_bad_states_from_groups(self):
        payload = self.result([self.account(self.window(60, 10), state='ready'), self.account(state='signedOut'), self.account(state='error')])
        self.write_pool([{'enabled': True}, {'enabled': True}, {'enabled': True}, {'enabled': False}])
        with self.run_pool(payload): data = r.refresh_limits(manual=True)
        self.assertEqual(data['pool_limits']['workers'], 3)
        self.assertEqual(data['pool_limits']['groups'][0]['accounts'], 1)

    def test_clamps_percent_and_excludes_passed_resets(self):
        payload = self.result([self.account(self.window(60, 130, self.now + 1), self.window(1440, 100, self.now - 1), state='limited')])
        with self.run_pool(payload): data = r.refresh_limits(manual=True)
        self.assertEqual(data['pool_limits']['groups'][0]['usedPercent'], 100)

    def test_failure_does_not_replace_data_and_attempt_is_throttled(self):
        old = {'checked': self.now - 10, 'workers': 1, 'windows': [{'minutes': 60, 'usedPercent': 20, 'resetsAt': None}]}
        r.update_config(lambda c: c.update(pool_limits=old))
        with self.run_pool(error=subprocess.TimeoutExpired(str(self.binary), 60)) as call: data = r.refresh_limits(manual=True)
        self.assertEqual(data['pool_limits']['groups'][0]['usedPercent'], 20)
        self.assertEqual(r.config()['pool_limits'], old)
        self.assertEqual(r.config()['pool_limits_attempt'], self.now)
        with self.run_pool(self.result([])) as call:
            r.refresh_limits()
            self.assertEqual(call.call_count, 0)
        with self.run_pool(self.result([])) as call:
            r.refresh_limits(manual=True)
            self.assertEqual(call.call_count, 1)

    def test_automatic_throttle_is_300_seconds_and_manual_bypasses(self):
        r.update_config(lambda c: c.update(pool_limits_attempt=self.now - 299))
        with self.run_pool(self.result([])) as call:
            r.refresh_limits()
            self.assertEqual(call.call_count, 0)
        with self.run_pool(self.result([])) as call:
            r.refresh_limits(manual=True)
            self.assertEqual(call.call_count, 1)

    def test_plain_text_and_malformed_payload_preserve_previous(self):
        old = {'checked': self.now, 'workers': 1, 'windows': []}
        r.update_config(lambda c: c.update(pool_limits=old))
        for stdout in ('old CLI output', json.dumps({'version': True, 'accounts': []}), json.dumps(self.result([self.account(self.window(True, 40))]))):
            proc = subprocess.CompletedProcess([str(self.binary)], 0, stdout, '')
            with patch.object(r.subprocess, 'run', return_value=proc): r.refresh_limits(manual=True)
            self.assertEqual(r.config()['pool_limits'], old)

    def test_start_on_main_true_is_not_queried(self):
        self.write_pool([{'enabled': True}], startOnMain=True)
        with patch.object(r.subprocess, 'run') as call:
            r.refresh_limits(manual=True)
        call.assert_not_called()

    def test_usage_stales_after_one_hour_and_never_exposes_labels_or_plans(self):
        payload = self.result([self.account(self.window(60, 25, self.now + 3600))])
        with self.run_pool(payload): r.refresh_limits(manual=True)
        stored = r.config()['pool_limits']
        self.assertNotIn('label', json.dumps(stored))
        self.assertNotIn('plan', json.dumps(stored))
        self.assertEqual(r.usage_data()['pool_limits']['groups'][0]['usedPercent'], 25)
        with patch.object(r.time, 'time', return_value=self.now + 3601): self.assertIsNone(r.usage_data()['pool_limits'])

    def test_reset_account_changes_and_usage_counting_preserve_pool_limits(self):
        value = {'checked': self.now, 'workers': 2, 'windows': []}
        r.update_config(lambda c: c.update(pool_limits=value))
        r.reset_usage()
        r._store_account('codex', 'default', {}, [], select=True)
        r._record_usage('Codex')
        self.assertEqual(r.config()['pool_limits'], value)

    def test_pool_throttle_allows_attempt_at_300_seconds_after_failure(self):
        r.update_config(lambda c: c.update(pool_limits_attempt=self.now))
        with patch.object(r.time, 'time', return_value=self.now + 299), self.run_pool(self.result([])) as call:
            r.refresh_limits()
            self.assertEqual(call.call_count, 0)
        with patch.object(r.time, 'time', return_value=self.now + 300), self.run_pool(self.result([])) as call:
            r.refresh_limits()
            self.assertEqual(call.call_count, 1)


if __name__ == '__main__': unittest.main()
