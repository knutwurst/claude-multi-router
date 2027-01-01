import json
import uuid

STOP_REASONS = {'stop': 'end_turn', 'length': 'max_tokens', 'tool_calls': 'tool_use', 'function_call': 'tool_use', 'content_filter': 'refusal'}


def _blocks(content):
    return [{'type': 'text', 'text': content}] if isinstance(content, str) else content or []


def _part(block):
    if block.get('type') == 'text':
        return {'type': 'text', 'text': block.get('text', '')}
    if block.get('type') == 'image':
        source = block.get('source') or {}
        if source.get('type') == 'url':
            return {'type': 'image_url', 'image_url': {'url': source['url']}}
        if source.get('type') == 'base64':
            return {'type': 'image_url', 'image_url': {'url': f"data:{source['media_type']};base64,{source['data']}"}}
    raise ValueError(f"This service does not support {block.get('type')} content.")


def _text_or_parts(parts):
    return '\n\n'.join(x['text'] for x in parts) if all(x['type'] == 'text' for x in parts) else parts


def _user(content):
    results, parts, images = [], [], []
    for block in _blocks(content):
        if block.get('type') != 'tool_result':
            parts.append(_part(block))
            continue
        inner = [_part(x) for x in _blocks(block.get('content'))]
        text = '\n\n'.join(x['text'] for x in inner if x['type'] == 'text')
        images += [x for x in inner if x['type'] != 'text']
        results.append({'role': 'tool', 'tool_call_id': block['tool_use_id'], 'content': ('Error: ' if block.get('is_error') else '') + text})
    parts = images + parts
    return results + ([{'role': 'user', 'content': _text_or_parts(parts)}] if parts else [])


def _assistant(content, replay_reasoning):
    texts, calls, thoughts = [], [], []
    for block in _blocks(content):
        kind = block.get('type')
        if kind == 'text':
            texts.append(block.get('text', ''))
        elif kind == 'tool_use':
            calls.append({'id': block['id'], 'type': 'function', 'function': {
                'name': block['name'], 'arguments': json.dumps(block.get('input') or {}, ensure_ascii=False)}})
        elif kind == 'thinking':
            thoughts.append(block.get('thinking') or '')
        elif kind != 'redacted_thinking':
            raise ValueError(f'This service does not support {kind} content.')
    if not texts and not calls:
        return []
    message = {'role': 'assistant', 'content': '\n\n'.join(texts) if texts else None}
    if calls:
        message['tool_calls'] = calls
        if replay_reasoning and any(thoughts):
            message['reasoning_content'] = '\n'.join(thoughts)
    return [message]


def _tool_choice(choice):
    kind = choice.get('type')
    return {'type': 'function', 'function': {'name': choice['name']}} if kind == 'tool' else 'required' if kind == 'any' else kind


def to_chat(body, model, effort, replay_reasoning):
    messages = []
    system = '\n\n'.join(x.get('text', '') for x in _blocks(body.get('system')) if x.get('type') == 'text')
    if system:
        messages.append({'role': 'system', 'content': system})
    for message in body.get('messages') or []:
        role = message.get('role')
        if role == 'assistant':
            messages += _assistant(message.get('content'), replay_reasoning)
        elif role == 'system':
            messages.append({'role': 'system', 'content': _text_or_parts([_part(x) for x in _blocks(message.get('content'))])})
        else:
            messages += _user(message.get('content'))
    out = {'model': model, 'messages': messages}
    for key in ('max_tokens', 'temperature', 'top_p'):
        if body.get(key) is not None:
            out[key] = body[key]
    if body.get('stop_sequences'):
        out['stop'] = body['stop_sequences']
    if body.get('tools'):
        if any(x.get('type') not in (None, 'custom') for x in body['tools']):
            raise ValueError('This service does not support server tools.')
        out['tools'] = [{'type': 'function', 'function': {
            'name': x['name'], **({'description': x['description']} if x.get('description') else {}),
            'parameters': x.get('input_schema') or {'type': 'object'}}} for x in body['tools']]
        choice = body.get('tool_choice')
        if isinstance(choice, dict):
            out['tool_choice'] = _tool_choice(choice)
            if choice.get('disable_parallel_tool_use'):
                out['parallel_tool_calls'] = False
    form = (body.get('output_config') or {}).get('format')
    if isinstance(form, dict) and form.get('type') == 'json_schema':
        out['response_format'] = {'type': 'json_schema', 'json_schema': {'name': 'answer', 'schema': form.get('schema') or {}}}
    if effort is not None:
        out['reasoning_effort'] = effort
    if body.get('stream'):
        out.update(stream=True, stream_options={'include_usage': True})
    return out


def _usage(value):
    value = value if isinstance(value, dict) else {}
    count = lambda x: x if type(x) is int and x >= 0 else 0
    total = count(value.get('prompt_tokens'))
    details = value.get('prompt_tokens_details')
    cached = details.get('cached_tokens') if isinstance(details, dict) else None
    out = {'input_tokens': total, 'output_tokens': count(value.get('completion_tokens'))}
    if type(cached) is int and 0 <= cached <= total:
        out.update(input_tokens=total - cached, cache_read_input_tokens=cached)
    return out


CUT_CALL = 'The answer reached the output limit inside a tool call.'


def _arguments(text):
    try:
        value = json.loads(text or '{}')
    except ValueError:
        value = None
    if not isinstance(value, dict):
        raise ValueError('The service returned an incomplete tool call.')
    return value


def _error_text(error):
    return str(error.get('message') or error.get('code') or 'Unknown error') if isinstance(error, dict) else str(error)


def _call_id(value):
    return value if isinstance(value, str) and value else 'toolu_' + uuid.uuid4().hex


