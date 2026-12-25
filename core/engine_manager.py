"""Finds, installs and updates the programs that do the downloading.

yt-dlp, deno, ffmpeg, aria2c and wget2 live in ``bin/`` next to the app and are
fetched from their official GitHub releases. Newest versions are read from the
redirect of ``/releases/latest/download/``, which needs no API key and has no
hourly limit. Every download is checked against the publisher's SHA-256 list and
test-run before it replaces the installed copy, and the swap is a rename, so an
update never interrupts a download that is in progress.
"""

import hashlib
import importlib.util
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import threading
import time
import zipfile
from dataclasses import dataclass, field
from urllib.error import HTTPError, URLError
from urllib.parse import unquote
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

from core import process

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN_DIR = os.environ.get('MDL_BIN_DIR', os.path.join(BASE_DIR, 'bin'))
GITHUB = os.environ.get('MDL_GITHUB_URL', 'https://github.com').rstrip('/')
# A yt-dlp source checkout placed here is used when nothing newer is installed.
SOURCE_DIR = os.path.join(BASE_DIR, 'yt-dlp-mastercode')

EXE = '.exe' if os.name == 'nt' else ''
LOG_TAG = '[media-downloader]'
RULE = '*' * 61
_USER_AGENT = {'User-Agent': 'media-downloader'}
_CHUNK = 256 * 1024


def current_platform():
    """(system, architecture) in the form used by the asset tables below."""
    system = platform.system().lower()
    machine = platform.machine().lower()
    arch = {'amd64': 'x64', 'x86_64': 'x64', 'arm64': 'arm64', 'aarch64': 'arm64',
            'x86': 'x86', 'i386': 'x86', 'i686': 'x86'}.get(machine, machine)
    if system == 'linux' and not platform.libc_ver()[0]:
        system = 'linux-musl'
    return system, arch


@dataclass(frozen=True)
class Component:
    key: str
    role: str
    repo: str
    assets: dict                      # (system, arch) -> asset file name; {v} = version
    version_args: tuple = ('--version',)
    version_pattern: str = r'(\d+(?:\.\d+)+)'
    programs: tuple = ()              # executables to take from the asset
    checksums: str = ''               # checksum file in the same release; {asset} allowed
    pinned: dict = field(default_factory=dict)  # asset -> sha256, where none is published
    last_built: str = ''              # newest release that has these builds, if not the latest
    rolling: bool = False             # rebuilt under one 'latest' tag: install only if missing
    universal: str = ''               # asset for Unix systems without a native build
    required: bool = False

    @property
    def exe(self):
        return self.key + EXE


_YTDLP_ASSETS = {
    ('windows', 'x64'): 'yt-dlp.exe', ('windows', 'arm64'): 'yt-dlp_arm64.exe', ('windows', 'x86'): 'yt-dlp_x86.exe',
    ('linux', 'x64'): 'yt-dlp_linux', ('linux', 'arm64'): 'yt-dlp_linux_aarch64',
    ('linux-musl', 'x64'): 'yt-dlp_musllinux', ('linux-musl', 'arm64'): 'yt-dlp_musllinux_aarch64',
    ('darwin', 'x64'): 'yt-dlp_macos', ('darwin', 'arm64'): 'yt-dlp_macos',
}
_DENO_ASSETS = {
    ('windows', 'x64'): 'deno-x86_64-pc-windows-msvc.zip', ('windows', 'arm64'): 'deno-aarch64-pc-windows-msvc.zip',
    ('linux', 'x64'): 'deno-x86_64-unknown-linux-gnu.zip', ('linux', 'arm64'): 'deno-aarch64-unknown-linux-gnu.zip',
    ('darwin', 'x64'): 'deno-x86_64-apple-darwin.zip', ('darwin', 'arm64'): 'deno-aarch64-apple-darwin.zip',
}
_FFMPEG_ASSETS = {
    ('windows', 'x64'): 'ffmpeg-master-latest-win64-gpl.zip',
    ('windows', 'arm64'): 'ffmpeg-master-latest-winarm64-gpl.zip',
    ('windows', 'x86'): 'ffmpeg-master-latest-win32-gpl.zip',
    ('linux', 'x64'): 'ffmpeg-master-latest-linux64-gpl.tar.xz',
    ('linux', 'arm64'): 'ffmpeg-master-latest-linuxarm64-gpl.tar.xz',
}

