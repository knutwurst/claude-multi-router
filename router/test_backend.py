import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import isolated_home
import router as r


class BackendTests(unittest.TestCase):
    def setUp(self):
        reader = patch.object(r.ollama, 'path_settings', r.provider_paths)
        reader.start()
        self.addCleanup(reader.stop)

    def test_health_status_cli_authenticates_and_prints_local_endpoint(self):
        with tempfile.TemporaryDirectory() as home:
            state=Path(home).resolve()/'Library/Application Support/Claude Multi Router';state.mkdir(parents=True)
            r.dump(state/'config.json',{'deepseek_key':'','gateway_token':'mock-token','profile':'pro','settings':{'port':18432}})
            requests=[]
            class Response:
                status=200
                def __enter__(self):return self
                def __exit__(self,*args):pass
                def read(self):return b'OK'
            def open_request(req,timeout=0):requests.append((req,timeout));return Response()
            with patch.dict(os.environ,{'HOME':home}),patch.object(r.urllib.request,'urlopen',side_effect=open_request),patch.object(r.sys,'argv',['router.py','health-status']):
                import runpy,contextlib,io
                output=io.StringIO()
                with contextlib.redirect_stdout(output):runpy.run_path(str(Path(r.__file__).resolve()),run_name='__main__')
            self.assertEqual(output.getvalue().strip(),'127.0.0.1:18432')
            self.assertEqual(requests[0][0].full_url,'http://127.0.0.1:18432/health')
            self.assertEqual(requests[0][0].get_header('Authorization'),'Bearer mock-token')
            self.assertEqual(requests[0][1],2)

    def test_health_status_cli_exits_one_when_gateway_fails(self):
        with tempfile.TemporaryDirectory() as home:
            state=Path(home).resolve()/'Library/Application Support/Claude Multi Router';state.mkdir(parents=True)
            r.dump(state/'config.json',{'gateway_token':'mock-token','profile':'pro','settings':{'port':r.PORT}})
            with patch.dict(os.environ,{'HOME':home}),patch.object(r.urllib.request,'urlopen',side_effect=OSError('offline')),patch.object(r.sys,'argv',['router.py','health-status']):
                import runpy,contextlib,io
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as ex:runpy.run_path(str(Path(r.__file__).resolve()),run_name='__main__')
                self.assertEqual(ex.exception.code,1)

    def test_codex_finds_application_binary_and_checks_version(self):
        app = '/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex'
        with patch.object(r.shutil, 'which', return_value=None), patch.object(r.Path, 'is_file', autospec=True, return_value=True), patch.object(r.os, 'access', return_value=True), patch.object(r.subprocess, 'run', return_value=r.subprocess.CompletedProcess([], 0, b'codex 1', b'')) as run:
            self.assertEqual(r.codex_ready(), app)
            run.assert_called_once_with([app, '--version'], stdout=r.subprocess.PIPE, stderr=r.subprocess.PIPE, timeout=10)

    def test_missing_codex_is_actionable(self):
        with patch.object(r.shutil, 'which', return_value=None), patch.object(r.Path, 'is_file', return_value=False):
            with self.assertRaisesRegex(ValueError, 'Codex CLI not found'):
                r.codex_ready()

    def test_codex_error_is_human_readable(self):
        with patch.object(r, 'codex_binary', return_value='/codex'), patch.object(r.subprocess, 'run', side_effect=FileNotFoundError('gone')):
            with self.assertRaisesRegex(ValueError, 'Codex CLI could not run --version'):
                r.codex_ready()

    def test_models_cli_data_and_selection_are_dynamic_and_persisted(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        state = Path(td.name)
        state=state.resolve()
        with patch.multiple(r, DESKTOP_DIR=state/'desktop',GATEWAY_DIR=state/'gateway', STATE=state/'RouterState', CONFIG=state/'RouterState/config.json'):
            r.update_config(lambda c: c.update(deepseek_key='secret'))
            class Response:
                def __enter__(self): return self
                def __exit__(self, *args): pass
                def read(self): return b'{"data":[{"id":"deepseek-chat"},{"id":"deepseek-reasoner"}]}'
            with patch.object(r.urllib.request, 'urlopen', return_value=Response()) as urlopen:
                self.assertEqual(r.api_models(), ['deepseek-chat', 'deepseek-reasoner'])
                self.assertEqual(urlopen.call_args.args[0].full_url, 'https://api.deepseek.com/models')
                r.choose_model('deepseek', 'deepseek-reasoner')
            self.assertEqual(r.selected_model(), 'deepseek-reasoner')
            cli_env=dict(os.environ,HOME=str(state))
            config=state/'Library/Application Support/Claude Multi Router/config.json'
            config.parent.mkdir(parents=True,exist_ok=True)
            r.dump(config,{'deepseek_key':'secret','deepseek_model':'deepseek-reasoner','gateway_token':'token','profile':'pro','settings':{'port':r.PORT}})
            for command, expected in (('selected-model','deepseek-reasoner'),):
                result=r.subprocess.run([r.sys.executable,str(Path(r.__file__).resolve()),command],env=cli_env,capture_output=True,text=True,check=True)
                self.assertEqual(result.stdout.strip(),expected)

    def test_deepseek_cli_activates_selected_model(self):
        with tempfile.TemporaryDirectory() as home:
            root=Path(home).resolve()/'Library/Application Support'
            state=root/'Claude Multi Router'
            state.mkdir(parents=True)
            r.dump(state/'config.json',{'deepseek_key':'secret','deepseek_model':'deepseek-chat','gateway_token':'token','profile':'pro','settings':{'port':r.PORT}})
            for p in (root/'Claude'/r.cfg,root/'Claude-3p'/r.cfg,root/'Claude-3p/configLibrary/_meta.json'):
                p.parent.mkdir(parents=True,exist_ok=True);r.dump(p,{'keep':True})
            class Response:
                def __init__(self,data):self.data=data
                def __enter__(self):return self
                def __exit__(self,*args):pass
                def read(self):return self.data
            requests=[]
            def open_request(req,timeout=0):
                requests.append(req)
                if req.full_url.endswith('/models'):return Response(b'{"data":[{"id":"deepseek-reasoner"}]}')
                return Response(b'OK')
            envpatch=patch.dict(os.environ,{'HOME':home,'TMPDIR':'/tmp'})
            with envpatch, patch.object(r.urllib.request,'urlopen',side_effect=open_request), patch.object(r.sys,'argv',['router.py','deepseek','deepseek-reasoner']):
                import runpy
                runpy.run_path(str(Path(r.__file__).resolve()),run_name='__main__')
            config=json.loads((state/'config.json').read_text())
            self.assertEqual(config['deepseek_model'],'deepseek-reasoner')
            self.assertEqual(config['profile'],'deepseek')
            profile=json.loads((root/'Claude-3p/configLibrary'/(r.ROUTER_PROFILE_ID+'.json')).read_text())
            self.assertEqual(profile['inferenceModels'][0]['name'],'deepseek-reasoner')
            self.assertEqual(profile['inferenceModels'][0]['labelOverride'],'deepseek-reasoner')
            self.assertEqual(requests[-1].full_url,'http://127.0.0.1:17843/health')

    def test_deepseek_cli_restores_previous_model_when_activation_fails(self):
        with tempfile.TemporaryDirectory() as home:
            root=Path(home).resolve()/'Library/Application Support';state=root/'Claude Multi Router';state.mkdir(parents=True)
            r.dump(state/'config.json',{'deepseek_key':'secret','deepseek_model':'deepseek-chat','gateway_token':'token','profile':'pro','settings':{'port':r.PORT}})
            for p in (root/'Claude'/r.cfg,root/'Claude-3p'/r.cfg,root/'Claude-3p/configLibrary/_meta.json'):
                p.parent.mkdir(parents=True,exist_ok=True);r.dump(p,{'keep':True})
            class Response:
                def __enter__(self):return self
                def __exit__(self,*args):pass
                def read(self):return b'{"data":[{"id":"deepseek-reasoner"}]}'
            def open_request(req,timeout=0):
                if req.full_url.endswith('/models'):return Response()
                raise OSError('gateway down')
            with patch.dict(os.environ,{'HOME':home,'TMPDIR':'/tmp'}), patch.object(r.urllib.request,'urlopen',side_effect=open_request), patch.object(r.sys,'argv',['router.py','deepseek','deepseek-reasoner']):
                import runpy
                with self.assertRaises(OSError):runpy.run_path(str(Path(r.__file__).resolve()),run_name='__main__')
            self.assertEqual(json.loads((state/'config.json').read_text())['deepseek_model'],'deepseek-chat')

    def test_active_service_hybrid(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name).resolve()
        with patch.multiple(r, DESKTOP_DIR=root/'desktop',GATEWAY_DIR=root/'gateway', CONFIG=root/'RouterState/config.json'):
            (root/'desktop').mkdir()
            (root/'gateway/configLibrary').mkdir(parents=True)
            r.dump(root/'desktop'/r.cfg, {'deploymentMode':'3p'})
            r.dump(root/'gateway/configLibrary/_meta.json', {'appliedId':r.ROUTER_PROFILE_ID})
            state=root/'RouterState'
            state.mkdir()
            r.dump(state/'config.json', {'settings':{'port':r.PORT}})
            r.dump(root/'gateway/configLibrary'/(r.ROUTER_PROFILE_ID+'.json'), {'inferenceGatewayBaseUrl':f'http://127.0.0.1:{r.PORT}/hybrid'})
            self.assertEqual(r.active_service(), 'Codex with Pool')

    def test_hybrid_delegates_at_most_two_readonly_pool_tasks_then_returns_tool(self):
        plan = {'delegate':['inspect X','inspect Y'],'text':''}
        tool = {'type':'tool_use','name':'Read','input':{'path':'README.md'}}
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name).resolve()
        state = root / 'RouterState'
        state.mkdir()
        r.dump(state/'config.json', {'gateway_token':'token','profile':'pro','settings':{'port':r.PORT}})
        with patch.multiple(r, DESKTOP_DIR=root/'desktop',GATEWAY_DIR=root/'gateway', STATE=state, CONFIG=state/'config.json'), patch.object(r, 'codex_ready', return_value='/codex'), patch.object(r.subprocess, 'run') as run, patch.object(r, 'pool', return_value={'type':'text','text':'finding'}) as pool, patch.object(r, 'codex_call', return_value=tool):
            def coordinator(args, **kw):
                schema = Path(args[args.index('--output-schema')+1])
                output = Path(args[args.index('--output-last-message')+1])
                output.write_text(json.dumps(plan))
                self.assertIn('read-only', args)
                self.assertIn('features.shell_tool=false', args)
                return r.subprocess.CompletedProcess(args, 0, b'', b'')
            run.side_effect = coordinator
            result = r.hybrid({'messages':[{'role':'user','content':'do work'}], 'tools':[{'name':'Read'}]})
            self.assertEqual(result, tool)
            self.assertEqual(pool.call_count, 2)
            self.assertEqual(pool.call_args_list[0].args[0]['tools'], [])
            final_request = r.codex_call.call_args.args[0]
            self.assertEqual(final_request['tools'], [{'name':'Read'}])


if __name__ == '__main__':
    unittest.main()
