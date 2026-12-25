"""Daily re-check of every list at a fixed local time."""

import threading
from datetime import datetime

import config


class DownloadScheduler:
    def __init__(self, manager, now=datetime.now):
        self._manager = manager
        self._now = now
        self._stop = threading.Event()
        self._last_fired = None

    def start(self):
        threading.Thread(target=self._loop, daemon=True, name='scheduler').start()

    def stop(self):
        self._stop.set()

    def _loop(self):
        while not self._stop.wait(20):
            self.tick()

    def tick(self):
        """Fire at most once per day, during the configured minute."""
        cfg, now = self._manager.config, self._now()
        due = (int(cfg.get('scheduled_restart_hour', 3)), int(cfg.get('scheduled_restart_minute', 0)))
        if not config.is_true(cfg.get('scheduled_restart_enabled')) or (now.hour, now.minute) != due:
            return False
        if self._last_fired == now.date():
            return False
        self._last_fired = now.date()
        self._manager.recheck_all(automatic=True)
        return True
