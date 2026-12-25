"""Runs yt-dlp and its helpers as child processes that can be stopped at once.

yt-dlp spends most of its time asleep between videos, and its Windows build is a
launcher with a second process inside, so stopping has to end the whole tree.
"""

import atexit
import os
import signal
import subprocess
import threading

_children = set()
_children_lock = threading.Lock()

if os.name == 'nt':
    _SPAWN = {'creationflags': subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW}
else:
    _SPAWN = {'start_new_session': True}


class Process:
    """A child process with line-by-line output."""

    def __init__(self, command, env=None, cwd=None, merge_stderr=True):
        self._popen = subprocess.Popen(
            command, env=env, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT if merge_stderr else subprocess.PIPE, **_SPAWN)
        with _children_lock:
            _children.add(self)

    def lines(self, stream=None):
        """Yield decoded lines until the stream closes."""
        with stream or self._popen.stdout as pipe:
            for raw in pipe:
                yield raw.decode('utf-8', 'replace').rstrip('\r\n ')

    def communicate(self, on_stderr_line):
        """Collect stdout as text while streaming stderr lines to a callback."""
        reader = threading.Thread(
            target=lambda: [on_stderr_line(line) for line in self.lines(self._popen.stderr)], daemon=True)
        reader.start()
        with self._popen.stdout as pipe:
            out = pipe.read().decode('utf-8', 'replace')
        reader.join()
        self.wait()
        return out

    def wait(self):
        """Wait for exit and return the exit code."""
        try:
            return self._popen.wait()
        finally:
            with _children_lock:
                _children.discard(self)

    def stop(self):
        """End the process and everything it started. Returns once it is gone."""
        if self._popen.poll() is not None:
            return
        if os.name == 'nt':
            subprocess.run(['taskkill', '/F', '/T', '/PID', str(self._popen.pid)],
                           capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                self._popen.wait(5)
            except subprocess.TimeoutExpired:
                self._popen.kill()
            return
        for sig, patience in ((signal.SIGINT, 3), (signal.SIGTERM, 3), (signal.SIGKILL, 5)):
            try:
                os.killpg(self._popen.pid, sig)
                self._popen.wait(patience)
                return
            except ProcessLookupError:
                return
            except subprocess.TimeoutExpired:
                continue


def run(command, env=None, cwd=None, timeout=60):
    """Run a short command; returns (exit code, combined output)."""
    done = subprocess.run(command, env=env, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, timeout=timeout, **_SPAWN)
    return done.returncode, done.stdout.decode('utf-8', 'replace')


@atexit.register
def stop_all():
    with _children_lock:
        running = list(_children)
    for child in running:
        child.stop()
