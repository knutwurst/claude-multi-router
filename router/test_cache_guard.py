import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import isolated_home
import cache_guard
import router as r
import sessions
from test_sessions import FAKE, user

FAKE_CLAUDE = '''#!{python}
import json,os,sys
total=0
for line in sys.stdin:
    text=json.loads(line)['message']['content'];new=len(text)//4;read=0 if 'IGNORE' in text else total;total+=new
    usage={{'input_tokens':new,'cache_read_input_tokens':read,'cache_creation_input_tokens':0,'output_tokens':1}}
    print(json.dumps({{'type':'result','subtype':'success','result':json.dumps({{'text':'ok','tool':'','arguments':'{{}}'}}),'usage':usage}}),flush=True)
'''


def guarded():
    return [(provider, name) for provider, name in r.catalog_providers() if provider not in r.API_PROVIDERS or r.API_PROVIDERS[provider].cache_guard]


def chat(steps, size=40000):
    messages = [user('x' * size)]
    for step in range(steps):
        messages += [{'role': 'assistant', 'content': [{'type': 'text', 'text': 'ok'}]}, user(f'step {step}')]
    return messages


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.guard = cache_guard.CacheGuard()

    def send(self, messages, total, cached, model='m', **request):
        check = self.guard.before('Service', model, {'messages': messages, **request})
        usage = {'input': total, 'output': 1, 'measured': True}
        if cached is not None:
            usage['cached'] = cached
        return self.guard.after(check, usage)

    def test_states(self):
        self.assertEqual(self.send(chat(0), 50000, 0), 'new')
        self.assertEqual(self.send(chat(1), 50100, 50000), 'hit')
        self.assertEqual(self.send(chat(2), 90000, 50000), 'hit')
        self.assertEqual(self.send(chat(3), 90100, 9088), 'missed')
        self.assertEqual(self.send(chat(4), 90200, 90000), 'hit')
        self.assertEqual(self.send(chat(5), 90300, None), 'unreported')
        self.assertEqual(self.send(chat(1), 50000, 0, model='other'), 'new')
        self.assertEqual(self.send([user('hi')], 100, 0), 'new')
        self.assertEqual(self.send([user('hi'), user('again')], 120, 0), 'small')

    def test_changed_tools_are_named_and_still_counted(self):
        self.send(chat(0), 50000, 0, tools=[{'name': 'A'}])
        self.assertEqual(self.send(chat(1), 50000, 0, tools=[{'name': 'B'}]), 'changed')
        self.assertEqual(self.send(chat(2), 50000, 0, tools=[{'name': 'C'}]), 'changed')
        with self.assertRaises(cache_guard.CacheIgnored):
            self.send(chat(3), 50000, 0, tools=[{'name': 'D'}])

    def test_two_misses_stop_the_chat_once(self):
        self.send(chat(0), 200000, 0)
        for step in (1, 2):
            self.assertEqual(self.send(chat(step), 200000, 9088), 'missed')
        with self.assertRaisesRegex(cache_guard.CacheIgnored, 'charged about 381,824 tokens again'):
            self.send(chat(3), 200000, 9088)
        self.assertEqual(self.send(chat(3), 200000, 199000), 'hit')

    def test_a_hit_clears_the_count(self):
        self.send(chat(0), 200000, 0)
        for step in range(1, 9):
            self.send(chat(step), 200000, 0 if step % 2 else 199000)

    def test_a_long_pause_expects_no_cache(self):
        self.send(chat(0), 50000, 0)
        with patch.object(cache_guard.time, 'monotonic', return_value=cache_guard.time.monotonic() + cache_guard.WINDOW_SECONDS + 1):
            self.assertEqual(self.send(chat(1), 50000, 0), 'new')


class ProviderCacheTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        binaries = {}
        for name, source in (('codex', FAKE), ('claude', FAKE_CLAUDE)):
            binaries[name] = root / name
            binaries[name].write_text(source.format(python=sys.executable))
            binaries[name].chmod(0o700)
        pool = sessions.Sessions()
        self.addCleanup(pool.close)
        self.deepseek = []
        routes = {provider: [provider, 'm'] for provider, _ in r.catalog_providers()}
        contexts = (patch.object(r, 'SESSIONS', pool), patch.object(r, 'GUARD', cache_guard.CacheGuard()),
                    patch.dict(os.environ, {'FAKE_LOG': str(root / 'log')}),
                    patch.multiple(r, STATE=root / 'state', CONFIG=root / 'state/config.json'),
                    patch.object(r, 'codex_ready', return_value=str(binaries['codex'])),
                    patch.object(r, 'pool_ready', return_value=str(binaries['codex'])),
                    patch.object(r, 'claude_ready', return_value='pro'),
                    patch.object(r, 'claude_binary', return_value=str(binaries['claude'])),
                    patch.object(cache_guard, 'MIN_TOKENS', 50),
                    patch.object(r.urllib.request, 'urlopen', side_effect=self.answer))
        for context in contexts:
            context.__enter__()
            self.addCleanup(context.__exit__, None, None, None)
        r.update_config(lambda c: c.update(gateway_token='t', deepseek_key='k', kimi_key='k', all_models=list(routes), all_routes=routes))

    def answer(self, request, **_):
        body = json.loads(request.data)
        text = json.dumps([body.get('system'), body['messages']])
        reused = max((len(x) for x in self.deepseek if text.startswith(x[:-2])), default=0)
        self.deepseek.append(text)
        data = json.dumps({'model': 'm', 'usage': {'input_tokens': len(text) - reused, 'cache_read_input_tokens': reused, 'output_tokens': 1}}).encode()
        response = io.BytesIO(data)
        response.headers = {'Content-Type': 'application/json'}
        return response

    def send(self, provider, messages, system='rules'):
        handler = object.__new__(r.Handler)
        raw = json.dumps({'model': provider, 'messages': messages, 'system': system, 'tools': []}).encode()
        handler.headers = {'Authorization': 'Bearer t', 'Content-Length': str(len(raw))}
        handler.path, handler.command = '/all/v1/messages', 'POST'
        handler.server = type('Server', (), {'token': 't'})()
        handler.rfile = io.BytesIO(raw)
        replies = []
        handler.reply = lambda status, data, mime='': replies.append((status, data))
        handler.do_POST()
        return replies[0]

    def test_every_provider_reuses_the_cache(self):
        for provider, name in guarded():
            with self.subTest(provider=provider):
                for step in range(3):
                    status, data = self.send(provider, chat(step), [{'type': 'text', 'text': f'x-anthropic-billing-header: {step}'}, {'type': 'text', 'text': 'rules'}])
                    self.assertEqual(status, 200, data)
                states = [x.get('cache') for x in reversed(r.config()['activity']) if x['service'] == name]
                self.assertEqual(states, ['new', 'hit', 'hit'])
                row = next(x for x in r.usage_data()['services'] if x['name'] == name)
                self.assertEqual(row['cache_misses'], 0)
                self.assertGreater(row['cached'], 0)

    def test_every_provider_stops_when_the_cache_is_ignored(self):
        def ignore(function):
            def call(d, usage, *args, **kwargs):
                usage.update(input=200000, output=1, cached=0, measured=True)
                return {'type': 'text', 'text': 'ok'}
            return patch.object(r, function, side_effect=call)
        with ignore('hybrid'), ignore('pool_request'), ignore('claude_request'), \
             patch.object(r, 'codex_request', side_effect=lambda d, binary, usage, **kwargs: usage.update(input=200000, output=1, cached=0, measured=True) or {'type': 'text', 'text': 'ok'}), \
             patch.object(r, '_body_usage', return_value={'input': 200000, 'output': 1, 'cached': 0, 'measured': True}):
            for provider, name in guarded():
                with self.subTest(provider=provider):
                    codes = [self.send(provider, chat(step))[0] for step in range(4)]
                    self.assertEqual(codes, [200, 200, 200, 422])
                    row = next(x for x in r.usage_data()['services'] if x['name'] == name)
                    self.assertEqual(row['cache_misses'], 2)

    def test_claude_answer_wrapped_in_text_is_read(self):
        self.assertEqual(sessions.parse_object('Here {x}: ```json\n{"text":"a","tool":"","arguments":"{}"}\n```')['text'], 'a')
        self.assertIsNone(sessions.parse_object('no json'))


if __name__ == '__main__':
    unittest.main()
