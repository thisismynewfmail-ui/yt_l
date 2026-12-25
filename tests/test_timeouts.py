"""When a site refuses to answer: wait, then go on with the same video. Nothing may be passed over."""
import os
import time
import unittest
from datetime import datetime, timezone

import config
from core.download_worker import discard_if_doubtful, run_archive
from models import db
from tests.helpers import QueueCase, wait_for

OTHER = 'https://site/other'
GONE = 'Video unavailable. This video is private'


class TimeoutCase(QueueCase):
    def setUp(self):
        super().setUp()
        self.site(OTHER, title='Other', videos=['x Extra'])

    def videos(self, *videos, **more):
        self.site(self.LIST, title='A list', videos=videos, **more)

    def seconds_left(self, download_id):
        at = datetime.fromisoformat(db.get_download(download_id)['retry_at'].replace('Z', '+00:00'))
        return (at - datetime.now(timezone.utc)).total_seconds()

    def assertWaiting(self, download_id, video, timeouts):
        entry = self.settle(download_id, 'rate_limited', 'completed', 'failed')
        self.assertEqual([entry[k] for k in ('status', 'continues_with', 'timeouts', 'failed')],
                         ['rate_limited', video, timeouts, 0], entry['error'])
        return entry


class SameVideoTest(TimeoutCase):
    def test_it_is_tried_again_until_it_works_and_only_then_the_next(self):
        for how in ('429', 'timeout', 'warned', 'piece', "Sign in to confirm you're not a bot"):
            with self.subTest(how):
                self.log.clear()
                url = f'https://site/{how[:4]}'
                self.site(url, title=how[:4], videos=[f'a{how[:4]} First', {
                    'id': f'b{how[:4]}', 'title': 'Second', 'refuse': [how] * 6}, f'c{how[:4]} Third'])
                entry = self.add(url=url, max_retries=1)
                for n in range(1, 7):  # far more often than failures are tried again
                    self.assertWaiting(entry, 'Second', n)
                    self.assertAlmostEqual(self.seconds_left(entry), 300, delta=3)
                    self.assertEqual(self.files(how[:4]), ['First.mp4'])
                    self.end_wait(entry)
                result = self.settle(entry, 'completed')
                self.assertEqual([result[k] for k in ('done', 'new', 'failed', 'unavailable', 'timeouts')], [3, 3, 0, 0, 0])
                self.assertEqual([i[0] for i in self.asked()], ['a', *'bbbbbbb', 'c'])

    def test_the_list_is_not_read_again_to_go_on(self):
        self.videos('a First', {'id': 'b', 'title': 'Second', 'refuse': ['429', '429']})
        entry = self.add()
        for n in (1, 2):
            self.assertWaiting(entry, 'Second', n)
            self.end_wait(entry)
        self.settle(entry, 'completed')
        self.assertEqual((len(self.calls('listing')), len(self.calls('download'))), (1, 3))
        self.assertIn(('info', 'Continuing with "Second"'), self.log)
        self.assertIn(('success', 'Finished "A list": 2 new, 0 already had'), self.log)
        # The next pass counts from the beginning again, also when it is interrupted before it saved anything.
        self.videos({'id': 'c', 'title': 'Third', 'refuse': ['429']}, 'a First', 'b Second')
        self.manager.recheck(entry)
        self.assertWaiting(entry, 'Third', 1)
        self.assertEqual(self.describe(entry)['new'], 2)
        self.end_wait(entry)
        self.assertEqual([self.settle(entry, 'completed')[k] for k in ('done', 'new')], [3, 1])

    def test_success_starts_the_count_anew(self):
        self.videos({'id': 'a', 'title': 'First', 'refuse': ['429', '429']}, {'id': 'b', 'title': 'Second', 'refuse': ['429']})
        entry = self.add()
        for video, n in (('First', 1), ('First', 2), ('Second', 1)):
            self.assertWaiting(entry, video, n)
            self.end_wait(entry)
        self.assertEqual(self.settle(entry, 'completed')['done'], 2)

    def test_when_the_list_itself_cannot_be_read(self):
        self.videos('a First', refuse=['429', 'timeout', '429', '429', '429'])
        entry = self.add()
        for n in range(1, 6):
            self.assertWaiting(entry, None, n)
            self.end_wait(entry)
        self.assertEqual(self.settle(entry, 'completed')['done'], 1)

    def test_when_only_the_rest_of_the_list_cannot_be_read(self):
        self.videos('a First', {'id': 'b', 'title': 'Second', 'error': GONE}, 'c Third', refuse=['page', 'page'])
        entry = self.add()
        for n in (1, 2):
            self.assertWaiting(entry, None, n)
            self.end_wait(entry)
        self.assertEqual([self.settle(entry, 'completed')[k] for k in ('total', 'done', 'unavailable')], [3, 2, 1])
        # The same at a later check: what is known about the others stays.
        with open(f'{self.scenario}.refused', 'w', encoding='utf-8') as f:
            f.write('{}')
        self.manager.recheck(entry)
        self.assertWaiting(entry, None, 1)
        self.assertEqual([self.describe(entry)[k] for k in ('total', 'done', 'unavailable')], [3, 2, 1])

    def test_a_single_video(self):
        self.site('https://site/one', kind='video', videos=[{'id': 'z', 'title': 'Alone', 'refuse': ['429', 'warned']}])
        entry = self.add(url='https://site/one')
        for n in (1, 2):
            self.assertWaiting(entry, 'Alone', n)
            self.end_wait(entry)
        self.assertEqual(self.settle(entry, 'completed')['done'], 1)

    def test_a_video_with_a_problem_of_its_own_does_not_hold_up_the_rest_forever(self):
        """A warning about the limit does not have to be the reason why a video fails."""
        self.videos({'id': 'a', 'title': 'First', 'warning': 'Unable to download webpage: HTTP Error 429: Too Many Requests',
                     'error': 'Requested format is not available'}, 'b Second')
        entry = self.add(max_retries=2)
        for n in (1, 2):
            self.assertWaiting(entry, 'First', n)
            self.end_wait(entry)
        result = self.settle(entry, 'completed')
        self.assertEqual((result['done'], result['failed']), (1, 1))

    def test_a_video_that_is_gone_is_gone_even_after_such_a_warning(self):
        self.videos({'id': 'a', 'title': 'First', 'error': GONE,
                     'warning': 'Unable to download webpage: HTTP Error 429: Too Many Requests'}, 'b Second')
        result = self.run_list()
        self.assertEqual([result[k] for k in ('status', 'done', 'unavailable')], ['completed', 1, 1])

    def test_videos_are_saved_whole_or_not_at_all(self):
        self.run_list()
        self.assertIn('--abort-on-unavailable-fragments', self.calls('download')[-1])
        self.run_list(url=OTHER, args='--live-from-start')
        self.assertNotIn('--abort-on-unavailable-fragments', self.calls('download')[-1])


