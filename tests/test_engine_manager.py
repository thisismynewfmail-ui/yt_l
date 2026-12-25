"""Finding, installing and updating yt-dlp and its helpers, against a pretend GitHub."""
import hashlib
import io
import os
import re
import threading
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from core import engine_manager as E
from tests.helpers import AppCase, wait_for

RULE = '*' * 61


def program(version, pad=0):
    """A stand-in executable that prints a version."""
    return f'#!/bin/sh\necho "{version}"\nexit 0\n'.encode() + b'#' * pad


def zipped(name, content):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        z.writestr(name, content)
    return out.getvalue()


class GitHub:
    """Serves releases: {repo: (latest tag, {asset: bytes})}."""

    def __init__(self):
        self.releases = {}
        self.slow = threading.Event()
        github = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                github.answer(self)

            do_HEAD = do_GET

            def log_message(self, *args):
                pass
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.url = f'http://127.0.0.1:{self.server.server_port}'
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def publish(self, repo, tag, assets, sums=None):
        listing = ''.join(f'{hashlib.sha256(data).hexdigest()}  {name}\n' for name, data in assets.items())
        self.releases[repo] = tag, {**assets, **{name: text or listing.encode() for name, text in (sums or {}).items()}}

    def answer(self, request):
        repo, _, rest = request.path[1:].partition('/releases/')
        tag, assets = self.releases.get(repo, (None, {}))
        if tag and rest.startswith('latest/download/'):
            request.send_response(302)
            request.send_header('Location', f'{self.url}/{repo}/releases/download/{tag}/{rest.rpartition("/")[2]}')
            request.end_headers()
            return
        data = assets.get(rest.rpartition('/')[2]) if rest.startswith(f'download/{tag}/') else None
        request.send_response(200 if data is not None else 404)
        request.send_header('Content-Length', str(len(data or b'')))
        request.end_headers()
        if data and request.command == 'GET':
            if self.slow.is_set() and len(data) > 100000:
                request.wfile.write(data[:70000])
                wait_for(lambda: not self.slow.is_set(), 10)
                data = data[70000:]
            try:
                request.wfile.write(data)
            except OSError:
                pass


