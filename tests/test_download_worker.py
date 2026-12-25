"""One pass over a list: scanning, downloading, and every way it can go wrong."""
import os
import time
import unittest

import config
from core.download_worker import DATA_DIR
from models import db
from tests.helpers import COOKIES, QueueCase, wait_for


class SuccessTest(QueueCase):
    def test_a_playlist_goes_into_its_own_folder(self):
        result = self.run_list()
        self.assertEqual((result['title'], result['kind'], result['status']), ('A list', 'playlist', 'completed'))
        self.assertEqual([result[k] for k in ('total', 'done', 'new', 'failed', 'unavailable')], [3, 3, 3, 0, 0])
        self.assertEqual(self.files(), ['A list/First.mp4', 'A list/Second.mp4', 'A list/Third.mp4'])
        self.assertEqual(result['size_bytes'], 3 * 1024)
        self.assertEqual(result['duration_seconds'], 180)
        self.assertEqual(result['folder'], os.path.join(self.out, 'A list'))
        self.assertTrue(result['last_download_at'] and result['last_run_at'])
        video = db.get_videos(result['id'])[0]
        self.assertEqual((video['filepath'], video['filesize'], video['is_new']),
                         (os.path.join(self.out, 'A list', 'First.mp4'), 1024, 1))

    def test_a_single_video_goes_straight_into_the_folder(self):
        self.site('https://site/one', kind='video', videos=['z Alone'])
        self.assertEqual(self.run_list(url='https://site/one')['kind'], 'video')
        self.assertEqual(self.files(), ['Alone.mp4'])

    def test_the_lists_own_folder_is_used(self):
        self.run_list(download_dir=self.path('mine'), subfolder='never')
        self.assertEqual(sorted(os.listdir(self.path('mine'))),
                         ['.archive.txt', 'First.mp4', 'Second.mp4', 'Third.mp4'])

    def test_only_new_videos_are_fetched_next_time(self):
        entry = self.run_list()
        self.site(self.LIST, title='A list', videos=['d Fourth', 'a First', 'b Second', 'c Third'])
        self.manager.recheck(entry['id'])
        result = self.settle(entry['id'])
        self.assertEqual([result[k] for k in ('total', 'done', 'new', 'recheck_count')], [4, 4, 1, 1])
        self.assertEqual([v['title'] for v in db.get_videos(entry['id']) if v['is_new']], ['Fourth'])

    def test_videos_removed_from_the_site_are_kept(self):
        entry = self.run_list()
        self.site(self.LIST, title='A list', videos=['a First'])
        self.manager.recheck(entry['id'])
        result = self.settle(entry['id'])
        self.assertEqual((result['total'], result['done'], result['preserved']), (1, 1, 2))
        self.assertEqual(len(self.files()), 3)

    def test_the_last_download_time_only_moves_when_something_was_saved(self):
        entry = self.run_list()
        db.update_download(entry['id'], last_download_at='2020-01-01T00:00:00Z', last_run_at='2020-01-01T00:00:00Z')
        self.manager.recheck(entry['id'])
        result = self.settle(entry['id'])
        self.assertEqual(result['last_download_at'], '2020-01-01T00:00:00Z')
        self.assertGreater(result['last_run_at'], '2020-01-01T00:00:00Z')


