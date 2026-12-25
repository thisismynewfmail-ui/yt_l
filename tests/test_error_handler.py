"""What each kind of error leads to."""
import unittest
from datetime import datetime, timedelta, timezone

from core.error_handler import MAX_PROXY_ROTATIONS, TIMEOUTS, ErrorHandler, classify, clean_message
from models import db
from tests.helpers import AppCase


class ClassifyTest(unittest.TestCase):
    def test_messages(self):
        for message, kind in (
            ('Sign in to confirm you’re not a bot. Use --cookies', 'bot_check'),
            ("Sign in to confirm you're not a bot", 'bot_check'),
            ('HTTP Error 429: Too Many Requests', 'rate_limit'),
            ('Video unavailable. This content isn\'t available, try again later. Your account has been '
             'rate-limited by YouTube', 'rate_limit'),
            ('Video unavailable. This video is private', 'unavailable'),
            ('This video is available to this channel\'s members on level: Fan', 'unavailable'),
            ('HTTP Error 404: Not Found', 'unavailable'),
            ('Requested format is not available', 'fatal'),
            ('Unsupported URL: https://x', 'fatal'),
            ('Unable to connect to proxy', 'proxy'),
            ('[SSL: WRONG_VERSION_NUMBER] wrong version number', 'proxy'),
            ('HTTP Error 403: Forbidden', 'network'),
            ('The read operation timed out', 'timeout'),
            ('HTTP Error 504: Gateway Timeout', 'timeout'),
            ('HTTP Error 503: Service Unavailable', 'rate_limit'),
            ('All player responses are invalid. Your IP is likely being blocked by Youtube', 'rate_limit'),
            ('HTTP Error 502: Bad Gateway', 'network'),
            ('Something new', 'other'),
        ):
            self.assertEqual(classify(message), kind, message)

    def test_boilerplate_is_removed(self):
        self.assertEqual(clean_message('ERROR: [x] a: Broken; please report this issue on  https://github.com/…'),
                         '[x] a: Broken')
        self.assertEqual(clean_message('Timed out (caused by TransportError(…))'), 'Timed out')
        self.assertEqual(clean_message('ERROR: \r[download] Got error: HTTP Error 429. Giving up after 10 retries'),
                         'HTTP Error 429. Giving up after 10 retries')


class HandleTest(AppCase):
    def setUp(self):
        super().setUp()
        self.id = db.add_download('https://site/list', max_retries=2, status='downloading')
        self.handler = ErrorHandler(db, lambda *a, **k: None, lambda: 120)

    def fail(self, kind, **how):
        self.handler.handle(self.id, f'{kind} happened', kind, **how)
        return db.get_download(self.id)

    def wait(self, entry):
        """Minutes until the list is tried again."""
        at = datetime.strptime(entry['retry_at'], '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)
        return round((at - datetime.now(timezone.utc)) / timedelta(minutes=1))

    def test_timeouts_are_waited_out_as_often_as_it_takes(self):
        for kind in TIMEOUTS:
            db.update_download(self.id, timeouts=0)
            for n in range(1, 21):
                entry = self.fail(kind, video='Second')
                self.assertEqual((entry['status'], entry['timeouts'], entry['retry_count'], self.wait(entry),
                                  entry['current_video']), ('rate_limited', n, 0, 2, 'Second'))
        self.assertEqual(self.fail('timeout', progressed=True)['timeouts'], 1)

    def test_connection_trouble_waits_longer_each_time_then_gives_up(self):
        entry = self.fail('network')
        self.assertEqual((entry['status'], entry['retry_count'], self.wait(entry)), ('rate_limited', 1, 5))
        entry = self.fail('network')
        self.assertEqual((entry['retry_count'], self.wait(entry)), (2, 15))
        entry = self.fail('network')
        self.assertEqual((entry['status'], entry['error_message'], entry['retry_at']),
                         ('failed', 'network happened', None))

    def test_progress_restores_the_retry_budget(self):
        self.fail('network')
        self.assertEqual(self.fail('network', progressed=True)['retry_count'], 1)

    def test_no_retries(self):
        db.update_download(self.id, max_retries=0)
        self.assertEqual(self.fail('network')['status'], 'failed')

    def test_hopeless_errors_fail_at_once(self):
        self.assertEqual(self.fail('fatal')['status'], 'failed')

    def test_a_fresh_proxy_means_a_quick_retry_that_costs_nothing(self):
        for rotation in range(1, MAX_PROXY_ROTATIONS + 1):
            entry = self.fail('network', proxy_switched=True)
            self.assertEqual((entry['status'], entry['proxy_rotations'], entry['retry_count'], self.wait(entry)),
                             ('rate_limited', rotation, 0, 0))
        self.assertEqual(self.fail('network', proxy_switched=True)['status'], 'failed')

    def test_a_block_that_no_proxy_gets_past_is_waited_out(self):
        for rotation in range(1, MAX_PROXY_ROTATIONS + 1):
            entry = self.fail('bot_check', proxy_switched=True)
            self.assertEqual((entry['timeouts'], entry['proxy_rotations'], self.wait(entry)), (rotation, rotation, 0))
        entry = self.fail('bot_check', proxy_switched=True)
        self.assertEqual((entry['status'], entry['proxy_rotations'], self.wait(entry)), ('rate_limited', 0, 2))


if __name__ == '__main__':
    unittest.main()
