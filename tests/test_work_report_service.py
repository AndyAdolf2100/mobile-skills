"""Run the service tests separately, without user configuration or network access."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SERVICE = Path(__file__).resolve().parents[1] / "services" / "work-report-bot"

OFFLINE = """
import os, sys, unittest
from pathlib import Path

def isolate(event, args):
    if event in {"socket.__new__", "socket.getaddrinfo", "subprocess.Popen", "os.system", "os.posix_spawn"}:
        raise AssertionError("external operation in offline test")

sys.addaudithook(isolate)
sys.path.insert(0, str(Path.cwd()))
suite = unittest.defaultTestLoader.discover(".", pattern="test_*.py")
assert suite.countTestCases() >= 20
result = unittest.TextTestRunner(verbosity=1).run(suite)
raise SystemExit(not result.wasSuccessful())
"""


@unittest.skipUnless(os.name == "posix", "The service uses POSIX file locks")
class WorkReportService(unittest.TestCase):
    def test_offline(self):
        with tempfile.TemporaryDirectory() as folder:
            home = str(Path(folder).resolve())
            result = subprocess.run(
                [sys.executable, "-I", "-B", "-S", "-c", OFFLINE],
                cwd=SERVICE, env={"HOME": home, "TMPDIR": home, "LC_ALL": "C"},
                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