@unittest.skipIf(os.name == 'nt', 'the stand-in programs are shell scripts')
class UpdateTest(AppCase):
    DENO = 'deno-x86_64-unknown-linux-gnu.zip'

    def setUp(self):
        super().setUp()
        self.github = GitHub()
        self.addCleanup(self.github.server.server_close)
        self.addCleanup(self.github.server.shutdown)
        self.bin = self.path('bin')
        os.makedirs(self.bin)
        self.github.publish('yt-dlp/yt-dlp', '2026.12.12', {'yt-dlp_linux': program('2026.12.12')}, {'SHA2-256SUMS': b''})
        deno = zipped('deno', program('deno 2.9.10 (stable, release)', pad=300000))
        self.github.publish('denoland/deno', 'v2.9.10', {self.DENO: deno}, {f'{self.DENO}.sha256sum': b''})
        for target, name, value in ((E, 'BIN_DIR', self.bin), (E, 'GITHUB', self.github.url),
                                    (E, 'current_platform', lambda: ('linux', 'x64')),
                                    (E, 'SOURCE_DIR', self.path('none')),
                                    # Only what a test puts into bin/ counts as installed.
                                    (E.shutil, 'which', lambda name: None),
                                    (E.importlib.util, 'find_spec', lambda name: None)):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.lines = []
        self.cancel_at = ()
        self.engine = E.EngineManager('Media Downloader', '3.0.0', log=self._log)

    def _log(self, download_id, level, message, key=None, channel=None):
        self.assertEqual(channel, 'engine')
        if key and self.lines and self.lines[-1][0] == key:
            self.lines.pop()  # a progress line replaces the one before, as on screen
        self.lines.append((key, message))
        if message.endswith(self.cancel_at):
            self.engine.cancel_update()

    def install(self, name, version):
        path = os.path.join(self.bin, name)
        with open(path, 'wb') as f:
            f.write(program(version))
        os.chmod(path, 0o755)

    def update(self, *keys):
        self.lines.clear()
        self.assertTrue(self.engine.start_update(keys or None))
        self.engine.join_update(30)
        return [message for _, message in self.lines]

    def component(self, key):
        return next(c for c in self.engine.status()['components'] if c['key'] == key)

    def test_log_of_an_update(self):
        self.install('yt-dlp', '2026.12.12')
        self.install('aria2c', 'aria2 version 1.37.0.28')
        self.install('wget2', 'GNU Wget2 2.2.1 - multithreaded metalink/file/website downloader')
        self.install('deno', 'deno 2.9.9 (stable, release)')
        lines = self.update('yt-dlp', 'aria2c', 'wget2', 'deno')
        url = f'{self.github.url}/denoland/deno/releases/download/v2.9.10/{self.DENO}'
        progress = next(i for i, line in enumerate(lines) if 'Downloading deno:' in line)
        self.assertEqual(lines[:progress], [f'[media-downloader] {line}' for line in (
            RULE,
            'Checking installed version of Media Downloader', 'Found version: 3.0.0',
            'Checking installed version of yt-dlp', 'Found version: 2026.12.12',
            'Checking installed version of aria2c', 'Found version: 1.37.0.28',
            'Checking installed version of wget2', 'Found version: 2.2.1',
            'Checking installed version of deno', 'Found version: 2.9.9',
            'Newest Version Is 2.9.10, Updating',
            'Start Downloading deno ... ...',
            f'Downloading: {url}',
            f'Destination: {self.bin}/{self.DENO}')])
        self.assertRegex(lines[progress], r'^\[media-downloader\] Downloading deno: \d+\.\d\d MiB / \d+\.\d\d MiB, '
                                          r'100\.00% at \d+\.\d\d MiB/s in \d+s$')
        self.assertEqual(lines[progress + 1:], [f'[media-downloader] {line}' for line in (
            'Download Completed', 'Checksum Verified', f'Extracting: {self.bin}/{self.DENO}',
            'Checking installed version of deno', 'Found version: 2.9.10', RULE)])
        self.assertEqual((self.component('deno')['version'], self.component('deno')['state']), ('2.9.10', 'ok'))
        self.assertEqual(sorted(os.listdir(self.bin)), ['aria2c', 'deno', 'wget2', 'yt-dlp'], 'nothing left behind')

    def test_missing_programs_are_installed_and_yt_dlp_becomes_ready(self):
        self.engine.start(auto_install=True)
        self.assertTrue(self.engine.wait_until_detected(10))
        self.assertTrue(wait_for(lambda: self.engine.ready and self.component('deno')['version'] == '2.9.10'))
        self.engine.join_update(10)
        self.assertEqual(self.engine.version, '2026.12.12')
        self.assertIn('[media-downloader] Not Installed, Newest Version Is 2026.12.12, Installing',
                      [m for _, m in self.lines])

    def test_a_damaged_download_never_replaces_a_working_program(self):
        self.install('deno', 'deno 2.9.9')
        assets = {self.DENO: zipped('deno', program('deno 2.9.10'))}
        self.github.publish('denoland/deno', 'v2.9.10', assets,
                            {f'{self.DENO}.sha256sum': f'{"0" * 64}  {self.DENO}\n'.encode()})
        self.assertIn('does not match its published checksum', '\n'.join(self.update('deno')))
        self.assertEqual((self.component('deno')['version'], self.component('deno')['state']), ('2.9.9', 'outdated'))
        # Checksum fine, but it doesn't run.
        broken = {self.DENO: zipped('deno', b'#!/bin/sh\necho "wrong system" >&2\nexit 1\n')}
        self.github.publish('denoland/deno', 'v2.9.10', broken, {f'{self.DENO}.sha256sum': b''})
        self.assertIn('Failed To Update deno: deno does not run: wrong system', '\n'.join(self.update('deno')))
        self.assertEqual(self.component('deno')['version'], '2.9.9')
        self.assertEqual(os.listdir(self.bin), ['deno'])

    def test_one_failure_does_not_stop_the_rest(self):
        del self.github.releases['yt-dlp/yt-dlp']
        text = '\n'.join(self.update('yt-dlp', 'deno'))
        self.assertIn('Failed To Update yt-dlp: GitHub answered HTTP 404', text)
        self.assertEqual(self.component('deno')['state'], 'ok')
        self.assertIsNone(self.engine.status()['last_checked'])

    def test_cancelling(self):
        self.github.slow.set()
        self.assertTrue(self.engine.start_update(['deno']))
        self.assertFalse(self.engine.start_update(), 'one at a time')
        self.assertTrue(wait_for(lambda: (self.engine.status()['activity'] or {}).get('phase') == 'downloading'))
        self.assertTrue(self.engine.cancel_update())
        self.github.slow.clear()
        self.engine.join_update(15)
        self.assertEqual(self.lines[-2][1], '[media-downloader] Update Cancelled')
        self.assertEqual((os.listdir(self.bin), self.engine.status()['updating']), ([], False))

    def test_cancelling_before_the_next_program(self):
        self.install('yt-dlp', '2026.12.12')
        self.cancel_at = 'Checking installed version of yt-dlp'
        lines = self.update('yt-dlp', 'deno')
        self.assertEqual(lines[-2], '[media-downloader] Update Cancelled')
        self.assertFalse([line for line in lines if 'deno' in line])

    def test_systems_without_a_published_build(self):
        with mock.patch.dict(self.engine.__dict__, _platform=('freebsd', 'x64')):
            self.assertIn('No aria2c build is published for this system', '\n'.join(self.update('aria2c')))

    def test_arguments_are_checked_by_yt_dlp_itself(self):
        self.assertIsNone(self.engine.verify_args(['--anything']), 'not installed: nothing to ask')
        for text, expected in (('yt-dlp: error: no such option: --nope', 'no such option: --nope'),
                               ('Usage: ...\nyt-dlp: error: You must provide at least one URL.', None),
                               ('ERROR: invalid format', 'invalid format')):
            self.install('yt-dlp', '2026.12.12')
            self.engine.detect_all()
            with open(os.path.join(self.bin, 'yt-dlp'), 'w', encoding='utf-8') as f:
                f.write(f"#!/bin/sh\necho '{text}' >&2\nexit 2\n")
            self.assertEqual(self.engine.verify_args(['--x']), expected)


