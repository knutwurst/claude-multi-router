import atexit
import os
import shutil
import tempfile

HOME = os.path.realpath(tempfile.mkdtemp(prefix='router-tests-'))
os.environ['HOME'] = HOME
for name in ('CLAUDE_MULTI_ROUTER_HOME', 'CLAUDE_CONFIG_DIR', 'CODEX_HOME', 'CODEXPOOL_ROOT'):
    os.environ.pop(name, None)
atexit.register(shutil.rmtree, HOME, ignore_errors=True)

import sessions

# Tests must not ask an installed Codex for its model catalog.
sessions.CATALOGS.args = lambda *_: ()
