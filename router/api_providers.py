from collections.abc import Mapping
from dataclasses import dataclass, field, replace

from limits import Limit


EFFORT_ORDER = ('low', 'medium', 'high', 'xhigh', 'max')


def _deepseek_balance(data):
    infos = data.get('balance_infos')
    if not isinstance(infos, list):
        return None
    return ', '.join(f"{x['total_balance']} {x['currency']}" for x in infos
                     if isinstance(x, dict) and isinstance(x.get('currency'), str) and isinstance(x.get('total_balance'), str)) or None


def _kimi_balance(data):
    values = data.get('data')
    amount = values.get('available_balance') if isinstance(values, dict) else None
    return f'{amount:.2f} USD' if type(amount) in (int, float) else None


def _deepseek_effort(body, effort):
    body['thinking'] = {'type': 'disabled' if effort == 'off' else 'enabled'}
    if effort in ('off', 'on'):
        body.pop('output_config', None)
    else:
        body['output_config'] = {'effort': effort}


def _gateway_effort(body, effort):
    _deepseek_effort(body, effort)
    if effort != 'off':  # OpenRouter models reject "enabled" without a token budget
        body['thinking'] = {'type': 'adaptive'}


def _chat_effort(body, effort):
    body['reasoning_effort'] = effort


def _listed_efforts(row):
    reasoning, extra = row.get('reasoning'), row.get('opencode')
    if isinstance(reasoning, dict):  # OpenRouter
        values = reasoning.get('supported_efforts')
        if isinstance(values, list):
            return values
        return ['none', 'on'] if reasoning.get('mandatory') is False else []
    options = extra.get('reasoning_options') if isinstance(extra, dict) else None
    for option in options if isinstance(options, list) else []:  # Kilo
        if isinstance(option, dict) and option.get('type') == 'effort' and isinstance(option.get('values'), list):
            return option['values']
        if isinstance(option, dict) and option.get('type') == 'toggle':
            return ['none', 'on']
    return []


def listed_efforts(rows):
    """Reads the reasoning levels of each model from the model list of a service."""
    rows = {x['id']: x for x in rows if isinstance(x, dict) and isinstance(x.get('id'), str)}
    found = {}
    for name, row in rows.items():
        values = _listed_efforts(row)
        found[name] = [x for x in ('off', 'on', *EFFORT_ORDER) if x in values or x == 'off' and 'none' in values]
    for name, row in rows.items():
        routing = row.get('autoRouting')
        targets = routing.get('models') if isinstance(routing, dict) else None
        if not found[name] and isinstance(targets, list) and targets:  # Only levels that each possible model accepts
            found[name] = [x for x in found.get(targets[0], []) if all(x in found.get(y, []) for y in targets)]
        elif not found[name] and name == 'openrouter/free' and 'reasoning_effort' in (row.get('supported_parameters') or []):
            found[name] = ['low', 'medium', 'high']
    return {k: v for k, v in found.items() if v}


def _kimi_effort(body, effort):
    body.pop('thinking', None)
    body['output_config'] = {'effort': effort}


@dataclass(frozen=True)
class ApiProvider:
    label: str
    endpoint: str
    models_path: str
    balance_path: str
    balance: object
    set_effort: object
    symbol: str
    color: str
    efforts: dict = field(default_factory=dict)
    model_prefix: str = ''
    default_model: str = ''
    auto_models: tuple = ()
    strict_effort: bool = False
    adapter: str = 'anthropic'
    provider_tools: bool = True
    messages_path: str = '/anthropic/v1/messages'
    free_proof: str = None
    price_fields: tuple = ('prompt', 'completion')
    free_flag: str = ''
    affinity_header: str = ''
    limits: tuple = ()
    live_limits: tuple = ()
    contexts: dict = field(default_factory=dict)
    request_bytes: int = 0
    request_tokens: int = 0
    max_output: int = 0
    cache_guard: bool = True
    keychain: bool = False
    replay_reasoning: bool = False
    chat_effort: bool = False  # the Messages API of the service ignores the reasoning effort
    custom: bool = False
    manual_models: tuple = ()
    note: str = ''

    def prepare(self, body, model, effort=None):
        allowed = self.efforts.get(model, ())
        if effort is not None:
            self.set_effort(body, effort)
        elif self.strict_effort and allowed and isinstance(body.get('output_config'), dict):
            current = body['output_config'].get('effort')
            if current in EFFORT_ORDER and current not in allowed:
                higher = [x for x in EFFORT_ORDER[EFFORT_ORDER.index(current):] if x in allowed]
                body['output_config'] = dict(body['output_config'], effort=higher[0] if higher else allowed[-1])


