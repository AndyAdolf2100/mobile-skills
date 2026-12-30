"""Synthetic DWS responses only. No account configuration or network access."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "shared"))
from dingtalk_attachments import transport as pm_media


TASK = "test+" + "a" * 37 + "/="
GROUP = "cidTest+/=="
KEY = "0123456789abcdef" * 2


def response(data, code=0):
    return subprocess.CompletedProcess([], code, stdout=json.dumps(data).encode())


def accepted():
    return response({
        "sendReceipt": {"contractVersion": "im.message-send-receipt.v1", "openTaskId": TASK},
        "result": {"success": True, "result": {"openTaskId": TASK}},
    })


def receipt(status="SUCCESS", **changes):
    ids = {"openConversationId": GROUP, "openMessageId": "msgTest+/=="}
    return response({
        "contractVersion": "im.message-send-status.v1", "success": True, "openTaskId": TASK,
        "result": {"sendStatus": status, **ids}, "messageRef": ids, **changes,
    })


class MediaTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "测试 文件.html"
        self.path.write_bytes(b"staged")
        self.config = {"dws": "/invalid/dws", "profile": "demo", "group": GROUP}
        self.remember = Mock(return_value=None)
        proc = patch.object(pm_media.subprocess, "run")
        sleep = patch.object(pm_media.time, "sleep")
        self.run = proc.start()
        self.addCleanup(proc.stop)
        self.sleep = sleep.start()
        self.addCleanup(sleep.stop)

    def send(self):
        return pm_media.send(self.config, self.path, KEY, self.remember)

    def test_html_saved_before_polling_until_success(self):
        calls = []

        def dws(args, **kwargs):
            calls.append(args)
            if len(calls) == 1:
                return accepted()
            self.remember.assert_called_once_with(TASK)
            return receipt("SENDING" if len(calls) == 2 else "SUCCESS")

        self.run.side_effect = dws
        self.assertEqual(self.send(), "success")
        base = ["/invalid/dws", "--profile", "demo", "chat"]
        self.assertEqual(calls[0], base + [
            "+messages-send", "--as", "user", "--group", GROUP, "--file", "./测试 文件.html",
            "--idempotency-key", KEY, "--yes", "-f", "json",
        ])
        self.assertEqual(self.run.call_args_list[0].kwargs["cwd"], self.path.parent)
        self.assertEqual(calls[1:], [base + [
            "+messages-query-send-status", "--open-task-id", TASK, "-f", "json",
        ]] * 2)

    def test_video_without_profile(self):
        self.config.pop("profile")
        self.path = self.path.rename(self.path.with_suffix(".mp4"))
        self.run.side_effect = [accepted(), receipt()]
        self.assertEqual(self.send(), "success")
        self.assertIn("./测试 文件.mp4", self.run.call_args_list[0].args[0])
        for call in self.run.call_args_list:
            self.assertNotIn("--profile", call.args[0])

    def test_wrong_task_group_or_unverified_message(self):
        for item in [
            receipt(openTaskId="other"),
            receipt(success=False),
            receipt(messageRef={"openConversationId": "other"}),
            receipt(messageRef={"openMessageId": "other"}),
            receipt(result={"sendStatus": "SUCCESS", "openConversationId": GROUP}),
            receipt(result={"sendStatus": "SUCCESS", "openMessageId": "msg"}),
            receipt(result={"sendStatus": "SUCCESS", "openConversationId": GROUP + "x",
                            "openMessageId": "msg"}),
            receipt(result={"sendStatus": "FAILED", "openConversationId": "other"}),
        ]:
            self.run.return_value = item
            self.assertEqual(pm_media.query(self.config, TASK), "unknown")

    def test_resume_never_sends_and_is_bounded(self):
        self.run.return_value = receipt("PENDING")
        self.assertEqual(pm_media.query(self.config, TASK), "unknown")
        self.assertEqual(self.run.call_count, 3)
        self.assertEqual(self.sleep.call_count, 2)
        for call in self.run.call_args_list:
            self.assertIn("+messages-query-send-status", call.args[0])

    def test_definite_failure(self):
        self.run.side_effect = [accepted(), receipt(result={"sendStatus": "FAILED"}, messageRef=None)]
        self.assertEqual(self.send(), "failed")
        self.remember.assert_called_once_with(TASK)
        self.assertEqual(self.run.call_count, 2)

    def test_send_uncertain_or_invalid_never_retries(self):
        for item in [
            subprocess.TimeoutExpired("private", 120), OSError("private"),
            subprocess.CompletedProcess([], 1, stdout=b"private"),
            response({"other": {"openTaskId": TASK}}),
            response({"sendReceipt": {"openTaskId": "--bad"}}),
            response({"sendReceipt": {"openTaskId": TASK},
                      "result": {"result": {"openTaskId": "other"}}}),
        ]:
            self.run.reset_mock()
            self.run.side_effect = [item]
            self.assertEqual(self.send(), "unknown")
            self.run.assert_called_once()
            self.remember.assert_not_called()

    def test_recorded_task_survives_query_timeout(self):
        self.run.side_effect = [accepted(), subprocess.TimeoutExpired("private", 15)]
        self.assertEqual(self.send(), "unknown")
        self.remember.assert_called_once_with(TASK)
        self.assertEqual(self.run.call_count, 2)

    def test_journal_failure_stops(self):
        self.remember.side_effect = OSError("private")
        self.run.return_value = accepted()
        self.assertEqual(self.send(), "unknown")
        self.run.assert_called_once()

    def test_invalid_inputs_do_not_launch_cli(self):
        self.assertEqual(pm_media.query(self.config, "x\ny"), "unknown")
        self.assertEqual(pm_media.send(self.config, self.path, KEY.upper(), self.remember), "failed")
        self.path = self.path.rename(self.path.with_suffix(".exe"))
        self.assertEqual(self.send(), "failed")
        self.config.pop("group")
        self.assertEqual(self.send(), "failed")
        self.run.assert_not_called()
