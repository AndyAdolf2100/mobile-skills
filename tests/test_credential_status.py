"""Only a temporary local checker runs. No upload, account or network is required."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "roles/product-manager/scripts"
sys.path.insert(0, str(SCRIPTS))
import bootstrap
import credential_status as status


class Credentials(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        env = patch.dict(os.environ, HOME=str(self.home), DEMO_SECRET="demo-private")
        env.start()
        self.addCleanup(env.stop)
        self.ws = self.home / "sample"
        self.private = self.ws / "private"
        self.private.mkdir(parents=True, mode=0o700)
        self.config = self.private / "oss-check.json"
        self.tool = self.home / status.CHECKER
        self.tool.parent.mkdir(parents=True)
        for parent in list(self.tool.parents)[:3]:
            parent.chmod(0o700)

    def configure(self, env="dev"):
        self.config.write_text(json.dumps({"environment": env}))
        self.config.chmod(0o600)

    def checker(self, script):
        self.tool.write_text(script)
        self.tool.chmod(0o700)

    def test_environment_check_distinguishes_local_ready_and_remote_unknown(self):
        self.configure()
        self.checker(
            "import os,sys\nassert sys.argv[1:]==['dev']\n"
            "assert 'DEMO_SECRET' not in os.environ\nprint('expired')"
        )
        before = {p: p.stat().st_mtime_ns for p in self.home.rglob("*")}
        data = bootstrap.bootstrap(self.ws, check=True)
        self.assertEqual(data["oss_credentials"]["code"], "expired")
        self.assertIn("已过期", data["oss_credentials"]["message"])
        self.assertIn("oss-upload-token", data["oss_credentials"]["message"])
        self.assertEqual(before, {p: p.stat().st_mtime_ns for p in self.home.rglob("*")})
        self.configure("test")
        self.checker("import sys\nassert sys.argv[1:]==['test']\nprint('fallback')")
        self.assertIn("未登录", status.check_oss(self.ws)["message"])
        self.checker("print('ok')")
        self.assertIn("尚未验证", status.check_oss(self.ws)["message"])

    def test_missing_controls_bad_targets_and_links_never_launch(self):
        with patch.object(status.subprocess, "run") as run:
            self.assertEqual(status.check_oss(self.ws)["code"], "unconfigured")
            self.configure("demo-private")
            self.assertEqual(status.check_oss(self.ws)["code"], "wrong_env")
            self.configure()
            self.assertEqual(status.check_oss(self.ws)["code"], "unavailable")
            self.checker("print('ok')")
            self.tool.chmod(0o777)
            self.assertEqual(status.check_oss(self.ws)["code"], "permissions")
            self.tool.unlink()
            self.tool.symlink_to(self.config)
            self.assertEqual(status.check_oss(self.ws)["code"], "permissions")
            self.config.chmod(0o644)
            self.assertEqual(status.check_oss(self.ws)["code"], "permissions")
            run.assert_not_called()

    def test_cli_rejects_extra_output_and_suppresses_all_private_text(self):
        self.configure()
        for text in ("print('expired\\ndemo-private')", "raise ValueError('demo-private')"):
            self.checker(text)
            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS / "credential_status.py"),
                    "--workspace",
                    str(self.ws),
                ],
                capture_output=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(json.loads(proc.stdout)["code"], "unavailable")
            self.assertNotIn(b"demo-private", proc.stdout + proc.stderr)
            self.assertNotIn(str(self.home).encode(), proc.stdout + proc.stderr)
        for bad in (None, [], "demo-private", "missing_env\nsecret"):
            self.assertEqual(status.credential_message(bad), "")
        with patch.object(
            status.subprocess, "run", side_effect=subprocess.TimeoutExpired("demo-private", 5)
        ):
            self.assertEqual(status.check_oss(self.ws)["code"], "unavailable")

    def test_every_issue_has_a_local_next_step_and_new_image_impact(self):
        for code in status.ISSUES:
            message = status.credential_message(code)
            self.assertIn("本机", message)
            self.assertIn("图片", message)
            self.assertLess(len(message), 200)
