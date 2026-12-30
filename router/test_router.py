import unittest,tempfile,json,os,stat,io
from pathlib import Path
from unittest.mock import patch
import isolated_home
import router as r
class Tests(unittest.TestCase):
 def setUp(self):
    t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
    root=Path(t.name).resolve()
    state=root/'RouterState'
    state.mkdir()
    p=patch.multiple(r,DESKTOP_DIR=root/'desktop',GATEWAY_DIR=root/'gateway',STATE=state.resolve(),CONFIG=(state/'config.json').resolve());p.start();self.addCleanup(p.stop)
    for f in r.profile_files()[:3]:
        x=root/f;x.parent.mkdir(exist_ok=True,parents=True);x.write_bytes(b'{"keep":1,"appliedId":"old"}')
 def test_dashboard_mode_roundtrip(self):
    catalog=([dict(name='demo',labelOverride='Demo')],{'demo':['codex','demo']})
    with patch.object(r,'_all_catalog',return_value=catalog),patch('urllib.request.urlopen') as health:
        health.return_value.read.return_value=b'OK'
        for mode,expected in [('pro','Claude Desktop'),('all','All models'),('pro','Claude Desktop')]:
            r.switch(mode)
            self.assertEqual(r.active_service(),expected)
            self.assertEqual(r.read(r.profile_files()[0])['keep'],1)
        self.assertEqual([x.name for x in r.STATE.iterdir() if x.is_dir()],['original'])
 def test_cycle(self):
    r.update_config(lambda c:c.update(deepseek_key='dummy-key'))
    with patch.object(r,'codex_ready',return_value='/codex'),patch('urllib.request.urlopen') as u:
        def response(req,*args,**kwargs):
            value=b'OK' if req.full_url.startswith('http://127.0.0.1:') else b'{"data":[{"id":"deepseek-flash"},{"id":"deepseek-v4-pro"}]}'
            result=type('Response',(),{'read':lambda self:value,'__enter__':lambda self:self,'__exit__':lambda *args:None})()
            return result
        u.side_effect=response
        for name in ('deepseek','codex'):
            r.switch(name)
            profile=r.read(r.GATEWAY_DIR/'configLibrary'/ (r.ROUTER_PROFILE_ID+'.json'))
            self.assertTrue(profile['inferenceGatewayBaseUrl'].endswith('/'+name))
            if name=='deepseek':
                self.assertEqual([x['name'] for x in profile['inferenceModels']],['deepseek-flash','deepseek-v4-pro'])
                self.assertEqual([x['labelOverride'] for x in profile['inferenceModels']],['deepseek-flash','deepseek-v4-pro'])
    r.switch('pro')
    self.assertEqual(r.read(r.profile_files()[0])['deploymentMode'],'1p')
    self.assertNotIn('appliedId',r.read(r.profile_files()[2]))
    r.switch('restore')
    for f in r.profile_files()[:3]:self.assertEqual(f.read_bytes(),b'{"keep":1,"appliedId":"old"}')
    self.assertTrue((r.GATEWAY_DIR/'configLibrary'/(r.ROUTER_PROFILE_ID+'.json')).exists())
 def test_foreign_applied_profile_is_preserved_through_switch_and_restore(self):
    foreign=r.GATEWAY_DIR/'configLibrary/old.json'
    original=b'{"keep":"foreign"}'
    foreign.write_bytes(original)
    r.dump(r.profile_files()[2],{'appliedId':'old'})
    r.update_config(lambda c:c.update(deepseek_key='dummy-key'))
    with patch('urllib.request.urlopen') as u:
        def response(req,*args,**kwargs):
            value=b'OK' if req.full_url.startswith('http://127.0.0.1:') else b'{"data":[{"id":"deepseek-flash"},{"id":"deepseek-v4-pro"}]}'
            return type('Response',(),{'read':lambda self:value,'__enter__':lambda self:self,'__exit__':lambda *args:None})()
        u.side_effect=response
        r.switch('deepseek')
    self.assertEqual(foreign.read_bytes(),original)
    self.assertEqual(r.read(r.profile_files()[2])['appliedId'],r.ROUTER_PROFILE_ID)
    r.switch('restore')
    self.assertEqual(foreign.read_bytes(),original)
    self.assertEqual(r.read(r.profile_files()[2])['appliedId'],'old')
 def test_symlink(self):
    f=r.profile_files()[0];f.unlink();f.symlink_to(r.profile_files()[1])
    with self.assertRaises(ValueError):r.switch('pro')
 def test_invalid(self):
    (r.profile_files()[2]).write_text('{')
    with self.assertRaises(ValueError):r.switch('pro')
    self.assertNotIn('deploymentMode',r.read(r.profile_files()[0]))
 def test_init_creates_private_state_under_temp_home(self):
    with tempfile.TemporaryDirectory() as home:
        env=dict(os.environ,HOME=home)
        code="import router; print(router.init())"
        token=__import__('subprocess').check_output([__import__('sys').executable,'-c',code],env=env,cwd=Path(r.__file__).parent,text=True).strip()
        self.assertEqual(len(token),64)
        cfg=Path(home).resolve()/'Library/Application Support/Claude Multi Router/config.json'
        self.assertTrue(cfg.is_file())
        self.assertEqual(stat.S_IMODE(cfg.stat().st_mode),0o600)
        self.assertFalse((Path(home)/'Library/Application Support/Claude').exists())
 def test_temp_home_dummy_key_cli(self):
    with tempfile.TemporaryDirectory() as home:
        env=dict(os.environ,HOME=home)
        base=[__import__('sys').executable,str(Path(r.__file__).resolve())]
        __import__('subprocess').run(base+['set-key'],input=b'dummy-key',env=env,check=True)
        __import__('subprocess').run(base+['has-key'],env=env,check=True)
        cfg=json.loads((Path(home)/'Library/Application Support/Claude Multi Router/config.json').read_text())
        self.assertEqual(cfg['deepseek_key'],'dummy-key')
 def test_init_rejects_symlinked_state(self):
    state=r.STATE.parent/'RouterState'
    state.rmdir()
    state.symlink_to(r.STATE.parent/'elsewhere')
    with self.assertRaises(ValueError): r.init()
 def test_config_migrates_token_and_profile(self):
    (r.STATE/'token').write_text('legacy-token')
    (r.STATE/'profile').write_text('codex')
    self.assertEqual(r.init(),'legacy-token')
    c=r.config()
    self.assertEqual(c['profile'],'codex')
    self.assertEqual(c['gateway_token'],'legacy-token')
    self.assertFalse((r.STATE/'token').exists())
    self.assertFalse((r.STATE/'profile').exists())
    self.assertEqual(stat.S_IMODE(r.CONFIG.stat().st_mode),0o600)
 def test_key_is_read_from_stdin(self):
    with patch.object(r.sys,'stdin',io.TextIOWrapper(io.BytesIO(b'deep-secret\n'))):
        r.set_key()
    self.assertEqual(r.config()['deepseek_key'],'deep-secret')
 def test_config_read_does_not_overwrite_key_written_after_read(self):
    r.dump(r.CONFIG,{'deepseek_key':'old-key','gateway_token':'token','profile':'pro','settings':{'port':r.PORT}})
    snapshot=r.config()
    r.update_config(lambda c:c.update(deepseek_key='dummy-key'))
    self.assertEqual(r.config()['deepseek_key'],'dummy-key')
    self.assertEqual(snapshot['deepseek_key'],'old-key')
 def test_config_missing_token_is_repaired_once(self):
    r.dump(r.CONFIG,{'deepseek_key':'existing'})
    token=r.init()
    self.assertTrue(token)
    self.assertEqual(token,r.init())
    self.assertEqual(r.read(r.CONFIG)['gateway_token'],token)
    self.assertEqual(r.config()['deepseek_key'],'existing')
 def test_config_persists_missing_defaults_but_preserves_complete_config_bytes(self):
    r.dump(r.CONFIG,{'gateway_token':'stable-token','settings':{}})
    c=r.config()
    self.assertEqual(c['deepseek_key'],'')
    self.assertEqual(c['profile'],'pro')
    self.assertEqual(c['settings']['port'],r.PORT)
    self.assertEqual(c['gateway_token'],'stable-token')
    complete={'deepseek_key':'','gateway_token':'stable-token','profile':'pro','settings':{'port':r.PORT}}
    r.CONFIG.write_bytes(b'{"deepseek_key":"","gateway_token":"stable-token","profile":"pro","settings":{"port":17843}}\n')
    original=r.CONFIG.read_bytes()
    self.assertEqual(r.config(),complete)
    self.assertEqual(r.CONFIG.read_bytes(),original)
 def test_deepseek_without_key_fails_before_profile_changes(self):
    before=[f.read_bytes() for f in r.profile_files()[:3]]
    with patch('urllib.request.urlopen') as u:
        u.return_value.read.return_value=b'OK'
        with self.assertRaisesRegex(ValueError,'DeepSeek key is missing'):
            r.switch('deepseek')
    self.assertEqual([f.read_bytes() for f in r.profile_files()[:3]],before)
    self.assertFalse((r.STATE.parent/'RouterState'/'original').exists())
 def test_hybrid_requires_pool_ready(self):
    with patch.object(r,'pool_ready',side_effect=ValueError('pool unavailable')) as ready:
        with self.assertRaisesRegex(ValueError,'pool unavailable'):r.switch('hybrid')
        ready.assert_called_once_with()
 def test_active_service_tracks_private_claude_profile_files(self):
    app=r.DESKTOP_DIR/r.cfg
    meta=r.GATEWAY_DIR/'configLibrary/_meta.json'
    profile=r.GATEWAY_DIR/'configLibrary'/(r.ROUTER_PROFILE_ID+'.json')
    r.dump(app,{'deploymentMode':'1p'})
    self.assertEqual(r.active_service(),'Claude Desktop')
    r.dump(app,{'deploymentMode':'3p'})
    r.dump(meta,{'appliedId':r.ROUTER_PROFILE_ID})
    for mode,name in (('deepseek','DeepSeek'),('codex','Codex')):
        r.dump(profile,{'inferenceGatewayBaseUrl':f'http://127.0.0.1:17843/{mode}'})
        self.assertEqual(r.active_service(),name)
    r.dump(meta,{'appliedId':'unexpected'})
    self.assertEqual(r.active_service(),'Unknown')
 def test_active_service_pool(self):
    app=r.DESKTOP_DIR/r.cfg
    meta=r.GATEWAY_DIR/'configLibrary/_meta.json'
    profile=r.GATEWAY_DIR/'configLibrary'/(r.ROUTER_PROFILE_ID+'.json')
    r.dump(app,{'deploymentMode':'3p'})
    r.dump(meta,{'appliedId':r.ROUTER_PROFILE_ID})
    r.dump(profile,{'inferenceGatewayBaseUrl':'http://127.0.0.1:17843/pool'})
    self.assertEqual(r.active_service(),'Codex Pool')
 def test_pool_rotation_after_quota_error_returns_tool_result(self):
    with tempfile.TemporaryDirectory() as home:
        h=Path(home).resolve()
        pool_root=h/'Library/Application Support/CodexPool';pool_root.mkdir(parents=True)
        (pool_root/'pool.json').write_text('{"startOnMain":false,"rotationMode":"balanced"}')
        fakebin=h/'bin';fakebin.mkdir()
        capture=h/'capture.json'
        attempts=h/'attempts.jsonl'
        fake=fakebin/'codex-pool'
        fake.write_text('''#!/usr/bin/env python3
import json,os,sys
args=sys.argv[1:]
prompt=sys.stdin.read()
with open(os.environ["FAKE_POOL_CAPTURE"],"w") as f: json.dump({"args":args,"prompt":prompt},f)
with open(os.environ["FAKE_POOL_ATTEMPTS"],"w") as f:
 f.write(json.dumps({"account":"pool-1","result":"quota_exceeded"})+"\\n")
 f.write(json.dumps({"account":"pool-2","result":"success"})+"\\n")
out=args[args.index("--output-last-message")+1]
with open(out,"w") as f: json.dump({"text":"","tool":"Read","arguments":"{\\"path\\":\\"README.md\\"}"},f)
''')
        fake.chmod(0o700)
        with patch.multiple(r,POOL_ROOT=pool_root.resolve(),POOL_CONFIG=pool_root/'pool.json'):
            test_path=str(fakebin)+':/usr/bin:/bin'
            with patch.dict(os.environ,{'PATH':test_path,'FAKE_POOL_CAPTURE':str(capture),'FAKE_POOL_ATTEMPTS':str(attempts),'OPENAI_API_KEY':'do-not-forward'}):
                result=r.pool({'messages':[{'role':'user','content':'hello'}],'tools':[{'name':'Read'}]})
                self.assertEqual(result['type'],'tool_use')
                self.assertEqual(result['name'],'Read')
                observed=json.loads(capture.read_text())
                self.assertIn('--json',observed['args'])
                self.assertIn('read-only',observed['args'])
                self.assertIn('features.shell_tool=false',observed['args'])
                self.assertIn('include_permissions_instructions=false',observed['args'])
                self.assertIn('include_environment_context=false',observed['args'])
                self.assertTrue(any(x.startswith('developer_instructions=') for x in observed['args']))
                self.assertIn('--ephemeral',observed['args'])
                self.assertIn('--skip-git-repo-check',observed['args'])
                self.assertEqual(observed['args'][observed['args'].index('-m')+1],'gpt-6-luna')
                self.assertEqual(observed['args'][-1],'-')
                self.assertIn('hello',observed['prompt'])
                self.assertEqual([json.loads(line)['result'] for line in attempts.read_text().splitlines()],['quota_exceeded','success'])
                self.assertFalse([arg for arg in observed['args'] if 'model_reasoning_effort' in arg])
                r.pool({'messages':[{'role':'user','content':'hello'}],'tools':[{'name':'Read'}]},model='gpt-b-luna',effort='high')
                observed=json.loads(capture.read_text())
                self.assertEqual(observed['args'][observed['args'].index('-m')+1],'gpt-b-luna')
                self.assertIn('model_reasoning_effort=high',observed['args'])
            with patch.dict(os.environ,{'PATH':test_path,'FAKE_POOL_CAPTURE':str(capture),'FAKE_POOL_ATTEMPTS':str(attempts)}):
                with patch('urllib.request.urlopen') as u:
                    u.return_value.read.return_value=b'OK'
                    r.switch('pool')
            self.assertTrue(r.read(r.GATEWAY_DIR/'configLibrary'/(r.ROUTER_PROFILE_ID+'.json'))['inferenceGatewayBaseUrl'].endswith('/pool'))
 def test_pool_total_cli_failure_has_no_fallback(self):
    with tempfile.TemporaryDirectory() as home:
        h=Path(home).resolve()
        pool_root=h/'Library/Application Support/CodexPool';pool_root.mkdir(parents=True)
        (pool_root/'pool.json').write_text('{"startOnMain":false}')
        fakebin=h/'bin';fakebin.mkdir()
        calls=h/'calls'
        fake=fakebin/'codex-pool'
        fake.write_text('''#!/usr/bin/env python3
import os,sys
with open(os.environ["FAKE_POOL_CALLS"],"a") as f: f.write("codex-pool\\n")
sys.stderr.write("all pool accounts exhausted after quota errors\\n")
sys.exit(75)
''')
        fake.chmod(0o700)
        with patch.multiple(r,POOL_ROOT=pool_root.resolve(),POOL_CONFIG=pool_root/'pool.json'):
            env={'PATH':str(fakebin)+':/usr/bin:/bin','FAKE_POOL_CALLS':str(calls)}
            with patch.dict(os.environ,env):
                with self.assertRaisesRegex(ValueError,'Codex Pool failed'):
                    r.pool({'messages':[{'role':'user','content':'hello'}]})
            self.assertEqual(calls.read_text().splitlines(),['codex-pool'])
 def test_pool_refuses_start_on_main_without_invoking_cli(self):
    with tempfile.TemporaryDirectory() as home:
        h=Path(home).resolve()
        pool_root=h/'CodexPool';pool_root.mkdir()
        (pool_root/'pool.json').write_text('{"startOnMain":true}')
        with patch.multiple(r,POOL_ROOT=pool_root,POOL_CONFIG=pool_root/'pool.json'):
            with self.assertRaisesRegex(ValueError,'Start on main'):
                r.pool({'messages':[]})
 def test_config_symlink_rejected(self):
    target=r.STATE/'elsewhere';target.write_text('{}')
    r.CONFIG.symlink_to(target)
    with self.assertRaises(ValueError):r.init()
 def test_tool(self):
    def fake(args,**kw):
        Path(kw['cwd'],'result').write_text(json.dumps(dict(tool='Read',arguments='{}',text='')))
        return r.subprocess.CompletedProcess(args,0)
    with patch.object(r,'codex_ready',return_value='/codex'), patch('subprocess.run',fake):
        b=r.codex({'tools':[{'name':'Read'}]})
        self.assertEqual(list(r.events(dict(content=[b],stop_reason='tool_use')))[2][1]['delta']['type'],'input_json_delta')
        with self.assertRaises(ValueError):r.codex({})
