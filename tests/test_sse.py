"""The live stream that keeps open pages up to date."""
import json
import threading
import unittest

from api.sse import LogBroadcaster, StatePublisher
from tests.helpers import wait_for


def read(event):
    name, data = event.strip().split('\n')
    return name.removeprefix('event: '), json.loads(data.removeprefix('data: '))


class LogTest(unittest.TestCase):
    def test_progress_lines_replace_each_other(self):
        logs = LogBroadcaster()
        logs.log(1, 'info', 'start')
        logs.log(1, 'debug', '10%', key='a')
        logs.log(1, 'debug', '20%', key='b')
        logs.log(1, 'debug', '90%', key='a')
        self.assertEqual([e['message'] for e in logs.get_recent()], ['start', '90%', '20%'])

    def test_limits_and_filters(self):
        logs = LogBroadcaster(max_buffer=3)
        logs.log(1, 'info', 'old', key='k')
        for n in range(3):
            logs.log(n, 'info', str(n), channel='engine' if n else 'queue')
        logs.log(1, 'info', 'new', key='k')  # its first line has scrolled away
        self.assertEqual([e['message'] for e in logs.get_recent()], ['1', '2', 'new'])
        self.assertEqual([e['message'] for e in logs.get_recent(download_id=1)], ['1', 'new'])
        self.assertEqual([e['message'] for e in logs.get_recent(channel='engine')], ['1', '2'])
        self.assertEqual([e['message'] for e in logs.get_recent(limit=1)], ['new'])
        logs.clear()
        self.assertEqual(logs.get_recent(), [])


class StreamTest(unittest.TestCase):
    def test_a_page_gets_everything_first_then_what_happens(self):
        logs = LogBroadcaster()
        logs.log(None, 'info', 'before')
        stream = logs.stream(lambda: {'n': 1})
        self.assertEqual(next(stream), 'retry: 2000\n\n')
        self.assertTrue(logs.watched)
        self.assertEqual(read(next(stream)), ('state', {'n': 1}))
        name, lines = read(next(stream))
        self.assertEqual((name, [e['message'] for e in lines]), ('logs', ['before']))
        logs.log(None, 'info', 'after\nwith a line break')
        self.assertEqual(read(next(stream))[1]['message'], 'after\nwith a line break')
        stream.close()
        self.assertFalse(logs.watched)

    def test_a_page_that_fell_behind_is_told_to_reload(self):
        logs = LogBroadcaster()
        stream = logs.stream(dict)
        for _ in range(3):
            next(stream)
        for n in range(2001):
            logs.publish('live', {'n': n})
        self.assertEqual(read(next(stream)), ('resync', {}))
        stream.close()


class FakeManager:
    def __init__(self):
        self.now = {}

    def live(self):
        return dict(self.now)


class PublisherTest(unittest.TestCase):
    def setUp(self):
        self.db = type('Db', (), {'revision': 1})
        self.manager, self.logs, self.states = FakeManager(), LogBroadcaster(), 0
        self.publisher = StatePublisher(self.logs, self.db, self.manager, self.state, interval=0.01)
        self.events = []
        self.publisher.start()
        self.addCleanup(self.publisher.stop)

    def state(self):
        self.states += 1
        if self.states == 5:
            raise OSError('disk gone')
        return {'state': self.states}

    def watch(self):
        def follow():
            for event in self.logs.stream(lambda: {}):
                if event.startswith('event:'):
                    self.events.append(read(event))
        threading.Thread(target=follow, daemon=True).start()
        self.assertTrue(wait_for(lambda: len(self.events) >= 3))

    def seen(self, name):
        return [data for event, data in self.events if event == name]

    def test_changes_are_pushed(self):
        self.watch()
        count = len(self.events)
        self.manager.now = {'1': {'percent': 5}}
        self.assertTrue(wait_for(lambda: self.seen('live') == [{'1': {'percent': 5}}]), self.events[count:])
        states = len(self.seen('state'))
        self.db.revision = 2
        self.assertTrue(wait_for(lambda: len(self.seen('state')) == states + 1))
        self.publisher.mark_dirty()
        self.assertTrue(wait_for(lambda: len(self.seen('state')) == states + 2))

    def test_trouble_is_shown_instead_of_going_quiet(self):
        self.watch()
        for revision in range(2, 9):
            self.db.revision = revision
            wait_for(lambda: self.states >= revision, 0.3)
        self.assertTrue(wait_for(lambda: self.seen('trouble')))
        self.assertIn('disk gone', self.seen('trouble')[0]['error'])

    def test_no_work_while_nobody_watches(self):
        self.db.revision = 5
        self.assertFalse(wait_for(lambda: self.states, 0.1))


if __name__ == '__main__':
    unittest.main()
