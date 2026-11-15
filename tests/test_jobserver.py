import os
import subprocess
import sys
import unittest
from unittest.mock import patch

from tools.jobserver import jobserver_fds


class JobserverTests(unittest.TestCase):
    def test_no_pipe_for_serial_or_fifo(self):
        for flags in ("", "-j2 --jobserver-auth=fifo:/example"):
            with self.subTest(flags=flags), patch.dict(os.environ, MAKEFLAGS=flags):
                self.assertEqual(jobserver_fds(), ())

    def test_pipe_survives_child_spawn(self):
        read_fd, write_fd = os.pipe()
        try:
            with patch.dict(os.environ, MAKEFLAGS=f"-j2 --jobserver-auth={read_fd},{write_fd}"):
                result = subprocess.run(
                    [sys.executable, "-c",
                     "import os,sys; os.write(int(sys.argv[1]), b'+')", str(write_fd)],
                    pass_fds=jobserver_fds(), capture_output=True, timeout=5)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(os.read(read_fd, 1), b"+")
        finally:
            os.close(read_fd)
            os.close(write_fd)

    def test_closed_advertised_pipe_is_not_silently_ignored(self):
        read_fd, write_fd = os.pipe()
        os.close(read_fd)
        os.close(write_fd)
        with patch.dict(os.environ, MAKEFLAGS=f"--jobserver-auth={read_fd},{write_fd}"):
            with self.assertRaises(OSError):
                jobserver_fds()

    def test_last_authorization_wins(self):
        with patch.dict(os.environ, MAKEFLAGS="--jobserver-fds=9998,9999 --jobserver-auth=fifo:/example"):
            self.assertEqual(jobserver_fds(), ())

    def test_unknown_authorization_fails(self):
        with patch.dict(os.environ, MAKEFLAGS="--jobserver-auth=invalid"):
            with self.assertRaises(RuntimeError):
                jobserver_fds()
