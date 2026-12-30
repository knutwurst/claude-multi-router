import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import isolated_home
import router as r


class ClaudeCacheCatalogTests(unittest.TestCase):
    def test_reads_only_current_supported_metadata_and_sorts_families(self):
        with tempfile.TemporaryDirectory() as temp:
            config = Path(temp).resolve()
            cache = config / 'cache' / 'model-catalog'
            cache.mkdir(parents=True)
            org = '12345678-1234-1234-1234-123456789abc'
            records = [
                {'id': 'claude-haiku-4-5', 'name': 'Haiku', 'section': 'main'},
                {'id': 'claude-sonnet-4-6', 'name': 'Sonnet', 'section': 'main'},
                {'id': 'claude-opus-4-6', 'name': 'Opus', 'section': 'main'},
                {'id': 'claude-fable-5', 'name': 'Fable', 'section': 'main'},
                {'id': 'retired-model', 'name': 'Retired', 'section': 'deprecated'},
                {'id': '../unsafe', 'name': 'Bad', 'section': 'main'},
                {'id': 'legacy-model', 'name': 'Legacy', 'section': 'deprecated models'},
            ]
            (cache / f'{org}-current.json').write_text(json.dumps({
                'catalog': {'surface':'cc','config': {'models': records}},
            }))
            (cache / f'{org}-wrong-catalog.json').write_text(json.dumps({
                'catalog': {'surface':'ccd','config': {'models': [{'id':'claude-wrong','section':'main'}]}},
            }))
            other_org = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
            (cache / f'{other_org}-foreign.json').write_text(json.dumps({
                'catalog': {'surface':'cc','config': {'models': [{'id':'claude-foreign','section':'main'}]}},
            }))
            (config / '.claude.json').write_text(json.dumps({
                'oauthAccount': {'organizationUuid': org},
            }))
            with patch.object(r, '_claude_env', return_value={'CLAUDE_CONFIG_DIR': str(config)}):
                self.assertEqual(r._claude_cached_models(), [
                    'claude-haiku-4-5', 'claude-sonnet-4-6', 'claude-opus-4-6', 'claude-fable-5',
                ])

    def test_missing_or_invalid_organization_uuid_rejects_all_cached_models(self):
        with tempfile.TemporaryDirectory() as temp:
            config = Path(temp).resolve()
            cache = config / 'cache' / 'model-catalog'
            cache.mkdir(parents=True)
            org = '12345678-1234-1234-1234-123456789abc'
            (cache / f'{org}-cached.json').write_text(json.dumps({
                'catalog': {'surface':'cc','config': {'models': [{'id':'claude-sonnet-4-6','section':'main'}]}},
            }))
            settings = config / '.claude.json'
            with patch.object(r, '_claude_env', return_value={'CLAUDE_CONFIG_DIR': str(config)}):
                for oauth_account in ({}, {'organizationUuid': ''}, {'organizationUuid': 'not-a-uuid'}):
                    settings.write_text(json.dumps({'oauthAccount': oauth_account}))
                    self.assertEqual(r._claude_cached_models(), [])
                settings.unlink()
                self.assertEqual(r._claude_cached_models(), [])

    def test_missing_cache_is_empty(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(r, '_claude_env', return_value={'CLAUDE_CONFIG_DIR': temp}):
                self.assertEqual(r._claude_cached_models(), [])

    def test_claude_ready_without_models_reports_cache_fallback(self):
        with patch.object(r, 'codex_ready', side_effect=ValueError('not ready')), \
             patch.object(r, 'pool_ready', side_effect=ValueError('not ready')), \
             patch.object(r, 'claude_ready', return_value='pro'), \
             patch.object(r, 'has_key', return_value=False), \
             patch.object(r, 'config', return_value={}), \
             patch.object(r, '_claude_cached_models', return_value=[]):
            with self.assertRaisesRegex(ValueError, 'No models available'):
                r._all_catalog()


if __name__ == '__main__':
    unittest.main()
