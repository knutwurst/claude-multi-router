import json
import unittest
from unittest.mock import patch

import isolated_home
import router as r


class ModelMeterTests(unittest.TestCase):
    def test_claude_model_from_assistant_message(self):
        data = (json.dumps({'type': 'assistant', 'message': {'model': 'claude-actual', 'usage': {'input_tokens': 2, 'output_tokens': 0}}}) + '\n' +
                json.dumps({'type': 'result', 'usage': {'input_tokens': 2, 'output_tokens': 3}})).encode()
        self.assertEqual(r._claude_usage(data), {'input': 2, 'output': 3, 'measured': True, 'actual_model': 'claude-actual'})

    def test_codex_explicit_jsonl_model_and_unconfirmed_final_clears_planner(self):
        process = type('Process', (), {'stdout': b'{"type":"turn.completed","model":"codex-actual","usage":{"input_tokens":2,"output_tokens":3}}', 'returncode': 0})()
        with patch.object(r.subprocess, 'run', return_value=process):
            _, observed = r._run_json_usage(['codex'])
        self.assertEqual(observed, {'input': 2, 'output': 3, 'measured': True, 'actual_model': 'codex-actual'})
        usage = {'input': 1, 'output': 1, 'measured': True, 'actual_model': 'planner-model'}
        with patch.object(r, 'request_prompt', return_value=({}, 'prompt')), \
             patch.object(r, 'resolved_tempdir') as tempdir, \
             patch.object(r, 'dump'), \
             patch.object(r, '_run_json_usage', return_value=(process, {'input': 2, 'output': 3, 'measured': True})), \
             patch.object(r, '_decode_model_result', return_value={'type': 'text', 'text': 'ok'}):
            tempdir.return_value.__enter__.return_value = '/tmp'
            r.codex_call({}, 'codex', usage=usage)
        self.assertNotIn('actual_model', usage)

    def test_deepseek_sse_model_and_merge(self):
        class Source:
            def __init__(self):
                self.parts = iter([b'data: {"type":"message_start","message":{"model":"deepseek-actual","usage":{"input_tokens":4,"output_tokens":0}}}\n', b'data: {"type":"message_delta","usage":{"output_tokens":2}}\n'])
            def read1(self, _): return next(self.parts, b'')
        tap = r._UsageTap(Source())
        tap.read1(8192); tap.read1(8192)
        target = {'workers': 7, 'input': 0, 'output': 0, 'measured': False}
        r._merge_usage(target, tap.usage)
        self.assertEqual(target, {'workers': 7, 'input': 4, 'output': 2, 'measured': True, 'actual_model': 'deepseek-actual'})


if __name__ == '__main__':
    unittest.main()
