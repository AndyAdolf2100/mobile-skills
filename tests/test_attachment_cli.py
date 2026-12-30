"""Offline CLI tests. No binding lookup, DWS command, or attachment read."""

import io
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "shared"))
from dingtalk_attachments import __main__ as cli


class AttachmentCliTest(unittest.TestCase):
    base = ["--channel", "demo-channel", "--request-id", "demo-request"]
    files = ["--file", "/local/report.html", "--file", "/local/demo.mp4"]

    def setUp(self):
        for name in ("deliver", "status"):
            handle = patch.object(cli, name)
            setattr(self, name, handle.start())
            self.addCleanup(handle.stop)

    def call(self, *args):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            try:
                code = cli.main(list(args))
            except SystemExit as error:
                code = error.code
        for private in ("demo-channel", "demo-request", "/local", "example-secret"):
            self.assertNotIn(private, out.getvalue())
        return code, out.getvalue()

    def test_preflight_by_default_and_explicit_delivery(self):
        for flags, state, expected in [([], "ready", "预检通过"), (["--deliver"], "success", "已确认送达")]:
            self.deliver.return_value = [state] * 2
            code, output = self.call(*self.base, *self.files, *flags)
            self.assertEqual(code, 0)
            self.assertEqual(output.count(expected), 2)
            self.deliver.assert_called_once_with(
                "demo-channel", "demo-request", [Path(x) for x in self.files[1::2]], dry_run=not flags
            )
            self.deliver.reset_mock()
        self.status.assert_not_called()

    def test_status_does_not_deliver(self):
        self.status.return_value = ["success", "unknown", "skipped"]
        code, output = self.call(*self.base, "--status")
        self.assertNotEqual(code, 0)
        self.assertIn("送达待核实", output)
        self.assertIn("未发送", output)
        self.status.assert_called_once_with("demo-channel", "demo-request")
        self.deliver.assert_not_called()

    def test_invalid_combinations_are_rejected(self):
        for extra in [
            [], ["--deliver"], [*self.files, "--status"], ["--deliver", "--status"],
            [*self.files, "--profile", "example-secret"], [*self.files, "--group", "example-secret"],
            [*self.files, "--channel", "other"], [*self.files, "--request-id", "other"],
            [*self.files, "--del"],
        ]:
            self.assertEqual(self.call(*self.base, *extra)[0], 2)
        self.assertEqual(self.call(*self.files)[0], 2)
        self.deliver.assert_not_called()
        self.status.assert_not_called()

    def test_partial_failure_and_uncertain_results(self):
        for result in [["success", "failed"], ["unknown", "skipped"], ["success"], [], ["ready"] * 2]:
            self.deliver.return_value = result
            self.assertNotEqual(self.call(*self.base, *self.files, "--deliver")[0], 0)

    def test_private_exception_details_are_not_printed(self):
        for error in (ValueError, OSError, RuntimeError):
            self.status.side_effect = error("example-secret")
            self.assertNotEqual(self.call(*self.base, "--status")[0], 0)
