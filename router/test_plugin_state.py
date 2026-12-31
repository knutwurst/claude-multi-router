import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import isolated_home
import router


class PluginStateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name).resolve()
        self.claude = home / 'claude'
        (self.claude / 'plugins').mkdir(parents=True)
        self.folder = home / 'plugin'
        for name in router.PLUGIN_FILES:
            item = router._plugin_source() / name
            (shutil.copytree if item.is_dir() else shutil.copy2)(item, self._target(name))
        self.write('settings.json', {'enabledPlugins': {router.PLUGIN_ID: True}})
        # The recorded version can stay old although Claude Code reads the current folder.
        self.write('plugins/installed_plugins.json', {'plugins': {router.PLUGIN_ID: [{'version': '0.1.2'}]}})
        self.write('plugins/known_marketplaces.json', {'multi-router': {'source': {'source': 'directory', 'path': str(self.folder)}}})
        item = patch.object(router, '_claude_env', return_value={'CLAUDE_CONFIG_DIR': str(self.claude)})
        item.start()
        self.addCleanup(item.stop)

    def _target(self, name):
        self.folder.mkdir(exist_ok=True)
        return self.folder / name

    def write(self, name, data):
        (self.claude / name).write_text(json.dumps(data))

    def test_same_files_are_current(self):
        self.assertEqual(router.plugin_state()['state'], 'current')

    def test_app_and_plugin_share_one_version(self):
        root = Path(router.__file__).resolve().parent.parent
        version = (root / 'VERSION').read_text().strip()
        lock = json.loads((root / 'plugin/package-lock.json').read_text())
        found = [json.loads((root / 'plugin' / name).read_text())['version'] for name in ('.claude-plugin/plugin.json', 'package.json')]
        self.assertEqual([*found, lock['version'], lock['packages']['']['version']], [version] * 4)
        self.assertEqual(router.plugin_state()['version'], version)

    def test_changed_or_missing_file_is_outdated(self):
        manifest = self.folder / '.claude-plugin/plugin.json'
        manifest.write_text(manifest.read_text() + ' ')
        self.assertEqual(router.plugin_state()['state'], 'outdated')
        manifest.unlink()
        self.assertEqual(router.plugin_state()['state'], 'outdated')

    def test_not_installed(self):
        self.write('plugins/installed_plugins.json', {'plugins': {}})
        self.assertEqual(router.plugin_state()['state'], 'missing')
        (self.claude / 'plugins/installed_plugins.json').write_text('broken')
        self.assertEqual(router.plugin_state()['state'], 'missing')

    def test_turned_off_in_claude_code(self):
        self.write('settings.json', {'enabledPlugins': {router.PLUGIN_ID: False}})
        self.assertEqual(router.plugin_state()['state'], 'disabled')

    def test_no_claude_profile(self):
        shutil.rmtree(self.claude)
        self.assertEqual(router.plugin_state()['state'], 'unavailable')

    def test_hint_depends_on_the_mode(self):
        for state, mode, hint in (('outdated', 'All models', True), ('missing', 'Claude Desktop', True), ('missing', 'All models', False),
                                  ('current', 'Claude Desktop', False), ('disabled', 'Claude Desktop', False)):
            with self.subTest(state=state, mode=mode), patch.object(router, 'plugin_state', return_value={'state': state, 'version': '1.0.0'}), \
                    patch.object(router, 'active_service', return_value=mode), patch.object(router.ollama, 'status', return_value={'running': False}):
                self.assertEqual(router.stats_data()['plugin'], {'state': state, 'version': '1.0.0', 'hint': hint})


if __name__ == '__main__':
    unittest.main()
