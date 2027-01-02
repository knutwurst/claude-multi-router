import io
import unittest
from unittest.mock import patch

import isolated_home
import router as r


class DisconnectTests(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(r, 'RETRY_DELAYS', ())
        patcher.start()
        self.addCleanup(patcher.stop)

    def handler(self):
        h = object.__new__(r.Handler)
        h.headers = {'Authorization': 'Bearer token', 'Content-Length': '2'}
        h.path = '/deepseek/v1/messages'
        h.command = 'POST'
        h.server = type('Server', (), {'token': 'token'})()
        h.rfile = io.BytesIO(b'{}')
        h.wfile = type('Writer', (), {'write': lambda self, data: (_ for _ in ()).throw(BrokenPipeError())})()
        h.responses = []
        h.send_response = lambda status: h.responses.append(status)
        h.send_header = lambda *args: None
        h.end_headers = lambda: None
        return h

    def test_stream_disconnect_after_headers_does_not_send_second_response(self):
        class Response:
            headers = {'Content-Type': 'text/event-stream'}
            def __enter__(self): return self
            def __exit__(self, *args): return None
            def read1(self, size): return b'data: partial\n\n'

        h = self.handler()
        recorded = []
        with patch.object(r, 'config', return_value={'deepseek_key': 'key', 'deepseek_models': ['model']}), \
             patch.object(r.urllib.request, 'urlopen', return_value=Response()), \
             patch.object(r, '_record_usage', side_effect=lambda *a, **k: recorded.append(k['error'])):
            h.do_GET()
        self.assertEqual(h.responses, [200])
        self.assertTrue(h.close_connection)
        self.assertEqual(recorded, [True])

    def test_upstream_break_after_one_chunk_on_unified_route(self):
        class Response:
            headers = {'Content-Type':'text/event-stream'}
            sent = False
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read1(self, size):
                if self.sent: raise ConnectionResetError()
                self.sent = True
                return b'data: partial\n\n'

        h = self.handler()
        h.path = '/all/v1/messages'
        body = b'{"model":"route"}'
        h.headers['Content-Length'] = str(len(body))
        h.rfile = io.BytesIO(body)
        h.wfile = io.BytesIO()
        cfg = {'deepseek_key':'test','all_routes':{'route':['deepseek','deepseek-flash']}}
        with patch.object(r,'config',return_value=cfg), patch.object(r.urllib.request,'urlopen',return_value=Response()), patch.object(r,'_record_usage') as record:
            h.do_POST()
        self.assertEqual(h.responses,[200])
        self.assertTrue(h.close_connection)
        self.assertEqual(h.wfile.getvalue(),b'data: partial\n\n')
        self.assertTrue(record.call_args.kwargs['error'])

    def test_error_before_headers_keeps_normal_502_response(self):
        h = self.handler()
        h.rfile = io.BytesIO(b'not-json')
        h.wfile = io.BytesIO()
        with patch.object(r, '_record_usage'):
            h.do_GET()
        self.assertEqual(h.responses, [502])
        self.assertFalse(getattr(h, 'close_connection', False))

    def test_incomplete_streams_keep_usage_and_model_on_both_routes(self):
        chunk = (b'data: {"type":"message_start","message":{"model":"actual-model",'
                 b'"usage":{"input_tokens":7,"output_tokens":2}}}\n\n'
                 b'data: {"type":"error","error":{"type":"api_error"}}\n\n')
        for path in ('/deepseek/v1/messages', '/all/v1/messages'):
            with self.subTest(path=path):
                class Response:
                    headers = {'Content-Type': 'text/event-stream'}
                    def __enter__(self): return self
                    def __exit__(self, *args): return None
                    def __init__(self): self.sent = False
                    def read1(self, size):
                        if self.sent: return b''
                        self.sent = True
                        return chunk

                h = self.handler()
                h.path = path
                h.wfile = io.BytesIO()
                if path.startswith('/all'):
                    body = b'{"model":"route"}'
                    h.headers['Content-Length'] = str(len(body))
                    h.rfile = io.BytesIO(body)
                    cfg = {'deepseek_key': 'key', 'all_routes': {'route': ['deepseek', 'deepseek-flash']}}
                else:
                    cfg = {'deepseek_key': 'key', 'deepseek_models': ['model']}
                with patch.object(r, 'config', return_value=cfg), \
                     patch.object(r.urllib.request, 'urlopen', return_value=Response()), \
                     patch.object(r, '_record_usage') as record:
                    h.do_GET()
                self.assertEqual(h.responses, [200])
                self.assertTrue(record.call_args.kwargs['error'])
                usage = record.call_args.kwargs['usage']
                self.assertEqual(usage['input'], 7)
                self.assertEqual(usage['output'], 2)
                self.assertEqual(usage['actual_model'], 'actual-model')


if __name__ == '__main__':
    unittest.main()
