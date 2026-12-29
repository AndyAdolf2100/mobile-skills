"""Route fictional feedback cases from a disposable home, with no database or remote."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "roles/feedbacker/scripts/route.py"
SCOPE = ("--market", "domestic", "--environment", "prod")


def private_file(path, content):
    path.write_text(content, encoding="utf-8")
    path.chmod(0o600)


class FeedbackRouting(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.home = Path(sandbox.name).resolve()
        self.env = {
            "PATH": os.environ["PATH"],
            "HOME": str(self.home),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_ALLOW_PROTOCOL": "",
            "GIT_TERMINAL_PROMPT": "0",
        }
        self.repo = self.home / "user-feedback"
        self.repo.mkdir()
        self.git("init", "-q", "--template=", "-b", "user-feedback")
        self.records = self.repo / "records"
        self.records.mkdir(mode=0o700)
        (self.repo / ".gitignore").write_text("records/\n")
        self.guide = self.repo / "SKILL.md"
        self.guide.write_text("private-guide")
        self.lookup = self.repo / "scripts/lookup_feedback.py"
        self.lookup.parent.mkdir()
        self.lookup.write_text(
            "from pathlib import Path\n(Path.home() / 'private-called').touch()\n"
        )
        self.git("add", ".")
        self.git(
            "-c",
            "user.name=Demo",
            "-c",
            "user.email=demo@example.invalid",
            "commit",
            "-qm",
            "private-message",
        )
        self.root = self.home / ".local/share/mobile-skills/local/feedbacker"
        self.root.mkdir(mode=0o700, parents=True)
        self.profile = self.root / "profile.json"
        self.cfg = {
            "project": "demo",
            "market": "domestic",
            "environment": "prod",
            "repo": str(self.repo),
            "branch": "user-feedback",
            "python": sys.executable,
            "statistics_project": "demo-stats",
            "note": "private-profile",
        }
        self.save()

    def git(self, *args):
        return subprocess.check_output(
            ["git", "-C", str(self.repo), *args], text=True, env=self.env
        ).strip()

    def save(self, **changes):
        private_file(self.profile, json.dumps({**self.cfg, **changes}))

    def register_stats(self):
        stats = self.home / "demo stats"
        self.git("worktree", "add", "-q", "-b", "statistics", str(stats))
        root = self.root.parent / "data-analyst"
        root.mkdir(mode=0o700)
        private_file(root / "statistics.md", "private-instructions")
        cfg = {
            "project": "demo-stats",
            "repo": str(stats),
            "branch": "statistics",
            "market": "domestic",
            "timezone": "Asia/Shanghai",
            "default_environment": "dev",
            "sources": {"business": ["prod"], "ops": ["prod"], "prompts": ["prod"]},
            "note": "private-data",
        }
        profile = root / "profile.json"
        private_file(profile, json.dumps(cfg))
        return profile, cfg

    def cli(self, *args, code=0, scope=SCOPE):
        result = subprocess.run(
            [sys.executable, "-I", "-B", str(SCRIPT), *scope, *args],
            cwd=self.home,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertFalse((self.home / "private-called").exists())
        self.assertNotIn("private-", result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(result.returncode, code, result.stderr)
        if code:
            self.assertEqual(result.stdout, "")
            self.assertNotIn(str(self.home), result.stderr)
            return None
        self.assertEqual(result.stderr, "")
        return json.loads(result.stdout)

    def test_feedback_alone_needs_no_stats_profile_and_preserves_local_notes(self):
        del self.cfg["statistics_project"]
        self.save()
        self.guide.write_text("private-local-draft")
        private_file(self.records / "private-case.html", "private-evidence")
        result = self.cli("--project", "demo")
        self.assertEqual(result["data"], {})
        self.assertEqual(result["head"], self.git("rev-parse", "HEAD"))
        self.assertEqual(result["lookup"], str(self.lookup))
        self.assertEqual(result["records"], str(self.records))
        self.cli("--source", "ops", code=2)
        self.assertEqual(self.guide.read_text(), "private-local-draft")

    def test_requested_sources_share_scope_without_using_the_stats_default(self):
        _, cfg = self.register_stats()
        sources = self.cli(
            "--source", "ops", "--source=business", "--source", "prompts"
        )["data"]
        self.assertEqual(set(sources), set(cfg["sources"]))
        for name, item in sources.items():
            self.assertEqual(item["source"], name)
            self.assertEqual(item["environment"], "prod")
            self.assertFalse(item["default_used"])
            for field in ("project", "market", "timezone", "branch", "repo"):
                self.assertEqual(item[field], cfg[field])
        self.assertEqual(set(self.cli("--source", "ops")["data"]), {"ops"})
        self.cli("--source", "ops", "--source=ops", code=2)

    def test_scope_errors_and_unknown_values_never_echo_input(self):
        for args in (
            (),
            ("--market", "domestic"),
            ("--market", "oversea", "--environment", "prod"),
            ("--market", "domestic", "--environment", "test"),
            (*SCOPE, "--environment=prod"),
            (*SCOPE, "--project", "private-account"),
            (*SCOPE, "--source", "private-source"),
            (*SCOPE, "--feedback-id", "private-id"),
        ):
            with self.subTest(args=args):
                self.cli(*args, scope=(), code=2)

    def test_incomplete_joint_authorization_does_not_return_partial_routes(self):
        profile, cfg = self.register_stats()
        for changes in (
            {"project": "private-other"},
            {"branch": "other"},
            {"market": "oversea"},
            {"timezone": "UTC"},
            {"sources": {"business": ["prod"], "ops": ["test"]}},
        ):
            with self.subTest(changes=changes):
                private_file(profile, json.dumps({**cfg, **changes}))
                self.cli("--source", "business", "--source", "ops", code=2)
        profile.chmod(0o644)
        self.cli("--source", "business", code=2)
        self.assertEqual(self.cli()["data"], {})

    def test_invalid_feedback_registration_fails_closed(self):
        for changes in (
            {"branch": "other"},
            {"market": "oversea"},
            {"environment": "dev"},
            {"repo": str(self.lookup.parent)},
            {"python": str(self.guide)},
            {"python": "~private-missing-user:/bin/python"},
        ):
            with self.subTest(changes=changes):
                self.save(**changes)
                self.cli(code=2)
        private_file(self.profile, "{private-invalid")
        self.cli(code=2)

    def test_private_registration_and_records_permissions_and_symlinks(self):
        for path in (
            self.root,
            self.profile,
            self.records,
            self.lookup,
            self.guide,
            self.repo,
        ):
            with self.subTest(path=path.name):
                if path in (self.root, self.profile, self.records):
                    original = path.stat().st_mode & 0o777
                    path.chmod(original | 0o044)
                    self.cli(code=2)
                    path.chmod(original)
                moved = path.rename(self.home / "private-link")
                path.symlink_to(moved, target_is_directory=moved.is_dir())
                self.cli(code=2)
                path.unlink()
                moved.rename(path)

    def test_changed_or_staged_lookup_cannot_be_used(self):
        self.lookup.write_text("private-change")
        self.cli(code=2)
        self.git("add", "scripts/lookup_feedback.py")
        self.cli(code=2)
        self.assertEqual(self.lookup.read_text(), "private-change")

    def test_records_must_stay_out_of_git(self):
        self.records.rmdir()
        self.assertEqual(self.cli()["records"], str(self.records))
        self.assertFalse(self.records.exists())
        self.records.mkdir(mode=0o700)
        report = self.records / "private-report.html"
        private_file(report, "private-evidence")
        ignore = self.repo / ".gitignore"
        ignore.write_text("records/*.md\n")
        self.cli(code=2)
        ignore.write_text("records/\n")
        self.git("add", "-f", "records/private-report.html")
        self.cli(code=2)
        self.assertEqual(report.read_text(), "private-evidence")