class GoingOnTest(TimeoutCase):
    """What the interrupted pass had found out still holds."""

    def test_videos_that_are_gone_are_not_asked_for_again(self):
        # Otherwise the site's limit could be used up by them every time.
        gone = [{'id': f'g{n}', 'title': f'Gone {n}', 'error': GONE} for n in range(4)]
        self.videos(*gone, 'a First', {'id': 'b', 'title': 'Second', 'refuse': ['429', '429']}, 'c Third')
        entry = self.add()
        for n in (1, 2):
            self.assertWaiting(entry, 'Second', n)
            self.assertEqual(self.describe(entry)['unavailable'], 4)
            self.end_wait(entry)
        result = self.settle(entry, 'completed')
        self.assertEqual([result[k] for k in ('total', 'done', 'unavailable', 'failed')], [7, 3, 4, 0])
        self.assertEqual(self.asked(), ['g0', 'g1', 'g2', 'g3', 'a', 'b', 'b', 'b', 'c'])
        with open(os.path.join(self.out, '.archive.txt'), encoding='utf-8') as f:
            self.assertEqual(f.read().split('\n'), ['site a', 'site b', 'site c', ''])
        self.assertFalse(os.path.exists(run_archive(entry)))
        # By hand, all of them are asked for again.
        self.manager.recheck(entry)
        self.settle(entry, 'completed')
        self.assertEqual(self.asked()[9:], ['g0', 'g1', 'g2', 'g3'])

    def test_the_lists_own_archive_options(self):
        for name, args in (('own', f'--download-archive "{self.path("own.txt")}"'), ('none', '--no-download-archive'),
                           ('stop', '--break-on-existing')):
            with self.subTest(name):
                self.site(f'https://site/{name}', title=name, videos=[
                    {'id': f'g{name}', 'title': 'Gone', 'error': GONE}, {'id': f'b{name}', 'title': 'Second', 'refuse': ['429']},
                    f'c{name} Third'])
                entry = self.add(url=f'https://site/{name}', args=args)
                self.assertWaiting(entry, 'Second', 1)
                self.end_wait(entry)
                result = self.settle(entry, 'completed')
                self.assertEqual((result['done'], result['unavailable']), (2, 1))
        with open(self.path('own.txt'), encoding='utf-8') as f:
            self.assertEqual(f.read().split('\n'), ['site bown', 'site cown', ''])

    def test_overwriting_goes_on_after_what_is_done(self):
        self.write('downloads/A list/First.mp4', 'old')
        self.write('downloads/A list/Third.mp4', 'old')
        self.videos('a First', {'id': 'b', 'title': 'Second', 'refuse': ['429', '429']}, 'c Third')
        entry = self.add(args='--force-overwrites')
        for n in (1, 2):
            self.assertWaiting(entry, 'Second', n)
            self.end_wait(entry)
        self.settle(entry, 'completed')
        self.assertEqual(self.asked(), ['a', 'b', 'b', 'b', 'c'])
        for name in ('First', 'Second', 'Third'):
            self.assertEqual(os.path.getsize(os.path.join(self.out, 'A list', f'{name}.mp4')), 1024)
        self.assertFalse(os.path.exists(run_archive(entry)))

    def test_after_a_restart_of_the_app(self):
        self.videos({'id': 'g', 'title': 'Gone', 'error': GONE}, {'id': 'b', 'title': 'Second', 'refuse': ['429']}, 'c Third')
        entry = self.add()
        self.assertWaiting(entry, 'Second', 1)
        self.manager.shutdown()
        self.manager = self.new_manager()
        self.manager._recover_interrupted()
        self.manager.tick()
        self.assertWaiting(entry, 'Second', 1)
        self.end_wait(entry)
        self.assertEqual(self.settle(entry, 'completed')['done'], 2)
        self.assertEqual(self.asked(), ['g', 'b', 'b', 'c'])

    def test_new_settings_start_over(self):
        self.videos({'id': 'g', 'title': 'Gone', 'error': GONE}, {'id': 'b', 'title': 'Second', 'refuse': ['429']})
        entry = self.add()
        self.assertWaiting(entry, 'Second', 1)
        self.manager.update_settings(entry, args='-f worst')
        self.end_wait(entry)
        self.settle(entry, 'completed')
        self.assertEqual(self.asked(), ['g', 'b', 'g', 'b'])

    def test_pausing_during_the_wait(self):
        self.videos({'id': 'g', 'title': 'Gone', 'error': GONE}, {'id': 'b', 'title': 'Second', 'refuse': ['429']})
        entry = self.add()
        self.assertWaiting(entry, 'Second', 1)
        self.manager.pause(entry)
        self.manager.tick()
        self.assertEqual(self.status(entry), 'paused')
        self.manager.resume(entry)
        self.assertEqual(self.settle(entry, 'completed')['done'], 1)
        self.assertEqual(self.asked(), ['g', 'b', 'b'])