COMPONENTS = (
    Component('yt-dlp', 'Download engine', 'yt-dlp/yt-dlp', _YTDLP_ASSETS,
              programs=('yt-dlp',), checksums='SHA2-256SUMS', universal='yt-dlp', required=True),
    Component('aria2c', 'Multi-connection downloader (optional)', 'aria2/aria2',
              {('windows', 'x64'): 'aria2-{v}-win-64bit-build1.zip',
               ('windows', 'arm64'): 'aria2-{v}-win-64bit-build1.zip',
               ('windows', 'x86'): 'aria2-{v}-win-32bit-build1.zip'},
              programs=('aria2c',),
              pinned={'aria2-1.37.0-win-64bit-build1.zip':
                      '67d015301eef0b612191212d564c5bb0a14b5b9c4796b76454276a4d28d9b288',
                      'aria2-1.37.0-win-32bit-build1.zip':
                      '35f6514cc5dd7e98a87b3c4c2d25a0754b9b063dbe59bc0f22d483464f61e5b6'}),
    # 2.3.0 was released without a Windows build; 2.2.1 is the last that has one.
    Component('wget2', 'Alternative downloader (optional)', 'rockdaboot/wget2',
              {('windows', 'x64'): 'wget2.exe', ('windows', 'arm64'): 'wget2.exe'},
              programs=('wget2',), last_built='v2.2.1',
              pinned={'v2.2.1/wget2.exe':
                      'c65f66842888b878d1fad48294d1372553985b86613f279cf4ed9612c4f80428'}),
    Component('deno', 'Script runtime YouTube downloads need', 'denoland/deno', _DENO_ASSETS,
              programs=('deno',), checksums='{asset}.sha256sum', required=True),
    Component('ffmpeg', 'Joins video and audio into one file', 'yt-dlp/FFmpeg-Builds', _FFMPEG_ASSETS,
              version_args=('-version',), version_pattern=r'version (\S+)',
              programs=('ffmpeg', 'ffprobe'), checksums='checksums.sha256', rolling=True, required=True),
)


class EngineError(Exception):
    """Something the user should read; never a traceback."""


class _Cancelled(Exception):
    pass


@dataclass
class Tool:
    """An installed component."""
    version: str
    source: str   # bin | system | source | module
    path: str
    argv: list
    env: dict = field(default_factory=dict)


@dataclass
class Release:
    version: str
    tag: str
    asset: str
    url: str


def version_tuple(text):
    return tuple(int(n) for n in re.findall(r'\d+', text or ''))


def _mib(count):
    return f'{count / 1048576:.2f} MiB'