def _openrouter_limits(data):
    row = data['data']['free_model_daily_requests']
    return {'*': [{'kind': 'requests', 'window': 'day', 'limit': row['limit'], 'used': row['used']}]}


def _orcarouter_limits(data):
    result = {}
    for model in data['data']['models']:
        tier = next((x for x in model.get('tiers') or [] if x.get('min_paid_usd') == 0), None)
        if tier:
            result[model['free_alias']] = [{'kind': 'requests', 'window': 'minute', 'limit': tier['rpm']}, {'kind': 'requests', 'window': 'day', 'limit': tier['rpd']}]
    return result


def chat_variant(spec):
    """The same service through its Chat Completions API."""
    return replace(spec, adapter='openai_chat', set_effort=_chat_effort, messages_path=spec.messages_path.removesuffix('/messages') + '/chat/completions')


def _free(label, endpoint, base, default_model, symbol, color, **values):
    adapter = values.get('adapter', 'anthropic')
    values.setdefault('set_effort', _gateway_effort if adapter == 'anthropic' else _chat_effort)
    return ApiProvider(label=label, endpoint=endpoint, models_path=base + '/models',
                       messages_path=base + ('/messages' if adapter == 'anthropic' else '/chat/completions'),
                       balance_path='', balance=None, symbol=symbol, color=color, default_model=default_model,
                       cache_guard=False, keychain=True, **values)


