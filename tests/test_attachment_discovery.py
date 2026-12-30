"""A new, synthetic bot can share the owner's existing CLI but never another group."""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "shared"))
from dingtalk_attachments import bindings, check, outbox


class NewBot(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        for obj, key, args in (
            (Path, "home", {"return_value": self.home}),
            (outbox.transport, "send", {"return_value": "success"}),
            (outbox.transport, "query", {"side_effect": AssertionError}),
        ):
            mock = patch.object(obj, key, **args)
            setattr(self, "mock_" + key, mock.start())
            self.addCleanup(mock.stop)
        dws = self.home / "dws"
        dws.touch(mode=0o700)
        self.account = dict(dws=str(dws), profile="fake:user")
        self.info = dict(owner="test-owner", bot="test-robot", group="target-group")
        self.file = self.home / "weekly.txt"
        self.file.write_text("demo")
        self.root = self.home / ".config/dingtalk-bots"
        self.path = self.root / "design/group.json"
        self.origin = self.home / bindings._GROUPS["product-rd"]
        self.put(self.origin, **dict(self.info, group="other-group", **self.account))

    def put(self, path, **fields):
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.write_text(json.dumps(fields))
        path.chmod(0o600)

    def bot(self, **changes):
        self.put(self.path, **dict(self.info, **changes))

    def test_hot_add_and_remove_without_writes_or_restarts(self):
        self.assertNotIn("design", bindings.channels())
        self.bot()
        self.assertIn("design", bindings.channels())
        before = self.path.read_bytes()
        self.assertEqual(bindings.load("design"), dict(self.account, owner="test-owner",
                         group="target-group", channel_bot="test-robot"))
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(check.main(["--channel", "design"]), 0)
        self.assertNotIn("test-owner", output.getvalue())
        self.assertNotIn("fake:user", output.getvalue())
        self.assertEqual(before, self.path.read_bytes())
        self.path.unlink()
        with self.assertRaises(bindings.BindingError):
            bindings.load("design")
        self.mock_send.assert_not_called()

    def test_explicit_account_or_exactly_one_matching_account(self):
        self.put(self.home / bindings._QA, **dict(self.info, **self.account, own="relay"))
        self.bot()
        self.assertEqual(bindings.load("design")["profile"], "fake:user")
        self.put(self.home / bindings._QA, **dict(self.info, **dict(self.account, profile="other")))
        with self.assertRaisesRegex(bindings.BindingError, "唯一"):
            bindings.load("design")
        self.bot(**self.account)
        self.assertEqual(bindings.load("design")["profile"], "fake:user")

    def test_wrong_owner_or_incomplete_binding_cannot_inherit(self):
        for change in [dict(owner="unknown"), dict(channel="other"), dict(bot="test-owner"),
                       dict(dws=self.account["dws"]), dict(profile="other"), dict(enabled=False),
                       dict(attachments=False), dict(group=""), dict(bot=None), dict(send_as="bot")]:
            self.bot(**change)
            with self.assertRaises(bindings.BindingError):
                bindings.load("design")
        self.bot(group="")
        with redirect_stdout(io.StringIO()) as log:
            self.assertEqual(check.main(["--channel", "design"]), 1)
        self.assertIn("group", log.getvalue())
        self.assertNotIn("test-owner", log.getvalue())

    def test_builtin_binding_cannot_be_overridden(self):
        self.put(self.root / "product-rd/group.json", **self.info, **self.account)
        self.assertEqual(bindings.load("product-rd")["group"], "other-group")
        self.origin.unlink()
        with self.assertRaises(bindings.BindingError):
            bindings.load("product-rd")

    def test_invalid_paths_and_permissions(self):
        self.bot()
        (self.root / "alias").symlink_to(self.path.parent)
        for name in ("alias", "../design", "design/.", "design\n", "Design", "a" * 50):
            with self.assertRaises(bindings.BindingError):
                bindings.load(name)
        self.path.chmod(0o644)
        with self.assertRaises(bindings.BindingError):
            bindings.load("design")

    def test_request_binds_sender_group_and_robot_until_delivery(self):
        self.bot()
        for key in self.info:
            with self.assertRaises(ValueError):
                outbox.receiver_binding("design", **dict(self.info, **{key: "different"}))
        pin = outbox.receiver_binding("design", **self.info)
        for change in (dict(group="new"), dict(bot="new"), dict(profile="new", dws=self.account["dws"])):
            self.bot(**change)
            with self.assertRaises(ValueError):
                outbox.deliver("design", "item", [self.file], expected_binding=pin)
        self.mock_send.assert_not_called()
        self.bot()
        for _ in range(2):
            self.assertEqual(outbox.deliver("design", "item", [self.file],
                                            expected_binding=pin), ["success"])
        self.mock_send.assert_called_once()
        self.assertEqual(self.mock_send.call_args.args[0]["group"], "target-group")
        self.bot(bot="new")
        with self.assertRaises(ValueError):
            outbox.status("design", "item")