def from_chat(data, model):
    if isinstance(data, dict) and data.get('error'):
        raise ValueError(_error_text(data['error']))
    try:
        choice = data['choices'][0]
        message = choice['message']
        content = []
        thought = message.get('reasoning_content') or message.get('reasoning')
        if isinstance(thought, str) and thought:
            content.append({'type': 'thinking', 'thinking': thought, 'signature': ''})
        if message.get('content'):
            content.append({'type': 'text', 'text': message['content']})
        for call in message.get('tool_calls') or []:
            content.append({'type': 'tool_use', 'id': _call_id(call.get('id')), 'name': call['function']['name'], 'input': _arguments(call['function'].get('arguments'))})
    except (KeyError, IndexError, TypeError, AttributeError):
        raise ValueError('The service returned an invalid reply.') from None
    used_tool = any(x['type'] == 'tool_use' for x in content)
    if used_tool and choice.get('finish_reason') == 'length':
        raise ValueError(CUT_CALL)
    return {'id': 'msg_' + uuid.uuid4().hex, 'type': 'message', 'role': 'assistant', 'model': data.get('model') or model, 'content': content,
            'stop_reason': 'tool_use' if used_tool else STOP_REASONS.get(choice.get('finish_reason'), 'end_turn'), 'stop_sequence': None, 'usage': _usage(data.get('usage'))}


class ChatStream:
    def __init__(self, source, model):
        self.source, self.model = source, model
        self.pending = b''
        self.out = []
        self.started = self.ended = False
        self.index = -1
        self.open = None
        self.calls = {}
        self.finish = None
        self.usage = None

    def read1(self, n):
        while not self.out and not self.ended:
            data = self.source.read1(n)
            if not data:
                self._line(self.pending)
                self._finish()
                break
            self.pending += data
            while b'\n' in self.pending and not self.ended:
                line, self.pending = self.pending.split(b'\n', 1)
                self._line(line)
        data, self.out = b''.join(self.out), []
        return data

    def _emit(self, kind, **value):
        self.out.append(f'event: {kind}\ndata: {json.dumps(dict(type=kind, **value))}\n\n'.encode())

    def _fail(self, message):
        if not self.ended:
            self._emit('error', error={'type': 'api_error', 'message': message[:500]})
            self.ended = True

    def _start(self, model=None):
        if not self.started:
            self.started = True
            self._emit('message_start', message={
                'id': 'msg_' + uuid.uuid4().hex, 'type': 'message', 'role': 'assistant', 'model': model or self.model, 'content': [],
                'stop_reason': None, 'stop_sequence': None, 'usage': {'input_tokens': 0, 'output_tokens': 0}})

    def _close(self):
        if self.open is not None:
            self._emit('content_block_stop', index=self.index)
            self.open = None

    def _block(self, kind, block):
        if self.open != kind:
            self._close()
            self.index += 1
            self.open = kind
            self._emit('content_block_start', index=self.index, content_block=block)

    def _delta(self, **value):
        self._emit('content_block_delta', index=self.index, delta=value)

    def _line(self, line):
        line = line.strip()
        if self.ended or not line.startswith(b'data:'):
            return
        text = line[5:].strip()
        if text == b'[DONE]':
            return self._finish()
        try:
            self._chunk(json.loads(text))
        except (ValueError, TypeError, AttributeError, KeyError, IndexError):
            self._fail('The service returned an invalid stream.')

    def _chunk(self, chunk):
        if chunk.get('error'):
            return self._fail(_error_text(chunk['error']))
        self._start(chunk.get('model'))
        if isinstance(chunk.get('usage'), dict):
            self.usage = chunk['usage']
        if not chunk.get('choices'):
            return
        choice = chunk['choices'][0]
        delta = choice.get('delta') or {}
        thought = delta.get('reasoning_content') or delta.get('reasoning')
        if isinstance(thought, str) and thought:
            self._block('thinking', {'type': 'thinking', 'thinking': '', 'signature': ''})
            self._delta(type='thinking_delta', thinking=thought)
        if delta.get('content'):
            self._block('text', {'type': 'text', 'text': ''})
            self._delta(type='text_delta', text=delta['content'])
        for part in delta.get('tool_calls') or []:
            call = self.calls.setdefault(part.get('index', 0), {'id': None, 'name': '', 'arguments': ''})
            function = part.get('function') or {}
            call['id'] = call['id'] or part.get('id')
            call['name'] = call['name'] or function.get('name') or ''
            call['arguments'] += function.get('arguments') or ''
        if delta.get('tool_calls') and not self.out:
            self._emit('ping')
        self.finish = choice.get('finish_reason') or self.finish

    def _finish(self):
        if self.ended:
            return
        if self.finish is None:
            return self._fail('The service ended the stream early.')
        self._close()
        if self.calls and self.finish == 'length':
            return self._fail(CUT_CALL)
        if any(not x['name'] for x in self.calls.values()):
            return self._fail('The service returned a tool call without a name.')
        try:
            ready = [(x, self.calls[x], _arguments(self.calls[x]['arguments'])) for x in sorted(self.calls)]
        except ValueError as error:
            return self._fail(str(error))
        for index, call, arguments in ready:
            self._block(('tool', index), {'type': 'tool_use', 'id': _call_id(call['id']), 'name': call['name'], 'input': {}})
            self._delta(type='input_json_delta', partial_json=json.dumps(arguments, ensure_ascii=False))
            self._close()
        self._emit('message_delta', delta={'stop_reason': 'tool_use' if self.calls else STOP_REASONS.get(self.finish, 'end_turn'), 'stop_sequence': None}, usage=_usage(self.usage))
        self._emit('message_stop')
        self.ended = True
