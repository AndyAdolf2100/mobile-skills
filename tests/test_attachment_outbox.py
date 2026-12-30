"""Exercise a per-channel attachment journal with no real account or network."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "shared"))
from dingtalk_attachments import outbox


class Outbox(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.cfg = dict(dws="dws", group="team", owner="user", profile="profile")
        self.file = self.home / "产品演示.html"
        self.file.write_bytes(b"<html>demo</html>")
        self.clip = self.home / "demo.mp4"
        self.clip.write_bytes(b"video")
        self.stub(Path, "home", return_value=self.home)
        self.binding = self.stub(outbox.bindings, "load", return_value=self.cfg)
        self.send = self.stub(outbox.transport, "send", side_effect=self.fake)
        self.read = self.stub(outbox.transport, "query", return_value="success")
        self.staged = []

    def stub(self, target, name, **kw):
        mock = patch.object(target, name, **kw)
        self.addCleanup(mock.stop)
        return mock.start()

    def fake(self, config, path, key, remember):
        self.assertNotIn(path, [self.file, self.clip])
        self.assertEqual(path.read_bytes(), (self.home / path.name).read_bytes())
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(len(key), 32)
        self.staged.append(path)
        remember("demo-task")
        return "success"

    def submit(self, **kw):
        return outbox.deliver("product-rd", "owner-task", [self.file, self.clip], **kw)

    def test_no_send_during_preflight_and_no_replay(self):
        self.assertEqual(self.submit(dry_run=True), ["ready", "ready"])
        self.send.assert_not_called()
        self.assertEqual(self.submit(), ["success", "success"])
        self.assertEqual(self.submit(), ["success", "success"])
        self.assertEqual(self.send.call_count, 2)
        self.assertFalse(any(p.exists() for p in self.staged))
        self.assertNotEqual(*[c.args[2] for c in self.send.call_args_list])
        doc, = self.home.rglob("*.json")
        self.assertEqual(doc.stat().st_mode & 0o777, 0o600)
        self.assertNotIn("产品演示", doc.read_text())
        self.assertNotIn("team", doc.read_text())
        self.assertNotIn(str(self.home), doc.read_text())
        self.assertNotIn("<html>", doc.read_text())
        self.assertEqual(len(json.loads(doc.read_text())["files"]), 2)

    def test_unknown_only_checks_receipt(self):
        def interrupted(config, path, key, remember):
            remember("accepted")
            return "unknown"
        self.send.side_effect = interrupted
        self.assertEqual(self.submit(), ["unknown", "skipped"])
        self.assertEqual(outbox.status("product-rd", "owner-task"), ["success", "skipped"])
        self.read.assert_called_once_with(self.cfg, "accepted")
        self.assertEqual(self.submit(), ["success", "skipped"])
        self.send.assert_called_once()

    def test_process_interruption_before_receipt(self):
        self.send.side_effect = RuntimeError("network lost")
        with self.assertRaises(RuntimeError):
            self.submit()
        self.assertEqual(self.submit(), ["unknown", "skipped"])
        self.send.assert_called_once()
        self.read.assert_not_called()

    def test_receipts_bound_to_content_and_group(self):
        self.submit()
        self.file.write_text("new")
        with self.assertRaises(ValueError):
            self.submit()
        self.binding.return_value = dict(self.cfg, group="other")
        with self.assertRaises(ValueError):
            outbox.status("product-rd", "owner-task")
        with self.assertRaises(ValueError):
            self.submit(expected_binding=outbox.fingerprint(self.cfg))
        self.assertEqual(self.send.call_count, 2)
        self.read.assert_not_called()

    def test_cancel_remaining_files_after_first_receipt(self):
        from unittest.mock import Mock
        guard = Mock(side_effect=[True, False])
        self.assertEqual(self.submit(before_send=guard), ["success", "skipped"])
        self.assertEqual(guard.call_count, 2)
        self.assertEqual(self.submit(), ["success", "skipped"])
        self.send.assert_called_once()

    def test_authorization_unavailable_or_ambiguous(self):
        def interrupted():
            raise OSError
        for guard in (interrupted, lambda: None, lambda: 1):
            self.assertEqual(self.submit(before_send=guard), ["skipped", "skipped"])
        self.send.assert_not_called()

    def test_changed_binding_before_second_send(self):
        self.binding.side_effect = [self.cfg, self.cfg, dict(self.cfg, owner="new")]
        self.assertEqual(self.submit(), ["success", "skipped"])
        self.send.assert_called_once()

    def test_unsafe_second_file_blocks_entire_batch(self):
        self.clip.unlink()
        self.clip.symlink_to(self.file)
        with self.assertRaises(ValueError):
            self.submit()
        self.send.assert_not_called()
        with self.assertRaises(ValueError):
            outbox.deliver("pmo", "../../elsewhere", [self.file])

    def test_separate_channels(self):
        self.submit()
        self.assertEqual(outbox.deliver("pmo", "owner-task", [self.file]), ["success"])
        self.assertEqual(self.send.call_count, 3)
