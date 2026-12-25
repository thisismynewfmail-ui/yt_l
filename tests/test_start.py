"""Starting the app and ending it again, as its own process."""
import io
import json
import os
import signal
import socket
import subprocess
import sys
import unittest
from unittest import mock
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener

import app as application
import config
from tests.helpers import FAKE_YTDLP, AppCase, wait_for

ROOT = os.path.dirname(os.path.abspath(application.__file__))
LOCAL = build_opener(ProxyHandler({}))


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def has_ipv6():
    try:
        socket.create_server(('::1', 0), family=socket.AF_INET6).close()
        return True
    except OSError:
        return False


class StartCase(AppCase):
    def setUp(self):
        super().setUp()
        self.port = free_port()
        self.bin = self.path('bin')
        os.makedirs(self.bin)

    def launch(self, **env):
        """Run app.py with its own data and nowhere to download programs from."""
        env = {**os.environ, 'PORT': str(self.port), 'PYTHONUNBUFFERED': '1', 'PYTHONIOENCODING': 'utf-8',
               'YTDLP_DB_PATH': self.path('test.db'), 'YTDLP_GOOD_PROXIES_PATH': self.path('good.json'),
               'MDL_BIN_DIR': self.bin, 'MDL_GITHUB_URL': 'http://127.0.0.1:9', **env}
        process = subprocess.Popen([sys.executable, os.path.join(ROOT, 'app.py')], env=env, text=True,
                                   encoding='utf-8', stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT)
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process

    def start(self, **env):
        """Launch it and wait until it says where to open it."""
        process = self.launch(**env)
        self.greeting = []
        for line in process.stdout:
            self.greeting.append(line)
            if 'Press Ctrl+C' in line:
                return process
        self.fail(''.join(self.greeting))

    def ask(self, path='/api/state', host='127.0.0.1', **body):
        data = json.dumps(body).encode() if body else None
        request = Request(f'http://{host}:{self.port}{path}', data, {'Content-Type': 'application/json'} if body else {})
        with LOCAL.open(request, timeout=20) as answer:
            return json.load(answer)


class StartTest(StartCase):
    def test_both_meanings_of_localhost_answer(self):
        self.start()
        self.assertIn('downloads', self.ask())
        name = '127.0.0.1'
        if has_ipv6():
            self.assertIn('downloads', self.ask(host='[::1]'))
            name = 'localhost'
        self.assertIn(f'{config.APP_NAME} {config.APP_VERSION} is running. Open http://{name}:{self.port} in',
                      ''.join(self.greeting))

    def test_host_limits_it_to_one_address(self):
        self.start(HOST='127.0.0.1')
        self.assertIn('downloads', self.ask())
        with self.assertRaises(URLError):
            self.ask(host='[::1]')

    def test_a_second_copy_ends_without_touching_the_queue(self):
        self.start()
        second = self.launch(YTDLP_DB_PATH=self.path('second.db'))
        output, _ = second.communicate(timeout=60)
        self.assertEqual(second.returncode, 1, output)
        self.assertIn(f'is already running, open http://localhost:{self.port}', output)
        self.assertNotIn('Traceback', output)
        self.assertFalse(os.path.exists(self.path('second.db')))
        self.assertIn('downloads', self.ask())


    def test_installed_packages_with_the_same_names_do_not_get_in_the_way(self):
        for name in ('api', 'core', 'models', 'config'):
            self.write(f'installed/{name}.py', 'raise ImportError("not this one")')
        self.start(PYTHONPATH=os.pathsep.join([self.path('installed'), os.environ.get('PYTHONPATH', '')]))
        self.assertIn('downloads', self.ask())


@unittest.skipIf(os.name == 'nt', 'uses signals and a script in place of yt-dlp')
class EndTest(StartCase):
    LIST = 'https://site/list'

    def setUp(self):
        super().setUp()
        self.scenario = self.write('scenario.json', json.dumps(
            {self.LIST: {'title': 'A list', 'videos': [{'id': 'a', 'title': 'First', 'pause': 60}]}}))
        program = os.path.join(self.bin, 'yt-dlp')
        with open(program, 'w', encoding='utf-8') as f:
            f.write(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE_YTDLP}" "$@"\n')
        os.chmod(program, 0o755)

    def downloading(self):
        state = self.ask()
        return (state['downloads'][0]['status'] == 'downloading'
                and any(live.get('title') for live in state['live'].values()))

    def running(self):
        """Processes that work on this test's files."""
        return subprocess.run(['pgrep', '-f', self.tmp], capture_output=True, text=True).stdout.split()

    def test_a_closed_terminal_or_a_polite_kill_ends_the_download_too(self):
        added = False
        for number in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            with self.subTest(number.name):
                process = self.start(FAKE_YTDLP=self.scenario)
                if not added:
                    self.ask('/api/downloads', url=self.LIST, args='')
                    added = True
                self.assertTrue(wait_for(self.downloading, 30))
                self.assertTrue(self.running())
                process.send_signal(number)
                output, _ = process.communicate(timeout=30)
                self.assertEqual((process.returncode, self.running()), (0, []), output)
                self.assertNotIn('Traceback', output)


class ConsoleTest(unittest.TestCase):
    class Terminal(io.StringIO):
        def isatty(self):
            return True

    def shown(self, out, *messages):
        with mock.patch.object(sys, 'stdout', out), \
                mock.patch.object(application.shutil, 'get_terminal_size', lambda: os.terminal_size((11, 5))):
            console = application.Console()
            for message in messages:
                console.show(message.lstrip('*'), progress=message.startswith('*'))
        return out.getvalue()

    def test_progress_updates_in_place(self):
        self.assertEqual(self.shown(self.Terminal(), 'Start', '*50.0% of it all', '*100%', 'Done', 'Next'),
                         'Start\n\r50.0% of i\r100%      \nDone\nNext\n')

    def test_a_file_only_gets_whole_lines(self):
        self.assertEqual(self.shown(io.StringIO(), 'Start', '*50.0%', '*100%', 'Done'), 'Start\nDone\n')

    def test_a_console_that_cannot_show_a_title(self):
        out = io.TextIOWrapper(io.BytesIO(), encoding='cp437', newline='\n')
        with mock.patch.object(sys, 'stdout', out):
            application.Console().show('Failed: \u65e5\u672c')
        self.assertEqual(out.buffer.getvalue(), b'Failed: ??\n')


if __name__ == '__main__':
    unittest.main()