class CommandTest(QueueCase):
    def last_download(self):
        return self.calls('download')[-1]

    def test_default_arguments_reach_yt_dlp_unchanged(self):
        self.site(self.LIST, title='A list', videos=['a First'])
        entry = self.manager.add_download(self.LIST)
        self.assertEqual(self.settle(entry)['done'], 1)
        text = ' '.join(self.last_download())
        self.assertIn(config.DEFAULT_ARGS, text)
        self.assertTrue(text.endswith(f'-- {self.LIST}'))
        self.assertIn(('info', '[download] Sleeping 240 seconds ...'), self.log)

    def test_own_arguments_replace_the_defaults(self):
        self.run_list(args='-f worst')
        self.assertIn('worst', self.last_download())
        self.assertNotIn('--sleep-interval', self.last_download())

    def test_cookies_are_passed_as_a_flag_everywhere(self):
        path = self.write('2026-cook-wwwyoutubecom_cookies.txt', COOKIES)
        db.set_config('cookies_file', path)
        self.manager.update_config(config.load_config())
        self.run_list()
        for call in self.calls():
            self.assertEqual(call[call.index('--cookies') + 1], path)

    def test_a_lists_own_cookies_win(self):
        db.set_config('cookies_file', self.write('general.txt', COOKIES))
        self.manager.update_config(config.load_config())
        self.run_list(args='--cookies own.txt')
        for call in self.calls():
            self.assertEqual(call.count('--cookies'), 1)
            self.assertIn('own.txt', call)

    def test_missing_cookies_stop_the_list_with_a_reason(self):
        db.set_config('cookies_file', self.path('gone.txt'))
        self.manager.update_config(config.load_config())
        result = self.run_list()
        self.assertEqual(result['status'], 'failed')
        self.assertIn('Cookies: File not found', result['error'])
        self.assertEqual(self.calls(), [])

    def test_without_an_archive_nothing_is_remembered(self):
        self.write('downloads/A list/First.mp4')
        entry = self.run_list(archive='off')
        self.assertEqual((entry['done'], entry['new']), (3, 2))
        self.assertFalse(os.path.exists(os.path.join(self.out, '.archive.txt')))
        self.assertFalse(os.path.exists(os.path.join(DATA_DIR, f'session-{entry["id"]}.txt')))

    def test_overwriting_fetches_everything_again(self):
        self.write('downloads/A list/First.mp4', 'old')
        entry = self.run_list(args='--force-overwrites')
        self.assertEqual(entry['new'], 3)
        self.assertEqual(os.path.getsize(os.path.join(self.out, 'A list', 'First.mp4')), 1024)

    def test_own_output_option_decides_where_files_go(self):
        template = os.path.join(self.path('elsewhere'), '%(id)s.%(ext)s')
        entry = self.run_list(args=f'-o "{template}"')
        self.assertEqual((entry['done'], sorted(os.listdir(self.path('elsewhere')))),
                         (3, ['a.mp4', 'b.mp4', 'c.mp4']))
        self.manager.recheck(entry['id'])
        self.assertEqual(self.settle(entry['id'])['done'], 3)
        self.assertEqual(len(self.calls('download')), 1)


