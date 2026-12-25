"""The queue: what runs when, and the commands behind the buttons."""
import time
import unittest
from unittest import mock

import config
from core.download_manager import DownloadWorker, NotFound
from models import db
from tests.helpers import QueueCase, wait_for

OTHER = 'https://site/other'


class SlowCase(QueueCase):
    """Lists whose videos take long enough to be caught in the act."""

    def setUp(self):
        super().setUp()
        for url, title in ((self.LIST, 'A list'), (OTHER, 'Other')):
            self.site(url, title=title, videos=[{'id': title[0] + str(n), 'title': f'{title} {n}', 'pause': 20}
                                                for n in range(3)])

    def running(self):
        return sorted(self.manager.live())

    def start(self, download_id):
        def is_on_a_video():
            self.manager.tick()
            return self.manager.live().get(download_id, {}).get('title')
        self.assertTrue(wait_for(is_on_a_video), self.log)
        self.assertEqual(self.status(download_id), 'downloading')


class SkipTest(SlowCase):
    def test_a_skipped_list_is_passed_over_until_switched_back_on(self):
        first, second = self.add(skip=1), self.add(OTHER)
        self.start(second)
        self.assertEqual((self.status(first), self.running()), ('queued', [second]))
        self.assertIsNone(self.describe(first)['queue_rank'])
        self.manager.pause(second)
        for _ in range(5):
            self.manager.tick()
        self.assertEqual(self.running(), [])
        self.manager.set_skip(first, False)
        self.start(first)

    def test_skipping_a_running_list_stops_it_and_lets_the_next_one_in(self):
        first, second = self.add(), self.add(OTHER)
        self.start(first)
        self.manager.set_skip(first, True)
        self.assertEqual((self.status(first), self.running()), ('queued', []))
        self.start(second)
        self.assertEqual(self.running(), [second])

    def test_skipped_lists_are_left_out_of_every_re_check(self):
        entry = self.add(skip=1)
        db.set_status(entry, 'completed')
        self.assertEqual(self.manager.recheck_all(), 0)
        db.update_download(entry, status='rate_limited', retry_at='2020-01-01T00:00:00Z')
        self.manager.tick()
        self.assertEqual(self.status(entry), 'rate_limited')


class CommandsTest(SlowCase):
    def test_one_list_at_a_time_unless_told_otherwise(self):
        first, second = self.add(), self.add(OTHER)
        self.start(first)
        self.assertEqual(self.running(), [first])
        db.set_config('max_concurrent', '2')
        self.manager.update_config(config.load_config())
        self.start(second)
        self.assertEqual(self.running(), [first, second])

    def test_pause_and_resume(self):
        entry = self.add()
        self.start(entry)
        self.manager.pause(entry)
        self.manager.tick()
        self.assertEqual((self.status(entry), self.running()), ('paused', []))
        self.manager.resume(entry)
        self.start(entry)

    def test_holding_the_queue_stops_everything_and_is_remembered(self):
        entry = self.add()
        self.start(entry)
        self.manager.set_held(True)
        self.manager.tick()
        self.assertEqual((self.status(entry), self.running()), ('queued', []))
        self.assertTrue(self.new_manager().held)
        self.manager.set_held(False)
        self.start(entry)

    def test_run_now_goes_first_and_the_other_list_continues_later(self):
        first, second = self.add(), self.add(OTHER, skip=1)
        self.start(first)
        self.manager.run_now(second)
        self.start(second)
        self.assertEqual((self.running(), self.status(first), self.describe(first)['queue_rank']),
                         ([second], 'queued', 1))
        self.assertEqual([d['id'] for d in self.manager.snapshot()], [second, first])

    def test_run_now_releases_a_held_queue(self):
        entry = self.add()
        self.manager.set_held(True)
        self.manager.run_now(entry)
        self.start(entry)

    def test_new_arguments_restart_a_running_list_with_them(self):
        entry = self.add()
        self.start(entry)
        self.manager.update_settings(entry, name='New name')
        self.assertEqual(self.status(entry), 'downloading')
        self.manager.update_settings(entry, args='-f worst')
        self.start(entry)
        self.assertIn('worst', self.calls('download')[-1])
        self.assertEqual(len(self.calls('download')), 2)

    def test_new_default_arguments_only_concern_lists_that_use_them(self):
        db.set_config('default_args', '-f best')
        db.set_config('max_concurrent', '2')
        self.manager.update_config(config.load_config())
        follows = self.add(args=None)
        self.start(follows)
        self.start(self.add(OTHER, args='-f worst'))
        db.set_config('default_args', '-f other')
        self.manager.update_config(config.load_config())
        self.start(follows)
        self.assertEqual([c[c.index('-f') + 1] for c in self.calls('download')], ['best', 'worst', 'other'])

    def test_a_new_address_starts_from_scratch(self):
        self.site(self.LIST, title='A list', videos=['a First'])
        entry = self.add()
        self.settle(entry)
        self.manager.update_settings(entry, url=OTHER)
        described = self.describe(entry)
        self.assertEqual([described[k] for k in ('title', 'total', 'done', 'status', 'preserved')],
                         [None, 0, 0, 'queued', 1])

    def test_moving(self):
        a, b, c = self.add(), self.add(OTHER), self.add('https://site/third')

        def order_after(entry, where):
            self.manager.move(entry, where)
            return [d['id'] for d in self.manager.snapshot()]
        self.assertEqual(order_after(c, 'top'), [c, a, b])
        self.assertEqual(order_after(c, 'up'), [c, a, b])
        self.assertEqual(order_after(c, 'down'), [a, c, b])
        self.assertEqual(order_after(a, 'bottom'), [c, b, a])
        self.assertEqual(order_after(a, 1), [c, a, b])
        self.assertEqual(self.manager.snapshot()[1]['queue_rank'], 2)
        self.assertEqual(self.add('https://site/fourth', top=True), self.manager.snapshot()[0]['id'])

    def test_commands_for_a_list_that_is_gone(self):
        for command in (self.manager.pause, self.manager.resume, self.manager.recheck, self.manager.run_now,
                        self.manager.remove_download, lambda i: self.manager.set_skip(i, True),
                        lambda i: self.manager.move(i, 'up')):
            with self.assertRaises(NotFound):
                command(99)


