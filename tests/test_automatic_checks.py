"""What the checks every few minutes ask the site for: the list, and only videos worth asking for."""
import unittest

import config
from core.engine_manager import Tool
from models import db
from tests.helpers import COOKIES, QueueCase

GONE = 'Video unavailable. This video is private'


class ChecksCase(QueueCase):
    def videos(self, *videos):
        self.site(self.LIST, title='A list', videos=videos)

    def assertAsked(self, times, download_id, after=None):
        """How many of the runs so far went over the videos; ``after`` that many more checks."""
        for _ in range(after or 0):
            self.check(download_id)
        self.assertEqual(len(self.calls('download')), times)

    def a_day_passes(self, download_id):
        db.update_videos([(v['id'], {'retry_at': '2020-01-01T00:00:00Z'}) for v in db.get_videos(download_id)
                          if v['retry_at']])


class WhatIsAskedForTest(ChecksCase):
    def test_videos_that_are_gone_are_left_alone_for_a_day(self):
        self.videos('a First', {'id': 'b', 'title': 'Second', 'error': GONE})
        entry = self.run_list()['id']
        result = self.check(entry)
        self.assertEqual([result[k] for k in ('status', 'total', 'done', 'unavailable')], ['completed', 2, 1, 1])
        self.assertEqual([v['error'] for v in db.get_videos(entry)], [None, f'[Site] b: {GONE}'])
        self.assertIn(('info', 'Found "A list": 2 video(s), 1 already downloaded, 0 to get, 1 left for later'), self.log)
        self.assertAsked(1, entry, after=2)
        self.assertEqual(len(self.calls('listing')), 4)

        self.videos('a First', 'b Second')
        self.a_day_passes(entry)
        self.assertEqual(self.check(entry)['done'], 2)

    def test_the_reason_stays_when_all_are_gone(self):
        self.videos(*({'id': i, 'title': i, 'error': GONE} for i in 'abc'))
        entry = self.run_list()['id']
        result = self.check(entry)
        self.assertEqual((result['status'], result['unavailable'], result['error']), ('completed', 3, f'[Site] c: {GONE}'))
        self.assertAsked(1, entry)

    def test_new_videos_are_fetched_at_the_next_check(self):
        self.videos('a First', {'id': 'b', 'title': 'Second', 'error': GONE})
        entry = self.run_list()['id']
        self.videos('c Third', 'a First', {'id': 'b', 'title': 'Second', 'error': GONE})
        result = self.check(entry)
        self.assertEqual([result[k] for k in ('total', 'done', 'new', 'unavailable')], [3, 2, 1, 1])
        self.assertAsked(2, entry, after=1)

    def test_a_premiere_is_fetched_once_the_list_says_it_is_out(self):
        self.videos('a First', {'id': 'b', 'title': 'Soon', 'live_status': 'is_upcoming', 'error': 'Premieres in 3 hours'})
        entry = self.run_list()['id']
        self.assertAsked(1, entry, after=1)
        self.videos('a First', 'b Soon')
        self.assertEqual(self.check(entry)['done'], 2)

    def test_failing_videos_get_a_few_tries_and_then_one_a_day(self):
        self.videos('a First', {'id': 'b', 'title': 'Second', 'error': 'Something odd'})
        entry = self.run_list(max_retries=2)['id']
        self.assertAsked(2, entry, after=1)
        self.assertAsked(3, entry, after=1)
        self.assertAsked(3, entry, after=1)
        result = self.describe(entry)
        self.assertEqual((result['status'], result['done'], result['failed']), ('completed', 1, 1))
        self.a_day_passes(entry)
        self.assertAsked(4, entry, after=2)

    def test_a_list_none_of_whose_videos_work_stays_failed(self):
        self.videos({'id': 'a', 'title': 'First', 'error': 'Something odd'})
        entry = self.run_list(max_retries=0)['id']
        result = self.check(entry)
        self.assertEqual((result['status'], result['failed'], result['error']), ('failed', 1, '[Site] a: Something odd'))
        self.assertAsked(1, entry)

    def test_trouble_with_the_connection_does_not_count_against_the_videos(self):
        self.videos({'id': 'a', 'title': 'First', 'error': 'HTTP Error 403: Forbidden'})
        entry = self.run_list(max_retries=0)['id']
        self.assertEqual(self.status(entry), 'failed')
        self.assertAsked(3, entry, after=2)

    def test_videos_left_out_by_the_settings_wait_too(self):
        self.videos('a First', {'id': 'b', 'title': 'Second', 'filtered': True})
        entry = self.run_list()['id']
        self.assertAsked(1, entry, after=2)
        self.assertEqual(self.titles(entry, 'pending'), ['Second'])
        self.a_day_passes(entry)
        self.assertAsked(2, entry, after=2)

    def test_a_limit_per_run_goes_on_at_every_check(self):
        entry = self.run_list(args='--max-downloads 1')
        self.assertEqual((entry['status'], entry['done'], entry['failed']), ('completed', 1, 0))
        self.assertEqual(self.check(entry['id'])['done'], 2)
        self.assertEqual(self.check(entry['id'])['done'], 3)
        self.assertAsked(3, entry['id'], after=1)

    def test_overwriting_is_not_repeated(self):
        entry = self.run_list(args='--force-overwrites')['id']
        self.assertAsked(1, entry, after=1)
        self.videos('a First', 'b Second', 'c Third', 'd Fourth')
        self.assertEqual(self.check(entry)['new'], 1)
        self.manager.recheck(entry)
        self.assertEqual(self.settle(entry)['new'], 4)

    def test_a_single_video_that_is_downloaded_is_done(self):
        self.site('https://site/one', kind='video', videos=['z Alone'])
        entry = self.run_list(url='https://site/one')['id']
        self.manager.tick()
        self.manager.tick()
        self.assertIsNone(self.manager.next_recheck_at)
        self.assertEqual((self.manager.recheck_all(automatic=True), self.manager.recheck_all()), (0, 1))
        self.settle(entry)


