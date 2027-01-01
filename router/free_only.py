from decimal import Decimal, InvalidOperation

PRICE_AGE = 3600
PAID_OPTIONS = ('models', 'fallbacks', 'plugins', 'provider', 'route', 'service_tier', 'speed')


def _zero(value):
    if isinstance(value, dict):
        return all(_zero(x) for x in value.values())
    if isinstance(value, list):
        return all(_zero(x) for x in value)
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return False
    try:
        return Decimal(str(value)) == 0
    except InvalidOperation:
        return False


def free_models(spec, rows):
    if spec.free_proof != 'price':
        return []
    result = []
    for row in rows:
        pricing = row.get('pricing')
        if (isinstance(pricing, dict) and all(x in pricing for x in spec.price_fields) and _zero(pricing)
                and (not spec.free_flag or row.get(spec.free_flag) is True)):
            result.append(row['id'])
    return result


def service_reason(spec, unfunded, default_address):
    if not default_address:
        return 'The Router cannot check prices at a changed API address.'
    if spec.free_proof == 'account' and not unfunded:
        return f'Confirm in the {spec.label} settings that this account has no balance and no billing.'
    if spec.free_proof is None:
        return f'{spec.label}: {spec.note}' if spec.note else f'{spec.label} gives no proof that its models are free.'
    return ''


def model_reason(spec, model, free, checked, now):
    if spec.free_proof != 'price':
        return ''
    if type(checked) not in (int, float) or not 0 <= now - checked <= PRICE_AGE:
        return f'The Router could not check the current price at {spec.label}.'
    return '' if model in free else f'{spec.label} does not list {model} as free.'


def strip_paid_options(body):
    for name in PAID_OPTIONS:
        body.pop(name, None)


def filter_provider_tools(body, guarded, adapter, provider_tools_supported=True):
    effective_filter = guarded or not provider_tools_supported or adapter == 'openai_chat'
    if not effective_filter:
        return body
    if adapter not in ('anthropic', 'openai_chat'):
        raise ValueError('This route cannot verify provider tools.')
    filtered = dict(body)
    filtered.pop('mcp_servers', None)
    tools = body.get('tools')
    tools = tools if isinstance(tools, list) else []
    provider_tools = [x for x in tools if isinstance(x, dict) and x.get('type') not in (None, 'custom')]
    provider_names = {name for x in provider_tools for name in (x.get('name'), x.get('type')) if isinstance(name, str)}
    client_names = {x.get('name') for x in tools if isinstance(x, dict) and x.get('type') in (None, 'custom') and isinstance(x.get('name'), str)}
    provider_names -= client_names
    native_markers = {'server_tool_use', 'mcp_tool_use', 'web_search_tool_result', 'web_fetch_tool_result', 'code_execution_tool_result', 'bash_code_execution_tool_result', 'text_editor_code_execution_tool_result', 'mcp_tool_result'}
    def reject(name):
        label = name if isinstance(name, str) and name else 'provider tool'
        prefix = 'Free Only blocked this request: ' if guarded else ''
        raise ValueError(f'{prefix}provider tool {label} is unavailable on this route.')

    for message in body.get('messages') if isinstance(body.get('messages'), list) else []:
        content = message.get('content') if isinstance(message, dict) else None
        for block in content if isinstance(content, list) else []:
            if not isinstance(block, dict):
                continue
            kind = block.get('type')
            if isinstance(kind, str) and (kind in native_markers or kind.startswith('web_search') or kind.endswith('_tool_result')):
                reject(block.get('name') or kind)
            if kind in ('tool_use', 'tool_result') and isinstance(block.get('name'), str) and block['name'] in provider_names:
                reject(block['name'])
    if provider_tools:
        choice = body.get('tool_choice')
        if isinstance(choice, dict) and choice.get('type') == 'tool' and isinstance(choice.get('name'), str) and choice['name'] in provider_names:
            reject(choice['name'])
        if 'tools' in body:
            filtered_tools = [x for x in tools if not (isinstance(x, dict) and x.get('type') not in (None, 'custom'))]
            if filtered_tools:
                filtered['tools'] = filtered_tools
            else:
                filtered.pop('tools', None)
    choice = body.get('tool_choice')
    if isinstance(choice, dict):
        choice_name = choice.get('name')
        if choice.get('type') == 'tool' and isinstance(choice_name, str) and choice_name not in client_names:
            reject(choice_name)
        if choice.get('type') == 'any' and not filtered.get('tools'):
            prefix = 'Free Only blocked this request: ' if guarded else ''
            raise ValueError(f'{prefix}tool_choice requires a tool, but no available tools remain.')
        if choice.get('type') in ('auto', 'none') and not filtered.get('tools'):
            filtered.pop('tool_choice', None)
    return filtered