class TroubleTest(QueueCase):
    def test_a_list_whose_videos_are_all_gone_is_not_a_failure(self):
        gone = 'Video unavailable. It was removed following a copyright removal request by Someone'
        self.site(self.LIST, title='A list', videos=[{'id': i, 'title': i, 'error': gone} for i in 'abc'])
        result = self.run_list()
        self.assertEqual([result[k] for k in ('status', 'total', 'done', 'unavailable', 'failed')], ['completed', 3, 0, 3, 0])
        self.assertEqual(result['error'], f'[Site] c: {gone}')
        # Once one is back, the reason disappears again.
        self.site(self.LIST, title='A list', videos=['a First', {'id': 'b', 'title': 'b', 'error': gone}])
        self.manager.recheck(result['id'])
        result = self.settle(result['id'])
        self.assertEqual([result[k] for k in ('status', 'done', 'unavailable', 'error')], ['completed', 1, 1, None])

    def test_the_reported_error_is_the_one_that_matters(self):
        self.site(self.LIST, title='A list', videos=[
            {'id': 'a', 'title': 'a', 'error': 'Requested format is not available. Use --list-formats'},
            {'id': 'b', 'title': 'b', 'error': 'Video unavailable. This video is private'}])
        result = self.run_list()
        self.assertEqual(result['status'], 'failed')
        self.assertIn('Requested format is not available', result['error'])

    def test_broken_videos_do_not_stop_the_others(self):
        self.site(self.LIST, title='A list', videos=[
            {'id': 'a', 'title': 'First', 'error': 'Video unavailable. This video is private'},
            {'id': 'b', 'title': 'Second', 'error': 'Something odd happened'}, 'c Third'])
        result = self.run_list()
        self.assertEqual([result[k] for k in ('status', 'done', 'unavailable', 'failed')], ['completed', 1, 1, 1])
        errors = {v['video_key']: v['error'] for v in db.get_videos(result['id'])}
        self.assertEqual(errors, {'a': '[Site] a: Video unavailable. This video is private',
                                  'b': '[Site] b: Something odd happened', 'c': None})
        # Both get another chance on the next pass.
        self.site(self.LIST, title='A list', videos=['a First', 'b Second', 'c Third'])
        self.manager.recheck(result['id'])
        self.assertEqual(self.settle(result['id'])['done'], 3)

    def test_a_list_none_of_whose_videos_work_fails_with_the_reason(self):
        self.site(self.LIST, title='A list', videos=[{'id': 'a', 'title': 'First', 'error': 'Something odd'}])
        result = self.run_list(max_retries=0)
        self.assertEqual((result['status'], result['error']), ('failed', '[Site] a: Something odd'))

    def test_being_blocked_ends_the_run_at_once_and_waits(self):
        self.site(self.LIST, title='A list', videos=[
            'a First', {'id': 'b', 'title': 'Second', 'error': "Sign in to confirm you're not a bot"},
            {'id': 'c', 'title': 'Third', 'pause': 5}])
        result = self.run_list()
        self.assertEqual((result['status'], result['done']), ('rate_limited', 1))
        self.assertTrue(result['retry_at'])
        self.assertEqual(self.files('A list'), ['First.mp4'], 'the third video must not be tried')

    def test_one_blocked_connection_is_the_videos_problem_three_are_ours(self):
        blocked = [{'id': x, 'title': x, 'error': 'HTTP Error 403: Forbidden'} for x in 'abcd']
        self.site(self.LIST, title='A list', videos=[blocked[0], 'y Fine'])
        self.assertEqual(self.run_list()['status'], 'completed')
        self.site('https://site/other', title='Other', videos=blocked)
        result = self.run_list(url='https://site/other')
        self.assertEqual((result['status'], result['failed']), ('rate_limited', 3))

    def test_a_run_that_did_not_work_is_not_called_finished(self):
        """... even if the list already has files."""
        self.site(self.LIST, title='A list', videos=['a First'])
        entry = self.run_list()['id']
        videos = ['a First', 'b Second', 'c Third']
        for reason, args, site in (
                ('invalid merge output format "xyz" given', '--merge-output-format xyz', {}),
                ('yt-dlp stopped with exit code 3', '', {'exit': 3}),
                ('yt-dlp stopped with exit code 1', '', {'exit': 1}),
                ('[Site:list] A list: Unable to download API page', '',
                 {'download_error': 'Unable to download API page'})):
            with self.subTest(reason):
                self.site(self.LIST, title='A list', videos=videos, **site)
                self.manager.update_settings(entry, args=args, max_retries=0)
                self.manager.recheck(entry)
                result = self.settle(entry)
                self.assertEqual((result['status'], result['error']), ('failed', reason))
                videos.append(f'{len(videos)} One more')

    def test_lists_that_cannot_be_read(self):
        self.site(self.LIST, error='HTTP Error 404: Not Found')
        self.assertEqual(self.run_list()['status'], 'failed')
        self.site('https://site/busy', error='HTTP Error 429: Too Many Requests')
        self.assertEqual(self.run_list(url='https://site/busy')['status'], 'rate_limited')
        self.assertEqual(self.run_list(url='https://unknown/')['status'], 'failed')

    def test_empty_answers(self):
        self.site('https://site/empty', title='Nothing')
        self.assertIn('empty', self.run_list(url='https://site/empty')['error'])
        # ... but a list that had videos before keeps them.
        entry = self.run_list()
        self.site(self.LIST, title='A list')
        self.manager.recheck(entry['id'])
        result = self.settle(entry['id'])
        self.assertEqual((result['status'], result['total'], result['done']), ('completed', 3, 3))

    def test_problems_in_the_app_itself_are_shown_not_swallowed(self):
        entry = self.run_list(download_dir=self.write('a file, not a folder'), max_retries=0)
        self.assertEqual(entry['status'], 'failed')
        self.assertRegex(entry['error'], 'Error: ')


class StoppingTest(QueueCase):
    def setUp(self):
        super().setUp()
        self.site(self.LIST, title='A list', videos=['a First', {'id': 'b', 'title': 'Second', 'pause': 30}])
        self.id = self.add(args='--sleep-interval 30')

    def test_a_pause_between_videos_can_be_interrupted(self):
        self.manager.tick()
        self.assertTrue(wait_for(lambda: self.manager.live().get(self.id, {}).get('title') == 'Second'
                                 and self.manager.live()[self.id]['stage'] == 'sleeping'))
        live = self.manager.live()[self.id]
        self.assertEqual((live['item'], live['items'], live['sleep_total']), (2, 2, 30))
        self.assertAlmostEqual(live['sleep_until'], time.time() + 30, delta=5)
        started = time.monotonic()
        self.manager.pause(self.id)
        self.assertLess(time.monotonic() - started, 5)
        result = self.describe(self.id)
        self.assertEqual((result['status'], result['done'], result['failed']), ('paused', 1, 0))
        self.assertEqual(self.manager.live(), {})

    def test_what_was_saved_before_stopping_is_kept(self):
        self.manager.tick()
        wait_for(lambda: self.describe(self.id)['done'] == 1)
        self.manager.pause(self.id)
        self.site(self.LIST, title='A list', videos=['a First', 'b Second'])
        self.manager.resume(self.id)
        result = self.settle(self.id)
        self.assertEqual((result['done'], result['new']), (2, 1))


if __name__ == '__main__':
    unittest.main()