class UnfinishedFileTest(TimeoutCase):
    """yt-dlp notes how many pieces of a file it has. Being cut off can leave that note wrong."""

    def pieces(self, note, *more):
        """An unfinished file; returns which of its parts are still there after the check."""
        self.write('v.mp4.part')
        if note is not None:
            self.write('v.mp4.ytdl', note)
        for name in more:
            self.write(f'v.mp4.part-{name}')
        self.write('other.mp4.part-Frag3')
        self.found = discard_if_doubtful(self.path('v.mp4'))
        left = {name[5:] for name in os.listdir(self.tmp) if name.startswith('v.mp4')}
        for name in left:
            os.remove(self.path(f'v.mp4{name}'))
        return sorted(left)

    def test_only_a_doubtful_file_is_started_over(self):
        note = '{"downloader": {"current_fragment": {"index": 4}, "fragment_count": 9}}'
        self.assertEqual(self.pieces(None), ['.part'])                 # not made of pieces
        self.assertEqual(self.pieces(note), ['.part', '.ytdl'])        # between two pieces
        self.assertEqual(self.pieces(note, 'Frag5.part'), ['.part', '.part-Frag5.part', '.ytdl'])  # within a piece
        self.assertFalse(self.found)
        self.assertEqual(self.pieces(note, 'Frag5'), ['.part-Frag5'])  # while adding it; the piece itself is fine
        self.assertTrue(self.found)
        for broken in ('', '{"downloader": {', '[]', 'null'):
            self.assertEqual(self.pieces(broken, 'Frag5'), ['.part-Frag5'])
            self.assertTrue(self.found)

    def test_it_is_checked_before_going_on(self):
        path = os.path.join(self.out, 'A list', 'Second.mp4')
        self.videos('a First', {'id': 'b', 'title': 'Second', 'pause': 30})
        entry = self.add()
        self.manager.tick()
        self.assertTrue(wait_for(lambda: db.get_download(entry)['writing_to'] == path), self.log[-5:])
        for name in ('.part', '.part-Frag5'):
            self.write(f'downloads/A list/Second.mp4{name}')
        self.write('downloads/A list/Second.mp4.ytdl', '')
        self.manager.pause(entry)
        self.videos('a First', 'b Second')
        self.manager.resume(entry)
        self.assertEqual(self.settle(entry)['done'], 2)
        self.assertEqual(sorted(os.listdir(os.path.dirname(path))), ['First.mp4', 'Second.mp4', 'Second.mp4.part-Frag5'])
        self.assertIn(('info', 'Starting over with Second.mp4, which was cut off while it was written'), self.log)
        self.assertIsNone(db.get_download(entry)['writing_to'])