class TryingAgainTest(ChecksCase):
    """Whatever someone does about a problem takes effect right away."""

    def setUp(self):
        super().setUp()
        self.videos('a First', {'id': 'b', 'title': 'Second', 'error': GONE})
        self.id = self.add(args=None)
        self.settle(self.id)
        self.asked = 1

    def assertAskedAgain(self):
        self.asked += 1
        self.assertAsked(self.asked, self.id)
        self.assertAsked(self.asked, self.id, after=1)  # once is enough

    def test_by_hand(self):
        for command in (lambda: self.manager.recheck(self.id), lambda: self.manager.run_now(self.id),
                        self.manager.recheck_all, lambda: self.manager.recheck_all(automatic=True)):
            command()
            self.settle(self.id)
            self.assertAskedAgain()

    def test_after_changing_the_settings_of_the_list(self):
        self.manager.update_settings(self.id, args='-f worst')
        self.check(self.id)
        self.assertAskedAgain()
        self.manager.update_settings(self.id, name='Only a name')
        self.assertAsked(self.asked, self.id, after=1)

    def test_after_changing_general_settings(self):
        for key, value in (('default_args', '-f worst'), ('cookies_file', self.write('cookies.txt', COOKIES)),
                           ('proxy_list', 'http://127.0.0.1:9')):
            db.set_config(key, value)
            self.manager.update_config(config.load_config())
            self.check(self.id)
            self.assertAskedAgain()
        db.set_config('max_concurrent', '2')
        self.manager.update_config(config.load_config())
        self.assertAsked(self.asked, self.id, after=1)

    def test_after_an_update(self):
        tools = self.manager.engine._tools
        tools['yt-dlp'].version = '2099.02.02'
        self.check(self.id)
        self.assertAskedAgain()
        tools['ffmpeg'] = Tool('9.1', 'bin', 'ffmpeg', ['ffmpeg'])
        self.check(self.id)
        self.assertAskedAgain()


if __name__ == '__main__':
    unittest.main()
