import io,json,unittest,tempfile
from pathlib import Path
from unittest.mock import patch
import isolated_home
import router as r

class UsageTests(unittest.TestCase):
 def setUp(self):
    self.tmp=tempfile.TemporaryDirectory(dir='/tmp');self.addCleanup(self.tmp.cleanup)
    root=Path(self.tmp.name).resolve();state=root/'RouterState';state.mkdir()
    self.patcher=patch.multiple(r,DESKTOP_DIR=root/'desktop',GATEWAY_DIR=root/'gateway',STATE=state,CONFIG=state/'config.json');self.patcher.start();self.addCleanup(self.patcher.stop)
 def test_json_and_sse_usage(self):
    self.assertEqual(r._body_usage(b'{"usage":{"input_tokens":12,"output_tokens":4}}'),{'input':12,'output':4,'measured':True})
    self.assertEqual(r._body_usage(b'data: {"usage":{"input_tokens":3,"output_tokens":2}}\n\n'),{'input':3,'output':2,'measured':True})
    self.assertIsNone(r._body_usage(b'{"content":[]}'))
 def test_cache_input_included_once_and_codex_cached_breakdown_not_added(self):
    self.assertEqual(r._body_usage(b'{"usage":{"input_tokens":20,"cache_read_input_tokens":8,"cache_creation_input_tokens":3,"output_tokens":4}}'),{'input':31,'output':4,'measured':True,'cached':8})
    value=r._event_usage(b'{"type":"turn.completed","usage":{"input_tokens":132184,"cached_input_tokens":120000,"output_tokens":201}}')
    self.assertEqual(value,{'input':132184,'output':201,'measured':True,'cached':120000})
 def test_partial_json_usage_does_not_invent_missing_side(self):
    self.assertIsNone(r._body_usage(b'{"usage":{"input_tokens":9}}'))
    self.assertIsNone(r._event_usage(b'{"type":"turn.completed","usage":{"output_tokens":2}}'))
 def test_stream_tap_keeps_bytes_and_measures_without_buffering(self):
    class Source:
     def __init__(self):self.parts=iter([b'data: {"type":"message_start","message":{"usage":{"input_tokens":8,"output_tokens":0}}}\n\n',b'data: {"type":"message_delta","usage":{"output_tokens":5}}\n\n',b''])
     def read1(self,n):return next(self.parts)
    tap=r._UsageTap(Source())
    got=b''.join(tap.read1(8192) for _ in range(3))
    self.assertIn(b'message_start',got)
    self.assertEqual(tap.usage,{'input':8,'output':5,'measured':True})
 def test_handler_reply_writes_read1_only_stream(self):
    class Source:
     def __init__(self):self.parts=iter([b'first',b'second',b''])
     def read1(self,n):return next(self.parts)
    class Writer:
     def __init__(self):self.data=b''
     def write(self,b):self.data+=b
    handler=object.__new__(r.Handler);handler.wfile=Writer();handler.send_response=lambda status:None;handler.send_header=lambda *args:None;handler.end_headers=lambda:None
    handler.reply(200,r._UsageTap(Source()),'text/event-stream')
    self.assertEqual(handler.wfile.data,b'firstsecond')
 def test_sse_usage_is_combined_without_adding_cumulative_snapshots(self):
    data=(b'data: {"type":"message_start","message":{"usage":{"input_tokens":12,"output_tokens":0}}}\n\n'
          b'data: {"type":"message_delta","usage":{"output_tokens":4}}\n\n'
          b'data: {"type":"message_delta","usage":{"output_tokens":4}}\n\n')
    self.assertEqual(r._body_usage(data),{'input':12,'output':4,'measured':True})
 def test_sse_separate_input_and_output_events_normalize_cache_once(self):
    cases=(
     (b'data: {"type":"message_start","message":{"usage":{"input_tokens":20,"cache_read_input_tokens":8,"cache_creation_input_tokens":3}}}\n\n'
      b'data: {"type":"message_delta","usage":{"output_tokens":4}}\n\n',31),
     (b'data: {"type":"message_start","message":{"usage":{"uncached_input_tokens":20,"cached_input_tokens":8}}}\n\n'
      b'data: {"type":"message_delta","usage":{"output_tokens":4}}\n\n',28),
    )
    for data,input_count in cases:
     with self.subTest(input_count=input_count):
      expected={'input':input_count,'output':4,'measured':True,'cached':8}
      self.assertEqual(r._body_usage(data),expected)
      class Source:
       def __init__(self):self.parts=iter(data.splitlines(keepends=True)+[b''])
       def read1(self,n):return next(self.parts)
      tap=r._UsageTap(Source())
      while tap.read1(8192):pass
      self.assertEqual(tap.usage,expected)
 def test_codex_turn_completed_usage_sums_and_ignores_other_events(self):
    value={'input':0,'output':0,'measured':False}
    for line in (b'{"type":"thread.started"}',b'{"type":"turn.completed","usage":{"input_tokens":7,"output_tokens":2}}',b'{"type":"turn.completed","usage":{"input_tokens":4,"output_tokens":3}}'):
     r._merge_usage(value,r._event_usage(line))
    self.assertEqual(value,{'input':11,'output':5,'measured':True})
    nullable={'input':None,'output':None,'measured':False}
    r._merge_usage(nullable,{'input':2,'output':3,'measured':True})
    self.assertEqual(nullable,{'input':2,'output':3,'measured':True})
 def test_legacy_profile_uuid_is_read_only_and_requires_exact_local_gateway_url(self):
    library=r.GATEWAY_DIR/'configLibrary';library.mkdir(parents=True)
    old='12345678-1234-5678-1234-567812345678'
    (r.DESKTOP_DIR/r.cfg).parent.mkdir(parents=True)
    (r.DESKTOP_DIR/r.cfg).write_text(json.dumps({'deploymentMode':'3p'}))
    (library/'_meta.json').write_text(json.dumps({'appliedId':old}))
    profile=library/(old+'.json')
    profile.write_text(json.dumps({'inferenceGatewayBaseUrl':f'http://127.0.0.1:{r.PORT}/deepseek'}))
    before=profile.read_bytes()
    self.assertEqual(r.active_service(),'DeepSeek')
    self.assertEqual(profile.read_bytes(),before)
    profile.write_text(json.dumps({'inferenceGatewayBaseUrl':f'http://example.test:{r.PORT}/deepseek'}))
    self.assertEqual(r.active_service(),'Unknown')
 def test_stats_schema_and_local_atomic_counters(self):
    r._record_usage('Codex',usage={'input':10,'output':6,'measured':True})
    r._record_usage('Codex',error=True)
    data=r.usage_data()
    self.assertEqual(data['since'],r.config()['usage_since'])
    self.assertEqual([x['name'] for x in data['services']],list(r.service_names()))
    codex=next(x for x in data['services'] if x['name']=='Codex')
    self.assertEqual((codex['requests'],codex['errors'],codex['input'],codex['output'],codex['measured']),(2,1,10,6,1))
    self.assertIsNone(next(x for x in data['services'] if x['name']=='DeepSeek')['quota'])
 def test_refresh_uses_explicit_key_and_real_balance_fields(self):
    r.update_config(lambda c:c.update(deepseek_key='dummy-key'))
    class Response:
     def __enter__(self):return self
     def __exit__(self,*args):pass
     def read(self):return b'{"balance_infos":[{"currency":"USD","total_balance":"12.50"}]}'
    with patch('urllib.request.urlopen',return_value=Response()) as urlopen, patch.object(r,'_refresh_pool_limits',return_value=False):
     data=r.refresh_usage()
    req=urlopen.call_args.args[0]
    self.assertEqual(req.full_url,'https://api.deepseek.com/user/balance')
    self.assertEqual(req.get_header('Authorization'),'Bearer dummy-key')
    deepseek=next(x for x in data['services'] if x['name']=='DeepSeek')
    self.assertEqual(deepseek['quota'],'12.50 USD')
 def test_refresh_without_key_makes_no_request(self):
    with patch('urllib.request.urlopen') as urlopen, patch.object(r,'_refresh_pool_limits',return_value=False):
     data=r.refresh_usage()
    urlopen.assert_not_called()
    names={x['name'] for x in data['services']}
    self.assertTrue({'Claude Pro','Claude Code','Codex','Codex with Pool','Codex Pool','DeepSeek'}.issubset(names))
 def test_usage_of_pool_only_moves_to_codex_pool(self):
    r.update_config(lambda c:c.update(usage={'Pool only':{'requests':3,'input':10,'output':2},'Codex Pool':{'requests':1}}))
    r._record_usage('Codex Pool')
    usage=r.config()['usage']
    self.assertNotIn('Pool only',usage)
    self.assertEqual((usage['Codex Pool']['requests'],usage['Codex Pool']['input']),(5,10))

if __name__=='__main__':unittest.main()