class QueueTest(TimeoutCase):
    def setUp(self):
        super().setUp()
        self.videos('a First', {'id': 'b', 'title': 'Second', 'refuse': ['429', '429']}, 'c Third')
        self.id = self.add()
        self.other = self.add(url=OTHER)
        self.assertWaiting(self.id, 'Second', 1)

    def test_a_waiting_list_keeps_its_turn(self):
        self.manager.move(self.other, 'top')
        for _ in range(3):
            self.manager.tick()
        self.assertEqual(self.status(self.other), 'queued')
        self.end_wait(self.id)
        self.assertWaiting(self.id, 'Second', 2)
        self.assertEqual(self.status(self.other), 'queued')
        self.end_wait(self.id)
        self.settle(self.id, 'completed')
        self.assertEqual(self.settle(self.other)['done'], 1)
        self.assertEqual(self.asked(), ['a', 'b', 'b', 'b', 'c', 'x'])

    def test_other_places_go_on_working(self):
        db.set_config('max_concurrent', '2')
        self.manager.update_config(config.load_config())
        self.assertEqual(self.settle(self.other)['done'], 1)
        self.assertEqual(self.status(self.id), 'rate_limited')

    def test_run_now_does_not_wait_any_longer(self):
        self.manager.run_now(self.id)
        self.assertWaiting(self.id, 'Second', 2)
        self.assertEqual(self.asked(), ['a', 'b', 'b'])

    def test_run_now_for_another_list(self):
        self.manager.run_now(self.other)
        self.assertEqual(self.settle(self.other)['done'], 1)
        self.assertWaiting(self.id, 'Second', 2)
        self.end_wait(self.id)
        self.assertEqual(self.settle(self.id, 'completed')['done'], 3)
        self.assertEqual(self.asked(), ['a', 'b', 'x', 'b', 'b', 'c'])

    def test_skipping_it_lets_the_next_one_begin(self):
        self.manager.set_skip(self.id, True)
        self.assertEqual(self.settle(self.other)['done'], 1)
        self.manager.set_skip(self.id, False)
        self.assertWaiting(self.id, 'Second', 2)

    def test_holding_the_queue(self):
        self.manager.set_held(True)
        self.end_wait(self.id)
        for _ in range(3):
            self.manager.tick()
        self.assertEqual(self.asked(), ['a', 'b'])
        self.manager.set_held(False)
        self.assertWaiting(self.id, 'Second', 2)


