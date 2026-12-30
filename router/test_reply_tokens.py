import json
import unittest
from unittest.mock import patch

import isolated_home
import router as r


class ReplyTokenTests(unittest.TestCase):
    def test_handler_json_and_sse_use_coordinator_usage_after_delegation(self):
        class FakeHandler:
            do_GET = r.Handler.do_GET
            def __init__(self, stream):
                self.headers = {'Authorization': 'Bearer token', 'Content-Length': '2'}
                self.path = '/hybrid/v1/messages'; self.command = 'POST'
                self.rfile = __import__('io').BytesIO(b'{}')
                self.server = type('Server', (), {'token': 'token'})()
                self.responses = []
            def send_response(self, status): self.status = status
            def send_header(self, *args): pass
            def end_headers(self): pass
            @property
            def wfile(self): return self
            def write(self, data): self.responses.append(data)
            def reply(self, status, data, mime='application/json'):
                self.responses.append(data if isinstance(data, bytes) else json.dumps(data).encode())
        for streaming in (False, True):
            with self.subTest(streaming=streaming):
                handler = FakeHandler(streaming)
                def hybrid(_d, meter):
                    meter.update(input=41, output=12, measured=True)
                    meter['reply_usage'] = {'input': 3, 'output': 2, 'measured': True}
                    return {'type': 'text', 'text': 'ok'}
                with patch.object(r, 'hybrid', side_effect=hybrid), patch.object(r, '_record_usage'), \
                     patch.object(r.json, 'loads', return_value={'stream': streaming, 'model': 'hybrid'}):
                    handler.do_GET()
                payload = b''.join(x if isinstance(x, bytes) else b'' for x in handler.responses)
                if streaming:
                    parsed = [json.loads(line[6:]) for line in payload.decode().splitlines() if line.startswith('data: ')]
                    start = next(x['message'] for x in parsed if x['type'] == 'message_start')
                    delta = next(x for x in parsed if x['type'] == 'message_delta')
                    self.assertEqual(start['usage'], {'input_tokens': 3, 'output_tokens': 0})
                    self.assertEqual(delta['usage'], {'output_tokens': 2})
                else:
                    msg = json.loads(payload)
                    self.assertEqual(msg['usage'], {'input_tokens': 3, 'output_tokens': 2})

    def test_events_uses_measured_output_cumulatively(self):
        msg = {
            'content': [{'type': 'text', 'text': 'ok'}],
            'stop_reason': 'end_turn',
            'usage': {'input_tokens': 17, 'output_tokens': 9},
        }
        events = list(r.events(msg))
        start = next(body['message'] for name, body in events if name == 'message_start')
        delta = next(body for name, body in events if name == 'message_delta')
        self.assertEqual(start['usage'], {'input_tokens': 17, 'output_tokens': 0})
        self.assertEqual(delta['usage'], {'output_tokens': 9})

    def test_handler_json_and_sse_use_metered_claude_tokens(self):
        class FakeHandler:
            do_GET = r.Handler.do_GET

            def __init__(self, stream):
                self.headers = {'Authorization': 'Bearer token', 'Content-Length': '2'}
                self.path = '/claude/v1/messages'
                self.command = 'POST'
                self.rfile = __import__('io').BytesIO(b'{}')
                self.server = type('Server', (), {'token': 'token'})()
                self.stream = stream
                self.responses = []

            def send_response(self, status): self.status = status
            def send_header(self, *args): pass
            def end_headers(self): pass
            @property
            def wfile(self): return self
            def write(self, data): self.responses.append(data)
            def reply(self, status, data, mime='application/json'):
                self.status = status
                self.mime = mime
                self.responses.append(data if isinstance(data, bytes) else json.dumps(data).encode())

        for streaming in (False, True):
            with self.subTest(streaming=streaming):
                handler = FakeHandler(streaming)
                def claude(_d, meter, _limits):
                    meter.update(input=41, output=12, measured=True)
                    return {'type': 'text', 'text': 'ok'}
                with patch.object(r, 'claude_request', side_effect=claude), \
                     patch.object(r, '_record_usage'):
                    with patch.object(r.json, 'loads', return_value={'stream': streaming, 'model': 'claude'}):
                        handler.do_GET()
                payload = b''.join(x if isinstance(x, bytes) else b'' for x in handler.responses)
                if streaming:
                    parsed = [json.loads(line[6:]) for line in payload.decode().splitlines() if line.startswith('data: ')]
                    start = next(x['message'] for x in parsed if x['type'] == 'message_start')
                    delta = next(x for x in parsed if x['type'] == 'message_delta')
                    self.assertEqual(start['usage'], {'input_tokens': 41, 'output_tokens': 0})
                    self.assertEqual(delta['usage'], {'output_tokens': 12})
                else:
                    msg = json.loads(payload)
                    self.assertEqual(msg['usage'], {'input_tokens': 41, 'output_tokens': 12})


if __name__ == '__main__':
    unittest.main()
