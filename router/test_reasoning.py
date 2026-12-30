import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import isolated_home
import router as r


class ReasoningEffortTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.codex_home = Path(self.tmp.name) / 'codex'
        self.codex_home.mkdir()
        self.env = patch.dict(os.environ, {'CODEX_HOME': str(self.codex_home)})
        self.env.start()
        self.addCleanup(self.env.stop)

    def write_cache(self, models):
        (self.codex_home / 'models_cache.json').write_text(json.dumps({'models': models}))

    def test_efforts_are_read_from_matching_cached_model(self):
        self.write_cache([
            {'id': 'a', 'supported_reasoning_levels': [{'reasoning_effort': 'low'}, {'reasoning_effort': 'high'}, {'reasoning_effort': 'bogus'}]},
            {'slug': 'b', 'supported_reasoning_levels': ['minimal', 'medium', 'medium']},
        ])
        self.assertEqual(r.model_reasoning_efforts('codex', 'a'), ['low', 'high'])
        self.assertEqual(r.model_reasoning_efforts('pool', 'b'), ['minimal', 'medium'])
        self.assertEqual(r.model_reasoning_efforts('codex', 'missing'), [])
        self.assertEqual(r.model_reasoning_efforts('claude', 'sonnet'), ['low', 'medium', 'high'])
        self.assertEqual(r.model_reasoning_efforts('deepseek', 'reasoner'), [])

    def test_codex_effort_uses_cli_config_override(self):
        captured = {}

        def run(args, **kwargs):
            captured['args'] = args
            Path(args[args.index('--output-last-message') + 1]).write_text(json.dumps({'text': 'ok', 'tool': '', 'arguments': '{}'}))
            return type('Proc', (), {'returncode': 0})(), None

        with patch.object(r, '_run_json_usage', side_effect=run):
            r.codex_call({'messages': [{'role': 'user', 'content': 'hello'}]}, '/codex', model='m', effort='high')
        self.assertEqual(captured['args'][captured['args'].index('model_reasoning_effort=high') - 1], '-c')
        self.assertIn('features.shell_tool=false', captured['args'])

    def test_claude_effort_is_forwarded(self):
        output = json.dumps({'type': 'result', 'structured_output': {'text': 'ok', 'tool': '', 'arguments': '{}'}}).encode()
        with patch.object(r, 'claude_ready'), patch.object(r, 'claude_binary', return_value='/claude'), patch('subprocess.run', return_value=r.subprocess.CompletedProcess([], 0, output, b'')) as run:
            r.claude({'messages': [{'role': 'user', 'content': 'hello'}]}, effort='medium')
        args = run.call_args.args[0]
        self.assertEqual(args[args.index('--effort') + 1], 'medium')


if __name__ == '__main__':
    unittest.main()
