"""All project metadata, receipts and adapters are local fixtures."""

import hashlib
import importlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "roles/product-manager/scripts"
sys.path.insert(0, str(SCRIPTS))
sync = importlib.import_module("sync_prd")
prd = importlib.import_module("prd")
route = importlib.import_module("route")

ADAPTER = """#!/usr/bin/env python3
import fcntl, json, sys
from pathlib import Path
with Path("private/prd.lock").open("a") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
request = json.load(sys.stdin)
with Path("requests").open("a") as log:
    log.write(json.dumps(request) + "\\n")
print(json.dumps({"status": "verified", "revision": request["expected"]}))
"""


class SyncPRD(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.ws = self.home / "demo"
        self.private = self.ws / "private"
        self.private.mkdir(mode=0o700, parents=True)
        self.adapter = self.private / "sync-prd"
        self.requests = self.ws / "requests"
        self.write_adapter(ADAPTER)
        self.file = self.ws / "entries.json"
        self.file.write_text(json.dumps({"entries": [{"number": 1, "title": "A"}]}))
        config = self.private / "project.json"
        config.write_text(
            json.dumps(
                {
                    "project_id": "demo",
                    "version": "2.1.8",
                    "entries": "entries.json",
                    "report_repo": ".",
                }
            )
        )
        config.chmod(0o600)
        self.location = route.locate("demo", "2.1.8", home=self.home)
        self.current = self.location["prd"]["revision"]
        self.previous = hashlib.sha256(b"earlier").hexdigest()
        self.change = {
            "project_id": "demo",
            "version": "2.1.8",
            "base": self.current,
            "updates": [{"number": 1, "title": "A", "set": {"title": "B"}}],
        }

    def write_adapter(self, text):
        self.adapter.write_text(text)
        self.adapter.chmod(0o700)

    def run_sync(self, retry=False):
        return sync.run_sync(
            self.location, previous=self.previous, expected=self.current, retry=retry
        )

    def cli(self, *args):
        return json.loads(
            subprocess.check_output(
                [
                    sys.executable,
                    "-B",
                    str(SCRIPTS / "sync_prd.py"),
                    "--project",
                    "demo",
                    "--version",
                    "2.1.8",
                    *args,
                ],
                env={**os.environ, "PM_HOME": str(self.home)},
            )
        )

    def test_only_real_apply_runs_after_unlock_and_deduplicates(self):
        prd.revise(self.location, self.change)
        prd.revise(self.location, self.change, preview=self.private / "preview", channel="dingtalk")
        with self.assertRaises(ValueError):
            prd.revise(self.location, self.change, apply=True, channel="dingtalk")
        self.assertFalse(self.requests.exists())
        result = prd.revise(self.location, self.change, apply=True)
        self.assertTrue(result["applied"])
        self.assertEqual(result["sync"], {"status": "verified", "revision": result["after"]})
        for args in [(), ("--retry",), ("--previous", self.current, "--expected", result["after"])]:
            self.assertEqual(self.cli(*args), result["sync"])
        self.assertEqual(
            json.loads(self.requests.read_text()),
            {
                "project_id": "demo",
                "version": "2.1.8",
                "previous": self.current,
                "expected": result["after"],
            },
        )

    def test_local_only_skips_sync_and_claim(self):
        result = prd.revise(self.location, self.change, apply=True, local_only=True)
        self.assertEqual(result["sync"]["status"], "local-only")
        self.assertFalse((self.private / "prd-sync").exists())
        self.assertEqual(self.cli("--retry")["status"], "pending")
        self.assertFalse(self.requests.exists())

    def test_direct_edit_missing_adapter_and_explicit_retry(self):
        self.adapter.unlink()
        self.assertEqual(self.cli()["status"], "pending")
        self.assertFalse((self.private / "prd-sync").exists())
        result = self.cli("--previous", self.previous, "--expected", self.current)
        self.assertEqual(result["status"], "unconfigured")
        self.write_adapter(ADAPTER)
        self.assertEqual(self.run_sync(), result)
        self.assertEqual(self.cli("--retry")["status"], "verified")
        self.assertEqual(len(self.requests.read_text().splitlines()), 1)

    def test_untrusted_adapter_never_runs(self):
        elsewhere = self.ws / "other"
        self.adapter.rename(elsewhere)
        self.adapter.symlink_to(elsewhere)
        self.assertEqual(self.run_sync()["status"], "pending")
        self.adapter.unlink()
        self.write_adapter(ADAPTER)
        self.adapter.chmod(0o755)
        self.assertEqual(self.run_sync(retry=True)["status"], "pending")
        self.assertFalse(self.requests.exists())

    def test_stale_revision_never_runs(self):
        self.file.write_bytes(b"new")
        self.assertEqual(self.run_sync()["status"], "pending")
        self.assertFalse(self.requests.exists())

    def test_two_channels_and_changed_handoff_do_not_repeat(self):
        args = ["--previous", self.previous, "--expected", self.current]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.cli(*args), range(2)))
        self.assertEqual([item["status"] for item in results], ["verified", "verified"])
        conflict = self.cli("--previous", "0" * 64, "--expected", self.current)
        self.assertEqual(conflict["status"], "pending")
        self.assertEqual(self.cli(), results[0])
        self.assertEqual(len(self.requests.read_text().splitlines()), 1)

    def test_source_changes_before_receipt_blocks_success(self):
        self.write_adapter(ADAPTER + 'Path("entries.json").write_text("changed")\n')
        self.assertEqual(self.run_sync()["status"], "pending")
        self.assertEqual(self.file.read_text(), "changed")
        self.assertEqual(self.run_sync(retry=True)["status"], "pending")
        self.assertEqual(len(self.requests.read_text().splitlines()), 1)

    def test_verified_revert_starts_a_new_cycle_only_on_explicit_edit(self):
        current = self.file.read_bytes()
        self.assertEqual(self.run_sync()["status"], "verified")
        self.file.write_bytes(b"earlier")
        rollback = sync.run_sync(self.location, previous=self.current, expected=self.previous)
        self.assertEqual(rollback["status"], "verified")
        self.file.write_bytes(current)
        self.assertEqual(self.cli()["status"], "pending")
        self.assertEqual(self.cli("--retry")["status"], "pending")
        self.assertEqual(self.run_sync(retry=True)["status"], "pending")
        wrong = sync.run_sync(self.location, previous="0" * 64, expected=self.current)
        self.assertEqual(wrong["status"], "pending")
        self.assertEqual(len(self.requests.read_text().splitlines()), 2)
        self.assertEqual(self.run_sync()["status"], "verified")
        self.assertEqual(self.run_sync()["status"], "verified")
        requests = [json.loads(line)["expected"] for line in self.requests.read_text().splitlines()]
        self.assertEqual(requests, [self.current, self.previous, self.current])

    def test_uncertain_revert_cannot_reuse_or_republish_a_past_success(self):
        current = self.file.read_bytes()
        self.assertEqual(self.run_sync()["status"], "verified")
        self.file.write_bytes(b"earlier")
        self.write_adapter(ADAPTER + "raise SystemExit(1)\n")
        rollback = sync.run_sync(self.location, previous=self.current, expected=self.previous)
        self.assertEqual(rollback["status"], "pending")
        self.write_adapter(ADAPTER)
        self.file.write_bytes(current)
        self.assertEqual(self.cli()["status"], "pending")
        self.assertEqual(self.run_sync()["status"], "pending")
        self.assertEqual(self.cli("--retry")["status"], "pending")
        self.assertEqual(len(self.requests.read_text().splitlines()), 2)

    def test_unmarked_historical_receipt_is_not_proof_of_delivery(self):
        self.assertEqual(self.run_sync()["status"], "verified")
        (self.private / "prd-sync/latest.json").unlink()
        self.assertEqual(self.run_sync()["status"], "pending")
        self.assertEqual(self.cli("--retry")["status"], "pending")
        self.assertEqual(len(self.requests.read_text().splitlines()), 1)

    def test_unknown_result_no_replay_or_sensitive_output(self):
        self.write_adapter(ADAPTER.replace('request["expected"]', '"private-output"'))
        result = prd.revise(self.location, self.change, apply=True)
        self.assertTrue(result["applied"])
        self.assertEqual(result["sync"]["status"], "pending")
        self.assertNotIn("private-output", json.dumps(result))
        self.assertFalse(self.cli("--retry")["retryable"])
        self.assertEqual(len(self.requests.read_text().splitlines()), 1)

    def test_timeout_records_durable_claim(self):
        with patch.object(
            sync.subprocess, "run", side_effect=subprocess.TimeoutExpired("demo", 900)
        ) as run:
            self.assertFalse(self.run_sync()["retryable"])
            self.assertFalse(self.run_sync(retry=True)["retryable"])
            run.assert_called_once()

    def test_confirmed_safe_failure_only_retries_on_request(self):
        self.write_adapter("#!/bin/sh\nexit 75\n")
        self.assertTrue(self.run_sync()["retryable"])
        self.write_adapter(ADAPTER)
        self.assertTrue(self.run_sync()["retryable"])
        self.assertFalse(self.requests.exists())
        self.assertEqual(self.run_sync(retry=True)["status"], "verified")

    def test_upload_warning_is_separate_from_verified_text_publication(self):
        with patch.object(sync, "check_oss", return_value={"code": "expired"}) as check:
            result = self.run_sync()
            self.assertEqual(result["status"], "verified")
            self.assertEqual(result["credential_code"], "expired")
            self.assertIn("已过期", result["credential_message"])
            self.assertEqual(self.run_sync(), result)
            check.assert_called_once()
        self.assertEqual(len(self.requests.read_text().splitlines()), 1)

    def test_credential_error_is_safe_to_query_but_retry_is_explicit(self):
        self.write_adapter("""#!/bin/sh
echo '{"credential_code":"missing_token"}'
exit 75
""")
        result = self.run_sync()
        self.assertTrue(result["retryable"])
        self.assertEqual(result["status"], "pending")
        self.assertIn("缺少", result["credential_message"])
        self.write_adapter(ADAPTER)
        self.assertEqual(self.cli(), result)
        self.assertFalse(self.requests.exists())
        self.assertEqual(self.run_sync(retry=True)["status"], "verified")

    def test_untrusted_credential_detail_cannot_approve_retry_or_disclose(self):
        self.write_adapter("""#!/bin/sh
echo '{"credential_code":"expired","message":"demo-private"}'
exit 75
""")
        result = self.run_sync()
        self.assertFalse(result["retryable"])
        self.assertNotIn("credential_code", result)
        self.assertNotIn("demo-private", json.dumps(result))
        self.assertNotIn(
            "demo-private", (self.private / "prd-sync" / (self.current + ".json")).read_text()
        )
