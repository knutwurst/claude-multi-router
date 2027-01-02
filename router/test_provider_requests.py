import contextlib
import http.client
import json
import socketserver
import threading
import time
import unittest
import urllib.error
from http.server import BaseHTTPRequestHandler
from unittest.mock import patch

import isolated_home
import cache_guard
import credentials
import router as r
from api_providers import API_PROVIDERS
from test_api_providers import StateTests

KEY = 'sk-secret-123'
ANSWER = {'id': 'm', 'type': 'message', 'role': 'assistant', 'model': 'real', 'content': [{'type': 'text', 'text': 'Hi'}],
          'stop_reason': 'end_turn', 'usage': {'input_tokens': 30000, 'output_tokens': 2}}
CHAT = {'model': 'real', 'choices': [{'message': {'content': 'Hi'}, 'finish_reason': 'stop'}], 'usage': {'prompt_tokens': 30000, 'completion_tokens': 2}}


def sse(*events):
    return ''.join(f'data: {json.dumps(x)}\n\n' for x in events).encode()


STREAM = sse({'type': 'message_start', 'message': dict(ANSWER, content=[], usage={'input_tokens': 9, 'output_tokens': 0})},
             {'type': 'message_delta', 'delta': {'stop_reason': 'end_turn'}, 'usage': {'output_tokens': 2}}, {'type': 'message_stop'})
