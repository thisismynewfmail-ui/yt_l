"""Live updates for the UI over Server-Sent Events.

One stream carries everything: log lines (``log``), the full state whenever a
list, setting or engine component changes (``state``), and the fast-moving
details of running downloads (``live``).
"""

import itertools
import json
import queue
import threading
import time
from collections import deque
from datetime import datetime, timezone


class LogBroadcaster:
    """Keeps recent log lines and fans events out to every open page."""

    def __init__(self, max_buffer=3000):
        self._buffer = deque(maxlen=max_buffer)
        self._keyed = {}
        self._subscribers = set()
        self._lock = threading.Lock()
        self._ids = itertools.count(1)

    def log(self, download_id, level, message, key=None, channel='queue', timestamp=None):
        """Record a line. Lines sharing a ``key`` replace each other (progress)."""
        entry = {
            'id': next(self._ids), 'download_id': download_id, 'level': level, 'channel': channel,
            'message': message, 'key': key,
            'timestamp': timestamp or datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
        }
        with self._lock:
            earlier = self._keyed.get(key) if key else None
            if earlier is not None:
                earlier.update(message=message, id=entry['id'], timestamp=entry['timestamp'])
            else:
                if len(self._buffer) == self._buffer.maxlen:
                    self._keyed.pop(self._buffer[0]['key'], None)
                self._buffer.append(entry)
                if key:
                    self._keyed[key] = entry
        self.publish('log', entry)

    def publish(self, event, payload):
        with self._lock:
            subscribers = list(self._subscribers)
        if not subscribers:
            return
        text = _format(event, payload)
        for q in subscribers:
            try:
                q.put_nowait(text)
            except queue.Full:
                # A stalled page: drop the backlog and have it reload everything.
                with q.mutex:
                    q.queue.clear()
                q.put_nowait(_format('resync', {}))

    def get_recent(self, limit=200, download_id=None, channel=None):
        with self._lock:
            entries = [dict(e) for e in self._buffer]
        return [e for e in entries
                if (download_id is None or e['download_id'] == download_id)
                and (channel is None or e['channel'] == channel)][-limit:]

    def clear(self):
        with self._lock:
            self._buffer.clear()
            self._keyed.clear()

    @property
    def watched(self):
        return bool(self._subscribers)

    def stream(self, get_state):
        """Generator for one page: everything it needs to draw itself, then live events.

        A page that reconnects gets the same treatment, so it never has to work out
        what it missed (or that the app was restarted in between).
        """
        q = queue.Queue(maxsize=2000)
        with self._lock:
            self._subscribers.add(q)
        try:
            yield 'retry: 2000\n\n'
            yield _format('state', get_state())
            yield _format('logs', self.get_recent(limit=600))
            while True:
                try:
                    yield q.get(timeout=15)
                except queue.Empty:
                    yield ': keepalive\n\n'
        finally:
            with self._lock:
                self._subscribers.discard(q)


def _format(event, payload):
    return f'event: {event}\ndata: {json.dumps(payload)}\n\n'


class StatePublisher:
    """Watches for changes and pushes them, at a pace a page can keep up with."""

    def __init__(self, broadcaster, db, manager, get_state, interval=0.35):
        self._broadcaster = broadcaster
        self._db = db
        self._manager = manager
        self._get_state = get_state
        self._interval = interval
        self._dirty = threading.Event()
        self._stop = threading.Event()

    def start(self):
        threading.Thread(target=self._loop, daemon=True, name='publisher').start()

    def stop(self):
        self._stop.set()

    def mark_dirty(self):
        self._dirty.set()

    def _loop(self):
        seen_revision, seen_live, last_full = None, None, 0
        while not self._stop.wait(self._interval):
            if not self._broadcaster.watched:
                seen_revision = None
                continue
            try:
                revision, live = self._db.revision, self._manager.live()
                # A full refresh now and then also catches changes no write announces
                # (a proxy expiring, a pool filling up).
                due = time.monotonic() - last_full > 5
                if revision != seen_revision or self._dirty.is_set() or due:
                    self._dirty.clear()
                    self._broadcaster.publish('state', self._get_state())
                    seen_revision, last_full = revision, time.monotonic()
                elif live != seen_live:
                    self._broadcaster.publish('live', live)
                seen_live = live
            except Exception as e:  # never let a hiccup end the live view
                self._broadcaster.publish('trouble', {'error': f'Could not read the current state: {e}'})
                self._stop.wait(5)
