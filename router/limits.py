import datetime
import email.utils
import fcntl
import json
import math
import os
import re
from dataclasses import dataclass
from zoneinfo import ZoneInfo

BUCKET = 1800
KEEP = 2 * 86400
HOUR = 3600
MAX_COOLDOWN = 25 * 3600
DAILY_CODES = ('free_daily_limit_exceeded', 'free_daily_limit')
TOKENS_LEFT = re.compile(r"([\d,]+) of today's free tokens (?:are|is) left")
COLUMNS = {'requests': (0,), 'input_tokens': (1,), 'output_tokens': (2,), 'tokens': (1, 2)}
NAMES = {'requests': 'Requests', 'input_tokens': 'Input tokens', 'output_tokens': 'Output tokens', 'tokens': 'Tokens'}


@dataclass(frozen=True)
class Limit:
    kind: str
    amount: float
    window: str
    zone: str = 'UTC'
    shared: bool = False

    @property
    def label(self):
        return f'{NAMES[self.kind]} per {self.window}'


def _day(now, zone):
    start = datetime.datetime.fromtimestamp(now, ZoneInfo(zone)).replace(hour=0, minute=0, second=0, microsecond=0)
    return start.timestamp(), (start + datetime.timedelta(days=1)).timestamp()


def _number(value):
    if isinstance(value, bool):
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _moment(value, now):
    value = _number(value)
    if value is None or value < 0:
        return None
    return value / 1000 if value > 1e11 else value if value > 1e9 else now + value


def _entry(data, provider, model):
    rows = data.get(provider)
    entry = rows.get(model) if isinstance(rows, dict) else None
    entry = entry if isinstance(entry, dict) else {}
    events = entry.get('events') if isinstance(entry.get('events'), list) else []
    buckets = entry.get('buckets') if isinstance(entry.get('buckets'), dict) else {}
    reported = entry.get('reported') if isinstance(entry.get('reported'), dict) else {}
    return {'events': [x for x in events if isinstance(x, list) and len(x) == 4 and all(_number(y) is not None for y in x)],
            'buckets': {k: v for k, v in buckets.items() if k.isdigit() and isinstance(v, list) and len(v) == 3 and all(_number(y) is not None for y in v)},
            'reported': {k: v for k, v in reported.items() if isinstance(v, dict)}, 'cooldown': _number(entry.get('cooldown')) or 0, 'quota': _number(entry.get('quota')) or 0}


def _local(entry, limit, now, since=None):
    columns = COLUMNS[limit.kind]
    if limit.window == 'minute':
        start = now - 60 if since is None else max(since, now - 60)
        return sum(x[1 + c] for x in entry['events'] if start < x[0] <= now for c in columns)
    start = now // HOUR * HOUR if limit.window == 'hour' else _day(now, limit.zone)[0]
    return sum(v[c] for k, v in entry['buckets'].items() if start <= int(k) <= now for c in columns)


class Ledger:
    def __init__(self, path):
        self.path = path

    def _read(self):
        try:
            data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _change(self, change):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with open(os.open(self.path.with_suffix('.lock'), os.O_RDWR | os.O_CREAT, 0o600), 'r+') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            data = self._read()
            change(data)
            temporary = self.path.with_suffix('.tmp')
            with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as file:
                json.dump(data, file)
            os.replace(temporary, self.path)

    def _update(self, provider, models, change):
        def apply(data):
            rows = data[provider] if isinstance(data.get(provider), dict) else {}
            data[provider] = rows
            for model in models:
                entry = _entry(data, provider, model)
                change(entry)
                rows[model] = entry
        self._change(apply)

    def _count(self, provider, model, values, now, shared):
        def add(entry):
            entry['events'] = [x for x in entry['events'] if now - 120 < x[0]] + [[now, *values]]
            key = str(int(now // BUCKET * BUCKET))
            entry['buckets'] = {k: v for k, v in entry['buckets'].items() if int(k) > now - KEEP}
            entry['buckets'][key] = [x + y for x, y in zip(entry['buckets'].get(key, [0, 0, 0]), values)]
        self._update(provider, (model, '*') if shared else (model,), add)

    def start(self, provider, model, now, shared=True):
        self._count(provider, model, [1, 0, 0], now, shared)

    def finish(self, provider, model, usage, headers, now, shared=True):
        usage = usage if isinstance(usage, dict) else {}
        values = [usage[x] if type(usage.get(x)) is int else 0 for x in ('input', 'output')]
        if any(values):
            self._count(provider, model, [0, *values], now, shared)
            if shared and _entry(self._read(), provider, '*')['quota']:
                self._update(provider, ('*',), lambda entry: entry.update(quota=0))
        headers = {k.lower(): v for k, v in (headers or {}).items()}
        rows = []
        for name, kind in (('requests', 'requests'), ('input-tokens', 'input_tokens'), ('output-tokens', 'output_tokens')):
            total, remaining = (_number(headers.get(f'x-ratelimit-{x}-{name}')) for x in ('limit', 'remaining'))
            if total is not None and remaining is not None:
                reset = _moment(headers.get(f'x-ratelimit-reset-{name}'), now) or now + 60
                rows.append({'kind': kind, 'window': 'minute', 'limit': total, 'used': max(0, total - remaining), 'resetAt': min(reset, now + 60)})
        if rows:
            self.report(provider, model, rows, now)

    def report(self, provider, model, rows, now):
        def save(entry):
            for row in rows:
                entry['reported'][row['kind'] + '/' + row['window']] = {
                    'limit': row['limit'], 'used': row.get('used'), 'resetAt': row.get('resetAt'), 'at': now,
                    'seen': _local(entry, Limit(row['kind'], 0, row['window'], row.get('zone', 'UTC')), now)}
        self._update(provider, (model,), save)

    def refused(self, provider, model, status, headers, body, limits, now):
        headers = {k.lower(): v for k, v in (headers or {}).items()}
        try:
            error = json.loads(body)
        except ValueError:
            error = {}
        error = error if isinstance(error, dict) else {}
        error = {**error, **error['error']} if isinstance(error.get('error'), dict) else error
        metadata = error.get('metadata') if isinstance(error.get('metadata'), dict) else {}
        candidates = []
        value = headers.get('retry-after')
        if value:
            candidates.append(_moment(value, now))
            try:
                candidates.append(email.utils.parsedate_to_datetime(value).timestamp())
            except (TypeError, ValueError):
                pass
        candidates += [_moment(x.get('retry_after_seconds'), now) for x in (error, metadata)]
        candidates.append(_moment(headers.get('x-ratelimit-reset'), now))
        fits = False
        if error.get('code') in DAILY_CODES or error.get('type') in DAILY_CODES:
            daily = next((x for x in limits if x.window == 'day'), None)
            reset = _day(now, daily.zone if daily else 'UTC')[1]
            candidates.append(reset)
            if daily and daily.kind == 'tokens':
                # Other programs can use the same key, so the number of the service replaces the local count.
                found = TOKENS_LEFT.search(str(error.get('message')))
                left = int(found[1].replace(',', '')) if found else 0
                fits = left > 0
                self.report(provider, '*' if daily.shared else model, [{'kind': daily.kind, 'window': 'day', 'zone': daily.zone,
                            'limit': daily.amount, 'used': max(0, daily.amount - left), 'resetAt': reset}], now)
        candidates.append(now + (15 if status == 503 else 60))
        end = min(next(x for x in candidates if x is not None and x > now), now + MAX_COOLDOWN)
        # Only this request was too large if tokens are left. Shorter ones may still pass.
        self._update(provider, (model,), lambda entry: entry.update(cooldown=0 if fits else end))
        return end

    def quota_used_up(self, provider, now):
        """Remembers the first refusal of an hourly quota. The quota is back at most one hour later."""
        if not self.quota_reset(provider, now):
            self._update(provider, ('*',), lambda entry: entry.update(quota=now))

    def quota_reset(self, provider, now):
        """Returns the likely and the latest reset time, or None. The likely time is the next full hour."""
        first = _entry(self._read(), provider, '*')['quota']
        if not first <= now < first + HOUR:
            return None
        likely = (first // HOUR + 1) * HOUR
        return likely if now < likely else None, first + HOUR

    def cooldown(self, provider, model, now):
        end = _entry(self._read(), provider, model)['cooldown']
        return end if now < end <= now + MAX_COOLDOWN else None

    def snapshot(self, provider, model, limits, now):
        data = self._read()
        rows = []
        for limit in limits:
            entry = _entry(data, provider, '*' if limit.shared else model)
            used, total, source, counted = _local(entry, limit, now), limit.amount, 'documented', True
            reset = _day(now, limit.zone)[1] if limit.window == 'day' else None
            reported = entry['reported'].get(limit.kind + '/' + limit.window, {})
            if _number(reported.get('limit')) is not None:
                total, source = reported['limit'], 'reported'
                end, count, at = (_number(reported.get(x)) for x in ('resetAt', 'used', 'at'))
                if count is not None and end is not None and at is not None and now < end:
                    later = _local(entry, limit, now, at) if limit.window == 'minute' else used - (_number(reported.get('seen')) or 0)
                    used, reset, counted = count + max(0, later), end, False
            rows.append({'label': limit.label, 'used': int(used), 'limit': int(total) if total == int(total) else total, 'resetAt': reset, 'source': source, 'counted': counted})
        return rows

    def forget(self, provider):
        if self.path.exists():
            def drop(data):
                for name in [x for x in data if x == provider or x.startswith(provider + '/')]:
                    del data[name]
            self._change(drop)