def _elapsed(seconds):
    seconds = int(seconds)
    return f'{seconds}s' if seconds < 60 else f'{seconds // 60}m{seconds % 60:02d}s'


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class EngineManager:
    def __init__(self, app_name, app_version, log=None, on_change=None):
        self.app_name = app_name
        self.app_version = app_version
        self._log_callback = log
        self._on_change = on_change or (lambda: None)
        self._platform = current_platform()
        self._lock = threading.Lock()
        self._swap_lock = threading.Lock()
        self._tools = {c.key: None for c in COMPONENTS}
        self._newest = {}
        self._errors = {}
        self._detected = threading.Event()
        self._cancel = threading.Event()
        self._thread = None
        self._activity = None      # {'component', 'phase', 'percent', ...} while updating
        self._last_checked = None
        self._node = None

    # ---- lifecycle ---------------------------------------------------------
    def start(self, auto_install=True, update=False):
        """Look for installed components, then install or update as configured."""
        def work():
            self._sweep_leftovers()
            self.detect_all()
            if update:
                self.start_update()
            elif auto_install and (missing := self.missing_required()):
                self.start_update(missing)
        threading.Thread(target=work, daemon=True, name='engine-start').start()

    def detect_all(self):
        for component in COMPONENTS:
            self._tools[component.key] = self._detect(component)
        self._node = self._find_node()
        self._detected.set()
        self._on_change()

    def missing_required(self):
        missing = [c.key for c in COMPONENTS if c.required and not self._tools[c.key]]
        if self._node and 'deno' in missing:
            missing.remove('deno')
        return missing

    # ---- finding what is installed ------------------------------------------
    def _candidates(self, component):
        """Places a component may be installed, most preferred first."""
        local = os.path.join(BIN_DIR, component.exe)
        if os.path.isfile(local):
            yield Tool('', 'bin', local, [local])
        found = shutil.which(component.key)
        if found and os.path.abspath(found) != os.path.abspath(local):
            yield Tool('', 'system', found, [found])
        if component.key == 'yt-dlp':
            if os.path.isfile(os.path.join(SOURCE_DIR, 'yt_dlp', '__main__.py')):
                yield Tool('', 'source', SOURCE_DIR, [sys.executable, '-m', 'yt_dlp'], {'PYTHONPATH': SOURCE_DIR})
            elif importlib.util.find_spec('yt_dlp'):
                yield Tool('', 'module', 'yt_dlp', [sys.executable, '-m', 'yt_dlp'])

    def _detect(self, component):
        best = None
        for tool in self._candidates(component):
            try:
                tool.version = self._read_version(component, tool)
            except EngineError as e:
                self._errors[component.key] = str(e)
                continue
            if component.key != 'yt-dlp':
                # Helpers are found by yt-dlp through PATH, where bin/ comes first.
                best = tool
                break
            if best is None or version_tuple(tool.version) > version_tuple(best.version):
                best = tool
        if best:
            self._errors.pop(component.key, None)
        return best

    def _read_version(self, component, tool):
        try:
            code, output = process.run([*tool.argv, *component.version_args], env=self._env(tool), timeout=90)
        except (OSError, subprocess.SubprocessError) as e:
            raise EngineError(f'{component.key} does not start: {e}') from None
        match = re.search(component.version_pattern, output)
        if code != 0 or not match:
            detail = output.strip().splitlines()[-1] if output.strip() else f'exit code {code}'
            raise EngineError(f'{component.key} does not run: {detail}')
        return match[1]

    @staticmethod
    def _find_node():
        """Path of a Node.js that yt-dlp accepts in place of deno, if any."""
        node = shutil.which('node')
        if node:
            try:
                _, output = process.run([node, '--version'], timeout=20)
                if version_tuple(output)[:1] >= (22,):
                    return node
            except (OSError, subprocess.SubprocessError):
                pass
        return None

    # ---- running yt-dlp ------------------------------------------------------
    @property
    def ready(self):
        return self._tools['yt-dlp'] is not None

    @property
    def version(self):
        tool = self._tools['yt-dlp']
        return tool.version if tool else None

    @property
    def installed(self):
        """Everything that is there, as a text that changes with every install and update."""
        return ' '.join(f'{key}={tool.version}' for key, tool in self._tools.items() if tool)

    @property
    def update_in_progress(self):
        thread = self._thread  # it clears itself when done
        return bool(thread and thread.is_alive())

    def wait_until_detected(self, timeout=None):
        return self._detected.wait(timeout)

    @staticmethod
    def _env(tool=None):
        env = dict(os.environ)
        env.update({'PYTHONIOENCODING': 'utf-8', 'PYTHONUTF8': '1', 'PYTHONUNBUFFERED': '1'})
        env.update(tool.env if tool else {})
        env['PATH'] = BIN_DIR + os.pathsep + env.get('PATH', '')
        return env

    def engine_args(self, tokens):
        """Arguments every yt-dlp call needs on this machine, given the user's ``tokens``."""
        tool = self._tools['yt-dlp']
        args = []
        if version_tuple(tool.version) < (2025, 11, 12):
            return args  # predates script runtimes
        if not self._tools['deno'] and self._node and '--js-runtimes' not in tokens:
            args += ['--js-runtimes', 'node']
        if tool.source in ('source', 'module') and '--remote-components' not in tokens \
                and not importlib.util.find_spec('yt_dlp_ejs'):
            # Release builds bundle these scripts; a plain source copy fetches them.
            args += ['--remote-components', 'ejs:github']
        return args

    def spawn(self, args, tokens=(), merge_stderr=True):
        """Start yt-dlp with ``args`` and return the running process."""
        if not self.ready:
            raise EngineError('yt-dlp is not installed yet. Open the ENGINE panel and press UPDATE.')
        # Don't start in the instant an update is swapping the file.
        with self._swap_lock:
            tool = self._tools['yt-dlp']
            return process.Process([*tool.argv, '--ignore-config', *self.engine_args(tokens), *args],
                                   env=self._env(tool), cwd=BASE_DIR, merge_stderr=merge_stderr)

    def verify_args(self, tokens):
        """Have yt-dlp itself check arguments. Returns an error message or None.

        Run without any address, yt-dlp validates every option and then stops
        because there is nothing to download.
        """
        if not self.ready:
            return None
        tool = self._tools['yt-dlp']
        try:
            _, output = process.run([*tool.argv, '--ignore-config', '--color', 'never', *tokens],
                                    env=self._env(tool), cwd=BASE_DIR, timeout=45)
        except (OSError, subprocess.SubprocessError):
            return None
        if 'You must provide at least one URL' in output:
            return None
        errors = re.findall(r'(?m)^(?:\S*(?:yt-dlp|__main__)\S*: error: |ERROR: |SyntaxError: )(.+)$', output)
        return errors[-1] if errors else None

    # ---- updating ------------------------------------------------------------
    def start_update(self, keys=None):
        """Check and update components in the background. False if already running."""
        with self._lock:
            if self.update_in_progress:
                return False
            self._cancel.clear()
            wanted = [c for c in COMPONENTS if keys is None or c.key in keys]
            self._thread = threading.Thread(target=self._update, args=(wanted,), daemon=True, name='engine-update')
            self._thread.start()
        self._on_change()
        return True

    def cancel_update(self):
        if self.update_in_progress:
            self._cancel.set()
            return True
        return False

    def join_update(self, timeout=None):
        thread = self._thread
        if thread:
            thread.join(timeout)

    def _update(self, components):
        self.log(RULE)
        self.log(f'Checking installed version of {self.app_name}')
        self.log(f'Found version: {self.app_version}')
        failures = 0
        try:
            for component in components:
                if self._cancel.is_set():
                    raise _Cancelled
                self._activity = {'component': component.key, 'phase': 'checking'}
                self._on_change()
                try:
                    self._update_component(component)
                    self._errors.pop(component.key, None)
                except (EngineError, OSError, URLError, zipfile.BadZipFile, tarfile.TarError) as e:
                    failures += 1
                    message = self._explain(e)
                    self._errors[component.key] = message
                    self.log(f'Failed To Update {component.key}: {message}', 'error')
            if not failures:
                self._last_checked = time.time()
        except _Cancelled:
            self.log('Update Cancelled', 'warning')
        finally:
            self._activity = None
            self._detected.set()
            self._sweep_leftovers()
            self.log(RULE)
            self._thread = None
            self._on_change()

    def _update_component(self, component):
        name = component.key
        self.log(f'Checking installed version of {name}')
        tool = self._tools[name] = self._detect(component)
        if tool:
            self.log(f'Found version: {tool.version}')
        release = self._newest_release(component)
        if release is None:
            if not tool:
                self.log(f'Not Installed. No {name} build is published for this system; '
                         f'install it with your package manager if you want to use it')
            return
        self._newest[name] = release.version
        if tool and (component.rolling or version_tuple(tool.version) >= version_tuple(release.version)):
            return
        if tool:
            self.log(f'Newest Version Is {release.version}, Updating')
        else:
            self.log(f'Not Installed, Newest Version Is {release.version}, Installing')
        self.log(f'Start Downloading {name} ... ...')

        os.makedirs(BIN_DIR, exist_ok=True)
        staging = os.path.join(BIN_DIR, f'.staging-{name}')
        shutil.rmtree(staging, ignore_errors=True)
        os.makedirs(staging)
        archive = os.path.join(BIN_DIR, release.asset)
        if os.path.basename(archive) == component.exe:
            archive += '.download'  # never write over the copy that is in use
        try:
            self._download(component, release, archive)
            self._verify(component, release, archive)
            staged = self._unpack(component, archive, staging)
            self._phase(component, 'installing')
            # Only replace a working copy with one that demonstrably runs.
            main = staged[component.exe]
            self._read_version(component, Tool('', 'bin', main, [main]))
            self._swap(staged)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
            _remove(archive)

        self.log(f'Checking installed version of {name}')
        tool = self._tools[name] = self._detect(component)
        self._on_change()
        if not tool:
            raise EngineError(self._errors.get(name) or f'{name} was installed but could not be found')
        self.log(f'Found version: {tool.version}')

    def _asset_for(self, component):
        native = component.assets.get(self._platform)
        return native or (component.universal if os.name == 'posix' else None)

    def _newest_release(self, component):
        """Newest published build for this machine, or None if there is none."""
        template = self._asset_for(component)
        if not template:
            return None
        base = f'{GITHUB}/{component.repo}/releases'
        if component.rolling:
            return Release('latest', 'latest', template, f'{base}/download/latest/{template}')
        tag = self._latest_tag(component, base, template)
        release = self._release(base, tag, template)
        if component.last_built and tag != component.last_built and not self._exists(release.url):
            release = self._release(base, component.last_built, template)
        return release

    @staticmethod
    def _release(base, tag, template):
        version = re.sub(r'^\D+', '', tag)  # v2.9.10, release-1.37.0, 2026.12.12
        asset = template.replace('{v}', version)
        return Release(version, tag, asset, f'{base}/download/{tag}/{asset}')

    @staticmethod
    def _latest_tag(component, base, asset):
        try:
            build_opener(_NoRedirect).open(
                Request(f'{base}/latest/download/{asset}', headers=_USER_AGENT), timeout=30).close()
        except HTTPError as e:
            match = re.search(r'/releases/download/([^/]+)/', e.headers.get('Location') or '')
            if match:
                return unquote(match[1])
            raise EngineError(f'GitHub answered HTTP {e.code} when asked for the newest version') from None
        raise EngineError('GitHub did not say which version is newest')

    @staticmethod
    def _exists(url):
        try:
            urlopen(Request(url, method='HEAD', headers=_USER_AGENT), timeout=30).close()
            return True
        except HTTPError as e:
            if e.code == 404:
                return False
            raise

    def _download(self, component, release, destination):
        self.log(f'Downloading: {release.url}')
        self.log(f'Destination: {destination.replace(os.sep, "/")}')
        line_key = f'engine-{component.key}-{time.time()}'
        started = time.monotonic()
        last_report = 0.0
        done = 0
        with urlopen(Request(release.url, headers=_USER_AGENT), timeout=60) as response, \
                open(destination, 'wb') as out:
            total = int(response.headers.get('Content-Length') or 0)
            while True:
                if self._cancel.is_set():
                    raise _Cancelled
                chunk = response.read1(_CHUNK)
                out.write(chunk)
                done += len(chunk)
                now = time.monotonic()
                if chunk and now - last_report < 0.4:
                    continue
                last_report = now
                elapsed = max(now - started, 0.001)
                speed = done / elapsed
                percent = done / total * 100 if total else 0
                size = f'{_mib(done)} / {_mib(total)}, {percent:.2f}%' if total else _mib(done)
                self.log(f'Downloading {component.key}: {size} at {_mib(speed)}/s in {_elapsed(elapsed)}',
                         key=line_key)
                self._phase(component, 'downloading', percent=round(percent, 1), speed=speed,
                            done=done, total=total)
                if not chunk:
                    break
        if total and done != total:
            raise EngineError('The connection dropped before the download was complete')
        self.log('Download Completed')

    def _verify(self, component, release, path):
        self._phase(component, 'verifying')
        expected = component.pinned.get(f'{release.tag}/{release.asset}') or component.pinned.get(release.asset)
        if not expected and component.checksums:
            listing = release.url.rsplit('/', 1)[0] + '/' + component.checksums.format(asset=release.asset)
            with urlopen(Request(listing, headers=_USER_AGENT), timeout=30) as response:
                expected = _find_checksum(response.read().decode('utf-8', 'replace'), release.asset)
            if not expected:
                raise EngineError(f'{release.asset} is not in the published checksum list')
        if not expected:
            self.log('No Checksum Is Published For This File', 'warning')
            return
        digest = hashlib.sha256()
        with open(path, 'rb') as f:
            while chunk := f.read(_CHUNK):
                digest.update(chunk)
        if digest.hexdigest() != expected.lower():
            raise EngineError('The downloaded file does not match its published checksum, so it was discarded')
        self.log('Checksum Verified')

    def _unpack(self, component, archive, staging):
        """Put the component's programs in ``staging``; returns {file name: path}."""
        wanted = {program + EXE for program in component.programs}
        staged = {}

        def take(name, source):
            target = os.path.join(staging, name)
            with open(target, 'wb') as out:
                shutil.copyfileobj(source, out, _CHUNK)
            os.chmod(target, os.stat(target).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            staged[name] = target

        if archive.endswith('.zip'):
            self.log(f'Extracting: {archive.replace(os.sep, "/")}')
            self._phase(component, 'extracting')
            with zipfile.ZipFile(archive) as z:
                for member in z.infolist():
                    name = member.filename.rsplit('/', 1)[-1]
                    if name in wanted:
                        with z.open(member) as source:
                            take(name, source)
        elif archive.endswith('.tar.xz'):
            self.log(f'Extracting: {archive.replace(os.sep, "/")}')
            self._phase(component, 'extracting')
            with tarfile.open(archive, 'r|xz') as t:
                for member in t:
                    name = member.name.rsplit('/', 1)[-1]
                    if name in wanted and member.isfile():
                        take(name, t.extractfile(member))
        else:
            with open(archive, 'rb') as source:
                take(component.exe, source)
        if component.exe not in staged:
            raise EngineError(f'{component.exe} was not found inside {os.path.basename(archive)}')
        return staged

    def _swap(self, staged):
        """Move new programs into place. Windows won't overwrite a program that is
        running but does allow renaming it, so the old copy steps aside first."""
        with self._swap_lock:
            for name, path in staged.items():
                target = os.path.join(BIN_DIR, name)
                aside = f'{target}.{time.time_ns()}.old'
                had_old = os.path.exists(target)
                if had_old:
                    _retry(os.replace, target, aside)
                try:
                    _retry(os.replace, path, target)
                except OSError:
                    if had_old:
                        os.replace(aside, target)
                    raise

    @staticmethod
    def _sweep_leftovers():
        """Delete replaced copies that were still running at the time."""
        if os.path.isdir(BIN_DIR):
            for name in os.listdir(BIN_DIR):
                if name.endswith('.old'):
                    _remove(os.path.join(BIN_DIR, name))

    # ---- reporting -----------------------------------------------------------
    def _phase(self, component, phase, **details):
        self._activity = {'component': component.key, 'phase': phase, **details}
        self._on_change()

    @staticmethod
    def _explain(error):
        if isinstance(error, HTTPError):
            return f'HTTP {error.code} from {error.url}'
        if isinstance(error, URLError):
            return f'Could not reach GitHub ({error.reason})'
        if isinstance(error, TimeoutError):
            return 'The connection timed out'
        return str(error) or type(error).__name__

    def log(self, message, level='info', key=None):
        if self._log_callback:
            self._log_callback(None, level, f'{LOG_TAG} {message}', key=key, channel='engine')

    def status(self):
        components = []
        for c in COMPONENTS:
            tool, newest = self._tools[c.key], self._newest.get(c.key)
            if not self._detected.is_set():
                state = 'checking'
            elif tool:
                behind = newest and not c.rolling and version_tuple(newest) > version_tuple(tool.version)
                state = 'outdated' if behind else 'ok'
            else:
                state = 'missing'
            components.append({
                'key': c.key, 'role': c.role, 'required': c.required, 'state': state,
                'version': tool.version if tool else None,
                'source': tool.source if tool else None,
                'path': tool.path if tool else None,
                'newest': None if c.rolling else newest,
                'installable': bool(self._asset_for(c)),
                'error': self._errors.get(c.key),
            })
        return {
            'ready': self.ready, 'version': self.version, 'app_version': self.app_version,
            'updating': self.update_in_progress, 'activity': self._activity,
            'last_checked': self._last_checked, 'components': components,
            'script_runtime': 'deno' if self._tools['deno'] else 'node' if self._node else None,
        }


def _find_checksum(listing, asset):
    """SHA-256 for ``asset`` from either 'hash  name' lines or PowerShell's
    'Hash : ...' block (which describes a single file)."""
    for line in listing.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].lstrip('*') == asset and re.fullmatch(r'[0-9a-fA-F]{64}', parts[0]):
            return parts[0]
    block = re.search(r'(?mi)^Hash\s*:\s*([0-9a-f]{64})\s*$', listing)
    if block and re.search(rf'[\\/]{re.escape(asset)}\s*$', listing.strip()):
        return block[1]
    return None


def _retry(action, *args):
    """Virus scanners briefly lock new files on Windows; give them a moment."""
    for attempt in range(6):
        try:
            return action(*args)
        except PermissionError:
            if attempt == 5:
                raise
            time.sleep(0.5)


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass
