"""Exercise both Agent markets using only temporary Git repositories."""

import json
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "roles/agent-engineer/scripts/route.py"


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


class EngineerRouting(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        home = Path(sandbox.name).resolve()
        env = patch.dict(os.environ, {
            "HOME": str(home), "PATH": os.environ["PATH"], "GIT_ALLOW_PROTOCOL": "",
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
        }, clear=True)
        env.start()
        self.addCleanup(env.stop)
        script = runpy.run_path(str(SCRIPT))
        self.route = script["route"]
        self.root = home / ".local/share/mobile-skills/local/agent-engineer"
        self.root.mkdir(mode=0o700, parents=True)
        self.profile = self.root / "profile.json"
        self.config = {}
        for market in ("domestic", "oversea"):
            target = self.config[market] = {"project": market, "versions": {}}
            for kind in ("agent", "server"):
                repo = home / f"{market} {kind}"
                repo.mkdir()
                git(repo, "init", "-q", "--template=", "-b", "main")
                name = f"{market}-{kind}"
                git(repo, "remote", "add", "origin", f"https://private.invalid/{name}.git")
                entry = target[kind] = {"path": str(repo), "name": name, "remote": "origin"}
                if kind == "agent":
                    (repo / "deploy").mkdir()
                    (repo / "deploy/market").write_text(market)
                else:
                    entry["branch"] = "main"
                git(repo, "add", ".")
                git(repo, "-c", "user.name=Demo", "-c", "user.email=demo@example.invalid",
                    "commit", "--allow-empty", "-qm", "fixture")
        self.cn = home / "domestic agent"
        self.shared = home / "shared development"
        self.global_server = home / "version server"
        git(self.cn, "switch", "-qc", "2.1.8")
        git(self.cn, "worktree", "add", "-q", "-b", "oversea-1.0.0", str(self.shared))
        git(home / "oversea server", "worktree", "add", "-q", "-b", "oversea-1.0.0", str(self.global_server))
        self.config["domestic"]["versions"]["2.1.8"] = {"branch": "2.1.8"}
        self.config["oversea"]["versions"]["1.0.0"] = {
            "source_market": "domestic", "branch": "oversea-1.0.0", "server_branch": "oversea-1.0.0",
        }
        self.save()

    def save(self):
        self.profile.write_text(json.dumps(self.config))
        self.profile.chmod(0o600)

    def cli(self, *args, code=0):
        result = subprocess.run(
            [sys.executable, "-B", str(SCRIPT), *args],
            cwd=self.shared, capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertNotIn("private.invalid", result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        if code == 0:
            return json.loads(result.stdout)
        self.assertEqual(result.stdout, "")

    def test_domestic_and_unchecked_main_preserve_dirty_worktree(self):
        git(self.cn, "-c", "user.name=Demo", "-c", "user.email=demo@example.invalid",
            "commit", "--allow-empty", "-qm", "version only")
        draft = self.cn / "private-draft"
        draft.write_text("keep")
        version = self.route("domestic", "2.1.8", root=self.root)
        self.assertEqual(version["agent"]["worktree"], str(self.cn))
        self.assertTrue(version["agent"]["dirty"])
        self.assertEqual(version["server"]["repo"], self.config["domestic"]["server"]["path"])
        main = self.cli("--market", "domestic", "--main")["agent"]
        self.assertIsNone(main["worktree"])
        self.assertIsNone(main["dirty"])
        self.assertEqual(main["head"], git(self.cn, "rev-parse", "refs/heads/main"))
        self.assertNotEqual(main["head"], version["agent"]["head"])
        self.assertEqual(git(self.cn, "branch", "--show-current"), "2.1.8")
        self.assertEqual(draft.read_text(), "keep")

    def test_oversea_version_and_main_use_their_own_server_branches(self):
        self.assertEqual(self.cli("--list"), {"domestic": ["2.1.8"], "oversea": ["1.0.0"]})
        main = self.cli("--market", "oversea", "--main")
        self.assertFalse(main["shared_development"])
        for key in ("agent", "server"):
            self.assertEqual(main[key]["worktree"], self.config["oversea"][key]["path"])
        dev = self.route("oversea", "1.0.0", root=self.root)
        self.assertTrue(dev["shared_development"])
        self.assertEqual((dev["market"], dev["source_market"]), ("oversea", "domestic"))
        self.assertEqual(dev["agent"]["worktree"], str(self.shared))
        self.assertEqual(dev["server"]["worktree"], str(self.global_server))

    def test_reject_wrong_market_and_unknown_versions(self):
        for market, version in [("unknown", None), ("domestic", "1.0.0"), ("oversea", "2.1.8")]:
            with self.assertRaises(ValueError):
                self.route(market, version, root=self.root)
        for branch in ("2.1.8", None):
            self.config["oversea"]["versions"]["1.0.0"]["branch"] = branch
            self.save()
            self.cli("--market", "oversea", "--version", "1.0.0", code=2)
        self.cli("--market", "domestic", "--market=oversea", "--main", code=2)
        self.cli("--market", "domestic", code=2)

    def test_private_registration_and_marker_must_match(self):
        self.profile.chmod(0o644)
        self.cli("--list", code=2)
        self.config["domestic"]["agent"]["name"] = "wrong-repo"
        self.save()
        self.cli("--market", "domestic", "--main", code=2)
        self.config["domestic"]["agent"]["name"] = "domestic-agent"
        self.save()
        marker = self.shared / "deploy/market"
        marker.write_text("oversea")
        self.cli("--market", "oversea", "--version", "1.0.0", code=2)
        self.assertEqual(marker.read_text(), "oversea")
        self.config["oversea"]["agent"] = self.config["domestic"]["agent"]
        self.save()
        self.cli("--market", "oversea", "--main", code=2)

    def test_an_oversea_worktree_cannot_be_the_domestic_version(self):
        self.config["domestic"]["versions"]["2.1.8"]["branch"] = "oversea-1.0.0"
        self.save()
        self.cli("--market", "domestic", "--version", "2.1.8", code=2)
        self.cli("--market", "domestic", "--version", "2.1.8", "--environment", "dev", code=2)

    def test_shared_host_separates_domestic_databases_and_oversea_targets(self):
        names = self.config["domestic"]["databases"] = {
            "dev": {"mysql": "demo_dev", "postgresql": "demo_state_dev"},
            "test": {"mysql": "demo_test", "postgresql": "demo_state_test"},
        }
        self.save()
        for env, port in [("dev", 8466), ("test", 8465)]:
            target = self.cli("--market", "domestic", "--environment", env)
            self.assertEqual(target["port"], port)
            self.assertEqual(target["config_file"], env + ".env")
            self.assertEqual(target["database_environment"], env)
            self.assertFalse(target["live_verified"])
            for engine in ("mysql", "postgresql"):
                self.assertEqual(target[engine], names[env][engine])
            other = self.cli("--market", "oversea", "--environment", env)
            self.assertEqual(other["database_environment"], "prod")
            self.assertEqual(other["config_file"], "global_" + env + ".env")
            self.assertNotIn("mysql", other)
        for engine in ("mysql", "postgresql"):
            original = names["test"][engine]
            names["test"][engine] = names["dev"][engine]
            self.save()
            self.cli("--market", "domestic", "--environment", "test", code=2)
            names["test"][engine] = original

    def test_production_checks_main_tree_not_version_or_credential_values(self):
        for market in ("domestic", "oversea"):
            repo = Path(self.config[market]["agent"]["path"])
            if market == "domestic":
                git(repo, "switch", "-q", "main")
            dest = repo / "deploy/docker/prod/embedded"
            dest.mkdir(parents=True)
            (repo / "Dockerfile").write_text("FROM scratch AS prod\n")
            (dest / "env.prod").write_text("private-sentinel")
            if market == "domestic":
                (dest / "login-public.pem").write_text("synthetic")
            git(repo, "add", ".")
            git(repo, "-c", "user.name=Demo", "-c", "user.email=demo@example.invalid",
                "commit", "-qm", "synthetic prod")
            if market == "domestic":
                git(repo, "switch", "-q", "2.1.8")
            result = self.cli("--market", market, "--environment", "prod")
            self.assertEqual(result["agent"]["branch"], "main")
            self.assertTrue(result["root_dockerfile_present"])
            self.assertTrue(result["embedded_profile_present"])
            self.assertEqual(result["domestic_key_present"], market == "domestic")
            self.assertNotIn("private-sentinel", json.dumps(result))
            self.assertFalse(result["live_verified"])
