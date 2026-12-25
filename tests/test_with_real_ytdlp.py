"""The whole path with the real yt-dlp, reading a podcast-style feed from this computer.

Needs the yt-dlp package (``pip install yt-dlp``); skipped without it. Guards the
assumptions the other tests build into their stand-in.
"""
import importlib.util
import os
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from core.engine_manager import Tool
from models import db
from tests.helpers import QueueCase, wait_for

VIDEO = b'\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom' + b'\x00' * 200000


@unittest.skipUnless(importlib.util.find_spec('yt_dlp'), 'needs the yt-dlp package')
class RealYtdlpTest(QueueCase):
    TITLES = ['First: part 1/2', 'Second', 'Käse 100%']

    def setUp(self):
        super().setUp()
        case, self.requests = self, []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                case.requests.append(self.path)
                if self.path == '/feed.xml':
                    items = ''.join(f'<item><title>{t}</title><guid>{n}</guid><link>{case.url}/{n}.mp4</link></item>'
                                    for n, t in enumerate(case.TITLES, 1))
                    kind, data = 'application/rss+xml', (f'<?xml version="1.0"?><rss version="2.0"><channel>'
                                                         f'<title>A feed</title>{items}</channel></rss>').encode()
                elif self.path.endswith('.mp4') and self.path != '/2.mp4':
                    kind, data = 'video/mp4', VIDEO
                else:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header('Content-Type', kind)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                if self.command == 'GET':
                    self.wfile.write(data)

            do_HEAD = do_GET

            def log_message(self, *args):
                pass
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f'http://127.0.0.1:{server.server_port}'
        threading.Thread(target=server.serve_forever, daemon=True).start()
        for name in ('HTTP_PROXY', 'HTTPS_PROXY', 'http_proxy', 'https_proxy'):
            value = os.environ.pop(name, None)
            if value:
                self.addCleanup(os.environ.__setitem__, name, value)

    @staticmethod
    def use_fake(manager):
        from yt_dlp.version import __version__
        manager.engine._tools['yt-dlp'] = Tool(__version__, 'bin', 'yt_dlp', [sys.executable, '-m', 'yt_dlp'])
        manager.engine._detected.set()

    def test_a_list_from_start_to_finish_and_again(self):
        result = self.run_list(url=f'{self.url}/feed.xml', args='-f best --fixup never')
        self.assertEqual([result[k] for k in ('title', 'kind', 'status', 'total', 'done', 'new', 'unavailable')],
                         ['A feed', 'playlist', 'completed', 3, 2, 2, 1])
        self.assertEqual(self.files(), ['A feed/First： part 1⧸2.mp4', 'A feed/Käse 100%.mp4'])
        videos = db.get_videos(result['id'])
        self.assertEqual([(v['title'], v['status'], v['filesize']) for v in videos],
                         [('First: part 1/2', 'done', len(VIDEO)), ('Second', 'unavailable', None),
                          ('Käse 100%', 'done', len(VIDEO))])
        # An automatic check only looks at the list.
        self.requests.clear()
        self.assertEqual(self.check(result['id'])['unavailable'], 1)
        self.assertEqual(self.requests, ['/feed.xml'])
        # Forgotten and added again without its archive: found by title.
        self.manager.remove_download(result['id'])
        os.remove(os.path.join(self.out, '.archive.txt'))
        again = self.run_list(url=f'{self.url}/feed.xml', args='-f best --fixup never')
        self.assertEqual((again['done'], again['new']), (2, 0))

    def test_what_the_arguments_leave_out(self):
        args = '-f best --fixup never'
        entry = self.run_list(url=f'{self.url}/feed.xml', args=f'{args} --max-downloads 1')['id']
        self.assertEqual([self.describe(entry)[k] for k in ('status', 'done', 'unavailable')], ['completed', 1, 0])
        self.assertEqual([self.check(entry)[k] for k in ('status', 'done', 'unavailable')], ['completed', 2, 1])
        self.manager.update_settings(entry, args=f'{args} --playlist-items 1,3')
        self.assertEqual([self.check(entry)[k] for k in ('status', 'done', 'unavailable')], ['completed', 2, 0])
        self.requests.clear()
        self.assertEqual(self.check(entry)['status'], 'completed')
        self.assertEqual(self.requests, ['/feed.xml'])
        self.manager.update_settings(entry, args=f'{args} --merge-output-format xyz')
        result = self.check(entry)
        self.assertEqual((result['status'], result['error']), ('failed', 'invalid merge output format "xyz" given'))

    def test_stopping_during_a_pause(self):
        entry = self.add(url=f'{self.url}/feed.xml', args='-f best --fixup never --sleep-interval 60')
        self.manager.tick()
        self.assertTrue(wait_for(lambda: self.manager.live()[entry]['stage'] == 'sleeping', 30), self.log)
        self.assertEqual(self.manager.live()[entry]['sleep_total'], 60)
        started = time.monotonic()
        self.manager.set_skip(entry, True)
        self.assertLess(time.monotonic() - started, 8)
        self.assertEqual((self.manager.live(), self.files()), ({}, []))

    def test_arguments_are_checked(self):
        verify = self.manager.engine.verify_args
        self.assertIsNone(verify(['-f', 'bv*+ba/b', '--sleep-interval', '5']))
        self.assertIn('no such option', verify(['--not-an-option']))
        self.assertIn('invalid', verify(['--sleep-interval', 'soon']))


if __name__ == '__main__':
    unittest.main()
