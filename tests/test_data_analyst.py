"""Offline statistics routing with a disposable home, private profile and local Git repo."""

import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from functools import partial
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "roles/data-analyst/scripts/route.py"
# Do not shadow the product manager's separate module named route during discovery.
spec = importlib.util.spec_from_file_location("analyst_route", SCRIPT)
analyst = importlib.util.module_from_spec(spec)
spec.loader.exec_module(analyst)


class AnalystRouting(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.home = Path(sandbox.name).resolve()
        env = patch.dict(
            os.environ,
            {
                "PATH": os.environ["PATH"],
                "HOME": str(self.home),
                "TMPDIR": str(self.home),
                "XDG_CONFIG_HOME": str(self.home / "config"),
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_ALLOW_PROTOCOL": "",
                "GIT_TERMINAL_PROMPT": "0",
                "GIT_CEILING_DIRECTORIES": str(self.home),
            },
            clear=True,
        )
        env.start()
        self.addCleanup(env.stop)
        self.root = self.home / "analyst"
        self.root.mkdir(mode=0o700)
        self.profile = self.root / "profile.json"
        self.guide = self.root / "statistics.md"
        self.guide.write_text("private-guide-marker", encoding="utf-8")
        self.guide.chmod(0o600)
        self.repo = self.home / "demo stats"
        self.repo.mkdir()
        self.git("init", "-q", "--template=", "-b", "statistics")
        self.metric = self.repo / "private-filename-marker"
        self.metric.write_text("initial")
        self.git("add", self.metric.name)
        self.git(
            "-c",
            "user.name=Example",
            "-c",
            "user.email=demo@example.invalid",
            "commit",
            "-qm",
            "private-commit-marker",
        )
        self.head = self.git("rev-parse", "HEAD")
        self.config = {
            "project": "Demo",
            "aliases": ["示例统计", "ListAPP"],
            "market": "domestic",
            "repo": str(self.repo),
            "branch": "statistics",
            "timezone": "Asia/Shanghai",
            "default_environment": "prod",
            "sources": {
                "business": ["prod", "test", "dev"],
                "ops": ["prod", "test", "dev"],
                "prompts": ["prod"],
            },
            "private_note": "private-profile-marker",
        }
        self.save()

    def git(self, *args):
        return subprocess.check_output(
            ["git", "-C", str(self.repo), *args], text=True
        ).strip()

    def save(self, **changes):
        self.profile.write_text(
            json.dumps({**self.config, **changes}), encoding="utf-8"
        )
        self.profile.chmod(0o600)

    def route(self, **options):
        return analyst.route(root=self.root, **options)

    def test_registered_default_aliases_and_exact_environment(self):
        default = self.route()
        self.assertEqual(default, self.route(project="示例统计", market="domestic"))
        self.assertEqual(default, self.route(project="listapp"))
        self.assertEqual(default["project"], "Demo")
        self.assertEqual(default["source"], "business")
        self.assertEqual(default["environment"], "prod")
        self.assertTrue(default["default_used"])
        self.assertEqual(default["timezone"], "Asia/Shanghai")
        self.assertEqual(default["head"], self.head)
        self.assertEqual(default["repo"], str(self.repo))
        self.assertEqual(default["branch"], "statistics")
        self.assertEqual(default["guide"], str(self.guide))
        self.assertFalse(default["tracked_changes"])
        for environment in ("prod", "test", "dev"):
            with self.subTest(environment=environment):
                result = self.route(project="DEMO", environment=environment)
                self.assertEqual(result["environment"], environment)
                self.assertFalse(result["default_used"])
        self.save(default_environment="dev")
        self.assertEqual(self.route()["environment"], "dev")
        self.assertEqual(self.route(environment="test")["environment"], "test")

    def test_cli_rejects_duplicate_environment_without_choosing_last(self):
        args = [str(SCRIPT), "--environment", "test", "--environment=prod"]
        with patch.object(sys, "argv", args), patch.object(analyst, "route") as lookup:
            with (
                redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit) as stopped,
            ):
                analyst.main()
            self.assertEqual(stopped.exception.code, 2)
            lookup.assert_not_called()

    def test_absent_default_requires_explicit_environment(self):
        del self.config["default_environment"]
        self.save()
        with self.assertRaises(ValueError):
            self.route()
        self.assertEqual(self.route(environment="test")["environment"], "test")

    def test_sources_are_authorized_independently_without_fallback(self):
        for source, permitted in (
            ("ops", {"prod", "test", "dev"}),
            ("prompts", {"prod"}),
        ):
            for env in ("prod", "test", "dev"):
                with self.subTest(source=source, environment=env):
                    if env in permitted:
                        row = self.route(source=source, environment=env)
                        self.assertEqual(
                            (row["source"], row["environment"]), (source, env)
                        )
                    else:
                        with self.assertRaises(ValueError):
                            self.route(source=source, environment=env)
        self.assertEqual(self.route(source="ops")["environment"], "prod")
        self.assertEqual(self.route(source="prompts")["environment"], "prod")
        self.save(sources={"business": ["prod"], "ops": ["test", "dev"]})
        with self.assertRaises(ValueError):
            self.route(source="ops")
        self.save(sources={"business": ["prod"], "ops": "prod"})
        for source in ("ops", "prompts"):
            with self.assertRaises(ValueError):
                self.route(source=source, environment="prod")

    def test_unknown_scope_or_unregistered_market_stops_before_git(self):
        with patch.object(analyst, "git") as git:
            for invalid in (
                {"project": "unknown"},
                {"source": "other"},
                {"market": "oversea"},
                {"environment": "staging"},
                {"project": "List"},
                {"environment": ""},
            ):
                with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                    self.route(**invalid)
            self.save(market="oversea")
            with self.assertRaises(ValueError):
                self.route()
            git.assert_not_called()

    def test_permissions_owner_and_symlinks_are_checked_before_use(self):
        for path, unsafe in (
            (self.root, 0o755),
            (self.profile, 0o644),
            (self.guide, 0o640),
        ):
            with self.subTest(path=path):
                original = path.stat().st_mode & 0o777
                path.chmod(unsafe)
                with self.assertRaises(ValueError):
                    self.route()
                path.chmod(original)
                moved = path.rename(self.home / ("moved-" + path.name))
                path.symlink_to(moved, target_is_directory=moved.is_dir())
                with self.assertRaises(ValueError):
                    self.route()
                path.unlink()
                moved.rename(path)
        with (
            patch.object(analyst.os, "getuid", return_value=os.getuid() + 1),
            self.assertRaises(ValueError),
        ):
            self.route()

    def test_wrong_branch_and_directory_leave_repository_untouched(self):
        self.metric.write_text("private-change-marker")
        self.assertTrue(self.route()["tracked_changes"])
        nested = self.repo / "subdirectory"
        nested.mkdir()
        alias = self.home / "linked"
        alias.symlink_to(self.repo, target_is_directory=True)
        for update in (
            {"branch": "wrong"},
            {"repo": "relative"},
            {"repo": str(self.home / "absent")},
            {"repo": str(alias)},
            {"repo": str(nested)},
            {"repo": str(self.metric)},
        ):
            self.save(**update)
            with self.subTest(update=update), self.assertRaises(ValueError):
                self.route()
        self.assertEqual(self.git("branch", "--show-current"), "statistics")
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)
        self.assertEqual(self.metric.read_text(), "private-change-marker")

    def test_cli_prints_only_location_and_never_echoes_private_values_or_errors(self):
        self.metric.write_text("private-change-marker")
        for failure in (False, True):
            self.save(branch="private-branch-marker" if failure else "statistics")
            out, err = io.StringIO(), io.StringIO()
            # Keep the CLI on the artificial profile even if the user's HOME is set.
            bound = partial(analyst.route, root=self.root)
            args = patch.object(sys, "argv", [str(SCRIPT)])
            routing = patch.object(analyst, "route", bound)
            with args, routing, redirect_stdout(out), redirect_stderr(err):
                if failure:
                    with self.assertRaises(SystemExit) as stopped:
                        analyst.main()
                    self.assertEqual(stopped.exception.code, 2)
                else:
                    analyst.main()
            if failure:
                self.assertEqual(out.getvalue(), "")
                self.assertNotIn(str(self.repo), err.getvalue())
            else:
                self.assertEqual(err.getvalue(), "")
                self.assertEqual(json.loads(out.getvalue()), self.route())
            for marker in ("private-", "ListAPP", "Traceback"):
                self.assertNotIn(marker, out.getvalue() + err.getvalue())
