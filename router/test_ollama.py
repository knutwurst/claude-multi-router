import json
import os
import socket
import sqlite3
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler
from socketserver import TCPServer
from pathlib import Path
from unittest.mock import patch

import isolated_home
import ollama
import router as r


TCPServer.allow_reuse_address = True


class OllamaTests(unittest.TestCase):
    def setUp(self):
        self.calls = calls = []
        self.loaded = running = {}

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, data):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(data).encode())

            def do_GET(self):
                if self.path == '/api/tags':
                    self.reply({'models': [{'name': 'one:1b', 'size': 10}, {'name': 'two:1b', 'size': 20}, {'name': 'big:cloud'}, {'name': 'far', 'remote_host': 'x'}]})
                else:
                    self.reply({'models': [{'name': name, 'size': 15, 'expires_at': until} for name, until in running.items()]})

            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                calls.append(data)
                keep = data['keep_alive']
                if keep == 0:
                    running.pop(data['model'], None)
                else:
                    running[data['model']] = '2318-01-01T00:00:00.123456789+01:00' if keep == -1 else '2026-12-30T12:00:00.123456789Z'
                self.reply({})

        server = TCPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        state = Path(tmp.name).resolve() / 'state'
        for item in (patch.multiple(r, STATE=state, CONFIG=state / 'config.json'), patch.object(ollama, 'BASE', f'http://127.0.0.1:{server.server_address[1]}')):
            item.start()
            self.addCleanup(item.stop)

    def plugin_keep(self):
        return json.loads((r.STATE / 'plugin.json').read_text())['ollama_keep']

    def test_load_and_unload(self):
        state = r.ollama_command(['load', 'one:1b'])
        self.assertEqual(self.calls, [{'model': 'one:1b', 'keep_alive': '30m'}])
        self.assertEqual([(m['name'], m['loaded']) for m in state['models']], [('one:1b', True), ('two:1b', False)])
        self.assertIsInstance(state['models'][0]['until'], int)
        state = r.ollama_command(['unload', 'one:1b'])
        self.assertEqual(self.calls[-1], {'model': 'one:1b', 'keep_alive': 0})
        self.assertFalse(state['models'][0]['loaded'])

    def test_keep_time_reaches_plugin_and_loaded_models(self):
        r.ollama_command(['load', 'two:1b'])
        state = r.ollama_command(['keep', 'forever'])
        self.assertEqual(self.calls[-1], {'model': 'two:1b', 'keep_alive': -1})
        self.assertEqual((state['keep'], self.plugin_keep()), (-1, -1))
        self.assertIsNone(state['models'][1]['until'])
        r.ollama_command(['keep', '90'])
        self.assertEqual(self.calls[-1], {'model': 'two:1b', 'keep_alive': '90m'})
        self.assertEqual(self.plugin_keep(), 90)
        self.assertEqual(len(self.calls), 3)

    def test_invalid_input_changes_nothing(self):
        for value in ('0', '-5', 'x', '10081', ''):
            with self.assertRaises(ValueError):
                r.ollama_command(['keep', value])
        for name in ('missing', 'big:cloud', 'far'):
            with self.assertRaisesRegex(ValueError, 'not installed locally'):
                r.ollama_command(['load', name])
        self.assertEqual((self.calls, r.ollama_command([])['keep']), ([], 30))

    def test_stopped_ollama_still_saves_the_time(self):
        with patch.object(ollama, 'BASE', 'http://127.0.0.1:9'):
            state = r.ollama_command(['keep', '60'])
            self.assertEqual((state['running'], state['keep'], self.plugin_keep()), (False, 60, 60))
            with self.assertRaisesRegex(ValueError, 'not running'):
                r.ollama_command(['load', 'one:1b'])


FAKE = """#!{python}
import json, os
from http.server import BaseHTTPRequestHandler
from socketserver import TCPServer
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        self.send_response(200); self.end_headers()
        self.wfile.write(json.dumps({{'models': [], 'env': {{k: v for k, v in os.environ.items() if k.startswith('OLLAMA_')}}}}).encode())
TCPServer.allow_reuse_address = True
host, port = os.environ['OLLAMA_HOST'].split(':')
TCPServer((host, int(port)), H).serve_forever()
"""


class ServerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.state, self.home, self.models = root / 'state', root / 'home', root / 'models'
        (self.home / 'Library/Application Support/Ollama').mkdir(parents=True)
        self.models.mkdir()
        self.save_app_settings(self.models)
        (root / 'bin').mkdir()
        binary = root / 'bin/ollama'
        binary.write_text(FAKE.format(python=sys.executable))
        binary.chmod(0o755)
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
        for item in (patch.multiple(r, STATE=self.state, CONFIG=self.state / 'config.json'), patch.object(ollama, 'BASE', f'http://127.0.0.1:{port}'),
                     patch.object(ollama, '_launch_value', side_effect=lambda name: 'cache' if name == 'OLLAMA_KV_CACHE_DIR' else ''),
                     patch.object(ollama.shutil, 'which', return_value=str(binary)),
                     patch.dict(os.environ, HOME=str(self.home))):
            item.start()
            self.addCleanup(item.stop)
        for name in ollama.LAUNCH_VARIABLES:
            os.environ.pop(name, None)
        self.addCleanup(lambda: ollama.stop(self.state))

    def save_app_settings(self, models):
        path = self.home / 'Library/Application Support/Ollama/db.sqlite'
        path.unlink(missing_ok=True)
        db = sqlite3.connect(path)
        db.execute('CREATE TABLE settings (id INTEGER, models TEXT, context_length INTEGER)')
        db.execute('INSERT INTO settings VALUES (1, ?, 4096)', (str(models),))
        db.commit()
        db.close()

    def test_start_uses_the_ollama_settings_and_stop_ends_it(self):
        state = r.ollama_command(['start'])
        self.assertEqual((state['running'], state['managed'], state['autostart']), (True, True, False))
        env = ollama._call('/api/version')['env']
        self.assertEqual((env['OLLAMA_MODELS'], env['OLLAMA_CONTEXT_LENGTH'], env['OLLAMA_KV_CACHE_DIR']), (str(self.models), '4096', 'cache'))
        pid = ollama.managed_pid(self.state)
        r.ollama_command(['start'])
        self.assertEqual(ollama.managed_pid(self.state), pid)
        state = r.ollama_command(['stop'])
        self.assertEqual((state['running'], state['managed']), (False, False))

    def test_autostart(self):
        self.assertFalse(r.ollama_command(['launch'])['running'])
        self.assertTrue(r.ollama_command(['autostart', 'on'])['running'])
        r.ollama_command(['quit'])
        self.assertFalse(ollama.is_running())
        self.assertTrue(r.ollama_command(['launch'])['running'])
        self.assertFalse(r.ollama_command(['autostart', 'off'])['autostart'])

    def test_missing_model_folder_starts_nothing(self):
        self.save_app_settings(self.models / 'unplugged')
        with self.assertRaisesRegex(ValueError, 'Connect its drive'):
            r.ollama_command(['start'])
        self.assertFalse(ollama.is_running())
        self.assertFalse((self.models / 'unplugged').exists())

    def test_foreign_server_is_never_stopped(self):
        r.ollama_command(['start'])
        record = self.state / 'ollama.pid'
        pid = record.read_text()
        try:
            record.write_text(str(os.getpid()))
            with self.assertRaisesRegex(ValueError, 'did not start this Ollama'):
                r.ollama_command(['stop'])
            r.ollama_command(['quit'])
            self.assertTrue(ollama.is_running())
        finally:
            record.write_text(pid)

    def test_server_that_hangs_while_starting_can_be_stopped(self):
        r.config()
        with patch.object(ollama, 'is_running', return_value=False):
            with self.assertRaisesRegex(ValueError, 'still starting'):
                ollama.start(r.STATE, 1.5)
            pid = ollama.managed_pid(self.state)
            with self.assertRaisesRegex(ValueError, 'still starting'):
                ollama.start(r.STATE, 1.5)
            self.assertEqual(ollama.managed_pid(self.state), pid)
        r.ollama_command(['quit'])
        self.assertIsNone(ollama.managed_pid(self.state))

    def use_app(self):
        """Replaces the Ollama app with the fake server, so no test touches the real app."""
        app = {'pid': None}

        def open_app(bundle):
            ollama._check_folder(ollama.server_env())
            app['pid'] = app['pid'] or ollama._spawn(self.state)
            (self.state / 'ollama.pid').unlink()

        def quit_app(pid):
            os.kill(pid, 15)
            os.waitpid(pid, 0)
            app['pid'] = None

        for item in (patch.object(ollama, 'app_bundle', return_value=Path('/fixture/Ollama.app')), patch.object(ollama, 'app_pid', side_effect=lambda: app['pid']),
                     patch.object(ollama, '_open_app', side_effect=open_app), patch.object(ollama, '_quit_app', side_effect=quit_app)):
            item.start()
            self.addCleanup(item.stop)
        self.addCleanup(lambda: app['pid'] and quit_app(app['pid']))
        r.config()
        return app

    def test_app_is_preferred_and_can_be_stopped(self):
        self.use_app()
        state = r.ollama_command(['start'])
        self.assertEqual((state['running'], state['app'], state['managed']), (True, True, True))
        self.assertIsNone(ollama.managed_pid(self.state))
        state = r.ollama_command(['stop'])
        self.assertEqual((state['running'], state['app'], state['managed']), (False, False, False))

    def test_quit_ends_only_an_app_the_router_started_with_autostart(self):
        app = self.use_app()
        r.ollama_command(['start'])
        r.ollama_command(['quit'])
        self.assertTrue(ollama.is_running())
        r.ollama_command(['autostart', 'on'])
        self.assertTrue(ollama.stops_on_quit(self.state, True))
        r.ollama_command(['quit'])
        self.assertFalse(ollama.is_running())
        ollama._open_app(None)
        while not ollama.is_running():
            pass
        r.ollama_command(['launch'])
        r.ollama_command(['quit'])
        self.assertIsNotNone(app['pid'])
        self.assertTrue(ollama.is_running())

    def test_missing_model_folder_does_not_open_the_app(self):
        app = self.use_app()
        self.save_app_settings(self.models / 'unplugged')
        with self.assertRaisesRegex(ValueError, 'Connect its drive'):
            r.ollama_command(['start'])
        self.assertIsNone(app['pid'])

    def test_app_is_skipped_without_bundle_or_with_custom_paths(self):
        bundle = self.home / 'Ollama.app'
        with patch.object(ollama, 'APP_FOLDERS', (str(bundle),)), patch.object(ollama, 'BASE', ollama.APP_ADDRESS):
            self.assertIsNone(ollama.app_bundle())
            (bundle / 'Contents/MacOS').mkdir(parents=True)
            (bundle / 'Contents/MacOS/Ollama').touch()
            self.assertEqual(ollama.app_bundle(), bundle)
            for paths in ({'ollama_models': '/x'}, {'ollama_binary': '/x'}, {'ollama_endpoint': 'http://127.0.0.1:12345'}):
                with self.subTest(paths=paths), patch.object(ollama, 'path_settings', return_value=paths):
                    self.assertIsNone(ollama.app_bundle())


if __name__ == '__main__':
    unittest.main()
