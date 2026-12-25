"""Running other programs, and never leaving them behind."""
import os
import subprocess
import sys
import time
import unittest

from core.process import Process, run
from tests.helpers import wait_for

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Prints a line, starts a child of its own that prints another, and stays.
FAMILY = ('import subprocess, sys, time; print("parent", flush=True); '
          'subprocess.run([sys.executable, "-c", "import time; print(\\"child\\", flush=True); time.sleep(60)"])')


class ProcessTest(unittest.TestCase):
    def test_output_comes_line_by_line_and_undecodable_bytes_do_no_harm(self):
        process = Process([sys.executable, '-c', r'import sys; sys.stdout.buffer.write(b"a\r\n\xffb\nlast"); sys.exit(3)'],
                          merge_stderr=True)
        self.assertEqual(list(process.lines()), ['a', '\ufffdb', 'last'])
        self.assertEqual(process.wait(), 3)

    def test_stop_ends_the_whole_family(self):
        process = Process([sys.executable, '-c', FAMILY], merge_stderr=True)
        lines = process.lines()
        self.assertEqual([next(lines), next(lines)], ['parent', 'child'])
        began = time.monotonic()
        process.stop()
        # The output only ends once nobody can write to it any more.
        self.assertNotIn('child', list(lines))
        self.assertLess(time.monotonic() - began, 15)
        process.wait()

    def test_short_commands(self):
        self.assertEqual(run([sys.executable, '-c', 'print("hello")'])[1].strip(), 'hello')
        with self.assertRaises(subprocess.TimeoutExpired):
            run([sys.executable, '-c', 'import time; time.sleep(30)'], timeout=0.5)

    @unittest.skipUnless(os.name == 'nt', 'elsewhere the app gets the chance to clean up')
    def test_closing_the_window_ends_the_downloads(self):
        # Windows does not ask the app, it just ends it. Whoever still holds the
        # output of the child would keep this from finishing.
        code = ('import sys, time; from core.process import Process\n'
                f'child = Process([sys.executable, "-c", {FAMILY!r}], merge_stderr=True)\n'
                'for line in child.lines(): print(child._popen.pid, line, flush=True)')
        app = subprocess.Popen([sys.executable, '-c', code], cwd=ROOT, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, text=True)
        self.addCleanup(app.stdout.close)
        pid = int(app.stdout.readline().split()[0])
        self.assertIn('child', app.stdout.readline())
        self.assertTrue(self.is_running(pid))
        app.kill()
        app.wait()
        self.assertTrue(wait_for(lambda: not self.is_running(pid), 10))

    @staticmethod
    def is_running(pid):
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            return bool(kernel32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)


if __name__ == '__main__':
    unittest.main()
