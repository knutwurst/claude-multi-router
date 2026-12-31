import fcntl,json,os,re,shutil,signal,sqlite3,subprocess,time,urllib.error,urllib.request
from contextlib import closing
from datetime import datetime
from pathlib import Path
from provider_paths import origin

BASE='http://127.0.0.1:11434'
DEFAULT_KEEP=30
MAX_KEEP=10080
FOREVER=-1
APP_BINARY='/Applications/Ollama.app/Contents/Resources/ollama'
APP_ADDRESS='http://127.0.0.1:11434'
APP_FOLDERS=('/Applications/Ollama.app','~/Applications/Ollama.app')
LAUNCH_VARIABLES=('OLLAMA_MODELS','OLLAMA_CONTEXT_LENGTH','OLLAMA_KV_CACHE_DIR','OLLAMA_KV_CACHE_DISK_SIZE','OLLAMA_KV_CACHE_TYPE','OLLAMA_FLASH_ATTENTION','OLLAMA_NUM_PARALLEL','OLLAMA_MAX_LOADED_MODELS')


path_settings=dict

def base_url():
    value=path_settings().get('ollama_endpoint')
    return origin(value,local=True) if value else BASE

def binary_path():
    override=path_settings().get('ollama_binary')
    if override and not (Path(override).is_file() and os.access(override,os.X_OK)):
        raise ValueError('ollama_binary: The configured executable is unavailable.')
    return override or shutil.which('ollama') or (APP_BINARY if os.access(APP_BINARY,os.X_OK) else None)

def keep_minutes(value):
    return value if type(value) is int and (value==FOREVER or 1<=value<=MAX_KEEP) else DEFAULT_KEEP

def parse_keep(text):
    if text=='forever':return FOREVER
    if not re.fullmatch(r'[0-9]{1,5}',text) or not 1<=int(text)<=MAX_KEEP:raise ValueError(f'Enter a time from 1 to {MAX_KEEP} minutes, or choose to keep models loaded until you unload them.')
    return int(text)

def keep_alive(minutes):
    return FOREVER if minutes==FOREVER else f'{minutes}m'

