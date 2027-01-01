import re
import subprocess

SECURITY = '/usr/bin/security'
SERVICE = 'Claude Multi Router'
NOT_FOUND = 44


def _check(name):
    if not re.fullmatch(r'[A-Za-z0-9._:/-]{1,300}', name):
        raise ValueError('Invalid key name.')
    return name


def _run(args, text=None):
    try:
        return subprocess.run([SECURITY, *args], input=text, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError('The macOS Keychain is not available.') from None


def save(name, key):
    _check(name)
    if not re.fullmatch(r'[!-~]{1,1000}', key):
        raise ValueError('The key contains invalid characters.')
    result = _run(['-i'], f'add-generic-password -U -s "{SERVICE}" -a "{name}" -X {key.encode().hex()}\n')
    if result.returncode or 'SecKeychain' in result.stderr:
        raise ValueError('Could not save the key in the macOS Keychain.')


def load(name):
    result = _run(['find-generic-password', '-s', SERVICE, '-a', _check(name), '-w'])
    if result.returncode == NOT_FOUND:
        return ''
    if result.returncode:
        raise ValueError('Could not read the key from the macOS Keychain.')
    return result.stdout.strip()


def delete(name):
    result = _run(['delete-generic-password', '-s', SERVICE, '-a', _check(name)])
    if result.returncode not in (0, NOT_FOUND):
        raise ValueError('Could not delete the key from the macOS Keychain.')
