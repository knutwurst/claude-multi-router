"""Running requests, reported to the app as one JSON line for each change."""
import json
import threading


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
