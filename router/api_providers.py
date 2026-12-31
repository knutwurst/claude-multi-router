from dataclasses import dataclass, field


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
    if effort == 'off':
        body.pop('output_config', None)
    else:
        body['output_config'] = {'effort': effort}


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
    strict_effort: bool = False

    def prepare(self, body, model, effort=None):
        allowed = self.efforts.get(model, ())
        if effort is not None:
            self.set_effort(body, effort)
        elif self.strict_effort and allowed and isinstance(body.get('output_config'), dict):
            current = body['output_config'].get('effort')
            if current in EFFORT_ORDER and current not in allowed:
                higher = [x for x in EFFORT_ORDER[EFFORT_ORDER.index(current):] if x in allowed]
                body['output_config'] = dict(body['output_config'], effort=higher[0] if higher else allowed[-1])


API_PROVIDERS = {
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
}