def _call(path,data=None,timeout=5):
    request=urllib.request.Request(base_url()+path,None if data is None else json.dumps(data).encode(),{'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(request,timeout=timeout) as response:return json.loads(response.read())
    except urllib.error.HTTPError as error:
        try:detail=json.loads(error.read()).get('error')
        except (ValueError,AttributeError):detail=None
        raise ValueError(f'Ollama: {detail or "HTTP "+str(error.code)}') from error
    except TimeoutError as error:raise ValueError('Ollama did not answer in time.') from error
    except OSError as error:raise ValueError('Ollama is not running.') from error

def _until(text):
    match=re.fullmatch(r'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.\d+)?(Z|[+-]\d\d:\d\d)',str(text))
    if not match:return None
    try:moment=datetime.fromisoformat(match[1]+(match[2] if match[2]!='Z' else '+00:00')).timestamp()
    except (ValueError,OverflowError):return None
    return None if moment-time.time()>366*86400 else int(moment)

def _rows(path):
    rows=_call(path).get('models')
    return [x for x in rows if isinstance(x,dict) and isinstance(x.get('name'),str)] if isinstance(rows,list) else []

def status(keep):
    try:installed,running=_rows('/api/tags'),{x['name']:x for x in _rows('/api/ps')}
    except ValueError as error:return {'running':False,'keep':keep,'models':[],'error':str(error)}
    models=[]
    for row in installed:
        name=row['name']
        if row.get('remote_host') or row.get('remote_model') or re.search(r'[:-]cloud$',name,re.I):continue
        active=running.get(name)
        models.append({'name':name,'size':(active or row).get('size') or row.get('size') or 0,'loaded':active is not None,'until':_until(active.get('expires_at')) if active else None})
    return {'running':True,'keep':keep,'models':models}

def _output(command):
    try:return subprocess.run(command,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=3).stdout.decode(errors='replace')
    except (OSError,subprocess.SubprocessError):return ''

def machine():
    gpu=[int(x) for x in re.findall(r'"Device Utilization %"=(\d+)',_output(['/usr/sbin/ioreg','-r','-d','1','-w','0','-c','IOAccelerator']))]
    cpu=[float(x[0].replace(',','.')) for line in _output(['/bin/ps','-Ao','pcpu=,comm=']).splitlines() if len(x:=line.split(None,1))==2 and Path(x[1]).name.lower().startswith('ollama')]
    try:memory=os.sysconf('SC_PHYS_PAGES')*os.sysconf('SC_PAGE_SIZE')
    except (OSError,ValueError):memory=None
    return {'gpu':min(100,max(gpu)) if gpu else None,'cpu':min(100,round(sum(cpu)/(os.cpu_count() or 1),1)) if cpu else None,'memory':memory}

def _local(name,keep):
    state=status(keep)
    if not state['running']:raise ValueError(state['error'])
    if not any(x['name']==name for x in state['models']):raise ValueError('This model is not installed locally in Ollama.')

def load(name,keep):
    _local(name,keep);_call('/api/generate',{'model':name,'keep_alive':keep_alive(keep)},600)

def unload(name,keep):
    _local(name,keep);_call('/api/generate',{'model':name,'keep_alive':0},60)
    for _ in range(40):
        if name not in {x['name'] for x in _rows('/api/ps')}:return
        time.sleep(0.25)
    raise ValueError('Ollama still uses this model. Try again after the current answer.')

def apply_keep(keep):
    for model in status(keep)['models']:
        if model['loaded']:_call('/api/generate',{'model':model['name'],'keep_alive':keep_alive(keep)},60)

def _app_settings():
    path=Path.home()/'Library/Application Support/Ollama/db.sqlite'
    if not path.is_file():return {}
    try:
        with closing(sqlite3.connect(f'{path.as_uri()}?mode=ro',uri=True,timeout=2)) as db:
            row=db.execute('SELECT models,context_length FROM settings WHERE id=1').fetchone()
    except sqlite3.Error:return {}
    return {name:str(value) for name,value in zip(('OLLAMA_MODELS','OLLAMA_CONTEXT_LENGTH'),row or ()) if value}

def _launch_value(name):
    try:return subprocess.run(['/bin/launchctl','getenv',name],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=5).stdout.decode().strip()
    except (OSError,subprocess.SubprocessError):return ''

def server_env():
    env=dict(os.environ);app=_app_settings()
    for name in LAUNCH_VARIABLES:
        value=app.get(name) or env.get(name) or _launch_value(name)
        if value:env[name]=value
    if models:=path_settings().get('ollama_models'):env['OLLAMA_MODELS']=models
    env['OLLAMA_HOST']=base_url()[len('http://'):]
    return env

def is_running():
    try:_call('/api/version',timeout=2)
    except ValueError:return False
    return True

def managed_pid(state):
    try:
        record=(state/'ollama.pid').read_text().splitlines();pid=int(record[0])
        binary=record[1] if len(record)>1 else None
    except (OSError,ValueError,IndexError):return None
    if pid<=1:return None
    found=subprocess.run(['/bin/ps','-p',str(pid),'-o','command='],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL).stdout.decode().strip()
    if binary:return pid if found==binary+' serve' else None
    return pid if re.search(r'ollama serve$',found) else None

def app_bundle():
    # The app only knows its own settings, so custom paths or another address need the command line server.
    if base_url()!=APP_ADDRESS or any(path_settings().get(x) for x in ('ollama_binary','ollama_models')):return None
    return next((x for x in (Path(folder).expanduser() for folder in APP_FOLDERS) if (x/'Contents/MacOS/Ollama').is_file()),None)

def app_pid():
    if base_url()!=APP_ADDRESS:return None
    names={str(Path(folder).expanduser()/'Contents/MacOS/Ollama') for folder in APP_FOLDERS}
    for line in _output(['/bin/ps','-xo','pid=,comm=']).splitlines():
        pid,_,command=line.strip().partition(' ')
        if command.strip() in names:return int(pid)
    return None

def _started_app(state):
    try:recorded=int((state/'ollama.app').read_text())
    except (OSError,ValueError):return None
    return recorded if recorded==app_pid() else None

def _open_app(bundle):
    _check_folder(server_env())
    if subprocess.run(['/usr/bin/open','-g','-j',str(bundle)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=30).returncode:
        raise ValueError('macOS could not open the Ollama app.')

def _quit_app(pid):
    # A normal quit request only hides the Ollama app. On SIGTERM it shuts down its server and exits.
    try:os.kill(pid,signal.SIGTERM)
    except ProcessLookupError:pass

def stops_on_quit(state,autostart):
    return managed_pid(state) is not None or autostart and _started_app(state) is not None

def _check_folder(env):
    folder=env.get('OLLAMA_MODELS')
    if folder and not Path(folder).is_dir():raise ValueError(f'The Ollama model folder {folder} is missing. Connect its drive and try again.')

def _spawn(state):
    binary=binary_path()
    if not binary:raise ValueError('Ollama is not installed.')
    env=server_env();_check_folder(env)
    descriptor=os.open(state/'ollama.log',os.O_WRONLY|os.O_CREAT|os.O_TRUNC|getattr(os,'O_NOFOLLOW',0),0o600)
    try:process=subprocess.Popen([binary,'serve'],stdin=subprocess.DEVNULL,stdout=descriptor,stderr=descriptor,env=env,cwd=Path.home(),start_new_session=True)
    finally:os.close(descriptor)
    staged=state/'ollama.pid.new';staged.write_text(str(process.pid)+(chr(10)+binary if path_settings().get('ollama_binary') else ''));staged.replace(state/'ollama.pid')
    return process.pid

def _reap(pid):
    try:os.waitpid(pid,os.WNOHANG)
    except ChildProcessError:pass

def start(state,wait=20):
    with open(state/'ollama.lock','a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if is_running():return
        pid=managed_pid(state);bundle=None if pid else app_bundle()
        if bundle:
            opened=app_pid() is None;_open_app(bundle)
        elif pid is None:pid=_spawn(state)
    if bundle:
        deadline=time.monotonic()+wait
        while time.monotonic()<deadline:
            if is_running():
                if opened and (started:=app_pid()):(state/'ollama.app').write_text(str(started))
                return
            time.sleep(0.25)
        raise ValueError('The Ollama app is still starting. If macOS asks for access to the drive with the models, allow it.')
    deadline=time.monotonic()+wait
    while time.monotonic()<deadline:
        _reap(pid)
        if is_running():return
        if managed_pid(state) is None and time.monotonic()>deadline-wait+1:raise ValueError(f'Ollama did not start. See {state/"ollama.log"}.')
        time.sleep(0.25)
    raise ValueError('Ollama is still starting. If macOS asks for access to the drive with the models, allow it.')

def stop(state,wait=15):
    pid=managed_pid(state)
    if pid is None:return False
    os.kill(pid,signal.SIGTERM);deadline=time.monotonic()+wait
    while time.monotonic()<deadline:
        _reap(pid)
        if managed_pid(state) is None:
            (state/'ollama.pid').unlink(missing_ok=True)
            return True
        time.sleep(0.25)
    raise ValueError('Ollama did not stop.')

def stop_app(state,wait=15,only_started=False):
    pid=_started_app(state) if only_started else app_pid()
    if pid is None:return False
    _quit_app(pid);deadline=time.monotonic()+wait
    while time.monotonic()<deadline:
        if app_pid()!=pid and not is_running():
            (state/'ollama.app').unlink(missing_ok=True)
            return True
        time.sleep(0.25)
    raise ValueError('The Ollama app did not quit.')