CHAT_STREAM = sse({'model': 'real', 'choices': [{'delta': {'tool_calls': [{'index': 0, 'id': 't', 'function': {'name': 'Read', 'arguments': '{"p":1}'}}]}}]},
                  {'choices': [{'delta': {}, 'finish_reason': 'tool_calls'}]}, {'choices': [], 'usage': {'prompt_tokens': 9, 'completion_tokens': 2}})


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class ProviderRequestTests(StateTests):
    def setUp(self):
        super().setUp()
        self.requests = []
        self.answers = []
        self.catalog = {}
        test = self

        class Upstream(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def answer(self, status, data, headers=None):
                data = data if isinstance(data, bytes) else json.dumps(data).encode()
                self.send_response(status)
                for name, value in {'Content-Type': 'application/json', **(headers or {})}.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self.answer(200, test.catalog.get(self.path, {'data': []}))

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                test.requests.append((self.path, dict(self.headers), body))
                default = (200, CHAT_STREAM if body.get('stream') else CHAT) if 'chat/completions' in self.path else (200, STREAM if body.get('stream') else ANSWER)
                status, data, *headers = test.answers.pop(0) if test.answers else (*default, {'Content-Type': 'text/event-stream' if body.get('stream') else 'application/json'})
                self.answer(status, data, *headers)

        self.upstream = self.start(Upstream)
        self.gateway = self.start(r.Handler)
        self.gateway.token = 'token'
        self.key = KEY
        self.origin = f'http://127.0.0.1:{self.upstream.server_address[1]}'
        send = r.api_open

        def local(provider, origin, request, timeout):
            request.full_url = request.full_url.replace(origin, self.origin, 1)
            return send(provider, origin, request, timeout)

        for patcher in (patch.object(r, 'RETRY_DELAYS', ()), patch.object(r, 'SPARSE_DELAYS', ()), patch.object(r, 'api_open', side_effect=local), patch.object(r, 'GUARD', cache_guard.CacheGuard()),
                        patch.object(r, 'api_target', side_effect=lambda provider, c: (r.api_origin(provider, c), self.key)),
                        patch.object(r, 'has_key', return_value=True)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.allow()

    def allow(self):
        r.update_config(lambda c: c.update(free_only={name: False for name in API_PROVIDERS}, vaaya_free={'checked': time.time(), 'models': ['m']}))

    def start(self, handler):
        server = Server(('127.0.0.1', 0), handler)
        threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def route(self, provider, model):
        name = 'route-' + provider + '-' + model.replace('/', '-')
        r.update_config(lambda c: c.setdefault('all_routes', {}).update({name: [provider, model]}))
        return name

    def send(self, provider='vaaya', model='m', body=None, **values):
        body = dict({'model': self.route(provider, model), 'max_tokens': 100, 'messages': [{'role': 'user', 'content': 'hi'}]}, **(body or {}), **values)
        connection = http.client.HTTPConnection('127.0.0.1', self.gateway.server_address[1], timeout=10)
        with contextlib.closing(connection):
            connection.request('POST', '/all/v1/messages', json.dumps(body), {'Authorization': 'Bearer token'})
            answer = connection.getresponse()
            data = answer.read()
        self.headers = dict(answer.getheaders())
        return answer.status, data


class RetryTests(ProviderRequestTests):
    BUSY = (503, {'error': 'Service Unavailable'})

    def setUp(self):
        super().setUp()
        for name, value in (('RETRY_DELAYS', (0.01,)), ('SPARSE_DELAYS', (0.01,))):
            patcher = patch.object(r, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_overloaded_model_is_asked_again(self):
        upstream = (429, {'error': {'message': 'Provider returned error', 'metadata': {'raw': 'm is temporarily rate-limited upstream.'}}})
        for provider in ('vaaya', 'nvidia', 'deepseek'):
            with self.subTest(provider=provider):
                self.requests.clear()
                self.answers = [self.BUSY, self.BUSY if provider == 'deepseek' else upstream]
                self.assertEqual((self.send(provider)[0], len(self.requests)), (200, 3))

    def test_attempts_end_without_a_pause_for_the_next_message(self):
        self.answers = [self.BUSY] * 99
        with patch.object(r, 'RETRY_SECONDS', 0.2):
            status, data = self.send()
        self.assertEqual(status, 503)
        self.assertGreater(len(self.requests), 2)
        self.assertIn(f'after {len(self.requests)} attempts', json.loads(data)['error']['message'])
        self.answers = []
        self.assertEqual(self.send()[0], 200)

    def test_pauses_grow_and_the_last_one_repeats(self):
        with patch.object(r.time, 'monotonic', side_effect=lambda: clock[0]):
            for delays, least in (((1, 2, 4, 6, 8, 10), 20), ((2, 5, 10, 20, 30, 40), 8)):
                clock = [0]
                retries = r.Retries(delays)
                while True:
                    retries.attempts += 1
                    pause = retries.pause()
                    if pause is None:
                        break
                    clock[0] += pause
                self.assertEqual(retries.attempts, least)
                self.assertLess(clock[0], r.RETRY_SECONDS)

    def test_broken_connection_and_empty_stream_are_repeated(self):
        event = {'Content-Type': 'text/event-stream'}
        start = sse({'type': 'message_start', 'message': dict(ANSWER, content=[])})
        failed = sse({'type': 'error', 'error': {'type': 'overloaded_error', 'message': 'busy'}})
        self.answers = [(200, b'', event), (200, start, event), (200, start + failed, event), (500, {})]
        status, data = self.send(stream=True)
        self.assertEqual((status, len(self.requests)), (200, 5))
        self.assertEqual(data.count(b'message_start'), 1)
        self.assertIn(b'message_stop', data)
        for error in (TimeoutError('slow'), urllib.error.URLError('refused'), http.client.RemoteDisconnected('gone')):
            with self.subTest(error=error):
                send, failures = r.api_open, [error, error]
                with patch.object(r, 'api_open', side_effect=lambda *a, **k: (_ for _ in ()).throw(failures.pop()) if failures else send(*a, **k)):
                    self.assertEqual(self.send()[0], 200)

    def test_broken_answers_are_repeated_as_often_as_overload(self):
        self.answers = [(500, {})] * 12
        self.assertEqual((self.send()[0], len(self.requests)), (200, 13))

    def test_silent_service_is_asked_again_and_a_started_answer_may_pause(self):
        begun = sse({'type': 'message_start', 'message': dict(ANSWER, content=[])}, {'type': 'content_block_start', 'index': 0, 'content_block': {'type': 'text', 'text': ''}})
        calls = []

        class Silent(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                calls.append(1)
                if len(calls) == 1:
                    time.sleep(0.6)
                    return
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.end_headers()
                self.wfile.write(begun)
                self.wfile.flush()
                time.sleep(0.6)
                self.wfile.write(sse({'type': 'message_stop'}))

        self.origin = f'http://127.0.0.1:{self.start(Silent).server_address[1]}'
        with patch.object(r, 'SILENT_SECONDS', 0.3):
            status, data = self.send(stream=True)
        self.assertEqual((status, len(calls)), (200, 2))
        self.assertIn(b'message_stop', data)

    def test_attempts_end_before_claude_code_gives_up(self):
        clock = [0]
        with patch.object(r.time, 'monotonic', side_effect=lambda: clock[0]):
            retries = r.Retries((1, 10))
            while True:
                retries.attempts += 1
                clock[0] += retries.timeout()
                pause = retries.pause()
                if pause is None:
                    break
                clock[0] += pause
        self.assertEqual((retries.attempts, clock[0]), (2, r.CHAT_SECONDS))

    def test_stream_that_breaks_after_content_is_not_repeated(self):
        text = {'type': 'content_block_start', 'index': 0, 'content_block': {'type': 'text', 'text': ''}}
        self.answers = [(200, sse({'type': 'message_start', 'message': dict(ANSWER, content=[])}, text), {'Content-Type': 'text/event-stream'})]
        self.assertIn(b'content_block_start', self.send(stream=True)[1])
        self.assertEqual(len(self.requests), 1)

    def test_limits_and_other_errors_are_not_repeated(self):
        for answer in ((429, {'error': {'message': 'Rate limit exceeded: free-models-per-day'}}), (503, {}, {'Retry-After': '300'}), (400, {}), (401, {})):
            with self.subTest(answer=answer):
                r.ledger().forget('vaaya')
                self.requests.clear()
                self.answers = [answer]
                self.assertEqual((self.send()[0], len(self.requests)), (answer[0], 1))

    def test_used_up_account_quota_names_the_reason(self):
        r.update_config(lambda c: c.update(free_only={'kilo': False}))
        self.answers = [(429, {'error': 'Rate limit exceeded', 'message': 'Free model usage limit reached, not overloaded.'}, {'X-Should-Retry': 'false'})]
        status, data = self.send('kilo')
        self.assertEqual((status, len(self.requests)), (429, 1))
        self.assertEqual(json.loads(data)['error']['message'], 'Kilo AI Gateway: Free model usage limit reached, not overloaded.')

    def test_hourly_quota_names_the_reset_time_also_during_the_pause(self):
        r.update_config(lambda c: c.update(free_only={'kilo': False}, kilo_free={'checked': time.time(), 'models': ['m']}))
        self.answers = [(429, {'error': 'Rate limit exceeded', 'message': 'Free model usage limit reached.', 'account_quota': True}, {'X-Should-Retry': 'false'})]
        for _ in range(2):
            status, data = self.send('kilo')
            self.assertEqual((status, len(self.requests)), (429, 1))
            self.assertRegex(json.loads(data)['error']['message'], r'300 free requests per hour.* Try again probably at \d\d:00, at the latest at \d\d:\d\d')

    def test_services_with_a_request_limit_get_fewer_attempts(self):
        with patch.object(r, 'RETRY_DELAYS', ()):
            r.update_config(lambda c: c.update(free_only={'kilo': False, 'nvidia': False}))
            for provider, status in (('kilo', 200), ('nvidia', 503)):
                self.answers = [self.BUSY]
                self.assertEqual(self.send(provider)[0], status)

    def test_fallback_order_switches_at_once(self):
        r.set_failover({'enabled': True, 'chain': [['nvidia', 'n']]})
        self.answers = [self.BUSY]
        self.assertEqual((self.send()[0], len(self.requests)), (200, 2))

    def test_cancelled_chat_stops_the_attempts(self):
        self.answers = [self.BUSY] * 4
        with patch.object(r, 'RETRY_DELAYS', (0.1,)), patch.object(r, 'client_left', return_value=True):
            self.assertEqual(self.send()[0], 502)
        self.assertEqual(len(self.requests), 1)


class EffortTests(ProviderRequestTests):
    def test_levels_come_from_the_model_list(self):
        option = lambda **x: {'opencode': {'reasoning_options': [x]}}
        rows = [{'id': 'a', 'reasoning': {'supported_efforts': ['max', 'low', 'minimal', 'none']}}, {'id': 'b', 'reasoning': {'mandatory': False}},
                {'id': 'c', 'reasoning': {'mandatory': True}}, {'id': 'd', **option(type='effort', values=['low', 'high', 'max'])},
                {'id': 'e', **option(type='toggle')}, {'id': 'f', 'opencode': {}}, {'id': 'g', 'autoRouting': {'models': ['a', 'd']}},
                {'id': 'openrouter/free', 'supported_parameters': ['reasoning_effort']}, {'id': 'h', 'reasoning': 'x', 'opencode': {'reasoning_options': 3}}]
        self.catalog = {'/api/v1/models': {'data': rows}}
        r.update_config(lambda c: c.update(free_only={'kilo': False}))
        r.api_models('kilo')
        self.assertEqual(r.config()['kilo_efforts'], {
            'a': ['off', 'low', 'max'], 'b': ['off', 'on'], 'd': ['low', 'high', 'max'], 'e': ['off', 'on'], 'g': ['low', 'max'],
            'openrouter/free': ['low', 'medium', 'high']})
        self.assertEqual(r.model_reasoning_efforts('kilo', 'd'), ['low', 'high', 'max'])

    def test_nul_patterns_are_rewritten_for_both_adapters(self):
        cases = {r'^[^\0]*$': r'^[^\x00]*$', r'\\0': r'\\0', r'\\\0': r'\\\x00', r'\01': r'\01', r'^\d{0,3}$': r'^\d{0,3}$'}
        schema = lambda values: {'type': 'object', 'properties': {str(i): {'type': 'array', 'items': {'type': 'string', 'pattern': x}} for i, x in enumerate(values)}}
        tools = [{'name': 'Artifact', 'input_schema': schema(cases)}]
        for provider in ('vaaya', 'nvidia'):
            self.assertEqual(self.send(provider, tools=tools)[0], 200)
            sent = self.requests[-1][2]['tools'][0]
            self.assertEqual(sent['function']['parameters'] if provider == 'nvidia' else sent['input_schema'], schema(cases.values()))

    def test_selected_level_reaches_both_adapters(self):
        r.update_config(lambda c: c.update(openrouter_efforts={'m': ['off', 'on', 'low']}, nvidia_efforts={'m': ['off', 'on', 'low']}))
        for level, thinking, config, chat in (('off', 'disabled', None, 'none'), ('on', 'adaptive', None, None), ('low', 'adaptive', {'effort': 'low'}, 'low')):
            with self.subTest(level=level):
                self.assertEqual(self.send('openrouter', router_effort=level, output_config={'effort': 'medium'})[0], 200)
                sent = self.requests[-1][2]
                self.assertEqual((sent['thinking']['type'], sent.get('output_config')), (thinking, config))
                self.assertEqual(self.send('nvidia', router_effort=level, output_config={'effort': 'medium'})[0], 200)
                self.assertEqual(self.requests[-1][2].get('reasoning_effort'), chat)

    def test_vaaya_sends_a_level_through_chat_completions(self):
        r.update_config(lambda c: c.update(vaaya_efforts={'m': ['off', 'low']}))
        for level, path, sent in (('off', 'chat/completions', 'none'), ('low', 'chat/completions', 'low'), (None, 'messages', None)):
            with self.subTest(level=level):
                self.assertEqual(self.send(**({'router_effort': level} if level else {}))[0], 200)
                self.assertTrue(self.requests[-1][0].endswith('/api/llm/v1/' + path), self.requests[-1][0])
                self.assertEqual(self.requests[-1][2].get('reasoning_effort'), sent)
        self.assertEqual(r.model_reasoning_efforts('vaaya', 'deepseek/deepseek-v4.1-flash:free'), ['off', 'low', 'high'])


class RequestTests(ProviderRequestTests):
    def test_both_adapters_answer_in_anthropic_format(self):
        for provider, path in (('vaaya', '/api/llm/v1/messages'), ('nvidia', '/v1/chat/completions')):
            with self.subTest(provider=provider):
                status, data = self.send(provider)
                self.assertEqual((status, json.loads(data)['content']), (200, [{'type': 'text', 'text': 'Hi'}]))
                self.assertEqual(self.requests[-1][0], path)
                self.assertEqual(self.requests[-1][1]['Authorization'], 'Bearer ' + KEY)
                status, data = self.send(provider, stream=True)
                self.assertEqual(status, 200)
                self.assertIn(b'"type": "message_stop"', data)
                self.assertEqual(r.config()['activity'][0]['error'], False)
                self.assertEqual(r.config()['activity'][0]['output'], 2)
        self.assertIn(b'"type": "tool_use"', data)

    def test_key_is_hidden_in_errors(self):
        for provider in ('vaaya', 'nvidia'):
            self.answers = [(401, {'error': {'message': 'bad key ' + KEY}})]
            status, data = self.send(provider)
            self.assertEqual(status, 401)
            self.assertEqual(json.loads(data)['error']['message'], 'bad key [hidden]')
            self.assertEqual(json.loads(data)['type'], 'error')
        self.assertNotIn(KEY, r.CONFIG.read_text())

    def test_account_change_during_key_load_keeps_the_checked_account(self):
        accounts = {'selected': 'paid', 'items': [{'id': x, 'title': x, 'origin': API_PROVIDERS['munito'].endpoint} for x in ('paid', 'free')]}
        r.update_config(lambda c: c.update(free_only={}, provider_accounts={'munito': accounts}, unfunded={'munito': ['free']}))

        def load(provider, c):
            r.update_config(lambda c: c['provider_accounts']['munito'].update(selected='free'))
            return API_PROVIDERS['munito'].endpoint, KEY
        with patch.object(r, 'api_target', side_effect=load):
            status, _ = self.send('munito')
        self.assertEqual((status, self.requests), (403, []))

    def test_free_proof_belongs_to_one_address(self):
        r.update_config(lambda c: c.update(free_only={}, vaaya_free={'checked': time.time(), 'models': ['m'], 'origin': 'https://other.example.com'}))
        status, _ = self.send()
        self.assertEqual((status, self.requests), (403, []))

    def test_key_is_hidden_in_successful_replies(self):
        for provider in ('vaaya', 'nvidia'):
            for stream in (True, False):
                error = sse({'type': 'error', 'error': {'message': 'bad ' + KEY}}) if stream else dict(ANSWER, content=[{'type': 'text', 'text': KEY}]) if provider == 'vaaya' else {'error': {'message': KEY}}
                self.answers = [(200, error, {'Content-Type': 'text/event-stream' if stream else 'application/json'})]
                with self.subTest(provider=provider, stream=stream):
                    self.assertNotIn(KEY.encode(), self.send(provider, stream=stream)[1])

    def test_hidden_key_can_be_split_between_reads(self):
        parts = [b'data: a sk-se', b'cret-123 b sk-s', b'o\n', b'']
        source = r.HiddenKey(type('Source', (), {'read1': lambda self, n: parts.pop(0)})(), KEY)
        out = b''
        while chunk := source.read1(10):
            out += chunk
        self.assertEqual(out, b'data: a [hidden] b sk-so\n')

    def test_stale_free_list_is_checked_before_caps_apply(self):
        r.update_config(lambda c: c['vaaya_free'].update(checked=0))
        self.catalog['/api/llm/v1/models'] = {'data': [{'id': 'm', 'pricing': {'prompt': '1', 'completion': '1'}}]}
        self.send('vaaya', 'm', max_tokens=32000)
        self.assertEqual(self.requests[-1][2]['max_tokens'], 32000)

    def test_paid_and_free_use_of_a_model_are_counted_apart(self):
        account = {'selected': 'a', 'items': [{'id': 'a', 'title': 'A', 'origin': API_PROVIDERS['munito'].endpoint}]}
        r.update_config(lambda c: c.update(provider_accounts={'munito': account}))
        self.answers = [(429, {'error': {'message': 'slow'}}, {'Retry-After': '60'})]
        self.assertEqual(self.send('munito')[0], 429)
        r.update_config(lambda c: c.update(unfunded={'munito': ['a']}))
        self.assertEqual(self.send('munito')[0], 200)
        service = next(x for x in r.usage_data()['services'] if x['name'] == 'Munito AI')
        self.assertEqual(next(x['used'] for x in service['free_limits'] if x['label'] == 'Requests per minute'), 1)

    def test_catalog_hides_paid_models_when_free_only_is_on(self):
        names = [self.route('vaaya', x) for x in ('m', 'paid')]
        r.update_config(lambda c: c.update(all_models=names, free_only={}, vaaya_models=['m']))
        connection = http.client.HTTPConnection('127.0.0.1', self.gateway.server_address[1], timeout=10)
        with contextlib.closing(connection):
            connection.request('GET', '/all/v1/models', headers={'Authorization': 'Bearer token'})
            self.assertEqual([x['id'] for x in json.loads(connection.getresponse().read())['data']], names[:1])

    def test_message_header_is_one_safe_line(self):
        self.answers = [(400, {'error': {'message': 'bad\r\nX-Evil: 1 ä ' + KEY}})]
        self.send()
        self.assertEqual(self.headers['X-Router-Message'], 'bad X-Evil: 1 [hidden]')
        self.assertNotIn('X-Evil', self.headers)

    def test_catalog_lists_details_and_third_party_models(self):
        name = self.route('munito', 'deepseek-ai/deepseek-v4.1-flash-1214')
        r.update_config(lambda c: c.update(all_models=[name], all_labels={name: 'Munito AI · x'}, munito_free={'models': ['deepseek-ai/deepseek-v4.1-flash-1214']},
                                           nvidia_models=['n'], visibility={'hidden_providers': ['codex', 'pool', 'pool-only', 'claude'], 'hidden_models': []}))
        connection = http.client.HTTPConnection('127.0.0.1', self.gateway.server_address[1], timeout=10)
        with contextlib.closing(connection):
            connection.request('GET', '/all/v1/models', headers={'Authorization': 'Bearer token'})
            row = json.loads(connection.getresponse().read())['data'][0]
        self.assertEqual((row['free'], row['request_cap'], row['context'], row['reasoning_efforts']), (True, 256000, 1048576, ['off', 'low', 'high', 'max']))
        models, routes = r._all_catalog()
        self.assertEqual([(x['labelOverride'], routes[x['name']]) for x in models if 'NVIDIA' in x['labelOverride']], [('NVIDIA NIM · n', ['nvidia', 'n'])])

    IMAGE = {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/png', 'data': 'AA=='}}

    def kilo(self, **values):
        models = ['kilo-auto/free', 'text:free', 'openrouter/free', 'eyes:free', 'other:free']
        r.update_config(lambda c: c.update(dict(kilo_models=models, kilo_free={'checked': time.time(), 'models': models},
                                                kilo_vision={x: x in ('openrouter/free', 'eyes:free', 'other:free') for x in models}), **values))

    def test_model_list_stores_which_models_read_images(self):
        rows = [dict(id=name, isFree=True, pricing={'prompt': '0', 'completion': '0'}, **extra) for name, extra in (
            ('eyes', {'architecture': {'input_modalities': ['text', 'image']}}), ('text', {'architecture': {'input_modalities': ['text']}}),
            ('unknown', {}), ('odd', {'architecture': {'input_modalities': 'image'}}))]
        self.catalog['/api/v1/models'] = {'data': rows}
        r.api_models('kilo')
        self.assertEqual(r.config()['kilo_vision'], {'eyes': True, 'text': False})
        self.assertEqual([r.model_details('kilo', x, r.config()).get('vision') for x in ('eyes', 'text', 'unknown')], [True, False, None])

    def test_automatic_model_sends_images_to_a_model_that_reads_them(self):
        self.kilo()
        nested = {'type': 'tool_result', 'tool_use_id': 'x', 'content': [self.IMAGE]}
        for content in ([self.IMAGE], [nested]):
            self.assertEqual(self.send('kilo', 'kilo-auto/free', messages=[{'role': 'user', 'content': content}])[0], 200)
            self.assertEqual(self.requests[-1][2]['model'], 'eyes:free')
        self.send('kilo', 'kilo-auto/free')
        self.assertEqual(self.requests[-1][2]['model'], 'kilo-auto/free')
        self.assertTrue(r.model_details('kilo', 'kilo-auto/free', r.config())['vision'])

    def test_automatic_model_tries_the_next_image_model_when_one_is_unavailable(self):
        self.kilo()
        self.answers = [(503, {'error': {'message': 'Service Unavailable'}})]
        self.assertEqual(self.send('kilo', 'kilo-auto/free', messages=[{'role': 'user', 'content': [self.IMAGE]}])[0], 200)
        self.assertEqual([x[2]['model'] for x in self.requests], ['eyes:free', 'other:free'])

    def test_text_model_refuses_images_and_names_models_that_read_them(self):
        self.kilo()
        status, data = self.send('kilo', 'text:free', messages=[{'role': 'user', 'content': [self.IMAGE]}])
        self.assertEqual((status, self.requests), (400, []))
        self.assertIn('text:free cannot read images', data.decode())
        self.assertIn('eyes:free', data.decode())

    def test_model_selection_marks_models_without_image_support(self):
        self.kilo()
        with patch.object(r, '_discover_models', return_value=({x: ['text:free', 'eyes:free'] if x == 'kilo' else [] for x, _ in r.catalog_providers()}, None)):
            row = next(x for x in r.model_options()['providers'] if x['id'] == 'kilo')
        self.assertEqual({x['id']: x['images'] for x in row['models']}, {'text:free': False, 'eyes:free': True})

    def test_unknown_image_support_is_left_to_the_provider(self):
        self.assertEqual(self.send(messages=[{'role': 'user', 'content': [self.IMAGE]}])[0], 200)

    NO_MESSAGES = (400, {'error': {'message': 'This model does not support the messages API, please use any of: chat_completions'}})

    def test_chat_completions_replace_an_unsupported_messages_api(self):
        self.kilo()
        tools = [{'type': 'web_search_20250305', 'name': 'web_search'}, {'name': 'Read', 'input_schema': {'type': 'object'}}]
        for stream in (False, True):
            with self.subTest(stream=stream):
                r.CHAT_ONLY.clear()
                self.requests.clear()
                self.answers = [self.NO_MESSAGES]
                status, data = self.send('kilo', 'text:free', tools=tools, stream=stream)
                self.assertEqual(status, 200)
                self.assertIn(b'message', data)
                self.assertEqual([x[0] for x in self.requests], ['/api/v1/messages', '/api/v1/chat/completions'])
                self.assertEqual([x['function']['name'] for x in self.requests[1][2]['tools']], ['Read'])
                self.send('kilo', 'text:free')
                self.assertEqual(self.requests[-1][0], '/api/v1/chat/completions')
                self.send('kilo', 'eyes:free')
                self.assertEqual(self.requests[-1][0], '/api/v1/messages')

    def test_missing_messages_path_falls_back(self):
        for status in (404, 405, 501):
            with self.subTest(status=status):
                r.CHAT_ONLY.clear()
                self.requests.clear()
                self.answers = [(status, b'Not Found')]
                self.assertEqual(self.send()[0], 200)
                self.assertEqual(len(self.requests), 2)

    def test_first_error_stays_when_chat_completions_fail_too(self):
        r.CHAT_ONLY.clear()
        self.answers = [(404, {'error': {'message': 'Unknown model m'}}), (404, {'error': {'message': 'other'}})]
        status, data = self.send()
        self.assertEqual(status, 404)
        self.assertIn('Unknown model m', data.decode())
        self.assertFalse(r.CHAT_ONLY)

    def test_limit_of_chat_completions_is_reported(self):
        r.CHAT_ONLY.clear()
        self.answers = [self.NO_MESSAGES, (429, {'error': {'message': 'slow down'}}, {'Retry-After': '20'})]
        status, data = self.send()
        self.assertEqual(status, 429)
        self.assertIn('slow down', data.decode())

    def test_other_errors_do_not_fall_back(self):
        r.CHAT_ONLY.clear()
        for status in (400, 401, 403, 429, 500, 503):
            with self.subTest(status=status), patch.object(r, 'ledger', return_value=r.ledger()):
                self.requests.clear()
                self.answers = [(status, {'error': {'message': 'messages: text is too long'}})]
                self.send(model=f'm{status}')
                self.assertEqual(len(self.requests), 1)

    def test_refused_requests_never_change_the_account(self):
        r.update_config(lambda c: c.update(provider_accounts={'vaaya': {'selected': 'a', 'items': [{'id': 'a', 'title': 'A', 'origin': 'x'}, {'id': 'b', 'title': 'B', 'origin': 'x'}]}}))
        self.answers = [(429, {'error': {'message': 'slow'}})]
        self.assertEqual(self.send()[0], 429)
        self.assertEqual(r.config()['provider_accounts']['vaaya']['selected'], 'a')
        self.assertEqual(len(self.requests), 1)

    def test_affinity_is_stable_per_chat(self):
        seen = []
        first, other = {'role': 'user', 'content': 'hi'}, {'role': 'user', 'content': 'other'}
        later = [first, {'role': 'assistant', 'content': 'a'}, {'role': 'user', 'content': 'b'}]
        for messages in ([first], later, [other]):
            self.send('munito', messages=messages, metadata={'user_id': 'private-id'})
            path, headers, body = self.requests[-1]
            seen.append(next(v for k, v in headers.items() if k.lower() == 'x-session-affinity'))
            self.assertNotIn('private-id', json.dumps([headers, body]))
        self.assertEqual(seen[0], seen[1])
        self.assertNotEqual(seen[0], seen[2])

    def test_long_chat_without_cache_data_is_not_stopped(self):
        messages = []
        for step in range(5):
            messages += [{'role': 'user', 'content': f'step {step} ' + 'x' * 2000}]
            self.assertEqual(self.send('vaaya', messages=messages)[0], 200)
            messages += [{'role': 'assistant', 'content': 'ok'}]

    def test_request_over_the_byte_cap(self):
        status, data = self.send('vaaya', messages=[{'role': 'user', 'content': 'x' * 524289}])
        self.assertEqual((status, self.requests), (413, []))
        self.assertIn(b'512 KB', data)

    def test_output_cap_lowers_max_tokens(self):
        self.send('vaaya', max_tokens=32000)
        self.assertEqual(self.requests[-1][2]['max_tokens'], 8192)
        self.send('vaaya', max_tokens=10)
        self.assertEqual(self.requests[-1][2]['max_tokens'], 10)

    def test_free_caps_do_not_apply_to_paid_models(self):
        status, _ = self.send('vaaya', 'paid', max_tokens=32000, messages=[{'role': 'user', 'content': 'x' * 524289}])
        self.assertEqual((status, self.requests[-1][2]['max_tokens']), (200, 32000))
        service = next(x for x in r.usage_data()['services'] if x['name'] == 'Vaaya')
        self.assertEqual((service['free_use'], service['free_limits'], service['request_cap_kb']), (False, [], 0))
        self.send('vaaya', 'm')
        service = next(x for x in r.usage_data()['services'] if x['name'] == 'Vaaya')
        self.assertEqual({x['label']: x['used'] for x in service['free_limits']}, {'Tokens per day': 30002, 'Requests per minute': 1})

    def test_redirect_is_not_followed(self):
        self.answers = [(302, {}, {'Location': self.origin + '/elsewhere'})]
        status, _ = self.send()
        self.assertEqual((status, len(self.requests)), (502, 1))

    def test_effort(self):
        self.send('nvidia', 'moonshotai/kimi-k3.1-pro', router_effort='max')
        self.assertEqual(self.requests[-1][2]['reasoning_effort'], 'max')
        self.send('nvidia', 'moonshotai/kimi-k3.1-pro', output_config={'effort': 'xhigh'})
        self.assertEqual(self.requests[-1][2]['reasoning_effort'], 'max')
        self.send('nvidia', 'other', output_config={'effort': 'high'})
        self.assertNotIn('reasoning_effort', self.requests[-1][2])
        self.send('munito', 'deepseek-ai/deepseek-v4.1-flash-1214', router_effort='low')
        self.assertEqual(self.requests[-1][2]['output_config'], {'effort': 'low'})
        self.send('munito', 'deepseek-ai/deepseek-v4.1-flash-1214', output_config={'effort': 'medium'})
        self.assertEqual(self.requests[-1][2]['output_config'], {'effort': 'high'})

    def test_single_service_route(self):
        r.update_config(lambda c: c.update(vaaya_models=['m'], vaaya_model='m'))
        connection = http.client.HTTPConnection('127.0.0.1', self.gateway.server_address[1], timeout=10)
        with contextlib.closing(connection):
            connection.request('POST', '/vaaya/v1/messages', json.dumps({'model': 'x', 'messages': [{'role': 'user', 'content': 'a'}]}), {'Authorization': 'Bearer token'})
            self.assertEqual(connection.getresponse().status, 200)
        self.assertEqual(self.requests[0][2]['model'], 'm')


if __name__ == '__main__':
    unittest.main()
