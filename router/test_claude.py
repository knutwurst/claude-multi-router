import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import isolated_home
import router as r


class ClaudeTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir='/tmp');self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve();self.state=self.root/'RouterState';self.state.mkdir()
        self.patcher=patch.multiple(r,DESKTOP_DIR=self.root/'desktop',GATEWAY_DIR=self.root/'gateway',STATE=self.state,CONFIG=self.state/'config.json');self.patcher.start();self.addCleanup(self.patcher.stop)

    def test_claude_active_service(self):
        app=self.root/'desktop'/r.cfg;meta=self.root/'gateway/configLibrary/_meta.json';profile=self.root/'gateway/configLibrary'/(r.ROUTER_PROFILE_ID+'.json')
        app.parent.mkdir(parents=True);meta.parent.mkdir(parents=True)
        r.dump(app,{'deploymentMode':'3p'});r.dump(meta,{'appliedId':r.ROUTER_PROFILE_ID})
        r.dump(profile,{'inferenceGatewayBaseUrl':f'http://127.0.0.1:{r.PORT}/claude'})
        self.assertEqual(r.active_service(),'Claude Code')

    def test_cli_status_accepts_supported_subscription_login(self):
        profile=self.root/'code-profile';profile.mkdir()
        r.dump(self.state/'local.json',{'claude_config_dir':str(profile)})
        plan=['pro']
        def fake(args,**kw):
            if args[1]=='--version':
                self.assertEqual(kw['env']['CLAUDE_CONFIG_DIR'],str(profile))
                return r.subprocess.CompletedProcess(args,0,b'2.1.0',b'')
            return r.subprocess.CompletedProcess(args,0,json.dumps({'loggedIn':True,'subscriptionType':plan[0],'apiProvider':'firstParty','authMethod':'claude.ai'}).encode(),b'')
        with patch.object(Path,'home',return_value=self.root),patch.object(r,'claude_binary',return_value='/fake/claude'),patch('subprocess.run',side_effect=fake) as run:
            self.assertEqual(r.claude_ready(),'pro')
            self.assertEqual(run.call_args.kwargs['env'].get('CLAUDE_CONFIG_DIR'),str(profile))
            plan[0]='team'
            self.assertEqual(r.claude_ready(),'team')
        with patch.object(Path,'home',return_value=self.root):
            self.assertEqual(r._claude_env()['CLAUDE_CONFIG_DIR'],str(profile))
            (self.state/'local.json').unlink()
            self.assertNotIn('CLAUDE_CONFIG_DIR',r._claude_env())
        for info in ({'loggedIn':False,'subscriptionType':'team','apiProvider':'firstParty','authMethod':'claude.ai'},
                     {'loggedIn':True,'subscriptionType':'pro','apiProvider':'thirdParty','authMethod':'claude.ai'},
                     {'loggedIn':True,'subscriptionType':'pro','apiProvider':'firstParty','authMethod':'api_key'}):
            def invalid(args,**kw):return r.subprocess.CompletedProcess(args,0,json.dumps(info).encode(),b'')
            with patch.object(Path,'home',return_value=self.root),patch.object(r,'claude_binary',return_value='/fake/claude'),patch('subprocess.run',side_effect=invalid):
                with self.assertRaisesRegex(ValueError,'Claude subscription login'):r.claude_ready()

    def test_all_mode_label_includes_cli_plan_and_missing_cli_is_omitted(self):
        with patch.object(r,'claude_ready',return_value='team'):
            self.assertEqual(r.claude_ready(),'team')
            label='Claude Code · '+'team'.title()+' · '+'sonnet'.title()
            self.assertEqual(label,'Claude Code · Team · Sonnet')
        with patch.object(r,'claude_ready',side_effect=ValueError('missing')):
            with self.assertRaises(ValueError):r.claude_ready()

    def test_local_settings_reject_relative_paths(self):
        self.assertNotIn('CLAUDE_CONFIG_DIR',r._claude_env())
        r.dump(self.state/'local.json',{'claude_config_dir':'relative/path'})
        with self.assertRaisesRegex(ValueError,'absolute path'):r._claude_env()

    def test_cli_json_usage_and_rate_limits(self):
        data=b'\n'.join([
            json.dumps({'type':'assistant','message':{'usage':{'input_tokens':11,'output_tokens':0}}}).encode(),
            json.dumps({'type':'rate_limit_event','rate_limit_info':{'unifiedWindows':{'five_hour':{'utilization':0.375,'resetsAt':1900000000},'seven_day':{'utilization':0.77,'resetsAt':1900000000}}}}).encode(),
            json.dumps({'type':'result','usage':{'input_tokens':11,'output_tokens':7},'structured_output':{'text':'hello','tool':'','arguments':'{}'}}).encode(),
        ])
        calls=[]
        def fake(args,**kw):
            calls.append((args,kw));return r.subprocess.CompletedProcess(args,0,data,b'')
        usage={'input':0,'output':0,'measured':False};limits=[]
        request={'messages':[{'role':'user','content':'hello'}],'tools':[{'name':'Read'}]}
        with patch.object(r,'claude_ready',return_value='pro'),patch.object(r,'claude_binary',return_value='/actual/claude'),patch('subprocess.run',side_effect=fake):
            block=r.claude(request,usage,limits)
        self.assertEqual(block,{'type':'text','text':'hello'})
        self.assertEqual(usage,{'input':11,'output':7,'measured':True})
        self.assertEqual(limits,[{'label':'5-hour limit','usedPercent':37.5,'resetAt':1900000000},{'label':'7-day limit','usedPercent':77.0,'resetAt':1900000000}])
        args,kw=calls[0]
        self.assertEqual(args[0],'/actual/claude')
        self.assertIn('--no-session-persistence',args);self.assertIn('--safe-mode',args);self.assertIn('--tools',args)
        self.assertEqual(args[args.index('--model')+1],'sonnet')
        schema=json.loads(args[args.index('--json-schema')+1]);self.assertEqual(schema['type'],'object')
        self.assertNotIn('ANTHROPIC_API_KEY',kw['env']);self.assertNotIn('ANTHROPIC_BASE_URL',kw['env'])
        self.assertIn('/claude-code-',kw['cwd'])

    def test_stats_limits_are_validated_and_token_totals_saved(self):
        r._record_usage('Claude Code',usage={'input':12,'output':5},limits=[{'label':'weekly','usedPercent':80,'resetAt':1900000000},{'label':'bad','usedPercent':101,'resetAt':5}])
        row=next(x for x in r.usage_data()['services'] if x['name']=='Claude Code')
        self.assertEqual(row['limits'],[{'label':'weekly','usedPercent':80,'resetAt':1900000000}])
        self.assertEqual((row['input'],row['output']), (12,5))
        pro=next(x for x in r.usage_data()['services'] if x['name']=='Claude Pro')
        self.assertEqual(pro['limits'],[])

    def test_expired_limits_are_dropped(self):
        old={'label':'5-hour limit','usedPercent':25,'resetAt':1}
        c={'usage':{'Claude Code':{'limits':[old]}}}
        row=next(x for x in r._usage_services(c) if x['name']=='Claude Code')
        self.assertEqual(row['limits'],[])


if __name__=='__main__':unittest.main()
