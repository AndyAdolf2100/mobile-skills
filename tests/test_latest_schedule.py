"""Simulate launchd and the binding in a disposable home. No service is started."""

import contextlib
import fcntl
import importlib.util
import io
import json
import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = (
    Path(__file__).resolve().parents[1] / "shared/latest-version/scripts/schedule.py"
)
spec = importlib.util.spec_from_file_location("latest_schedule", SCRIPT)
schedule = importlib.util.module_from_spec(spec)
with patch.object(sys, "path", list(sys.path)), patch.dict(sys.modules):
    spec.loader.exec_module(schedule)


class Schedule(unittest.TestCase):
    def mock(self, context):
        self.addCleanup(context.stop)
        return context.start()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.mock(patch.dict(os.environ, HOME=str(self.home)))
        self.mock(patch.object(sys, "platform", "darwin"))
        self.mock(patch.object(schedule.time, "timezone", -28800))
        self.mock(patch.object(schedule.time, "daylight", 0))
        self.scripts = self.home / "isolated skill/scripts"
        self.scripts.mkdir(parents=True)
        (self.scripts / "latest.py").write_text("raise AssertionError")
        self.mock(patch.object(schedule, "HERE", self.scripts))
        self.binding = self.mock(patch.object(schedule.delivery, "check_binding"))
        send = self.mock(
            patch.object(schedule.delivery, "send", side_effect=AssertionError)
        )
        self.addCleanup(send.assert_not_called)
        self.launch = self.mock(
            patch.object(schedule.subprocess, "run", side_effect=self.simulate)
        )
        self.label = "com.aicloset.latest-version"
        self.domain = f"gui/{os.getuid()}"
        self.plist = self.home / "Library/LaunchAgents" / (self.label + ".plist")
        self.root = self.home / ".local/share/latest-version"
        self.root.mkdir(parents=True, mode=0o700)
        self.state = self.root / "state.json"
        self.marker = self.root / "paused"
        self.loaded = None
        self.starts = 0
        self.bootstrap_error = False

    def simulate(self, args, **options):
        self.assertEqual(args[0], "/bin/launchctl")
        self.assertTrue(options["capture_output"])
        if args[1] == "print":
            self.assertEqual(args[2:], [self.domain + "/" + self.label])
            if self.loaded:
                return subprocess.CompletedProcess(
                    args, 0, f"\tpath = {self.loaded}\nstate = running", ""
                )
            return subprocess.CompletedProcess(args, 113, "", "Could not find service")
        self.assertEqual(args[1:], ["bootstrap", self.domain, str(self.plist)])
        self.starts += 1
        if self.bootstrap_error:
            return subprocess.CompletedProcess(args, 5, "", "private details")
        self.loaded = self.plist
        return subprocess.CompletedProcess(args, 0, "", "")

    def baseline(self, **kwargs):
        data = {
            "schema": 1,
            "snapshot": {
                "version": "2.1.9",
                "baseline": "2.1.8",
                "url": "https://example.invalid/version",
                "groups": {"change-1": {}},
            },
        }
        self.state.write_text(json.dumps({**data, **kwargs}))
        self.state.chmod(0o600)

    def action(self, action, expected="ok"):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = schedule.main([action])
        self.assertEqual(code, 0 if expected == "ok" else 1)
        result = json.loads(output.getvalue())
        self.assertEqual(result["status"], expected)
        self.assertNotIn("private details", output.getvalue())
        self.assertNotIn(str(self.home), output.getvalue())
        return result

    def test_install_only_this_job_and_repeat_without_reload(self):
        self.assertFalse(self.action("status")["installed"])
        self.assertFalse(self.plist.parent.exists())
        self.baseline()
        self.plist.parent.mkdir(parents=True)
        other = self.plist.parent / "other.plist"
        other.write_text("keep")
        result = self.action("install")
        self.assertTrue(result["installed"] and result["loaded"])
        self.assertFalse(result["paused"])
        props = plistlib.loads(self.plist.read_bytes())
        self.assertEqual(props["Label"], self.label)
        self.assertEqual(props["WorkingDirectory"], str(self.scripts))
        self.assertEqual(
            props["ProgramArguments"],
            [
                sys.executable,
                "-I",
                "-B",
                str(self.scripts / "latest.py"),
                "scheduled",
            ],
        )
        self.assertIs(props["RunAtLoad"], True)
        self.assertEqual(len(props["StartCalendarInterval"]), 216)
        self.assertEqual(
            props["StartCalendarInterval"],
            [
                {"Hour": h, "Minute": m}
                for h in (*range(8, 24), 0, 1)
                for m in range(0, 60, 5)
            ],
        )
        self.assertEqual(props["StandardOutPath"], "/dev/null")
        self.assertEqual(props["StandardErrorPath"], "/dev/null")
        self.assertNotIn("EnvironmentVariables", props)
        inode = self.plist.stat().st_ino
        self.baseline(pending={"phase": "unknown"})
        self.assertEqual(self.action("install"), result)
        self.assertEqual(self.plist.stat().st_ino, inode)
        self.assertEqual(self.starts, 1)
        self.binding.assert_called_once_with()
        self.assertEqual(other.read_text(), "keep")

    def test_baseline_pending_and_binding_are_checked_before_install(self):
        self.action("install", "not_initialized")
        self.baseline(snapshot={})
        self.action("install", "not_initialized")
        self.baseline(pending={"phase": "sending"})
        self.action("install", "pending")
        self.binding.assert_not_called()
        self.baseline()
        self.binding.side_effect = schedule.delivery.Rejected("private details")
        self.action("install", "binding_unavailable")
        self.assertFalse(self.plist.exists())
        self.assertEqual(self.starts, 0)

    def test_pause_does_not_stop_delivery_and_resume_checks_again(self):
        self.baseline()
        self.action("install")
        with (self.root / "run.lock").open("r+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertTrue(self.action("pause")["paused"])
            self.assertTrue(self.action("pause")["loaded"])
            self.assertTrue(self.action("install")["paused"])
            self.action("resume", "busy")
        self.assertTrue(self.action("status")["paused"])
        self.baseline(pending={"phase": "sending"})
        self.action("resume", "pending")
        self.assertTrue(self.marker.exists())
        self.baseline()
        self.assertFalse(self.action("resume")["paused"])
        self.assertFalse(self.marker.exists())
        self.assertTrue(self.action("resume")["loaded"])
        self.assertEqual(self.starts, 1)
        self.assertEqual(self.binding.call_count, 2)

    def test_conflicting_plist_or_live_label_is_preserved(self):
        self.baseline()
        self.plist.parent.mkdir(parents=True)
        other = plistlib.dumps({"Label": self.label, "ProgramArguments": ["foreign"]})
        self.plist.write_bytes(other)
        self.action("install", "plist_conflict")
        self.assertEqual(self.plist.read_bytes(), other)
        self.plist.unlink()
        self.loaded = self.home / "unrelated.plist"
        self.action("install", "service_conflict")
        self.assertFalse(self.plist.exists())
        self.assertEqual(self.starts, 0)

    def test_symlinks_and_untrusted_state_do_not_grant_access(self):
        self.baseline()
        self.state.chmod(0o644)
        self.action("install", "unsafe_path")
        self.state.chmod(0o600)
        self.plist.parent.mkdir(parents=True)
        self.plist.symlink_to(self.state)
        self.action("install", "unsafe_path")
        self.plist.unlink()
        self.action("install")
        self.marker.symlink_to(self.state)
        self.action("resume", "unsafe_path")
        self.assertTrue(self.marker.is_symlink())
        self.assertTrue(self.state.is_file())

    def test_bootstrap_failure_is_not_reported_as_loaded(self):
        self.baseline()
        self.bootstrap_error = True
        self.action("install", "bootstrap_failed")
        self.assertFalse(self.action("status")["loaded"])
        self.bootstrap_error = False
        self.assertTrue(self.action("install")["loaded"])

    def test_other_host_timezones_use_beijing_gate_in_child(self):
        with patch.object(schedule.time, "timezone", 0):
            slots = schedule.definition()["StartCalendarInterval"]
            self.assertEqual(slots, [{"Minute": m} for m in range(0, 60, 5)])
