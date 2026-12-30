import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import isolated_home
import sessions
import router as r

FAKE = '''#!{python}
import json,os,sys
log=open(os.environ['FAKE_LOG'],'a')
if sys.argv[1:]==['debug','models']:
    print(json.dumps({{'models':[{{'slug':'m','tool_mode':'code_mode_only','context_window':9,'supports_search_tool':True}}]}}));sys.exit()
total={{}};count=0
log.write(json.dumps({{'args':sys.argv[1:]}})+'\\n');log.flush()
def send(x):print(json.dumps(x),flush=True)
for line in sys.stdin:
    d=json.loads(line);m=d.get('method')
    if 'id' not in d:continue
    if m=='initialize':send({{'id':d['id'],'result':{{}}}})
    elif m=='thread/start':
        count+=1;t=f'{{os.getpid()}}-{{count}}';total[t]=0
        log.write(json.dumps({{'start':t,'params':d['params']}})+'\\n');log.flush()
        send({{'id':d['id'],'result':{{'thread':{{'id':t}},'model':'m'}}}})
    elif m=='thread/unsubscribe':send({{'id':d['id'],'result':{{}}}})
    elif m=='turn/interrupt':
        log.write(json.dumps({{'interrupt':d['params']}})+'\\n');log.flush()
        send({{'id':d['id'],'result':{{}}}})
        send({{'method':'turn/completed','params':{{'threadId':d['params']['threadId'],'turn':{{'id':'x','items':[],'status':'interrupted'}}}}}})
    elif m=='turn/start':
        p=d['params'];t=p['threadId'];text=p['input'][0]['text']
        log.write(json.dumps({{'turn':t,'text':text,'effort':p.get('effort'),'images':[x.get('url') for x in p['input'][1:]]}})+'\\n');log.flush()
        send({{'id':d['id'],'result':{{'turn':{{'id':'x'}}}}}})
        if 'CRASH' in text:sys.exit(1)
        if 'OVERFULL' in text:
            send({{'method':'turn/completed','params':{{'threadId':t,'turn':{{'id':'x','items':[],'status':'failed','error':{{'message':'Your input exceeds the context window of this model.','codexErrorInfo':'contextWindowExceeded'}}}}}}}});continue
        broken='could not be used' not in text or 'ALWAYS' in text
        if 'LOOP' in text and broken:
            for i in range(6):send({{'method':'thread/tokenUsage/updated','params':{{'threadId':t,'turnId':'x','tokenUsage':{{'total':{{'inputTokens':total[t]+i+1}},'last':{{'inputTokens':40}}}}}}}})
            continue
        total[t]+=100
        send({{'method':'thread/tokenUsage/updated','params':{{'threadId':t,'turnId':'x','tokenUsage':{{'total':{{'inputTokens':total[t],'outputTokens':total[t]//10,'cachedInputTokens':total[t]-100}},'last':{{'inputTokens':40,'outputTokens':4}}}}}}}})
        failed='FAIL' in text and (total[t]>100 or 'ALWAYS' in text)
        plan='SPLIT' in text and 'Worker findings' not in text
        reply={{'text':'ok','tool':'','arguments':'{{}}','delegate':['a','b','c'] if plan else []}}
        if 'TOOL' in text:reply.update(text='',tool='Read')
        if 'BADARGS' in text and broken:reply.update(text='',tool='Read',arguments='{{"a":"\\\\("}}')
        send({{'method':'item/completed','params':{{'threadId':t,'turnId':'x','item':{{'type':'agentMessage','id':'i','text':json.dumps(reply)}}}}}})
        if 'TRAILING' in text:send({{'method':'item/completed','params':{{'threadId':t,'turnId':'x','item':{{'type':'agentMessage','id':'j','text':json.dumps(dict(text='',tool='',arguments='{{}}',delegate=[]))}}}}}})
        send({{'method':'turn/completed','params':{{'threadId':t,'turn':{{'id':'x','items':[],'status':'failed' if failed else 'completed','error':{{'message':'usage limit'}} if failed else None}}}}}})
'''


def user(text):
    return {'role': 'user', 'content': [{'type': 'text', 'text': text}]}


class SessionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.log = root / 'log'
        self.binary = root / 'codex'
        self.binary.write_text(FAKE.format(python=sys.executable))
        self.binary.chmod(0o700)
        self.sessions = sessions.Sessions()
        self.addCleanup(self.sessions.close)
        for context in (patch.object(r, 'SESSIONS', self.sessions), patch.dict(os.environ, {'FAKE_LOG': str(self.log)}),
                        patch.multiple(r, STATE=root / 'state', CONFIG=root / 'state/config.json')):
            context.__enter__()
            self.addCleanup(context.__exit__, None, None, None)

    def ask(self, messages, system='rules', tools=(), usage=None, effort=None, model='m'):
        return r.codex_request({'system': system, 'messages': messages, 'tools': list(tools)}, str(self.binary), usage=usage, model=model, effort=effort)

    def events(self, kind):
        return [x for x in map(json.loads, self.log.read_text().splitlines()) if kind in x]

    def test_empty_trailing_message_does_not_drop_the_tool_call(self):
        reply = self.ask([user('TOOL TRAILING')], tools=[{'name': 'Read', 'input_schema': {}}])
        self.assertEqual((reply['type'], reply.get('name')), ('tool_use', 'Read'))

    def test_follow_up_sends_only_new_entries(self):
        tools = [{'name': 'Read', 'input_schema': {}}]
        first = [user('FIRST TOOL')]
        reply = self.ask(first, tools=tools)
        usage = {}
        follow = [{**first[0], 'content': [{**first[0]['content'][0], 'cache_control': {'type': 'ephemeral'}}]},
                  {'role': 'assistant', 'content': [reply]},
                  {'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': reply['id'], 'content': 'RESULT'}]}]
        self.assertEqual(self.ask(follow, tools=tools, usage=usage, effort='high')['text'], 'ok')
        self.assertEqual(len(self.events('start')), 1)
        text = self.events('turn')[1]['text']
        self.assertIn('RESULT', text)
        self.assertNotIn('FIRST', text)
        self.assertNotIn('tool_use"', text)
        self.assertNotIn('replacement_system', text)
        self.assertEqual(self.events('turn')[1]['effort'], 'high')
        self.assertEqual(usage, {'input': 100, 'output': 10, 'cached': 100, 'measured': True, 'cache_basis': {'input': 100, 'cached': 100}, 'context': {'input': 40, 'output': 4}})

    def test_changed_tools_and_system_are_sent_as_updates(self):
        self.ask([user('one')], tools=[{'name': 'A'}, {'name': 'B'}])
        self.ask([user('one'), {'role': 'assistant', 'content': 'ok'}, user('two')], system='new rules', tools=[{'name': 'A'}, {'name': 'C'}])
        update = json.loads(self.events('turn')[1]['text'][len(sessions.CONTINUE):])
        self.assertEqual(update['messages'], [{'role': 'user', 'content': {'type': 'text', 'text': 'two'}}])
        self.assertEqual(update['added_or_changed_tools'], [{'name': 'C'}])
        self.assertEqual(update['removed_tools'], ['B'])
        self.assertEqual(update['replacement_system'][0]['text'], 'new rules')

    def test_edited_history_other_model_and_repeat_start_over(self):
        self.ask([user('one')])
        self.ask([user('edited'), user('two')])
        self.ask([user('one')])
        self.ask([user('one'), user('two')], model='other')
        self.assertEqual(len(self.events('start')), 4)

    def test_failed_follow_up_retries_with_the_whole_request(self):
        self.ask([user('one')])
        self.assertEqual(self.ask([user('one'), user('FAIL')])['text'], 'ok')
        self.assertEqual(len(self.events('start')), 2)
        self.assertIn('one', self.events('turn')[2]['text'])

    def test_images_are_attached_and_never_sent_as_text(self):
        def picture(data):
            return {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/png', 'data': data}}
        quoted = '{"source": {"type": "base64", "media_type": "image/png", "data": "KEEP"}}'
        first = [{'role': 'user', 'content': [picture('AAAA'), {'type': 'text', 'text': quoted},
                  {'type': 'tool_result', 'tool_use_id': 't', 'content': [picture('BBBB')]},
                  {'type': 'document', 'source': {'type': 'base64', 'media_type': 'application/pdf', 'data': 'CCCC'}}]}]
        self.ask(first)
        self.ask([*first, {'role': 'assistant', 'content': [{'type': 'text', 'text': 'ok'}]}, {'role': 'user', 'content': [picture('DDDD')]}])
        turns = self.events('turn')
        self.assertEqual([x['images'] for x in turns], [['data:image/png;base64,AAAA', 'data:image/png;base64,BBBB'], ['data:image/png;base64,DDDD']])
        for data in ('AAAA', 'BBBB', 'CCCC', 'DDDD'):
            self.assertNotIn(data, turns[0]['text'] + turns[1]['text'])
        self.assertIn('KEEP', turns[0]['text'])
        self.assertIn('attached image 2', turns[0]['text'])

    def test_single_run_attaches_images_as_files(self):
        text = json.dumps({'source': {'type': 'base64', 'media_type': 'image/jpeg', 'data': 'aGk='}})
        with tempfile.TemporaryDirectory() as folder:
            prompt, args = sessions.image_files(text, folder)
            self.assertNotIn('aGk=', prompt)
            self.assertEqual(Path(args[0].removeprefix('--image=')).read_bytes(), b'hi')

    def test_too_large_request_is_reported_and_not_retried(self):
        for text in ('x' * (sessions.MAX_INPUT + 1), 'OVERFULL'):
            with patch.object(r, 'codex_call') as single, self.assertRaises(sessions.RequestTooLarge):
                self.ask([user(text)])
            single.assert_not_called()

    def test_failed_first_turn_reports_the_reason(self):
        with patch.object(r, 'codex_call') as fallback, self.assertRaisesRegex(ValueError, 'usage limit'):
            self.ask([user('FAIL ALWAYS')])
        fallback.assert_not_called()

    def test_stopped_server_falls_back_to_a_single_run(self):
        with patch.object(r, 'codex_call', return_value={'type': 'text', 'text': 'single'}):
            self.assertEqual(self.ask([user('CRASH')])['text'], 'single')
        self.assertEqual(self.ask([user('one')])['text'], 'ok')

    def test_unusable_reply_is_corrected_in_the_same_thread(self):
        reply = self.ask([user('BADARGS')], tools=[{'name': 'Read', 'input_schema': {}}])
        self.assertEqual(reply['text'], 'ok')
        self.assertEqual((len(self.events('start')), len(self.events('turn'))), (1, 2))
        self.assertIn('arguments is not valid JSON', self.events('turn')[1]['text'])

    def test_a_reply_that_stays_unusable_ends_after_one_correction(self):
        with self.assertRaises(sessions.BadReply), patch.object(r, 'REPAIR', 'could not be used {} BADARGS ALWAYS'):
            self.ask([user('BADARGS')], tools=[{'name': 'Read', 'input_schema': {}}])
        self.assertEqual((len(self.events('start')), len(self.events('turn'))), (1, 2))

    def test_repeated_internal_calls_are_interrupted(self):
        self.assertEqual(self.ask([user('LOOP')])['text'], 'ok')
        self.assertEqual([x['interrupt']['turnId'] for x in self.events('interrupt')], ['x'])
        self.assertEqual((len(self.events('start')), len(self.events('turn'))), (1, 2))

    def test_codex_gets_a_catalog_without_its_own_tools(self):
        with patch.object(r, 'CATALOGS', sessions.Catalogs()), patch.object(r, 'codex_binary', return_value=str(self.binary)):
            self.ask([user('one')])
            args = self.events('args')[-1]['args']
            self.assertEqual((args[0], args[-1]), ('-c', 'app-server'))
            model = json.loads(Path(json.loads(args[1].split('=', 1)[1])).read_text())['models'][0]
        self.assertNotIn('tool_mode', model)
        self.assertEqual((model['context_window'], model['supports_search_tool']), (9, False))

    def test_codex_starts_without_a_readable_catalog(self):
        self.assertEqual(sessions.Catalogs().args('/missing/codex', {}), ())

    def test_threads_are_private_and_read_only(self):
        self.ask([user('one')])
        params = self.events('start')[0]['params']
        self.assertEqual((params['ephemeral'], params['sandbox'], params['approvalPolicy']), (True, 'read-only', 'never'))
        self.assertIn('live client tools', params['baseInstructions'])
        for key in ('features.shell_tool', 'features.unified_exec', 'include_permissions_instructions', 'include_environment_context'):
            self.assertIs(params['config'][key], False)

    def test_hybrid_plans_and_answers_in_one_thread(self):
        usage = {}
        with patch.object(r, 'codex_ready', return_value=str(self.binary)), patch.object(r, 'worker_limit', return_value=5), \
             patch.object(r, 'pool', return_value={'type': 'text', 'text': 'FOUND'}) as pool:
            result = r.hybrid({'messages': [user('SPLIT')], 'tools': []}, usage, model_override='m')
        self.assertEqual(result['text'], 'ok')
        self.assertEqual(pool.call_count, 3)
        self.assertEqual(len(self.events('start')), 1)
        self.assertEqual(self.events('turn')[1]['text'].count('FOUND'), 3)
        self.assertEqual((usage['input'], usage['workers_completed'], usage['reply_usage']['input']), (200, 3, 100))
        self.assertEqual(usage['reply_usage']['context'], {'input': 40, 'output': 4})

    def test_reply_reports_the_context_size_and_not_the_sum_of_internal_calls(self):
        usage = {}
        self.ask([user('one')], usage=usage)
        self.assertEqual((usage['input'], usage['output']), (100, 10))
        self.assertEqual(r.reply_tokens(usage), {'input_tokens': 40, 'output_tokens': 4})
        self.assertEqual(r.reply_tokens({'input': 7, 'output': 2, 'measured': True}), {'input_tokens': 7, 'output_tokens': 2})
        self.assertEqual(r.reply_tokens({'input': 0, 'output': 0, 'measured': False}), {'input_tokens': 0, 'output_tokens': 0})

    def test_pool_failure_moves_to_another_account(self):
        with patch.object(r, 'pool_ready', return_value=str(self.binary)), patch.object(r, 'pool', return_value={'type': 'text', 'text': 'rotated'}) as pool:
            self.assertEqual(r.pool_request({'messages': [user('FAIL ALWAYS')]})['text'], 'rotated')
        pool.assert_called_once()
        self.assertEqual(self.sessions.servers, {})


if __name__ == '__main__':
    unittest.main()
