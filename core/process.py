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


def _tie_to_this_process():
    """Windows ends the app without warning when its console window is closed. A job object
    makes it end our child processes at that moment too, instead of leaving them behind.
    Returns the function that puts a Popen object into the job."""
    import ctypes
    from ctypes import wintypes

    class BasicLimits(ctypes.Structure):
        _fields_ = [('process_time', ctypes.c_int64), ('job_time', ctypes.c_int64), ('flags', wintypes.DWORD),
                    ('min_working_set', ctypes.c_size_t), ('max_working_set', ctypes.c_size_t),
                    ('active_processes', wintypes.DWORD), ('affinity', ctypes.c_size_t),
                    ('priority_class', wintypes.DWORD), ('scheduling_class', wintypes.DWORD)]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [('basic', BasicLimits), ('io_counters', ctypes.c_uint64 * 6),
                    ('process_memory', ctypes.c_size_t), ('job_memory', ctypes.c_size_t),
                    ('peak_process_memory', ctypes.c_size_t), ('peak_job_memory', ctypes.c_size_t)]

    kernel32 = ctypes.WinDLL('kernel32')
    kernel32.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD)
    kernel32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    job = kernel32.CreateJobObjectW(None, None)
    limits = ExtendedLimits()
    limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    kernel32.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))  # 9: extended limits
    return lambda popen: kernel32.AssignProcessToJobObject(job, int(popen._handle))


if os.name == 'nt':
    _SPAWN = {'creationflags': subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW}
    _tie = _tie_to_this_process()
else:
    _SPAWN = {'start_new_session': True}
    _tie = None


class Process:
    """A child process with line-by-line output."""

    def __init__(self, command, env=None, cwd=None, merge_stderr=True):
        self._popen = subprocess.Popen(
            command, env=env, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT if merge_stderr else subprocess.PIPE, **_SPAWN)
        if _tie:
            _tie(self._popen)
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
