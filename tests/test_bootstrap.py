import json
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "roles/product-manager" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import bootstrap


class BootstrapTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.workspace = self.root / "my workspace"

    def cli(self, *args, code=0):
        proc = subprocess.run(
            [
                sys.executable,
                str(SCRIPTS / "bootstrap.py"),
                "--workspace",
                str(self.workspace),
                *args,
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout)
        return json.loads(proc.stdout)

    def test_check_build_recheck_and_preserve(self):
        self.assertFalse(self.cli("--check", code=1)["ready"])
        self.assertFalse(self.workspace.exists())
        result = self.cli()
        self.assertTrue(result["ready"])
        self.assertIn("git version", result["git"])
        self.assertIn("secret_refs", result["clarify"])
        for name in ("worktrees", "repos", "artifacts"):
            self.assertTrue((self.workspace / name).is_dir())
        private = self.workspace / "private"
        self.assertEqual(stat.S_IMODE(private.stat().st_mode), 0o700)
        example = private / "project.example.json"
        self.assertTrue(all(v is None for v in json.loads(example.read_text()).values()))
        python = self.workspace / ".venv/bin/python"
        prefix = subprocess.check_output(
            [str(python), "-I", "-c", "import sys; print(sys.prefix)"], text=True
        ).strip()
        self.assertEqual(Path(prefix).resolve(), self.workspace / ".venv")
        example.write_text("{}")
        config = private / "project.json"
        data = '{"version":"2.1.8","product":"private-example","channel":"  "}'
        config.write_text(data)
        before = {p: p.stat().st_mtime_ns for p in self.workspace.rglob("*")}
        for args in (("--check",), ()):
            status = self.cli(*args)
            self.assertNotIn("version", status["clarify"])
            self.assertIn("channel", status["clarify"])
            self.assertNotIn("private-example", json.dumps(status))
            self.assertEqual(config.read_text(), data)
            self.assertEqual(example.read_text(), "{}")
            self.assertEqual(before, {p: p.stat().st_mtime_ns for p in self.workspace.rglob("*")})

    def test_refuse_project_directory_or_redirected_private(self):
        (self.root / ".git").mkdir()
        with self.assertRaisesRegex(ValueError, "仓库"):
            bootstrap.bootstrap(self.workspace)
        self.assertFalse(self.workspace.exists())
        (self.root / ".git").rmdir()
        self.workspace.mkdir()
        (self.workspace / "private").symlink_to(self.root)
        with self.assertRaisesRegex(ValueError, "符号链接"):
            bootstrap.bootstrap(self.workspace)
        self.assertFalse((self.root / "project.example.json").exists())

    def test_do_not_modify_existing_insecure_private_or_partial_env(self):
        private = self.workspace / "private"
        private.mkdir(parents=True)
        private.chmod(0o755)
        env = self.workspace / ".venv"
        env.mkdir()
        result = bootstrap.bootstrap(self.workspace)
        self.assertFalse(result["ready"])
        self.assertFalse(any(private.iterdir()))
        self.assertFalse(any(env.iterdir()))
        self.assertEqual(stat.S_IMODE(private.stat().st_mode), 0o755)

    def test_missing_assets_and_old_git_prevent_build(self):
        with (
            patch.object(bootstrap, "ROOT", self.root / "absent"),
            patch.object(subprocess, "check_output", return_value="git version 2.30.0"),
        ):
            result = bootstrap.bootstrap(self.workspace)
        self.assertIn("Git >= 2.31", result["missing"])
        self.assertIn("shared/final-version-comparison/scripts/render_report.py", result["missing"])
        self.assertFalse(self.workspace.exists())

    def test_native_paths_are_verified_separately_and_never_printed(self):
        self.assertEqual(set(self.cli()["native_issues"]), set(bootstrap.NATIVE))
        config = self.workspace / "private/project.json"
        root = self.workspace / "repos/native-only-demo"
        root.mkdir()
        ios = root / "ios"
        android = root / "android"
        ios.mkdir()

        def inspect(other):
            config.write_text(json.dumps({"ios_repo_path": str(ios), "android_repo_path": other}))
            status = self.cli("--check")
            self.assertNotIn("native-only-demo", json.dumps(status))
            return set(status["clarify"]).intersection(bootstrap.NATIVE)

        self.assertEqual(inspect(str(android)), {"android_repo_path"})
        self.assertEqual(inspect("repos/native-only-demo/ios"), set(bootstrap.NATIVE))
        android.symlink_to(ios)
        self.assertEqual(inspect(str(android)), set(bootstrap.NATIVE))
        android.unlink()
        android.mkdir()
        self.assertFalse(inspect("repos/native-only-demo/android"))
