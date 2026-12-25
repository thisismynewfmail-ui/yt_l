"""Persistence: upgrades from older versions, video bookkeeping, ordering, totals."""
import sqlite3
import unittest
from unittest import mock

from models import db
from tests.helpers import AppCase

# The tables as the first release created them.
FIRST_SCHEMA = """
CREATE TABLE downloads (
    id INTEGER PRIMARY KEY AUTOINCREMENT, url TEXT NOT NULL, title TEXT DEFAULT NULL,
    download_dir TEXT DEFAULT NULL, status TEXT NOT NULL DEFAULT 'queued', retry_count INTEGER DEFAULT 0,
    max_retries INTEGER DEFAULT 3, total_videos INTEGER DEFAULT 0, completed_videos INTEGER DEFAULT 0,
    failed_videos INTEGER DEFAULT 0, current_video TEXT DEFAULT NULL, current_speed REAL DEFAULT NULL,
    current_eta INTEGER DEFAULT NULL, error_message TEXT DEFAULT NULL, last_checked_at TIMESTAMP DEFAULT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE log_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT, download_id INTEGER DEFAULT NULL, level TEXT NOT NULL DEFAULT 'info',
    message TEXT NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE app_config (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def entry(key, position, **more):
    return {'video_key': key, 'position': position, 'title': key.upper(), 'status': 'pending', **more}


class UpgradeTest(AppCase):
    def test_lists_from_the_first_release_survive(self):
        self._close_database()
        db.DB_PATH = self.path('old.db')
        old = sqlite3.connect(db.DB_PATH)
        old.executescript(FIRST_SCHEMA)
        old.execute("INSERT INTO downloads (url, title, status, total_videos, completed_videos, last_checked_at, "
                    "updated_at) VALUES ('https://a', 'A', 'completed', 22, 12, '2026-01-02', '2026-01-03')")
        old.execute("INSERT INTO downloads (url) VALUES ('https://b')")
        old.execute("INSERT INTO app_config VALUES ('sleep_interval', '10')")
        old.commit()
        old.close()

        db.init_db()
        db.init_db()  # a second start changes nothing further

        first, second = db.get_all_downloads()
        self.assertEqual((first['url'], first['total_videos'], first['completed_videos']), ('https://a', 22, 12))
        self.assertEqual((first['last_run_at'], first['last_download_at']), ('2026-01-02', '2026-01-03'))
        self.assertEqual((first['position'], second['position']), (1, 2))
        for row in (first, second):
            self.assertEqual((row['args'], row['skip'], row['subfolder'], row['archive'], row['recheck']),
                             (None, 0, 'auto', 'default', 1))
        self.assertIsNone(second['last_download_at'])
        self.assertEqual(db.get_config('sleep_interval'), '10')

    def test_videos_from_the_first_version_that_had_them_survive(self):
        download = db.add_download('https://a')
        db.sync_videos(download, [entry('a', 1)])
        for column in ('listed_as', 'retry_count', 'retry_at'):
            db.get_conn().execute(f'ALTER TABLE videos DROP COLUMN {column}')
        db.init_db()
        video, = db.get_videos(download)
        self.assertEqual([video[k] for k in ('video_key', 'listed_as', 'retry_count', 'retry_at')], ['a', None, 0, None])
        db.sync_videos(download, [entry('a', 1), entry('b', 2)])
        self.assertEqual(len(db.get_videos(download)), 2)


class VideosTest(AppCase):
    def setUp(self):
        super().setUp()
        self.id = db.add_download('https://site/list')
        db.sync_videos(self.id, [entry('a', 1), entry('b', 2), entry('c', 3)])

    def rows(self):
        return {v['video_key']: v for v in db.get_videos(self.id)}

    def test_a_new_scan_keeps_what_is_downloaded(self):
        db.update_video(self.rows()['a']['id'], status='done', filepath='/a.mp4', filesize=5)
        db.update_video(self.rows()['b']['id'], status='failed', error='broken')
        # 'a' vanished from the site, 'c' too, 'b' moved up, 'd' is new.
        db.sync_videos(self.id, [entry('b', 1), entry('d', 2), entry('d', 3)])
        rows = self.rows()
        self.assertEqual(sorted(rows), ['a', 'b', 'd'])
        self.assertEqual((rows['a']['listed'], rows['a']['status']), (0, 'done'))
        self.assertEqual((rows['b']['position'], rows['b']['status'], rows['b']['error']), (1, 'pending', None))
        listed = db.get_all_downloads()[0]
        self.assertEqual((listed['v_total'], listed['v_done'], listed['v_preserved'], listed['size_bytes']),
                         (2, 0, 1, 5))
        # It is back: known as downloaded at once.
        db.sync_videos(self.id, [entry('a', 1)])
        self.assertEqual((self.rows()['a']['listed'], self.rows()['a']['status']), (1, 'done'))

    def test_a_scan_starts_over_with_what_did_not_work_unless_it_is_to_wait(self):
        later, ago = db.now_iso(60), db.now_iso(-60)
        db.sync_videos(self.id, [entry(k, 1, listed_as='is_live' if k == 'd' else None) for k in 'abcdef'])
        rows = self.rows()
        gone = {'status': 'unavailable', 'error': 'gone', 'retry_count': 5}
        db.update_videos([(rows['a']['id'], {**gone, 'retry_at': later}), (rows['b']['id'], {**gone, 'retry_at': ago}),
                          (rows['c']['id'], gone), (rows['d']['id'], {**gone, 'retry_at': later}),
                          (rows['e']['id'], {**gone, 'retry_at': later}), (rows['f']['id'], {'retry_at': later})])
        # The stream of 'd' is over and 'e' has been made private.
        db.sync_videos(self.id, [*(entry(k, 1) for k in 'abcdf'),
                                 entry('e', 6, status='unavailable', listed_as='gone')])
        self.assertEqual({k: (v['status'], v['error'], v['retry_count'], v['retry_at']) for k, v in self.rows().items()},
                         {'a': ('unavailable', 'gone', 5, later), 'b': ('pending', None, 5, None),
                          'c': ('pending', None, 5, None), 'd': ('pending', None, 0, None),
                          'e': ('unavailable', None, 0, None), 'f': ('pending', None, 0, later)})
        db.forget_retries(self.id)
        db.sync_videos(self.id, [entry('a', 1)])
        self.assertEqual([self.rows()['a'][k] for k in ('status', 'error', 'retry_count')], ['pending', None, 0])

    def test_counters_come_from_the_videos(self):
        rows = self.rows()
        db.update_videos([(rows['a']['id'], {'status': 'done', 'is_new': 1}), (rows['b']['id'], {'status': 'done'}),
                          (rows['c']['id'], {'status': 'unavailable'})])
        db.refresh_counts(self.id)
        row = db.get_download(self.id)
        self.assertEqual([row[k] for k in ('total_videos', 'completed_videos', 'archived_videos', 'failed_videos',
                                           'unavailable_videos')], [3, 1, 1, 0, 1])

    def test_deleting_a_list_deletes_its_rows(self):
        db.add_log(self.id, 'info', 'x')
        db.delete_download(self.id)
        self.assertEqual((db.get_videos(self.id), db.get_recent_logs(download_id=self.id)), ([], []))


class QueueOrderTest(AppCase):
    def test_order_and_skipping(self):
        a, b, c = (db.add_download(f'https://{x}') for x in 'abc')
        db.reorder([c, a, b])
        self.assertEqual([d['id'] for d in db.get_all_downloads()], [c, a, b])
        db.update_download(a, skip=1)
        self.assertEqual([d['id'] for d in db.next_runnable()], [c, b])
        self.assertEqual(db.get_all_downloads()[-1]['id'], b)
        self.assertEqual(db.add_download('https://d'), db.get_all_downloads()[-1]['id'])

    def test_totals(self):
        self.assertEqual(db.get_stats()['total'], 0)
        db.add_download('https://a', status='failed')
        db.add_download('https://b', status='failed', skip=1)
        stats = db.get_stats()
        self.assertEqual((stats['total'], stats['failed'], stats['skipped']), (2, 1, 1))


class LogTest(AppCase):
    def test_old_lines_are_dropped(self):
        for n in range(5):
            db.add_log(None, 'info', str(n))
        with mock.patch.object(db, 'MAX_LOG_ROWS', 2):
            db.init_db()
        self.assertEqual([r['message'] for r in db.get_recent_logs()], ['4', '3'])


if __name__ == '__main__':
    unittest.main()