class ReleaseTest(unittest.TestCase):
    def test_versions_compare_as_numbers(self):
        self.assertGreater(E.version_tuple('2.9.10'), E.version_tuple('2.9.9'))
        self.assertGreaterEqual(E.version_tuple('1.37.0.28'), E.version_tuple('1.37.0'))

    def test_checksum_lists(self):
        digest = 'ab' * 32
        self.assertEqual(E._find_checksum(f'{digest}  other\n{digest[::-1]} *mine.zip\n', 'mine.zip'), digest[::-1])
        self.assertEqual(E._find_checksum(f'\r\nAlgorithm : SHA256\r\nHash      : {digest.upper()}\r\n'
                                          'Path      : D:\\a\\deno\\mine.zip\r\n\r\n', 'mine.zip'), digest.upper())
        self.assertIsNone(E._find_checksum(f'{digest}  other\n', 'mine.zip'))

    def test_every_windows_program_has_a_build(self):
        for component in E.COMPONENTS:
            self.assertIn(('windows', 'x64'), component.assets, component.key)
            self.assertTrue(component.checksums or component.pinned, component.key)

    def test_pinned_checksums_are_well_formed(self):
        for component in E.COMPONENTS:
            for digest in component.pinned.values():
                self.assertTrue(re.fullmatch(r'[0-9a-f]{64}', digest))


if __name__ == '__main__':
    unittest.main()