BUILT_IN = {
    'deepseek': ApiProvider(
        label='DeepSeek', endpoint='https://api.deepseek.com', models_path='/models',
        balance_path='/user/balance', balance=_deepseek_balance, set_effort=_deepseek_effort,
        symbol='water.waves', color='blue',
        efforts=dict.fromkeys(('deepseek-flash', 'deepseek-v4-pro', 'deepseek-v4-flash'), ('off', 'low', 'high', 'max'))),
    'kimi': ApiProvider(
        label='Kimi', endpoint='https://api.moonshot.ai', models_path='/v1/models',
        balance_path='/v1/users/me/balance', balance=_kimi_balance, set_effort=_kimi_effort,
        symbol='moon.stars.fill', color='pink', model_prefix='kimi-', default_model='kimi-k3.2-flash', strict_effort=True,
        efforts={'kimi-k3.2-flash': EFFORT_ORDER,
                 **dict.fromkeys(('kimi-k3.1-pro', 'kimi-k3.1-pro-highspeed', 'kimi-k3'), ('low', 'high', 'max'))}),
    'nvidia': _free(
        'NVIDIA NIM', 'https://integrate.api.nvidia.com', '/v1', 'moonshotai/kimi-k3.1-pro', 'cpu', 'mint',
        adapter='openai_chat', replay_reasoning=True, strict_effort=True, efforts={'moonshotai/kimi-k3.1-pro': ('low', 'medium', 'high', 'max')},
        note='Trial credits for testing and evaluation. Do not send confidential data.'),
    'orcarouter': _free(
        'OrcaRouter', 'https://api.orcarouter.ai', '/v1', 'deepseek/deepseek-v4.1-flash-1214-free', 'water.waves', 'cyan',
        adapter='openai_chat', replay_reasoning=True, free_proof='price', price_fields=('request',),
        affinity_header='X-OrcaRouter-Session-Id',
        # The model list names no levels. I measured these on 2027-01-01.
        efforts={'deepseek/deepseek-v4.1-flash-1214-free': ('off', 'low', 'high', 'max'), 'z-ai/glm-5.3-flash-free': ('low', 'high', 'max')},
        limits=(Limit('requests', 50, 'day'), Limit('requests', 10, 'minute')),
        live_limits=('/api/free-package/public', _orcarouter_limits),
        note='Free requests can hold about 20,000 tokens. A normal Claude Code chat starts above that.'),
    'openrouter': _free(
        'OpenRouter', 'https://openrouter.ai', '/api/v1', 'openrouter/free', 'arrow.triangle.branch', 'purple',
        free_proof='price', affinity_header='x-session-id',
        limits=(Limit('requests', 50, 'day', shared=True), Limit('requests', 20, 'minute', shared=True)),
        live_limits=('/api/v1/key', _openrouter_limits),
        note='The free router can pick a different model for each chat.'),
    'munito': _free(
        'Munito AI', 'https://api.eu.munito.ai', '/inference/v1', 'deepseek-ai/deepseek-v4.1-flash-1214', 'bolt.fill', 'indigo',
        free_proof='account', affinity_header='x-session-affinity', request_tokens=256000, strict_effort=True,
        limits=(Limit('tokens', 1000000, 'day'), Limit('output_tokens', 2000, 'minute'), Limit('input_tokens', 250000, 'minute'), Limit('requests', 2.5, 'minute')),
        contexts={'deepseek-ai/deepseek-v4.1-flash-1214': 1048576},
        efforts={'deepseek-ai/deepseek-v4.1-flash-1214': ('off', 'low', 'high', 'max')}, set_effort=_deepseek_effort,
        note='The same model costs money on a funded account. Free requests have a limit of 256,000 tokens.'),
    'vaaya': _free(
        'Vaaya', 'https://vaaya.ai', '/api/llm/v1', 'deepseek/deepseek-v4.1-flash:free', 'wind', 'red',
        free_proof='price', request_bytes=524288, max_output=8192, chat_effort=True,
        # The model list names no levels. I measured these on 2027-01-02. DeepSeek treats max like high, Gemma only thinks or not.
        efforts={'vaaya/free': ('off', 'low', 'high'), 'deepseek/deepseek-v4.1-flash:free': ('off', 'low', 'high'),
                 'google/gemma-4-26b-a4b-it:free': ('off', 'high'),
                 **dict.fromkeys(('openai/gpt-oss-120b:free', 'openai/gpt-oss-20b:free'), ('low', 'medium', 'high'))},
        limits=(Limit('tokens', 200000, 'day', 'Asia/Kolkata', True), Limit('requests', 30, 'minute', shared=True)),
        note='Keep "Keep going on credit" off in your Vaaya account. The Router cannot check it.'),
    'kilo': _free(
        'Kilo AI Gateway', 'https://ai-gateway.kilo.ai', '/api/v1', 'kilo-auto/free', 'scalemass.fill', 'yellow',
        auto_models=('kilo-auto/free', 'openrouter/free'), provider_tools=False, free_proof='price', free_flag='isFree', affinity_header='X-KiloCode-TaskId',
        # Kilo's docs give no number. This is the rule free-model-inference-user in the public repository Kilo-Org/cloud, read on 2027-01-02.
        limits=(Limit('requests', 300, 'hour', shared=True),),
        note='Providers of free models can store your prompts and train on them. Do not send confidential data.'),
    'tokenrouter': _free(
        'TokenRouter', 'https://api.tokenrouter.com', '/v1', 'deepseek/deepseek-v4.1-flash-1214-free', 'point.3.connected.trianglepath.dotted', 'brown',
        note='No published proof that this model is free.'),
}


def _custom(row):
    return _free(row['label'], row['origin'], row['path'], '', 'server.rack', 'gray', adapter=row['adapter'],
                 free_proof='price', custom=True, manual_models=tuple(row['models']))


class Providers(Mapping):
    def __init__(self):
        self._rows = None
        self._all = dict(BUILT_IN)

    def __getitem__(self, name):
        return self._all[name]

    def __iter__(self):
        return iter(self._all)

    def __len__(self):
        return len(self._all)

    def sync(self, config):
        rows = config.get('custom_providers')
        rows = rows if isinstance(rows, dict) else {}
        if rows != self._rows:
            self._all = {**BUILT_IN, **{name: _custom(row) for name, row in rows.items()}}
            self._rows = {name: dict(row) for name, row in rows.items()}


API_PROVIDERS = Providers()
