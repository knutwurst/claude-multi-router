"""Running requests, reported to the app as one JSON line for each change."""
import json
import subprocess
import threading
import time


class Live:
    def __init__(self):
        self.lock = threading.Lock()
        self.requests = {}
        self.out = None
        self.last = None

    def set(self, request, card, model=None):
        with self.lock:
            self.requests[request] = (card, model if isinstance(model, str) else '')
            self._report()

    def clear(self, request):
        with self.lock:
            if self.requests.pop(request, None):
                self._report()

    def snapshot(self):
        cards = {}
        for card, model in self.requests.values():
            models = cards.setdefault(card, [])
            if model and model not in models:
                models.append(model)
        return cards

    def _report(self):
        line = json.dumps(self.snapshot())
        if self.out is None or line == self.last:
            return
        self.last = line
        try:
            self.out.write(line + '\n')
            self.out.flush()
        except (OSError, ValueError):
            # The app is gone. Requests must continue without it.
            self.out = None


def _is_worker(pid):
    try:
        name = subprocess.run(['/bin/ps', '-o', 'comm=', '-p', pid], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False
    return 'codex-pool' in name


def running_workers(folder, known):
    """CodexPool keeps a file ACCOUNT.PID for each running worker. A crash can leave one behind."""
    try:
        markers = {x.name for x in folder.iterdir() if x.name.rpartition('.')[2].isdigit()}
    except OSError:
        markers = set()
    for name in set(known) - markers:
        del known[name]
    for name in markers:
        # A dead worker stays dead, and a living one needs a fresh look.
        if known.get(name, True):
            known[name] = _is_worker(name.rpartition('.')[2])
    return any(known.values())


def watch_workers(state, folder, pause=1):
    known, shown = {}, False
    while True:
        try:
            running = running_workers(folder(), known)
        except (OSError, ValueError):
            running = False
        if running and not shown:
            state.set('workers', 'pool')
        elif shown and not running:
            state.clear('workers')
        shown = running
        time.sleep(pause)
