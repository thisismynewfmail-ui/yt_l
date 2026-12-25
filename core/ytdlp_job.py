"""Builds yt-dlp command lines from a list's settings and runs them."""

import json
import os
import threading

import config
from core.error_handler import classify, clean_message
from core.output_parser import INSTRUMENTATION, parse_line, strip_ansi
from core.ytdlp_args import ArgumentError, check_args, has_option, option_value, scan_args

OVERWRITE_OPTIONS = ('--force-overwrites', '--yes-overwrites')


class RunFailed(Exception):
    """The run can't continue; ``kind`` is an error_handler classification."""

    def __init__(self, message, kind):
        super().__init__(message)
        self.kind = kind


class Stopped(Exception):
    """Someone called ``stop()``."""


class Job:
    """Everything yt-dlp needs to know to work on one list, and the process doing it."""

    def __init__(self, args_text, cfg, engine, log, proxy=None):
        self.cfg = cfg
        self.engine = engine
        self._log = log
        self._stop_event = threading.Event()
        self._process = None
        self._process_lock = threading.Lock()
        try:
            self.tokens = check_args(args_text)
        except ArgumentError as e:
            raise RunFailed(f'Arguments: {e}', 'fatal') from None
        self.cookies = config.cookies_status(cfg)
        self.brings_own_proxy = has_option(self.tokens, '--proxy')
        self.proxy = None if self.brings_own_proxy else proxy

    # ---- control ----------------------------------------------------------
    def stop(self):
        """End whatever is running, now. Safe from any thread."""
        self._stop_event.set()
        with self._process_lock:
            running = self._process
        if running:
            running.stop()

    @property
    def stopping(self):
        return self._stop_event.is_set()

    def spawn(self, args, use, merge_stderr=True):
        """Start yt-dlp, hand the process to ``use``, and return what that returns."""
        with self._process_lock:
            if self.stopping:
                raise Stopped
            process = self._process = self.engine.spawn(args, self.tokens, merge_stderr=merge_stderr)
        try:
            result = use(process)
        finally:
            with self._process_lock:
                self._process = None
        if self.stopping:
            raise Stopped
        return result

    # ---- arguments ----------------------------------------------------------
    @property
    def overwrites(self):
        return has_option(self.tokens, *OVERWRITE_OPTIONS)

    def _connection_args(self):
        args = []
        if self.cookies['state'] != 'off' and not has_option(self.tokens, '--cookies'):
            args += ['--cookies', self.cookies['path']]
        if self.proxy:
            args += ['--proxy', self.proxy]
        return args

    def archive_file(self, entry, session_archive=None, overwrite=True):
        """The archive yt-dlp should use, or None if there is to be none.

        With the archive switched off, ``session_archive`` (a throwaway file) still
        keeps existing files from being fetched twice without remembering anything.
        ``overwrite=False``: overwriting everything was done by an earlier run.
        """
        if has_option(self.tokens, '--no-download-archive') or (overwrite and self.overwrites):
            return None
        own = option_value(self.tokens, '--download-archive')
        if own:
            return config.resolve_path(own)
        if config.archive_enabled(entry, self.cfg):
            return config.archive_path(entry, self.cfg)
        return session_archive

    def download_args(self, entry, archive, instrumented=True):
        """Everything passed to yt-dlp for a download, after the executable. The
        user's own arguments come after the app's, so they win where both apply."""
        args = ['--output', config.output_template(entry, self.cfg)]
        if archive and not has_option(self.tokens, '--download-archive'):
            args += ['--download-archive', archive]
        args += [*self._connection_args(), *self.tokens]
        return [*args, *(INSTRUMENTATION if instrumented else ()), '--', entry['url']]

    # ---- listing -------------------------------------------------------------
    def fetch_listing(self, url):
        """Ask yt-dlp for a list's contents without downloading anything."""
        if self.cookies['state'] == 'error' and not has_option(self.tokens, '--cookies'):
            raise RunFailed(f'Cookies: {self.cookies["error"]}', 'fatal')
        errors = []

        def on_line(line):
            event, data = parse_line(strip_ansi(line))
            if self.stopping:
                return
            if event == 'error':
                errors.append(data['message'])
                self._log('error', clean_message(data['message']))
            elif event == 'warning':
                self._log('warning', data)
            elif line.strip():
                self._log('debug', line)

        args = [*self._connection_args(), *scan_args(self.tokens), '--flat-playlist', '--dump-single-json',
                '--no-progress', '--color', 'never', '--encoding', 'utf-8', '--', url]
        output = self.spawn(args, lambda process: process.communicate(on_line), merge_stderr=False)
        # The listing is the last line; options such as --print could add others.
        for line in reversed(output.splitlines()):
            if line.startswith('{'):
                try:
                    return json.loads(line)
                except ValueError:
                    break
        message = errors[-1] if errors else 'yt-dlp returned nothing for this address'
        raise RunFailed(clean_message(message), list_failure_kind(message))


def list_failure_kind(message):
    """Classify an error that concerns a whole list: if it isn't available, that's final."""
    kind = classify(message)
    return 'fatal' if kind == 'unavailable' else kind


def remove_file(path):
    try:
        os.remove(path)
    except OSError:
        pass
