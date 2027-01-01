import io
import json
import unittest

import openai_chat as chat


def user(text):
    return {'role': 'user', 'content': text}


def sse(*chunks, done=True):
    text = ''.join('data: ' + json.dumps(x, ensure_ascii=False) + '\n\n' for x in chunks)
    return (text + ('data: [DONE]\n\n' if done else '')).encode()


def delta(finish=None, **value):
    return {'id': 'c1', 'model': 'real', 'choices': [{'index': 0, 'delta': value, 'finish_reason': finish}]}


def call(index, name=None, arguments='', id=None):
    return {'index': index, **({'id': id} if id else {}), 'function': {**({'name': name} if name else {}), 'arguments': arguments}}


class Slow(io.BytesIO):
    def read1(self, n):
        return super().read(1)


def run(source):
    stream = chat.ChatStream(source, 'asked')
    data = b''
    while part := stream.read1(8192):
        data += part
    return [json.loads(line[6:]) for line in data.decode().splitlines() if line.startswith('data: ')]


def blocks(events):
    out = {}
    opened = None
    for event in events:
        if event['type'] == 'content_block_start':
            assert opened is None
            opened = event['index']
            out[opened] = dict(event['content_block'], parts='')
        elif event['type'] == 'content_block_delta':
            assert event['index'] == opened
            d = event['delta']
            out[opened]['parts'] += d.get('text') or d.get('partial_json') or d.get('thinking') or ''
        elif event['type'] == 'content_block_stop':
            assert event['index'] == opened
            opened = None
    return out


TOOLS = {'model': 'x', 'max_tokens': 50, 'stream': True, 'metadata': {'user_id': 'u'}, 'thinking': {'type': 'enabled'},
         'system': [{'type': 'text', 'text': 'rules', 'cache_control': {'type': 'ephemeral'}}, {'type': 'text', 'text': 'more'}],
         'tools': [{'name': 'Read', 'description': 'd', 'input_schema': {'type': 'object'}}],
         'tool_choice': {'type': 'any', 'disable_parallel_tool_use': True},
         'messages': [user('hi'),
                      {'role': 'assistant', 'content': [{'type': 'thinking', 'thinking': 'hm', 'signature': ''}, {'type': 'text', 'text': 'ok'},
                          {'type': 'tool_use', 'id': 't1', 'name': 'Read', 'input': {'p': 'ä'}}, {'type': 'tool_use', 'id': 't2', 'name': 'Read', 'input': {}}]},
                      {'role': 'user', 'content': [{'type': 'text', 'text': 'next'}, {'type': 'tool_result', 'tool_use_id': 't1', 'content': [{'type': 'text', 'text': 'A'}]},
                          {'type': 'tool_result', 'tool_use_id': 't2', 'content': 'B', 'is_error': True}]}]}


class RequestTests(unittest.TestCase):
    def test_converts_a_tool_round_trip(self):
        out = chat.to_chat(TOOLS, 'real', None, False)
        self.assertEqual([x['role'] for x in out['messages']], ['system', 'user', 'assistant', 'tool', 'tool', 'user'])
        system, _, assistant, first, second, last = out['messages']
        self.assertEqual(system['content'], 'rules\n\nmore')
        self.assertEqual([x['id'] for x in assistant['tool_calls']], ['t1', 't2'])
        self.assertEqual(json.loads(assistant['tool_calls'][0]['function']['arguments']), {'p': 'ä'})
        self.assertEqual((first, second['content'], last['content']), ({'role': 'tool', 'tool_call_id': 't1', 'content': 'A'}, 'Error: B', 'next'))
        self.assertEqual(out['tools'], [{'type': 'function', 'function': {'name': 'Read', 'description': 'd', 'parameters': {'type': 'object'}}}])
        self.assertEqual((out['model'], out['tool_choice'], out['parallel_tool_calls'], out['max_tokens']), ('real', 'required', False, 50))
        self.assertEqual(out['stream_options'], {'include_usage': True})
        for text in ('cache_control', 'metadata', 'thinking', 'reasoning'):
            self.assertNotIn(text, json.dumps(out))

    def test_conversion_is_stable(self):
        longer = dict(TOOLS, messages=TOOLS['messages'] + [{'role': 'assistant', 'content': 'done'}, user('again')])
        first, second = chat.to_chat(TOOLS, 'm', None, True), chat.to_chat(longer, 'm', None, True)
        self.assertEqual(second['messages'][:len(first['messages'])], first['messages'])
        self.assertEqual(second['tools'], first['tools'])

    def test_effort_and_reasoning_replay(self):
        out = chat.to_chat(TOOLS, 'm', 'high', True)
        self.assertEqual(out['reasoning_effort'], 'high')
        self.assertEqual(out['messages'][2]['reasoning_content'], 'hm')
        plain = {'messages': [user('a'), {'role': 'assistant', 'content': [{'type': 'thinking', 'thinking': 'x'}, {'type': 'text', 'text': 'b'}]}, user('c')]}
        self.assertNotIn('reasoning_content', json.dumps(chat.to_chat(plain, 'm', None, True)))

    def test_images_and_tool_choices(self):
        image = {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/png', 'data': 'QQ=='}}
        out = chat.to_chat({'messages': [{'role': 'user', 'content': [image, {'type': 'text', 'text': 'what'}]}]}, 'm', None, False)
        self.assertEqual(out['messages'][0]['content'][0], {'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,QQ=='}})
        result = {'type': 'tool_result', 'tool_use_id': 't', 'content': [image]}
        out = chat.to_chat({'messages': [{'role': 'user', 'content': [result]}]}, 'm', None, False)
        self.assertEqual([x['role'] for x in out['messages']], ['tool', 'user'])
        for kind, expected in (({'type': 'auto'}, 'auto'), ({'type': 'none'}, 'none'), ({'type': 'tool', 'name': 'R'}, {'type': 'function', 'function': {'name': 'R'}})):
            self.assertEqual(chat.to_chat(dict(TOOLS, tool_choice=kind), 'm', None, False)['tool_choice'], expected)

    def test_unknown_content_is_rejected(self):
        with self.assertRaises(ValueError):
            chat.to_chat({'messages': [{'role': 'user', 'content': [{'type': 'document'}]}]}, 'm', None, False)


class ReplyTests(unittest.TestCase):
    def test_converts_a_reply(self):
        message = {'content': 'text', 'reasoning_content': 'why', 'tool_calls': [{'id': 'a', 'function': {'name': 'Read', 'arguments': '{"p":1}'}}]}
        out = chat.from_chat({'id': 'x', 'model': 'real', 'choices': [{'message': message, 'finish_reason': 'tool_calls'}],
                              'usage': {'prompt_tokens': 100, 'completion_tokens': 5, 'prompt_tokens_details': {'cached_tokens': 60}}}, 'asked')
        self.assertEqual([x['type'] for x in out['content']], ['thinking', 'text', 'tool_use'])
        self.assertEqual((out['content'][2]['input'], out['stop_reason'], out['model']), ({'p': 1}, 'tool_use', 'real'))
        self.assertEqual(out['usage'], {'input_tokens': 40, 'output_tokens': 5, 'cache_read_input_tokens': 60})

    def test_finish_reasons(self):
        for reason, expected in (('stop', 'end_turn'), ('length', 'max_tokens'), ('content_filter', 'refusal')):
            out = chat.from_chat({'choices': [{'message': {'content': 'a'}, 'finish_reason': reason}]}, 'm')
            self.assertEqual(out['stop_reason'], expected)

    def test_invalid_replies_raise(self):
        for data in ({}, {'choices': []}, {'error': {'message': 'busy'}},
                     {'choices': [{'message': {'tool_calls': [{'id': 'a', 'function': {'name': 'R', 'arguments': '{"p'}}]}}]}):
            with self.assertRaises(ValueError):
                chat.from_chat(data, 'm')


class StreamTests(unittest.TestCase):
    def test_stream_with_text_then_two_tool_calls(self):
        events = run(io.BytesIO(sse(delta(role='assistant', content='Hi'), delta(tool_calls=[call(0, 'Read', '{"a"', 't1')]),
            delta(tool_calls=[call(1, 'Edit', '{"b"', 't2')]), delta(tool_calls=[call(0, arguments=':1}')]),
            delta(tool_calls=[call(1, arguments=':2}')]), delta('tool_calls'))))
        found = blocks(events)
        self.assertEqual(list(found), [0, 1, 2])
        self.assertEqual([(found[i]['name'], found[i]['id'], json.loads(found[i]['parts'])) for i in (1, 2)], [('Read', 't1', {'a': 1}), ('Edit', 't2', {'b': 2})])
        self.assertEqual(found[0]['parts'], 'Hi')
        self.assertEqual(events[-2]['delta']['stop_reason'], 'tool_use')
        self.assertEqual(events[-1]['type'], 'message_stop')
        self.assertEqual(events[0]['message']['model'], 'real')

    def test_stream_split_inside_utf8_and_lines(self):
        source = b': ping\r\n\r\n' + sse(delta(content='Größe'), delta('stop')).replace(b'\n', b'\r\n')
        self.assertEqual(blocks(run(Slow(source)))[0]['parts'], 'Größe')

    def test_reasoning_comes_first(self):
        found = blocks(run(io.BytesIO(sse(delta(reasoning_content='hm'), delta(reasoning='m'), delta(content='a'), delta('stop')))))
        self.assertEqual([(x['type'], x['parts']) for x in found.values()], [('thinking', 'hmm'), ('text', 'a')])

    def test_usage_after_finish_reason(self):
        usage = {'choices': [], 'usage': {'prompt_tokens': 100, 'completion_tokens': 7, 'prompt_tokens_details': {'cached_tokens': 60}}}
        events = run(io.BytesIO(sse(delta(content='a'), delta('stop'), usage)))
        self.assertEqual(events[-2]['usage'], {'input_tokens': 40, 'output_tokens': 7, 'cache_read_input_tokens': 60})

    def test_empty_tool_arguments_become_an_object(self):
        found = blocks(run(io.BytesIO(sse(delta(tool_calls=[call(0, 'Now', '', 't')]), delta('tool_calls')))))
        self.assertEqual(json.loads(found[0]['parts'] or '{}'), {})

    def test_output_limit_inside_a_tool_call_is_an_error(self):
        call = {'index': 0, 'id': 't', 'function': {'name': 'Read', 'arguments': ''}}
        source = io.BytesIO(b''.join(f'data: {json.dumps(x)}\n\n'.encode() for x in (
            {'choices': [{'delta': {'tool_calls': [call]}}]}, {'choices': [{'delta': {}, 'finish_reason': 'length'}]})))
        stream = chat.ChatStream(source, 'm')
        out = b''.join(iter(lambda: stream.read1(9999), b''))
        self.assertIn(b'event: error', out)
        self.assertNotIn(b'tool_use', out)
        with self.assertRaises(ValueError):
            chat.from_chat({'choices': [{'message': {'tool_calls': [call]}, 'finish_reason': 'length'}]}, 'm')

    def test_no_tool_call_is_sent_if_a_later_one_is_broken(self):
        calls = [{'index': i, 'id': str(i), 'function': {'name': 'Read', 'arguments': x}} for i, x in enumerate(('{}', '{"a'))]
        source = io.BytesIO(f"data: {json.dumps({'choices': [{'delta': {'tool_calls': calls}, 'finish_reason': 'tool_calls'}]})}\n\n".encode())
        stream = chat.ChatStream(source, 'm')
        out = b''.join(iter(lambda: stream.read1(9999), b''))
        self.assertIn(b'event: error', out)
        self.assertNotIn(b'tool_use', out)

    def test_cut_stream_is_an_error(self):
        for source in (sse(delta(tool_calls=[call(0, 'Read', '{"a"', 't1')]), done=False), sse(delta(content='a'), done=False), b'',
                       sse(delta(tool_calls=[call(0, 'Read', '{"a"', 't1')]), delta('tool_calls'))):
            kinds = [x['type'] for x in run(io.BytesIO(source))]
            self.assertEqual(kinds[-1], 'error')
            self.assertNotIn('message_stop', kinds)

    def test_finish_without_done_marker_is_complete(self):
        self.assertEqual(run(io.BytesIO(sse(delta(content='a'), delta('stop'), done=False)))[-1]['type'], 'message_stop')

    def test_error_chunk_in_stream(self):
        events = run(io.BytesIO(sse(delta(content='a'), {'error': {'message': 'busy'}})))
        self.assertEqual((events[-1]['type'], events[-1]['error']['message']), ('error', 'busy'))


if __name__ == '__main__':
    unittest.main()
