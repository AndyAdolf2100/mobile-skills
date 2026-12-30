"""No real inbox, user records, model calls, or delivery."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import run


class ReportAttachments(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.c = dict(owner="owner", bot="bot", group="group", start=1, dws="test", profile="test")
        self.message = dict(senderOpenDingTalkId="owner", openConversationId="group",
                            messageId="base64+/=", atOpenDingTalkIds=["bot"], createTime=100,
                            text="麻烦把 12 月 18 日发过的日报做成附件给群里。")
        self.key = run._request_key(self.message)
        self.outbox = Mock()
        self.outbox.fingerprint.return_value = "bound"
        self.outbox.deliver.return_value = ["success"]
        self.post = Mock(return_value=0)
        self.model = Mock(return_value=dict(action="attachment", target="daily2026-12-18",
                                            authorization=self.message["text"]))
        self.feed = dict(complete=True, messages=[dict(conversationId="group", senderId="owner",
                                                       messageId=self.message["messageId"])])
        self.cli = Mock(side_effect=[self.feed, dict(success=True, result=dict(messages=[self.message]))])
        mocks = patch.multiple(run, VAR=self.root, model=self.model, post=self.post, cli=self.cli,
                               _outbox=Mock(return_value=self.outbox))
        mocks.start()
        self.addCleanup(mocks.stop)
        run.save(self.root / "group.json", self.c)
        self.daily = dict(kind="daily", start="2026-12-18", end="2026-12-18",
                          items=[dict(topic="测试", units=22, text="原始正文", internal="hidden")],
                          plans=["计划"], raw="hidden")
        self.record(self.daily)

    def record(self, data, key="original", status="accepted"):
        run.save(self.root / (key + ".report"), data)
        run.save(self.root / (key + ".receipt"), dict(status=status, code=0))

    def request(self):
        run.revise(self.key, self.message["text"], message=self.message, binding=self.c)

    def status(self):
        return run.read(self.root / (self.key + ".receipt"))["status"]

    def test_authenticated_request_uses_exact_key_binding_and_private_snapshot(self):
        seen = []

        def send(channel, key, paths, expected_binding):
            self.assertEqual((channel, key, expected_binding), ("work-report", self.key, "bound"))
            path, = paths
            self.assertEqual(path.name, "日报-2026-12-18.txt")
            self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertNotIn("提交人", path.read_text())
            self.assertIn("原始正文", path.read_text())
            self.assertNotIn("hidden", path.read_text())
            self.assertEqual(self.status(), "unknown")
            seen.append(path)
            return ["success"]

        self.outbox.deliver.side_effect = send
        run.listen()
        self.request()
        self.assertEqual(self.status(), "accepted")
        self.assertFalse(seen[0].exists())
        self.outbox.deliver.assert_called_once()
        self.outbox.fingerprint.assert_called_once_with(self.c)
        self.assertNotIn("hidden", self.model.call_args.args[0])
        self.post.assert_not_called()

    def test_weekly_body_excludes_picture_links_and_keeps_plans(self):
        self.record(dict(self.daily, kind="weekly", start="2026-12-14",
                         items=[dict(version="2.1.9", text="验证周报")],
                         pictures=[dict(label="hidden", url="https://example.invalid/pic")]), "edit-revision")
        self.message["text"] = "这周修订后的周报，发个附件到这里。"
        self.model.return_value.update(target="weekly2026-12-18", authorization=self.message["text"])
        content = []
        self.outbox.deliver.side_effect = lambda a, b, paths, **kw: content.append(paths[0].read_text()) or ["success"]
        self.request()
        self.assertIn("修订版", content[0])
        self.assertIn("验证周报", content[0])
        self.assertIn("下周计划", content[0])
        self.assertNotIn("https:", content[0])
        self.assertNotIn("hidden", self.model.call_args.args[0])

    def test_unauthorized_requests_never_reach_model(self):
        for change in (dict(senderOpenDingTalkId="other"), dict(openConversationId="other"),
                       dict(atOpenDingTalkIds=[]), dict(atOpenDingTalkIds="bot"), dict(messageAiSendFlag=True)):
            message = dict(self.message, **change)
            self.cli.side_effect = [self.feed, dict(success=True, result=dict(messages=[message]))]
            (self.root / "cursor.json").unlink(missing_ok=True)
            run.listen()
        self.model.assert_not_called()
        self.outbox.deliver.assert_not_called()

    def test_only_direct_complete_text_to_one_bot_can_authorize_attachment(self):
        initial = self.message
        for changed in (dict(atOpenDingTalkIds=["bot", "peer"]), dict(quotedMessage=True),
                        dict(truncated=True), dict(messageType="file"), dict(resourceRefs=[{"type": "file"}])):
            self.message = dict(initial, **changed)
            self.request()
            self.assertEqual(self.status(), "needs_context")
            (self.root / (self.key + ".receipt")).unlink()
        self.outbox.deliver.assert_not_called()

    def test_only_unmodified_authorization_one_key_and_no_extra_action(self):
        original = self.model.return_value
        for change in (dict(authorization="发个附件"), dict(target=["daily2026-12-18"]),
                       dict(target="../../other"), dict(group="other"), dict(items=[]), dict(action="clarify")):
            self.model.return_value = dict(original, **change)
            self.request()
            self.assertEqual(self.status(), "needs_context")
            (self.root / (self.key + ".receipt")).unlink()
        self.model.return_value = original
        run.revise(self.key, self.message["text"])
        self.outbox.deliver.assert_not_called()

    def test_unsafe_unaccepted_usage_and_invalid_reports_excluded(self):
        for data, status in ((self.daily, "unknown"), (self.daily, "rejected"),
                             (dict(self.daily, plans=["secret=hidden"]), "accepted"),
                             (dict(self.daily, kind="usage", text="hidden"), "accepted"),
                             (dict(self.daily, end="../other"), "accepted")):
            self.record(data, status=status)
            self.request()
            self.assertEqual(self.status(), "needs_context")
            self.assertNotIn("hidden", self.model.call_args.args[0])
            (self.root / (self.key + ".receipt")).unlink()
        self.outbox.deliver.assert_not_called()

    def test_timeout_failure_and_noncanonical_receipts_never_resend(self):
        for i, (result, status) in enumerate(((["unknown"], "unknown"), (["failed"], "rejected"),
                                               (["skipped"], "rejected"), (["success", "success"], "unknown"),
                                               (TimeoutError("private"), "unknown"))):
            self.message["messageId"] = f"id-{i}"
            self.key = run._request_key(self.message)
            self.outbox.deliver.side_effect = [result]
            self.request()
            self.request()
            self.assertEqual(self.status(), status)
            self.assertEqual(self.outbox.deliver.call_count, i + 1)
            self.assertNotIn("private", str(self.post.call_args))

    def test_normal_structured_revision_keeps_original(self):
        self.model.return_value = dict(action="revise", target="daily2026-12-18",
                                       items=self.daily["items"], plans=["新计划"])
        self.message["text"] = "修改计划"
        self.request()
        self.assertEqual(self.status(), "accepted")
        self.assertEqual(run.read(self.root / "original.report"), self.daily)
        self.assertIn("新计划", self.post.call_args.args[0])
        self.outbox.deliver.assert_not_called()
