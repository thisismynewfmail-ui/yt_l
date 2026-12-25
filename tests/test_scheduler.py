"""The daily re-check."""
import unittest
from datetime import datetime

from core.scheduler import DownloadScheduler


class FakeManager:
    def __init__(self, **config):
        self.config = {'scheduled_restart_enabled': 'true', 'scheduled_restart_hour': '3',
                       'scheduled_restart_minute': '30', **config}
        self.rechecks = 0

    def recheck_all(self, automatic=False):
        assert automatic, 'lists that are only checked by hand must be left out'
        self.rechecks += 1


class SchedulerTest(unittest.TestCase):
    def ticks(self, manager, *times):
        scheduler = DownloadScheduler(manager, now=lambda: datetime.fromisoformat(clock[0]))
        results = []
        for time in times:
            clock = [time]
            results.append(scheduler.tick())
        return results

    def test_once_a_day_at_the_set_time(self):
        manager = FakeManager()
        self.assertEqual(self.ticks(manager, '2026-12-24T03:29:59', '2026-12-24T03:30:05', '2026-12-24T03:30:25',
                                    '2026-12-24T15:30:00', '2026-12-25T03:30:10'), [False, True, False, False, True])
        self.assertEqual(manager.rechecks, 2)

    def test_switched_off(self):
        manager = FakeManager(scheduled_restart_enabled='false')
        self.assertEqual(self.ticks(manager, '2026-12-24T03:30:05'), [False])


if __name__ == '__main__':
    unittest.main()
