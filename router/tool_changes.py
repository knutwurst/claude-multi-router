"""Claude Code changes tools and reasoning effort inside the chat. Other services only know the plain request fields."""

import re


def portable_patterns(value):
    """Writes the NUL escape in JSON Schema patterns as \\x00. GLM rejects tools whose patterns contain \\0."""
    if isinstance(value, list):
        return [portable_patterns(x) for x in value]
    if not isinstance(value, dict):
        return value
    return {k: re.sub(r'(?<!\\)((?:\\\\)*)\\0(?!\d)', r'\1\\x00', v) if k == 'pattern' and isinstance(v, str) else portable_patterns(v) for k, v in value.items()}


def _name(tool):
    if not isinstance(tool, dict):
        return None
    return tool.get('tool_name') or tool.get('name')


def _rewrite(content, change):
    """Applies each tool change in order and returns the content without these blocks."""
    out = []
    for block in content:
        kind = block.get('type') if isinstance(block, dict) else None
        if kind in ('tool_addition', 'tool_removal'):
            change(kind, block.get('tool'))
            if block.get('cache_control') and out and isinstance(out[-1], dict):
                out[-1] = {'cache_control': block['cache_control'], **out[-1]}
        elif kind == 'tool_reference':
            change('tool_addition', block)
            out.append({'type': 'text', 'text': f'Tool loaded: {_name(block)}'})
        elif kind == 'tool_result' and isinstance(block.get('content'), list):
            out.append({**block, 'content': _rewrite(block['content'], change)})
        else:
            out.append(block)
    return out


def _uses_changes(content):
    return isinstance(content, list) and any(
        isinstance(x, dict) and (x.get('type') in ('tool_addition', 'tool_removal', 'tool_reference') or _uses_changes(x.get('content')))
        for x in content)


def flatten(body):
    """Returns the request with the current tools and reasoning effort in the plain request fields."""
    return _flatten_tools(_flatten_messages(body))


def _flatten_messages(body):
    """Keeps role and content of each message. The last effort set on a message applies to the request."""
    messages = body.get('messages') if isinstance(body.get('messages'), list) else []
    if not any(isinstance(x, dict) and x.keys() - {'role', 'content'} for x in messages):
        return body
    out = dict(body)
    result = []
    for message in messages:
        if isinstance(message, dict):
            config = message.get('output_config')
            if isinstance(config, dict) and isinstance(config.get('effort'), str):
                top = out.get('output_config')
                out['output_config'] = {**(top if isinstance(top, dict) else {}), 'effort': config['effort']}
            message = {k: message[k] for k in ('role', 'content') if k in message}
            if message.get('role') == 'system' and not message.get('content'):
                continue
        result.append(message)
    out['messages'] = result
    return out


def _flatten_tools(body):
    messages = body.get('messages') if isinstance(body.get('messages'), list) else []
    tools = [x for x in body.get('tools') or [] if isinstance(x, dict)] if isinstance(body.get('tools'), list) else []
    if not any(x.get('defer_loading') for x in tools) and not any(isinstance(x, dict) and _uses_changes(x.get('content')) for x in messages):
        return body
    known = {x.get('name'): {k: v for k, v in x.items() if k != 'defer_loading'} for x in tools}
    active = {x.get('name'): known[x.get('name')] for x in tools if not x.get('defer_loading')}

    def change(kind, tool):
        if isinstance(tool, dict) and isinstance(tool.get('definition'), dict):
            tool = tool['definition']
            known[tool.get('name')] = {k: v for k, v in tool.items() if k != 'defer_loading'}
        name = _name(tool)
        if kind == 'tool_removal':
            active.pop(name, None)
        elif name in known:
            active[name] = known[name]

    result = []
    for message in messages:
        content = message.get('content') if isinstance(message, dict) else None
        if _uses_changes(content):
            content = _rewrite(content, change)
            if not content:
                continue
            message = {**message, 'content': content}
        result.append(message)
    out = {**body, 'messages': result, 'tools': list(active.values())}
    if not active:
        del out['tools']
    return out
