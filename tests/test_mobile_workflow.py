"""Offline behavior, including missing platform evidence and publication failures."""

import base64
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [
    str(ROOT),
    str(ROOT / "roles/product-manager/scripts"),
    str(ROOT / "shared/final-version-comparison/scripts"),
]
from bootstrap import bootstrap
from inspect_mobile import inspect
from render_report import render
from simulate import DEMO, EVENT, git, manifest, receive, simulate, verify

from install import install


class Workflow(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_install_does_not_replace_project_skill(self):
        directory = self.root / "skills"
        original = directory / "final-version-comparison"
        original.mkdir(parents=True)
        (original / "SKILL.md").write_text("custom")
        added = install(directory)
        self.assertIn("data-analyst", added)
        self.assertIn("agent-engineer", added)
        self.assertIn("feedbacker", added)
        self.assertIn("test-engineer", added)
        for tool in ("mobile-test-cases", "mobile-test-acceptance"):
            self.assertIn(tool, added)
            self.assertEqual((directory / tool).resolve(), ROOT / "shared" / tool)
        self.assertEqual(install(directory), [])
        for name in (
            "product-manager", "data-analyst", "agent-engineer", "feedbacker", "test-engineer",
        ):
            self.assertEqual((directory / name).resolve(), ROOT / "roles" / name)
        self.assertEqual((original / "SKILL.md").read_text(), "custom")

    def test_occupied_skill_path_stops_install_without_writing_other_links(self):
        for name in (
            "data-analyst", "agent-engineer", "feedbacker", "test-engineer",
            "mobile-test-cases", "mobile-test-acceptance",
        ):
            with self.subTest(skill=name):
                directory = self.root / name / "skills"
                occupied = directory / name
                occupied.mkdir(parents=True)
                note = occupied / "local.txt"
                note.write_text("keep")
                with self.assertRaises(ValueError):
                    install(directory)
                self.assertEqual(list(directory.iterdir()), [occupied])
                self.assertEqual(note.read_text(), "keep")

    def test_two_platform_refs_and_dirty_worktree(self):
        bootstrap(self.root)
        conf = {}
        for key, marker, branch in [
            ("ios_repo_path", "List.xcodeproj/project.pbxproj", "dev_2.1.8"),
            ("android_repo_path", "settings.gradle", "release"),
        ]:
            repo = self.root / "repos" / key
            path = repo / marker
            path.parent.mkdir(parents=True)
            path.write_text("initial")
            git(repo, "init", "-q", "-b", branch)
            git(repo, "add", marker)
            git(repo, "commit", "-qm", "start")
            path.write_text("keep")
            conf[key] = str(repo)
        (self.root / "private/project.json").write_text(json.dumps(conf))
        ref = "refs/heads/dev_2.1.8"
        state = inspect(self.root, ref, ref)
        self.assertTrue(state["iOS"]["head_matches"])
        self.assertTrue(state["Android"]["dirty"])
        self.assertIn("issue", state["Android"])
        self.assertNotIn("requested_commit", state["Android"])
        self.assertEqual(path.read_text(), "keep")
        self.assertEqual(git(repo, "branch", "--show-current").strip(), b"release")

    def test_duplicate_unauthorized_and_old_messages(self):
        seen = set()
        for changed in ({"group": "another"}, {"sender": "other"}, {"time": 0}, {"text": " "}):
            self.assertFalse(receive("dingtalk", {**EVENT, **changed}, seen))
        self.assertTrue(receive("dingtalk", EVENT, seen))
        self.assertFalse(receive("dingtalk", EVENT, seen))
        self.assertTrue(receive("wechat", EVENT, seen))

    def test_two_channels_and_offline_images(self):
        for channel in ("dingtalk", "wechat"):
            folder = self.root / channel
            trace = simulate(folder, channel)
            site = folder / "site"
            self.assertEqual(trace["steps"][-1]["会话"], EVENT["group"])
            self.assertEqual(trace["steps"][1]["changed"], ["label"])
            self.assertEqual(trace["steps"][2]["临时文档分支"], "docs/2.1.8")
            source = json.loads((DEMO / "entries.json").read_text())
            for file in ("index.html", "FINAL_COMPARISON_OFFLINE.html", "FINAL_COMPARISON.md"):
                contents = (site / file).read_text()
                self.assertIn(source["title"], contents)
                self.assertIn("1.1 " + source["entries"][0]["points"][0], contents)
            offline = (site / "FINAL_COMPARISON_OFFLINE.html").read_text()
            images = re.findall('src="data:image/svg\\+xml;base64,([^"]+)"', offline)
            self.assertEqual(
                [base64.b64decode(i) for i in images],
                [
                    (DEMO / "assets/before.svg").read_bytes(),
                    (DEMO / "assets/after.svg").read_bytes(),
                ],
            )
            with self.assertRaises(FileExistsError):
                simulate(folder, channel)
        self.assertEqual(manifest(self.root / "dingtalk/site"), manifest(self.root / "wechat/site"))

    def test_reject_mistaken_delivery(self):
        site = self.root / "public"
        render(DEMO / "entries.json", site)
        expected = manifest(site)
        (site / "index.html").write_text("stale")
        with self.assertRaises(ValueError):
            verify(site, expected)

    def test_invalid_inputs_do_not_produce_reports(self):
        source = self.root / "source"
        shutil.copytree(DEMO, source)
        path = source / "entries.json"
        original = path.read_text()
        for invalid in (
            "assets/../private.png",
            "assets/missing.png",
            "https://example.invalid/test.png",
        ):
            path.write_text(original.replace("assets/before.svg", invalid))
            with self.assertRaises((ValueError, FileNotFoundError)):
                render(path, self.root / "output")
        path.write_text(original.replace('"number": 1', '"number": 2'))
        with self.assertRaises(ValueError):
            render(path, self.root / "output")
        self.assertFalse((self.root / "output").exists())

    def test_preview_packages_only_the_demo(self):
        gitlab = ROOT / "roles/product-manager/assets/gitlab"
        render(DEMO / "entries.json", self.root / "public")
        for f in (".gitlab.yml", ".gitlab-ci.yml"):
            shutil.copyfile(gitlab / "preview.yml", self.root / f)
        (self.root / "public/other.txt").write_text("keep private")
        subprocess.run(["bash", str(gitlab / "package.sh")], cwd=self.root, check=True)
        self.assertEqual(
            set(manifest(self.root / "build")),
            {"index.html", "before.svg", "after.svg", "SHA256SUMS"},
        )
