"""Synthetic versions and intercepted delivery. The host's state and bindings are never used."""

import fcntl
import importlib.util
import json
import sys
import tempfile
import unittest
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

DIR = Path(__file__).resolve().parents[1] / "shared/latest-version/scripts"
spec = importlib.util.spec_from_file_location("latest_cli", DIR / "latest.py")
app = importlib.util.module_from_spec(spec)
with patch.object(sys, "path", sys.path[:]):
    spec.loader.exec_module(app)


def snapshot(version="2.1.8", baseline="2.1.7"):
    return {
        "baseline": baseline,
        "version": version,
        "url": app.source.BASE
        + f"2026-12-28/version-{baseline}-to-{version}/index.html",
        "groups": {
            "header": {"title": "版本需求", "lines": ["版本需求"], "images": {}},
            "change-1": {
                "title": "预览",
                "lines": ["预览", "展示三张"],
                "images": {"pic": "a"},
            },
            "change-2": {"title": "撤销", "lines": ["支持撤销"], "images": {}},
        },
    }


class Latest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "latest"
        self.old = snapshot()
        self.new = snapshot("2.1.10", "2.1.8")
        self.fetch = self.mock(app.source, "collect", return_value=self.old)
        self.send = self.mock(app.delivery, "send")
        self.mock(app.delivery, "check_binding")

    def mock(self, target, name, **kwargs):
        mocked = patch.object(target, name, **kwargs)
        self.addCleanup(mocked.stop)
        return mocked.start()

    def run_action(self, action, **kw):
        return app.execute(action, root=self.root, **kw)

    def test_initialization_preview_status_and_idempotent_check(self):
        self.assertEqual(self.run_action("check")["version"], "2.1.8")
        self.assertEqual(self.run_action("status")["status"], "not_initialized")
        self.assertFalse(self.root.exists())
        self.run_action("init")
        self.assertEqual(self.run_action("notify")["status"], "unchanged")
        self.fetch.return_value = self.new
        self.assertEqual(self.run_action("init")["version"], "2.1.8")
        event = self.run_action("check")["event"]
        self.assertEqual(event["type"], "version")
        self.assertEqual(event["requirements"], 2)
        self.assertEqual(self.run_action("status")["version"], "2.1.8")
        self.send.assert_not_called()
        delivered = self.run_action("notify")
        self.assertEqual(delivered["event"]["event_id"], event["event_id"])
        self.assertEqual(self.run_action("notify")["status"], "unchanged")
        self.send.assert_called_once()
        title, body = self.send.call_args.args
        self.assertIn("2.1.10", title)
        self.assertIn("2.1.8 → 2.1.10", body)
        self.assertIn(self.new["url"], body)
        self.assertEqual(self.run_action("events")["events"], [delivered["event"]])
        self.assertEqual(self.run_action("events", after=1)["events"], [])
        self.assertEqual((self.root / "state.json").stat().st_mode & 0o777, 0o600)

    def test_same_version_wording_images_add_remove_and_revert(self):
        self.run_action("init")
        doc = deepcopy(self.old)
        doc["groups"]["change-1"]["lines"][-1] = "展示四张"
        doc["groups"]["change-1"]["images"]["pic"] = "b"
        doc["groups"]["change-3"] = doc["groups"].pop("change-2")
        self.fetch.return_value = doc
        first = self.run_action("notify")["event"]
        self.assertEqual(first["type"], "revision")
        self.assertEqual(
            {x["action"] for x in first["changes"]}, {"added", "updated", "removed"}
        )
        self.assertEqual(first["changes"][0]["images_changed"], 1)
        self.assertIn("展示三张 → 展示四张", self.send.call_args.args[1])
        self.fetch.return_value = self.old
        self.run_action("notify")
        self.fetch.return_value = doc
        third = self.run_action("notify")["event"]
        self.assertNotEqual(first["event_id"], third["event_id"])
        self.assertEqual(self.send.call_count, 3)
        doc["groups"]["change-1"]["images"] = {"moved": "b"}
        update = self.run_action("notify")["event"]["changes"][0]
        self.assertFalse(update["text_changed"])
        self.assertGreater(update["images_changed"], 0)

    def test_failed_download_or_regression_never_resets_the_snapshot(self):
        self.run_action("init")
        self.fetch.return_value = snapshot("2.1.6", "2.1.5")
        self.assertEqual(self.run_action("notify")["status"], "check_failed")
        self.fetch.side_effect = OSError("synthetic failure")
        self.assertEqual(self.run_action("notify")["status"], "check_failed")
        self.assertEqual(self.run_action("status")["version"], "2.1.8")
        self.assertNotIn("synthetic failure", (self.root / "state.json").read_text())
        self.send.assert_not_called()

    def test_uncertain_result_blocks_retry_until_reconciled(self):
        self.run_action("init")
        self.fetch.return_value = self.new
        self.send.side_effect = app.delivery.Uncertain()
        pending = self.run_action("notify")
        self.assertEqual(pending["status"], "unverified")
        self.assertEqual(self.run_action("notify"), pending)
        self.send.assert_called_once()
        self.assertEqual(self.run_action("events")["cursor"], 0)
        with self.assertRaises(ValueError):
            self.run_action("confirm-accepted", event_id="wrong")
        self.run_action("confirm-accepted", event_id=pending["pending"]["event_id"])
        self.assertEqual(self.run_action("events")["cursor"], 1)
        self.assertEqual(self.run_action("notify")["status"], "unchanged")
        self.send.assert_called_once()

    def test_explicit_rejection_is_bounded_and_never_advances_the_baseline(self):
        self.run_action("init")
        self.fetch.return_value = self.new
        self.send.side_effect = app.delivery.Rejected()
        for _ in range(5):
            result = self.run_action("notify")
            self.assertEqual(result["version"], "2.1.8")
        self.assertEqual(self.send.call_count, 3)
        self.run_action("confirm-unsent", event_id=result["pending"]["event_id"])
        self.send.side_effect = None
        self.assertEqual(self.run_action("notify")["status"], "accepted")

    def test_schedule_beijing_window_across_midnight(self):
        self.run_action("init")
        self.fetch.reset_mock()
        clock = self.mock(app, "now")
        for day, hour, minute, expected in (
            (1, 7, 59, "outside_window"),
            (1, 8, 0, "unchanged"),
            (1, 22, 0, "unchanged"),
            (1, 23, 55, "accepted"),
            (2, 0, 0, "unchanged"),
            (2, 1, 55, "unchanged"),
            (2, 1, 59, "unchanged"),
            (2, 2, 0, "outside_window"),
            (2, 7, 59, "outside_window"),
            (2, 8, 0, "unchanged"),
        ):
            with self.subTest(day=day, hour=hour, minute=minute):
                clock.return_value = datetime(2026, 1, day, hour, minute, tzinfo=app.BEIJING)
                if expected == "accepted":
                    self.fetch.return_value = self.new
                before = self.fetch.call_count
                self.assertEqual(self.run_action("scheduled")["status"], expected)
                self.assertEqual(self.fetch.call_count - before, int(expected != "outside_window"))
        self.send.assert_called_once()
        self.assertEqual(self.run_action("events")["cursor"], 1)

    def test_schedule_pause_and_overlap(self):
        self.run_action("init")
        self.fetch.return_value = self.new
        clock = self.mock(
            app, "now", return_value=datetime(2026, 1, 1, 2, tzinfo=app.BEIJING)
        )
        self.assertEqual(self.run_action("scheduled")["status"], "outside_window")
        clock.return_value = clock.return_value.replace(hour=8)
        paused = self.root / "paused"
        paused.touch()
        self.assertEqual(self.run_action("scheduled")["status"], "paused")
        paused.unlink()
        with (self.root / "run.lock").open() as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            self.assertEqual(self.run_action("scheduled")["status"], "busy")
        self.send.assert_not_called()
        self.assertEqual(self.run_action("scheduled")["status"], "accepted")
        self.send.assert_called_once()

    def test_crash_after_send_is_not_replayed(self):
        self.run_action("init")
        self.fetch.return_value = self.new
        with (
            patch.object(app, "_accepted", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            self.run_action("notify")
        self.assertEqual(self.run_action("notify")["status"], "unverified")
        self.send.assert_called_once()

    def test_body_is_bounded_and_cannot_supply_mentions_or_links(self):
        self.run_action("init")
        for number in range(1, 100):
            self.new["groups"][f"change-{number}"] = {
                "title": "@someone ［备注］(https://example.invalid) " + "详情" * 80,
                "lines": ["示例"],
                "images": {},
            }
        self.fetch.return_value = self.new
        self.run_action("notify")
        title, body = self.send.call_args.args
        self.assertNotIn("@", body)
        self.assertNotIn("example.invalid", body)
        self.assertIn("另有", body)
        self.assertEqual(body.count("https://"), 1)
        self.assertLessEqual(len((title + body).encode()), 2800)
        self.assertEqual(
            len(
                json.loads((self.root / "events/00000001.json").read_text())["changes"]
            ),
            99,
        )
