import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from contextlib import ExitStack
from unittest.mock import patch

import isolated_home
import router as r


BEGIN = '<!-- router:external-rules -->'
END = '<!-- /router:external-rules -->'
RULE = 'Do not create a branch without a request.'
BLOCK = {'type': 'text', 'text': 'External workflow rules:\n' + RULE}


class ExternalRulesTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name).resolve()
        state = patch.object(r, 'STATE', self.directory)
        state.start()
        self.addCleanup(state.stop)
        self.source = self.directory / 'CLAUDE.md'
        (self.directory / 'local.json').write_text(json.dumps({'external_rules_file': str(self.source)}))
        self.source.write_text(f'Private prefix\n{BEGIN}\n{RULE}\n{END}\nPrivate suffix\n')

    def test_marked_content_only(self):
        self.assertEqual(r.external_rules(), RULE)

    def test_absent_or_ambiguous_section(self):
        read = r.external_rules
        self.source.unlink()
        self.assertEqual(read(), '')
        for text in ('Private', f'{BEGIN}\nPrivate', f'{END}\n{BEGIN}', f'{BEGIN}\n{RULE}\n{BEGIN}\nPrivate\n{END}'):
            with self.subTest(text=text):
                self.source.write_text(text)
                self.assertEqual(read(), '')
        self.source.write_text(f'{BEGIN}\n{RULE}\n{END}')
        (self.directory / 'local.json').unlink()
        self.assertEqual(read(), '')

    def test_preserves_system_and_request(self):
        apply = r.with_external_rules
        original = [{'type': 'text', 'text': 'Host context', 'cache_control': {'type': 'ephemeral'}}]
        request = {'system': original, 'tools': [{'name': 'Read'}]}
        self.assertEqual(apply(request), {**request, 'system': [*original, BLOCK]})
        self.assertEqual(len(request['system']), 1)
        self.assertEqual(apply({'system': 'Host context'})['system'], [{'type': 'text', 'text': 'Host context'}, BLOCK])
        self.assertEqual(apply({})['system'], [BLOCK])

    def test_reads_updates_on_next_request(self):
        apply = r.with_external_rules
        first = apply({})
        self.source.write_text(f'{BEGIN}\nUpdated rule.\n{END}\n')
        self.assertEqual(first.get('system'), [BLOCK])
        self.assertEqual(apply({})['system'], [{'type': 'text', 'text': 'External workflow rules:\nUpdated rule.'}])

    def test_legacy_and_unified_dispatch(self):
        for path, provider, target in (('codex', 'codex', 'codex'), ('all', 'codex', 'codex_request'),
                ('hybrid', 'pool', 'hybrid'), ('all', 'pool', 'hybrid'),
                ('pool', 'pool-only', 'pool_request'), ('all', 'pool-only', 'pool_request'),
                ('deepseek', 'deepseek', None), ('all', 'deepseek', None),
                ('claude', 'claude', 'claude_request'), ('all', 'claude', 'claude_request')):
            with self.subTest(path=path, provider=provider), ExitStack() as stack:
                payload = json.dumps({'model': 'sample', 'messages': [], 'system': 'Host context'}).encode()
                handler = object.__new__(r.Handler)
                handler.path = f'/{path}/v1/messages'
                handler.command = 'POST'
                handler.server = type('Server', (), {'token': 'token'})()
                handler.headers = {'Authorization': 'Bearer token', 'Content-Length': str(len(payload))}
                handler.rfile = io.BytesIO(payload)
                replies = []
                handler.reply = lambda status, *args: replies.append(status)
                stack.enter_context(patch.object(r, '_record_usage'))
                stack.enter_context(patch.object(r, 'config', return_value={
                    'all_routes': {'sample': [provider, 'sample']}, 'deepseek_key': 'test', 'deepseek_models': ['sample']}))
                if target:
                    stack.enter_context(patch.object(r, 'codex_ready', return_value='codex'))
                    outbound = stack.enter_context(patch.object(r, target, return_value={'type': 'text', 'text': 'ok'}))
                else:
                    reply = io.BytesIO(b'{}')
                    reply.headers = {'Content-Type': 'application/json'}
                    outbound = stack.enter_context(patch.object(r.urllib.request, 'urlopen', return_value=reply))
                handler.do_POST()
                self.assertEqual(replies, [200])
                outbound_request = outbound.call_args.args[0]
                if not target:
                    outbound_request = json.loads(outbound_request.data)
                expected = 'Host context' if provider == 'claude' else [{'type': 'text', 'text': 'Host context'}, BLOCK]
                self.assertEqual(outbound_request['system'], expected)

    def test_only_codex_with_pool_may_start_pool_workers(self):
        prompts = {}

        def session(identity, create, mode, d, schema, prompt, *rest):
            prompts[mode] = prompt
            return {'type': 'text', 'text': 'ok'}

        with patch.object(r, 'session_call', side_effect=session), patch.object(r, 'codex_ready', return_value='codex'), \
             patch.object(r, 'pool_binary', return_value='/Apps/Codex Pool/codex-pool'), patch.object(r, 'pool_root', return_value='/Pool Data'), \
             patch.object(r, '_codex_env', return_value={}), patch.object(r, 'provider_env', return_value={}), patch.object(r, '_codex_identity', return_value=('codex',)), \
             patch.object(r, 'worker_limit', return_value=2), patch.object(r, 'hybrid_models', return_value={'models': [], 'selected': ''}):
            r.codex_request({'messages': []}, 'codex')
            r.hybrid({'messages': []})
        self.assertIn('Never start codex-pool', prompts['direct'])
        self.assertNotIn('Never start codex-pool', prompts['hybrid'])
        self.assertIn("CODEXPOOL_ROOT='/Pool Data' '/Apps/Codex Pool/codex-pool' exec", prompts['hybrid'])

    def test_hybrid_workers_keep_rules_without_tools(self):
        apply = r.with_external_rules
        request = apply({'messages': [{'role': 'user', 'content': 'Coordinator context'}], 'tools': [{'name': 'Bash'}]})
        with patch.object(r, 'pool', return_value={'type': 'text', 'text': 'ok'}) as worker:
            self.assertEqual(r._run_workers(request, ['Isolated task'], None), ['ok'])
        sent = worker.call_args.args[0]
        self.assertEqual(sent.get('system'), [BLOCK])
        self.assertEqual(sent['tools'], [])
        self.assertNotIn('Coordinator context', json.dumps(sent['messages']))
