import isolated_home
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path


class ShutdownTests(unittest.TestCase):
    def test_sigterm_removes_session_folders(self):
        router = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as temp:
            fake = Path(temp)/'codex'
            fake.write_text('#!'+sys.executable+'\nimport sys,json\nfor line in sys.stdin:\n    m=json.loads(line)\n    if "id" in m:print(json.dumps({"id":m["id"],"result":{}}),flush=True)\n')
            fake.chmod(0o700)
            code = ('import runpy,sys,socketserver,sessions,http.server\n'
                    'def serve(self,*a,**k):\n'
                    f'    sessions.SESSIONS.servers["x"]=sessions.Server([{str(fake)!r}],dict())\n'
                    '    print("ready",flush=True)\n'
                    '    import time;time.sleep(60)\n'
                    'http.server.ThreadingHTTPServer=type("S",(),{"__init__":lambda self,*a:None,"serve_forever":serve})\n'
                    f'sys.argv=["router.py","serve"];runpy.run_path({str(router/"router.py")!r},run_name="__main__")\n')
            env = {**os.environ, 'TMPDIR': temp}
            process = subprocess.Popen([sys.executable, '-c', code], cwd=router, env=env, stdout=subprocess.PIPE, text=True)
            try:
                self.assertEqual(process.stdout.readline(), 'ready\n')
                self.assertTrue(list(Path(temp).glob('claude-router-codex-*')))
                process.send_signal(signal.SIGTERM)
                process.wait(timeout=20)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
                process.stdout.close()
            self.assertEqual(list(Path(temp).glob('claude-router-codex-*')), [])


if __name__ == '__main__':
    unittest.main()
