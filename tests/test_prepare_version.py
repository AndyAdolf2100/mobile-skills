import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "roles/product-manager" / "scripts"
sys.path.insert(0, str(SCRIPTS))
from prepare_version import prepare


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


class PrepareVersionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(
            HOME=str(root),
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_AUTHOR_NAME="Demo",
            GIT_AUTHOR_EMAIL="demo@example.invalid",
            GIT_COMMITTER_NAME="Demo",
            GIT_COMMITTER_EMAIL="demo@example.invalid",
        )
        ctx = patch.dict(os.environ, env, clear=True)
        ctx.start()
        self.addCleanup(ctx.stop)
        self.repo = root / "source"
        self.target = root / "version docs"
        self.repo.mkdir()
        self.base = "refs/heads/report"
        self.branch = "docs/2.1.8"
        git(self.repo, "init", "-q", "-b", "report")
        (self.repo / "doc").write_text("baseline")
        git(self.repo, "add", "doc")
        git(self.repo, "commit", "-qm", "baseline")
        self.oid = git(self.repo, "rev-parse", "HEAD")

    def run_prepare(self):
        return prepare(self.repo, self.base, self.branch, self.target)

    def test_cli_and_repeat_keep_original_and_existing_work(self):
        (self.repo / "doc").write_text("my edits")
        reply = json.loads(
            subprocess.check_output(
                [
                    sys.executable,
                    str(SCRIPTS / "prepare_version.py"),
                    "--repo",
                    str(self.repo),
                    "--worktree",
                    str(self.target),
                    "--base",
                    self.base,
                    "--branch",
                    self.branch,
                ]
            )
        )
        self.assertEqual(
            reply,
            {
                "base_commit": self.oid,
                "head_commit": self.oid,
                "branch": self.branch,
                "worktree": str(self.target),
                "created": True,
            },
        )
        self.assertEqual((self.target / "doc").read_text(), "baseline")
        git(self.target, "commit", "--allow-empty", "-qm", "next")
        result = self.run_prepare()
        self.assertFalse(result["created"])
        self.assertEqual(result["head_commit"], git(self.target, "rev-parse", "HEAD"))
        self.assertEqual(git(self.repo, "branch", "--show-current"), "report")
        self.assertEqual((self.repo / "doc").read_text(), "my edits")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.oid)

    def test_local_branch_tag_commit_and_tracking_ref(self):
        git(self.repo, "branch", self.branch)
        git(self.repo, "tag", "-a", "v2.1.7", "-m", "baseline")
        git(self.repo, "update-ref", "refs/remotes/origin/report", self.oid)
        for base in ("refs/tags/v2.1.7", self.oid, "refs/remotes/origin/report"):
            self.base = base
            self.assertEqual(self.run_prepare()["base_commit"], self.oid)

    def test_reject_revisions_and_control_characters(self):
        for base in ("report", self.oid[:7], "HEAD", "refs/heads/report~0", self.base + "\n"):
            with self.assertRaises(ValueError):
                prepare(self.repo, base, self.branch, self.target)
        for branch in ("-B", "docs/2.1.8\r", "refs/heads/release", "docs/../test"):
            with self.assertRaises(ValueError):
                prepare(self.repo, self.base, branch, self.target)
        self.assertFalse(self.target.exists())

    def test_reject_dirty_worktree_and_occupied_branch(self):
        self.run_prepare()
        (self.target / "note").write_text("unfinished")
        with self.assertRaisesRegex(ValueError, "未提交"):
            self.run_prepare()
        git(self.target, "add", "note")
        with self.assertRaisesRegex(ValueError, "未提交"):
            self.run_prepare()
        self.assertEqual((self.target / "note").read_text(), "unfinished")
        with self.assertRaisesRegex(ValueError, "占用"):
            prepare(self.repo, self.base, self.branch, self.target.parent / "other")
        with self.assertRaisesRegex(ValueError, "占用"):
            prepare(self.repo, self.base, "other", self.target)

    def test_reject_unmanaged_and_nested_directories(self):
        self.target.mkdir()
        (self.target / "keep").touch()
        with self.assertRaisesRegex(ValueError, "占用"):
            self.run_prepare()
        self.assertTrue((self.target / "keep").exists())
        with self.assertRaisesRegex(ValueError, "独立"):
            prepare(self.repo, self.base, self.branch, self.repo / "nested")

    def test_reject_tracking_branch_without_local_branch(self):
        git(self.repo, "update-ref", "refs/remotes/origin/" + self.branch, self.oid)
        with self.assertRaisesRegex(ValueError, "远端"):
            self.run_prepare()
        self.assertFalse(self.target.exists())
        self.assertEqual(git(self.repo, "branch", "--list", self.branch), "")

    def test_reject_updated_base_without_moving_target(self):
        self.run_prepare()
        git(self.repo, "commit", "--allow-empty", "-qm", "updated")
        with self.assertRaisesRegex(ValueError, "基线"):
            self.run_prepare()
        self.assertEqual(git(self.target, "rev-parse", "HEAD"), self.oid)

    def test_reject_newer_tracking_branch_and_locked_target(self):
        self.run_prepare()
        git(self.repo, "worktree", "lock", str(self.target))
        with self.assertRaisesRegex(ValueError, "锁定"):
            self.run_prepare()
        git(self.repo, "worktree", "unlock", str(self.target))
        tree = git(self.repo, "rev-parse", "HEAD^{tree}")
        newer = git(self.repo, "commit-tree", tree, "-p", self.oid, "-m", "newer")
        git(self.repo, "update-ref", "refs/remotes/origin/" + self.branch, newer)
        with self.assertRaisesRegex(ValueError, "远端"):
            self.run_prepare()
        self.assertEqual(git(self.target, "rev-parse", "HEAD"), self.oid)

    def test_reject_unrelated_history(self):
        tree = git(self.repo, "rev-parse", "HEAD^{tree}")
        unrelated = git(self.repo, "commit-tree", tree, "-m", "unrelated")
        git(self.repo, "branch", self.branch, unrelated)
        with self.assertRaisesRegex(ValueError, "共同提交"):
            self.run_prepare()
        self.assertFalse(self.target.exists())
