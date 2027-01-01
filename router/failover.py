import threading

IDLE = 3600
MAX_CHATS = 200
STATUSES = (429, 503)


class Affinity:
    def __init__(self):
        self.lock = threading.Lock()
        self.chats = {}

    def get(self, chat, origin, now):
        with self.lock:
            entry = self.chats.pop((chat, origin), None)
            if entry is None or now - entry[1] > IDLE:
                return None
            self.chats[(chat, origin)] = (entry[0], now)
            return entry[0]

    def set(self, chat, origin, route, now):
        with self.lock:
            self.chats.pop((chat, origin), None)
            if route != origin:
                self.chats[(chat, origin)] = (route, now)
            while len(self.chats) > MAX_CHATS:
                self.chats.pop(next(iter(self.chats)))


def candidates(chain, origin):
    return [x for x in dict.fromkeys(tuple(x) for x in chain) if x != origin]