class SettingTest(TimeoutCase):
    def set_wait(self, seconds):
        config.save_config({'timeout_wait': seconds})
        self.manager.update_config(config.load_config())

    def test_limits(self):
        for wrong in ('', '0', '-5', '1.5', 'ten', '86401'):
            with self.assertRaises(config.SettingError) as caught:
                config.save_config({'timeout_wait': wrong})
            self.assertEqual((caught.exception.field, str(caught.exception)),
                             ('timeout_wait', 'Timeout wait must be a whole number from 1 to 86400.'))

    def test_it_applies_at_once_even_to_a_wait_that_has_begun(self):
        self.videos({'id': 'a', 'title': 'First', 'refuse': ['429', '429', '429']})
        self.set_wait(1000)
        entry = self.add()
        self.assertWaiting(entry, 'First', 1)
        self.assertAlmostEqual(self.seconds_left(entry), 1000, delta=3)
        self.set_wait(2000)
        self.assertAlmostEqual(self.seconds_left(entry), 2000, delta=3)
        self.set_wait(60)
        self.assertAlmostEqual(self.seconds_left(entry), 60, delta=3)
        self.set_wait(1)  # for real this time
        started = time.monotonic()
        self.assertEqual(self.settle(entry, 'completed')['done'], 1)
        self.assertGreater(time.monotonic() - started, 1)
        self.assertEqual(self.asked(), ['a', 'a', 'a', 'a'])


class ProxyTest(TimeoutCase):
    def test_public_proxies_are_not_used_for_it_but_your_own_are(self):
        self.videos({'id': 'a', 'title': 'First', 'refuse': ['429', '429', '429']})
        self.manager.proxies._public_allowed = False  # nothing is fetched in tests
        db.set_config('proxy_mode', 'auto')
        self.manager.update_config(config.load_config())
        entry = self.add()
        self.assertWaiting(entry, 'First', 1)
        self.assertFalse(self.manager.proxies.active)
        db.set_config('proxy_list', 'http://127.0.0.1:9\nhttp://127.0.0.1:19')
        self.manager.update_config(config.load_config())
        self.end_wait(entry)
        self.assertWaiting(entry, 'First', 2)
        self.assertTrue(self.manager.proxies.active)
        self.assertLess(self.seconds_left(entry), 30)
        self.end_wait(entry)
        self.assertWaiting(entry, 'First', 3)
        self.assertIn('--proxy', self.calls('download')[-1])


if __name__ == '__main__':
    unittest.main()
