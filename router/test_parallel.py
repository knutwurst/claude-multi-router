import json
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import isolated_home
import router as r


class ParallelHybridTests(unittest.TestCase):
    def run_hybrid(self, tasks, worker):
        request = {'system': 'system', 'messages': [{'role': 'user', 'content': 'request'}], 'tools': []}
        usage = {'input': 0, 'output': 0, 'measured': False}

        def coordinator(args, **kwargs):
            output = args[args.index('--output-last-message') + 1]
            with open(output, 'w') as stream:
                json.dump({'delegate': tasks, 'text': ''}, stream)
            return SimpleNamespace(returncode=0), {'input': 3, 'output': 2, 'measured': True, 'actual_model': 'coord-model'}

        def finish(*args,usage,**kwargs):
            usage.update(input=11,output=8,measured=True,actual_model='final-model')
            return {'type':'text','text':'done'}

        with patch.object(r, 'codex_ready', return_value='/mock/codex'), \
             patch.object(r, 'hybrid_models', return_value={'models': ['coord-model'], 'selected': 'coord-model'}), \
             patch.object(r, '_run_json_usage', side_effect=coordinator), \
             patch.object(r, 'pool', side_effect=worker), \
             patch.object(r, 'codex_call', side_effect=finish) as final:
            result = r.hybrid(request, usage=usage)
        return result, usage, final

    def test_two_workers_overlap_and_usage_is_aggregated(self):
        gate = threading.Barrier(2)
        active = 0
        maximum = 0
        lock = threading.Lock()

        def worker(request, usage=None):
            nonlocal active, maximum
            with lock:
                active += 1
                maximum = max(maximum, active)
            gate.wait(timeout=2)
            with lock:
                active -= 1
            usage.update(input=5, output=7, measured=True)
            return {'type': 'text', 'text': request['messages'][0]['content'][-8:]}

        _, usage, final = self.run_hybrid(['a', 'b'], worker)
        self.assertEqual(maximum, 2)
        self.assertEqual((usage['workers_started'], usage['workers_completed']), (2, 2))
        self.assertEqual((usage['input'], usage['output']), (24, 24))
        self.assertEqual((usage['reply_usage']['input'], usage['reply_usage']['output']), (11, 8))
        self.assertEqual(usage['actual_model'],'final-model')
        self.assertEqual(final.call_args.kwargs['model'], 'coord-model')

    def test_failed_worker_does_not_count_completed(self):
        def worker(request, usage=None):
            if request['messages'][0]['content'].endswith('bad'):
                usage['started']=True
                raise RuntimeError('mock failure')
            usage.update(input=4, output=6, measured=True)
            return {'type': 'text', 'text': 'ok'}

        _, usage, _ = self.run_hybrid(['good', 'bad'], worker)
        self.assertEqual((usage['workers_started'], usage['workers_completed']), (2, 1))
        self.assertEqual((usage['input'], usage['output']), (18, 16))

    def test_pool_unavailable_does_not_count_a_start(self):
        def worker(request, usage=None):
            raise FileNotFoundError('pool unavailable')
        _, usage, _ = self.run_hybrid(['bounded task'], worker)
        self.assertEqual((usage['workers_started'], usage['workers_completed']), (0, 0))

    def test_direct_tool_without_second_call(self):
        request = {
            'system': 'system',
            'messages': [{'role': 'user', 'content': 'use request_prompt'}],
            'tools': [{'name': 'request_prompt', 'input_schema': {'type': 'object'}}],
        }

        def coordinator(args, **kwargs):
            output = args[args.index('--output-last-message') + 1]
            with open(output, 'w') as stream:
                json.dump({'delegate': [], 'text': '', 'tool':'request_prompt', 'arguments':'{"question":"continue?"}'}, stream)
            return SimpleNamespace(returncode=0), None

        tool_block = {'type': 'tool_use', 'id': 'toolu_mock', 'name': 'request_prompt', 'input': {'question': 'continue?'}}
        with patch.object(r, 'codex_ready', return_value='/mock/codex'), \
             patch.object(r, 'hybrid_models', return_value={'models': [], 'selected': ''}), \
             patch.object(r, '_run_json_usage', side_effect=coordinator), \
             patch.object(r, 'codex_call', return_value=tool_block) as final:
            result = r.hybrid(request)

        final.assert_not_called()
        for key in ('type','name','input'):
            self.assertEqual(result[key],tool_block[key])

    def test_worker_tool_use_is_serialized_into_final_context(self):
        request = {'messages': [{'role': 'user', 'content': 'request'}], 'tools': []}
        tool_result = {'type': 'tool_use', 'id': 'toolu_worker', 'name': 'request_prompt', 'input': {'arguments': 'optional'}}

        def worker(request, usage=None):
            return tool_result

        result, _, final = self.run_hybrid(['bounded task'], worker)
        self.assertEqual(result['text'], 'done')
        self.assertIn('toolu_worker', final.call_args.args[2])
        self.assertIn('request_prompt', final.call_args.args[2])


if __name__ == '__main__':
    unittest.main()
