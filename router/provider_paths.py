import os
from pathlib import Path
import re
from urllib.parse import urlsplit

from api_providers import API_PROVIDERS


FIELDS = {
    'codex_binary': 'file', 'codex_home': 'directory', 'codex_temp_dir': 'temporary',
    'claude_binary': 'file', 'claude_config_dir': 'directory', 'claude_temp_dir': 'temporary',
    'pool_binary': 'file', 'pool_root': 'directory', 'pool_temp_dir': 'temporary',
    **{provider + '_endpoint': 'url' for provider in API_PROVIDERS},
    'ollama_binary': 'file', 'ollama_models': 'directory', 'ollama_endpoint': 'url',
}
OLLAMA_DEFAULT = 'http://127.0.0.1:11434'


def origin(value, local=False, key='ollama_endpoint'):
    example = OLLAMA_DEFAULT if local else API_PROVIDERS[key.removesuffix('_endpoint')].endpoint
    error = ValueError(f'{key}: Enter an address like {example}, without a path, credentials or query.')
    if not isinstance(value, str) or any(x.isspace() or ord(x) < 32 or x in '?#' or ord(x) == 92 for x in value):
        raise error
    try:
        parts = urlsplit(value)
        host, port = parts.hostname, parts.port
    except ValueError:
        raise error from None
    if not host or parts.username is not None or parts.path not in ('', '/') or port == 0 or parts.netloc.endswith(':'):
        raise error
    if local:
        if parts.scheme != 'http' or host not in ('127.0.0.1', 'localhost', '::1') or port is None:
            raise error
        host = '127.0.0.1' if host == 'localhost' else '[::1]' if host == '::1' else host
    elif parts.scheme != 'https' or not re.fullmatch(r'[a-z0-9.-]+', host):
        raise error
    return f'{parts.scheme}://{host}' + (f':{port}' if port is not None and (local or port != 443) else '')


def base_url(value):
    error = ValueError('Enter an HTTPS address like https://api.example.com/v1, without credentials or query.')
    match = re.fullmatch(r'(https://[^/?#]+)((?:/[A-Za-z0-9._~-]+)*)/?', value) if isinstance(value, str) else None
    if not match or any(part in ('.', '..') for part in match[2].split('/')):
        raise error
    try:
        return origin(match[1], key='deepseek_endpoint'), match[2]
    except ValueError:
        raise error from None


def settings(config):
    return (config.get('settings') or {}).get('provider_paths') or {}


def validate(changes):
    if not isinstance(changes, dict) or changes.keys() - FIELDS.keys():
        raise ValueError('Unknown provider path.')
    out = {}
    for key, value in changes.items():
        kind = FIELDS[key]
        if value is None or value == '':
            out[key] = None
            continue
        if not isinstance(value, str):
            raise ValueError(f'{key}: Enter a path or address.')
        if kind == 'url':
            out[key] = origin(value, local=key == 'ollama_endpoint', key=key)
            continue
        path = Path(value).expanduser()
        if not path.is_absolute():
            raise ValueError(f'{key}: Enter an absolute path.')
        if kind == 'file' and not (path.is_file() and os.access(path, os.X_OK)):
            raise ValueError(f'{key}: Choose an executable file.')
        if kind != 'file' and not path.is_dir():
            raise ValueError(f'{key}: Choose an existing folder.')
        if kind == 'temporary' and not os.access(path, os.W_OK | os.X_OK):
            raise ValueError(f'{key}: Choose a writable folder.')
        out[key] = str(path)
    return out
