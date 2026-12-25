"""Shared setup: every test gets its own database, folders and stand-in for yt-dlp."""

import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

import config
from core import download_worker, proxy_manager
from core.download_manager import DownloadManager
from core.engine_manager import Tool
from models import db

FAKE_YTDLP = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fake_ytdlp.py')
COOKIES = '# Netscape HTTP Cookie File\n\n.youtube.com\tTRUE\t/\tTRUE\t2000000000\tSID\tsecret\n'


def wait_for(condition, timeout=15):
    """Poll until ``condition()`` is true; returns what it returned."""
    end = time.monotonic() + timeout
    while True:
        result = condition()
        if result or time.monotonic() > end:
            return result
        time.sleep(0.02)


class AppCase(unittest.TestCase):
    """A clean slate that never touches the app's real data or the network."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.out = os.path.join(self.tmp, 'downloads')
        os.makedirs(self.out)
        for target, name, value in ((db, 'DB_PATH', os.path.join(self.tmp, 'test.db')),
                                    (download_worker, 'DATA_DIR', self.tmp),
                                    (proxy_manager, 'GOOD_LIST_PATH', os.path.join(self.tmp, 'good.json'))):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        db._local.conn = None
        self.addCleanup(self._close_database)
        db.init_db()
        # 'auto' would start collecting public proxies.
        db.set_config('proxy_mode', 'off')
        db.set_config('output_dir', self.out)

    @staticmethod
    def _close_database():
        if db._local.conn:
            db._local.conn.close()
        db._local.conn = None

    def path(self, *parts):
        return os.path.join(self.tmp, *parts)

    def write(self, name, text='x'):
        path = self.path(*name.split('/'))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text)
        return path


class QueueCase(AppCase):
    """A queue whose yt-dlp is tests/fake_ytdlp.py."""

    LIST = 'https://site/list'

    def setUp(self):
        super().setUp()
        self.scenario = self.path('scenario.json')
        self.sites = {}
        self.site(self.LIST, title='A list', videos=['a First', 'b Second', 'c Third'])
        patch = mock.patch.dict(os.environ, {'FAKE_YTDLP': self.scenario})
        patch.start()
        self.addCleanup(patch.stop)
        self.log = []
        self.manager = self.new_manager()

    def new_manager(self, **settings):
        for key, value in settings.items():
            db.set_config(key, value)
        manager = DownloadManager(db, config.load_config(), log_callback=self._record)
        self.use_fake(manager)
        self.addCleanup(manager.shutdown)
        return manager

    @staticmethod
    def use_fake(manager):
        manager.engine._tools['yt-dlp'] = Tool('2099.01.01', 'bin', FAKE_YTDLP, [sys.executable, FAKE_YTDLP])
        manager.engine._detected.set()

    def _record(self, download_id, level, message, key=None, channel='queue'):
        self.log.append((level, message))

    # ---- the pretend site ----
    def site(self, url, videos=(), **playlist):
        """Define an address. Videos are "id Title" texts, or dicts."""
        videos = [dict(zip(('id', 'title'), v.split(' ', 1))) if isinstance(v, str) else v for v in videos]
        self.sites[url] = {'videos': videos, **playlist}
        with open(self.scenario, 'w', encoding='utf-8') as f:
            json.dump(self.sites, f)

    def calls(self, kind=None):
        """Command lines yt-dlp was started with: all, or only 'listing' / 'download' ones."""
        try:
            with open(f'{self.scenario}.calls', encoding='utf-8') as f:
                calls = [json.loads(line) for line in f]
        except FileNotFoundError:
            return []
        if kind:
            calls = [c for c in calls if ('--dump-single-json' in c) == (kind == 'listing')]
        return calls

    def asked(self):
        """The videos the site was asked for so far, in that order."""
        return [m.rsplit('=', 1)[1] for _, m in self.log if m.startswith('Extracting URL: ')]

    # ---- the queue ----
    def add(self, url=LIST, **fields):
        fields.setdefault('args', '')  # no pauses
        return self.manager.add_download(url, fields.pop('download_dir', None), **fields)

    def status(self, download_id):
        return db.get_download(download_id)['status']

    def settle(self, download_id, *statuses):
        """Turn the queue's handle until the list reaches one of ``statuses``."""
        statuses = statuses or ('completed', 'failed', 'rate_limited')

        def reached():
            self.manager.tick()
            return self.status(download_id) in statuses
        self.assertTrue(wait_for(reached), f'{self.status(download_id)}: {self.log[-6:]}')
        return self.describe(download_id)

    def run_list(self, **fields):
        """Add a list and let it run to its outcome."""
        return self.settle(self.add(**fields))

    def check(self, download_id):
        """Let the countdown to the next automatic check run out, and that check finish."""
        self.assertTrue(wait_for(lambda: self.manager.tick() or self.manager.next_recheck_at))
        self.manager._idle_since -= 300
        self.manager.tick()
        self.assertNotIn(self.status(download_id), ('completed', 'failed'))
        return self.settle(download_id)

    def end_wait(self, download_id):
        """The waiting time of a list has passed."""
        wait_for(lambda: self.manager.tick() or download_id not in self.manager._workers)  # the last run is over
        self.assertEqual(self.status(download_id), 'rate_limited')
        db.update_download(download_id, retry_at='2020-01-01T00:00:00Z')

    def describe(self, download_id):
        return next(d for d in self.manager.snapshot() if d['id'] == download_id)

    def titles(self, download_id, status):
        return [v['title'] for v in db.get_videos(download_id) if v['status'] == status]

    def files(self, *parts):
        """Finished files below the download folder, relative to it."""
        top = os.path.join(self.out, *parts)
        return sorted(os.path.relpath(os.path.join(folder, name), top).replace(os.sep, '/')
                      for folder, _, names in os.walk(top) for name in names if name.endswith('.mp4'))