class RecheckTest(QueueCase):
    def finish(self, *urls, **fields):
        entries = [self.add(url, **fields) for url in urls]
        for entry in entries:
            self.settle(entry)
        return entries

    def test_finished_lists_are_gone_over_again_after_the_interval(self):
        self.site(OTHER, title='Other', videos=['x Extra'])
        first, second = self.finish(self.LIST, OTHER)
        db.update_download(second, recheck=0)
        self.manager.tick()
        due = self.manager.next_recheck_at
        self.assertAlmostEqual(due, time.time() + 300, delta=5)
        self.manager.tick()
        self.assertEqual(self.status(first), 'completed')
        self.manager._idle_since -= 300
        self.manager.tick()
        self.assertEqual((self.status(first), self.status(second)), ('queued', 'completed'))
        self.assertIsNone(self.manager.next_recheck_at)
        self.settle(first)
        self.assertEqual(self.describe(first)['recheck_count'], 1)

    def test_the_daily_check_leaves_out_lists_checked_by_hand_only(self):
        self.site(OTHER, title='Other', videos=['x Extra'])
        first, second = self.finish(self.LIST, OTHER)
        db.update_download(second, recheck=0)
        self.assertEqual(self.manager.recheck_all(automatic=True), 1)
        self.assertEqual((self.status(first), self.status(second)), ('queued', 'completed'))
        self.assertEqual(self.manager.recheck_all(), 1)
        self.assertEqual(self.status(second), 'queued')

    def test_no_countdown_when_switched_off_or_while_something_is_left(self):
        self.finish(self.LIST)
        db.set_config('auto_recheck', 'false')
        self.manager.update_config(config.load_config())
        self.manager.tick()
        self.assertIsNone(self.manager.next_recheck_at)
        db.set_config('auto_recheck', 'true')
        self.manager.update_config(config.load_config())
        waiting = self.add(OTHER)
        db.update_download(waiting, status='rate_limited', retry_at='2999-01-01T00:00:00Z')
        self.manager.tick()
        self.assertIsNone(self.manager.next_recheck_at)
        self.manager.pause(waiting)
        self.manager.tick()
        self.assertIsNotNone(self.manager.next_recheck_at)

    def test_checking_by_hand_counts_too(self):
        entry, = self.finish(self.LIST)
        self.manager.recheck(entry)
        self.assertEqual(self.describe(entry)['recheck_count'], 1)
        self.manager.recheck(entry)  # still waiting its turn: not another check
        self.assertEqual(self.describe(entry)['recheck_count'], 1)

    def test_run_now_right_after_finishing_starts_again(self):
        entry, = self.finish(self.LIST)  # its thread may not have been cleared away yet
        self.manager.run_now(entry)
        self.assertEqual(self.status(entry), 'queued')
        self.settle(entry)


class RestartTest(QueueCase):
    def test_interrupted_lists_carry_on_after_a_restart(self):
        ids = {status: db.add_download(f'https://{status}', status=status)
               for status in ('extracting', 'downloading', 'paused', 'completed', 'failed')}
        old_timer = db.add_download('https://x', status='rate_limited')
        cooling = db.add_download('https://y', status='rate_limited', retry_at='2999-01-01T00:00:00Z')
        self.manager._recover_interrupted()
        self.assertEqual([self.status(i) for i in (*ids.values(), old_timer, cooling)],
                         ['queued', 'queued', 'paused', 'completed', 'failed', 'queued', 'rate_limited'])

    def test_a_run_that_breaks_off_without_an_outcome_does_not_stay_running(self):
        entry = self.add()
        with mock.patch.object(DownloadWorker, 'run', lambda worker: None):
            self.assertIn('unexpectedly', self.settle(entry)['error'])
        self.manager.run_now(entry)
        self.settle(entry, 'completed')

    def test_cool_downs_end(self):
        entry = self.add()
        db.update_download(entry, status='rate_limited', error_message='blocked', retry_at='2020-01-01T00:00:00Z')
        self.assertEqual(self.settle(entry, 'completed')['error'], None)

    def test_nothing_starts_before_yt_dlp_is_installed(self):
        tools = self.manager.engine._tools
        fake, tools['yt-dlp'] = tools['yt-dlp'], None
        entry = self.add()
        self.manager.tick()
        self.manager.tick()
        self.assertEqual((self.status(entry), len([m for _, m in self.log if 'as soon as' in m])), ('queued', 1))
        tools['yt-dlp'] = fake
        self.settle(entry, 'completed')

    def test_the_dispatcher_runs_the_queue_by_itself(self):
        entry = self.add()
        self.manager.engine.start = lambda **_: None
        self.manager.start()
        self.assertTrue(wait_for(lambda: self.status(entry) == 'completed'), self.log)


if __name__ == '__main__':
    unittest.main()
