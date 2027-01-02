import io
import json
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import isolated_home
import router as r


def gateway_id(provider, actual):
    digest = hashlib.sha256((provider + ':' + actual).encode()).hexdigest()[:20]
    return f'router-{digest}/claude-sonnet-4-6'


class UnifiedCatalogTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / 'state-root'
        self.state = self.root / 'RouterState'
        self.state.mkdir(parents=True)
        self.config = self.state / 'config.json'
        self.config.write_text(json.dumps({'gateway_token': 'token', 'deepseek_key': 'test', 'settings': {'port': r.PORT}}))
        p = patch.multiple(r, DESKTOP_DIR=self.root/'desktop',GATEWAY_DIR=self.root/'gateway', STATE=self.state, CONFIG=self.config)
        p.start()
        self.addCleanup(p.stop)
        for path in r.profile_files()[:3]:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('{}')

    def handler(self, path, body=None, command='POST'):
        handler = object.__new__(r.Handler)
        raw = json.dumps(body or {}).encode()
        handler.headers = {'Authorization': 'Bearer token', 'Content-Length': str(len(raw))}
        handler.path = path
        handler.command = command
        handler.server = type('Server', (), {'token': 'token'})()
        handler.rfile = io.BytesIO(raw)
        handler.wfile = io.BytesIO()
        handler.replies = []
        handler.reply = lambda status, data, mime='application/json', headers=None: handler.replies.append((status, data, mime, headers))
        return handler

    def test_activation_catalog_labels_routes_and_availability(self):
        r.update_config(lambda c:c.update(all_routes={'pool:pool-live':['pool','pool-live'],'pool:gone':['pool','gone']}))
        with patch.object(r, 'api_models', return_value=['deepseek-live']), \
             patch.object(r, 'has_key', side_effect=lambda provider='deepseek': provider == 'deepseek'), \
             patch.object(r, 'hybrid_models', return_value={'models': ['codex-live'], 'selected': 'codex-live'}), \
             patch.object(r, 'pool_models', return_value=['pool-live']), \
             patch.object(r, 'codex_ready', return_value='/codex'), \
             patch.object(r, 'pool_ready', return_value='/pool'), \
             patch.object(r, 'claude_ready', return_value='pro'), \
             patch.object(r, '_claude_cached_models', return_value=['claude-haiku-4-5','claude-sonnet-4-6','claude-opus-4-6']), \
             patch('urllib.request.urlopen') as urlopen:
            urlopen.return_value.read.return_value = b'OK'
            r.switch('all')
        profile = r.read(self.root / 'gateway/configLibrary' / (r.ROUTER_PROFILE_ID + '.json'))
        names = [x['name'] for x in profile['inferenceModels']]
        deepseek_id = gateway_id('deepseek', 'deepseek-live')
        codex_id = gateway_id('codex', 'codex-live')
        pool_id = gateway_id('pool', 'pool-live')
        self.assertEqual(names, [deepseek_id, codex_id, pool_id, 'claude-opus-4-6', 'claude-sonnet-4-6', 'claude-haiku-4-5'])
        saved = json.loads(self.config.read_text())
        self.assertNotIn('pool:pool-live', saved['all_models'])
        self.assertNotIn('pool:gone', saved['all_routes'])
        self.assertEqual(saved['all_routes']['pool:pool-live'], ['pool','pool-live'])
        self.assertEqual(saved['all_routes'][pool_id], ['pool', 'pool-live'])
        self.assertEqual(saved['all_routes']['claude-sonnet-4-6'], ['claude', 'claude-sonnet-4-6'])
        self.assertEqual(saved['all_labels'][pool_id], 'Codex with Pool · pool-live')
        self.assertEqual(profile['inferenceModels'][0]['labelOverride'], 'DeepSeek · deepseek-live')
        self.assertEqual(profile['inferenceModels'][1]['labelOverride'], 'Codex · codex-live')
        self.assertEqual(profile['inferenceModels'][2]['labelOverride'], 'Codex with Pool · pool-live')
        self.assertNotIn('All models', r.service_names())

    def test_tier_catalog_groups_providers_and_orders_by_strength(self):
        names = ['claude-haiku-4-5', 'gpt-6.3-terra', 'deepseek-flash', 'gpt-6.2-sol',
                 'claude-opus-4-6', 'gpt-6.4-astra', 'deepseek-v4-pro', 'gpt-5.6-luna',
                 'claude-sonnet-4-6', 'gpt-6.1-sol', 'gpt-6.10-astra', 'gpt-6.3-astra', 'gpt-6-astra']
        providers = ['claude', 'codex', 'deepseek', 'codex', 'claude', 'codex', 'deepseek',
                     'codex', 'claude', 'codex', 'codex', 'codex', 'codex']
        routes = {name: [provider, name] for name, provider in zip(names, providers)}
        models = [{'name': name, 'labelOverride': provider.title() + ' · ' + name}
                  for name, provider in zip(names, providers)]
        ordered, returned_routes = r.tier_catalog(models, routes)
        self.assertEqual([x['name'] for x in ordered], [
            'deepseek-v4-pro', 'deepseek-flash', 'gpt-6.10-astra', 'gpt-6.4-astra',
            'gpt-6.3-astra', 'gpt-6-astra', 'gpt-6.2-sol', 'gpt-6.1-sol', 'gpt-6.3-terra',
            'gpt-5.6-luna', 'claude-opus-4-6', 'claude-sonnet-4-6', 'claude-haiku-4-5'])
        self.assertEqual(ordered[0]['labelOverride'], 'Deepseek · deepseek-v4-pro')
        self.assertEqual(returned_routes, routes)
        self.assertEqual(r.tier_catalog(ordered, returned_routes), (ordered, returned_routes))

    def test_tier_catalog_orders_claude_fable_opus_sonnet_haiku(self):
        names = ['claude-haiku-4-5','claude-sonnet-4-6','claude-opus-4-6','claude-fable-5']
        models = [{'name': name} for name in names]
        routes = {name: ['claude', name] for name in names}
        ordered, _ = r.tier_catalog(models, routes)
        self.assertEqual([x['name'] for x in ordered], [
            'claude-fable-5','claude-opus-4-6','claude-sonnet-4-6','claude-haiku-4-5'])

    def test_versioned_model_routes(self):
        for model,family in [('gpt-6.3-astra','fable'),('gpt-6.2-sol','opus'),('gpt-6.1-terra','sonnet'),('gpt-5.6-luna','haiku'),('deepseek-flash','sonnet'),('deepseek-v4-pro','opus')]:
            provider='deepseek' if model.startswith('deepseek') else 'codex'
            old=gateway_id(provider,model)
            entries,routes=r.tier_catalog([dict(name=old)],{old:[provider,model]})
            new=entries[0]['name']
            self.assertIn('/claude-'+family+'-',new)
            self.assertEqual(routes[new],routes[old])
            self.assertEqual(r.tier_catalog(entries,routes),(entries,routes))

    def test_tier_catalog_keeps_codex_and_pool_adjacent(self):
        pool = gateway_id('pool', 'shared')
        codex = gateway_id('codex', 'shared')
        models = [{'name': pool, 'labelOverride': 'Pool · shared'}, {'name': codex, 'labelOverride': 'Codex · shared'}]
        ordered, _ = r.tier_catalog(models, {pool: ['pool', 'shared'], codex: ['codex', 'shared']})
        self.assertEqual([x['name'] for x in ordered], [codex, pool])

    def test_tier_catalog_preserves_provider_labels_and_old_routes(self):
        old = 'router-old/claude-sonnet-4-6'
        models = [{'name': old, 'labelOverride': 'DeepSeek · terra'},
                  {'name': 'claude:sonnet', 'labelOverride': 'Claude Code · Pro'}]
        routes = {old: ['deepseek', 'terra'], 'claude:sonnet': ['claude', 'sonnet']}
        ordered, kept = r.tier_catalog(models, routes)
        self.assertEqual(ordered, models)
        self.assertEqual(kept, routes)
        self.config.write_text(json.dumps({'gateway_token': 'token', 'settings': {'port': r.PORT},
            'all_models': [old, 'claude:sonnet'], 'all_routes': kept,
            'all_labels': {x['name']: x['labelOverride'] for x in models}}))
        with patch.object(r, 'claude_request', return_value={'type': 'text', 'text': 'ok'}) as claude, patch.object(r, '_record_usage'):
            handler = self.handler('/all/v1/messages', {'model': 'claude:sonnet', 'messages': []})
            handler.do_POST()
        self.assertEqual(handler.replies[0][0], 200)
        self.assertEqual(claude.call_args.kwargs['model'], 'sonnet')

    def test_refresh_catalog_on_pro_updates_cache_without_profile_writes(self):
        cfg = json.loads(self.config.read_text()); cfg['profile'] = 'pro'; self.config.write_text(json.dumps(cfg))
        before = {rel: rel.read_bytes() for rel in r.profile_files()[:3]}
        with patch.object(r, 'api_models', return_value=['deepseek-live']), \
             patch.object(r, 'has_key', side_effect=lambda provider='deepseek': provider == 'deepseek'), \
             patch.object(r, 'hybrid_models', return_value={'models': ['codex-live']}), \
             patch.object(r, 'pool_models', return_value=['pool-live']), \
             patch.object(r, 'codex_ready'), patch.object(r, 'pool_ready'), \
             patch.object(r, 'claude_ready', return_value='pro'):
            self.assertEqual(r.refresh_catalog(), {'updated': True, 'active': False})
        self.assertEqual({rel: rel.read_bytes() for rel in r.profile_files()[:3]}, before)
        saved = json.loads(self.config.read_text())
        self.assertEqual(saved['profile'], 'pro')
        self.assertIn(gateway_id('deepseek', 'deepseek-live'), saved['all_models'])

    def test_refresh_catalog_uses_active_service_not_stale_cache_profile(self):
        cfg = json.loads(self.config.read_text()); cfg['profile'] = 'all'; self.config.write_text(json.dumps(cfg))
        before = {rel: rel.read_bytes() for rel in r.profile_files()[:3]}
        with patch.object(r, 'active_service', return_value='Claude Pro'), \
             patch.object(r, 'api_models', side_effect=AssertionError('unexpected provider call')), \
             patch.object(r, 'has_key', side_effect=lambda provider='deepseek': provider == 'deepseek'), \
             patch.object(r, '_all_catalog', return_value=([{'name': 'cached', 'labelOverride': 'cached'}], {'cached': ['codex', 'cached']})):
            self.assertEqual(r.refresh_catalog(), {'updated': True, 'active': False})
        self.assertEqual({rel: rel.read_bytes() for rel in r.profile_files()[:3]}, before)
        self.assertEqual(json.loads(self.config.read_text())['profile'], 'all')

    def test_refresh_catalog_preserves_deepseek_models_on_temporary_failure(self):
        cfg = json.loads(self.config.read_text()); cfg.update(deepseek_models=['known-good'], deepseek_model='known-good'); self.config.write_text(json.dumps(cfg))
        with patch.object(r, 'active_service', return_value='Claude Pro'), \
             patch.object(r, 'api_models', side_effect=ValueError('offline')), \
             patch.object(r, 'has_key', side_effect=lambda provider='deepseek': provider == 'deepseek'), \
             patch.object(r, '_all_catalog', return_value=([{'name': 'known-good', 'labelOverride': 'DeepSeek · known-good'}], {'known-good': ['deepseek', 'known-good']})):
            self.assertEqual(r.refresh_catalog(), {'updated': True, 'active': False})
        saved = json.loads(self.config.read_text())
        self.assertEqual(saved['deepseek_models'], ['known-good'])
        self.assertEqual(saved['deepseek_model'], 'known-good')

    def test_switch_all_noop_requires_exact_claude_file_contents(self):
        with patch.object(r, 'api_models', return_value=['deepseek-live']), \
             patch.object(r, 'has_key', side_effect=lambda provider='deepseek': provider == 'deepseek'), \
             patch.object(r, 'hybrid_models', return_value={'models': ['codex-live']}), \
             patch.object(r, 'pool_models', return_value=['pool-live']), \
             patch.object(r, 'codex_ready'), patch.object(r, 'pool_ready'), \
             patch.object(r, 'claude_ready', return_value='pro'), \
             patch('urllib.request.urlopen') as urlopen:
            urlopen.return_value.read.return_value = b'OK'
            r.switch('all')
            app = r.profile_files()[0]
            data = json.loads(app.read_text()); data['deploymentMode'] = '1p'; app.write_text(json.dumps(data))
            with patch.object(r, '_save_all_catalog') as save:
                r.switch('all')
                save.assert_called_once()
            self.assertEqual(json.loads(app.read_text())['deploymentMode'], '3p')

    def test_failed_switch_all_does_not_save_new_catalog(self):
        with patch.object(r, 'api_models', return_value=['deepseek-live']), \
             patch.object(r, 'has_key', side_effect=lambda provider='deepseek': provider == 'deepseek'), \
             patch.object(r, 'hybrid_models', return_value={'models': ['codex-live']}), \
             patch.object(r, 'pool_models', return_value=['pool-live']), \
             patch.object(r, 'codex_ready'), patch.object(r, 'pool_ready'), \
             patch.object(r, 'claude_ready', return_value='pro'), \
             patch('urllib.request.urlopen', side_effect=OSError('gateway down')), \
             patch.object(r, '_save_all_catalog') as save:
            with self.assertRaises(OSError): r.switch('all')
        save.assert_not_called()

    def test_unchanged_all_activation_creates_no_backup_and_keeps_model(self):
        with patch.object(r, 'api_models', return_value=['deepseek-live']), \
             patch.object(r, 'has_key', side_effect=lambda provider='deepseek': provider == 'deepseek'), \
             patch.object(r, 'hybrid_models', return_value={'models': ['codex-live']}), \
             patch.object(r, 'pool_models', return_value=['pool-live']), \
             patch.object(r, 'codex_ready'), patch.object(r, 'pool_ready'), \
             patch.object(r, 'claude_ready', return_value='pro'), \
             patch('urllib.request.urlopen') as urlopen:
            urlopen.return_value.read.return_value = b'OK'
            r.switch('all')
            data = json.loads(self.config.read_text()); data['active_all_model'] = 'codex-live'; self.config.write_text(json.dumps(data))
            before = {rel: rel.read_bytes() for rel in r.profile_files() if rel.exists()}
            count = len(list(self.state.iterdir()))
            r.switch('all')
        self.assertEqual({rel: rel.read_bytes() for rel in before}, before)
        self.assertEqual(len(list(self.state.iterdir())), count)

    def test_each_provider_dispatch_and_usage_service(self):
        routes = {gateway_id('deepseek', 'deepseek-live'): ['deepseek', 'deepseek-live'],
                  gateway_id('codex', 'codex-live'): ['codex', 'codex-live'],
                  gateway_id('pool', 'pool-live'): ['pool', 'pool-live'],
                  'claude:opus': ['claude', 'opus']}
        labels = {key: key for key in routes}
        data = {'gateway_token': 'token', 'deepseek_key': 'test', 'settings': {'port': r.PORT},
                'all_models': list(routes), 'all_routes': routes, 'all_labels': labels}
        self.config.write_text(json.dumps(data))
        calls = []
        def result(tag, *a, **kw):
            calls.append((tag, a, kw)); kw.get('usage', a[1] if len(a) > 1 else {}).update(input=3, output=4, measured=True)
            if tag=='pool-hybrid':a[1].update(workers_started=2,workers_completed=1,actual_model='confirmed-model')
            return {'type': 'text', 'text': tag}
        with patch.object(r, 'codex_ready', return_value='/codex'), \
             patch.object(r, 'codex_request', side_effect=lambda *a, **kw: result('codex', *a, **kw)), \
             patch.object(r, 'hybrid', side_effect=lambda *a, **kw: result('pool-hybrid', *a, **kw)), \
             patch.object(r, 'claude_request', side_effect=lambda *a, **kw: result('claude', *a, **kw)), \
             patch.object(r, '_record_usage') as record, \
             patch('urllib.request.urlopen') as urlopen:
            urlopen.return_value.__enter__.return_value.read.return_value = b'{"content":[]}'
            for model in routes:
                handler = self.handler('/all/v1/messages', {'model': model, 'messages': [], 'stream': False})
                handler.do_POST()
                self.assertEqual(handler.replies[0][0], 200, handler.replies)
            recorded = [x.args[0] for x in record.call_args_list]
        self.assertEqual(recorded, ['DeepSeek', 'Codex', 'Codex with Pool', 'Claude Code'])
        events=[x.kwargs['activity'] for x in record.call_args_list]
        self.assertEqual([x['service'] for x in events],recorded)
        self.assertNotIn('actual_model',events[1])
        self.assertEqual(events[2]['requested_model'],'pool-live')
        self.assertEqual(events[2]['actual_model'],'confirmed-model')
        self.assertEqual((events[2]['workers_started'],events[2]['workers_completed']),(2,1))
        self.assertEqual(calls[0][0], 'codex')
        self.assertEqual(calls[1][0], 'pool-hybrid')
        self.assertEqual(calls[1][2]['model_override'], 'pool-live')
        self.assertEqual(calls[2][0], 'claude')
        self.assertEqual(calls[2][2]['model'], 'opus')

    def test_unknown_and_malformed_routes_rejected(self):
        data = {'gateway_token': 'token', 'settings': {'port': r.PORT}, 'all_models': ['known'], 'all_routes': {}}
        self.config.write_text(json.dumps(data))
        with patch.object(r, '_record_usage'):
            for model in ('missing', 'known'):
                handler = self.handler('/all/v1/messages', {'model': model, 'messages': []})
                handler.do_POST()
                self.assertEqual(handler.replies[0][0], 502)
                self.assertIn('Unknown', handler.replies[0][1]['error']['message'])
                self.assertIn('Unknown', handler.replies[0][3]['X-Router-Message'])

    def test_all_models_display_label_matches_override_and_streams(self):
        model = gateway_id('pool', 'abc')
        self.config.write_text(json.dumps({'gateway_token': 'token', 'settings': {'port': r.PORT},
            'all_models': [model], 'all_routes': {model: ['pool', 'abc']},
            'all_labels': {model: 'Codex with Pool · abc'}}))
        handler = self.handler('/all/v1/models', command='GET')
        handler.do_GET()
        self.assertEqual(handler.replies[0][1]['data'][0]['display_name'], 'Codex with Pool · abc')
        with patch.object(r, 'hybrid', return_value={'type': 'text', 'text': 'done'}), patch.object(r, '_record_usage'):
            handler = self.handler('/all/v1/messages', {'model': model, 'messages': [], 'stream': True})
            handler.do_POST()
            self.assertEqual(handler.replies[0][0], 200)
            self.assertEqual(handler.replies[0][2], 'text/event-stream')
            self.assertIn(b'event: message_start', handler.replies[0][1])


    def test_pool_only_never_uses_the_main_account(self):
        model = gateway_id('pool-only', 'x-luna')
        self.config.write_text(json.dumps({'gateway_token': 'token', 'settings': {'port': r.PORT},
            'all_models': [model], 'all_routes': {model: ['pool-only', 'x-luna']}}))
        with patch.object(r, 'pool_request', return_value={'type': 'text', 'text': 'done'}) as pool, patch.object(r, 'hybrid') as hybrid, \
             patch.object(r, 'codex_call') as codex, patch.object(r, 'codex_reasoning_efforts', return_value=['high']), \
             patch.object(r, '_record_usage') as record:
            handler = self.handler('/all/v1/messages', {'model': model, 'messages': [], 'router_effort': 'high'})
            handler.do_POST()
        self.assertEqual(handler.replies[0][0], 200)
        self.assertEqual(pool.call_args.kwargs, {'model': 'x-luna', 'effort': 'high'})
        hybrid.assert_not_called()
        codex.assert_not_called()
        self.assertIn('Codex Pool', str(record.call_args))


if __name__ == '__main__':
    unittest.main()
