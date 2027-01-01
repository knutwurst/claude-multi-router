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
    if any(isinstance(x, dict) and x.get('type') not in (None, 'custom') for x in body.get('tools') or []):
        raise ValueError('Free Only blocked this request: tools that run at the provider, such as web search, can cost money.')
