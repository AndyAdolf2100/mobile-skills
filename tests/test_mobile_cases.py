"""Offline mobile QA rehearsal. All builds, evidence and device labels are fictional."""

import base64
import hashlib
import io
import json
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
ROUTE = ROOT / "roles/test-engineer/scripts/route.py"
PLAN = ROOT / "shared/mobile-test-cases/scripts/plan.py"
CHECK = ROOT / "shared/mobile-test-acceptance/scripts/check.py"
CASE = {
    "id": "A01",
    "group": 1,
    "priority": "P0",
    "title": "打开示例",
    "pre": "空白页",
    "steps": "点按钮",
    "function": "进入下一页",
    "ui": "标题居中",
    "source": "app/Example.kt:2",
}
# Two distinct one-pixel fixtures stand in for design and device captures.
PNG = [
    base64.b64decode(s)
    for s in (
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=",
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR4nGP4/x8AAwAB//wl3FEAAAAASUVORK5CYII=",
    )
]


def save(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    path.chmod(0o600)
    return path


class Sandbox(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.env = {
            "HOME": str(self.home),
            "PATH": os.environ["PATH"],
            "PM_HOME": str(self.home / "projects"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_ALLOW_PROTOCOL": "",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_AUTHOR_NAME": "Demo",
            "GIT_AUTHOR_EMAIL": "demo@example.invalid",
            "GIT_COMMITTER_NAME": "Demo",
            "GIT_COMMITTER_EMAIL": "demo@example.invalid",
        }

    def cli(self, script, *args, code=0):
        # Exercise the real entry points without spawning an interpreter for every invalid fixture.
        stdout, stderr = io.StringIO(), io.StringIO()
        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, self.env, clear=True))
            stack.enter_context(patch.object(sys, "argv", [str(script), *map(str, args)]))
            stack.enter_context(redirect_stdout(stdout))
            stack.enter_context(redirect_stderr(stderr))
            actual = 0
            try:
                runpy.run_path(str(script), run_name="__main__")
            except SystemExit as exc:
                actual = exc.code
        out, err = stdout.getvalue(), stderr.getvalue()
        self.assertNotIn("private-marker", out + err)
        self.assertEqual(actual, code, err or out)
        if code == 2:
            self.assertEqual(out, "")
        return out

    def repository(self, name, files):
        folder = self.home / name
        folder.mkdir(parents=True)
        for path, content in files.items():
            file = folder / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(content)

        def git(*args):
            return subprocess.check_output(
                ["git", "-C", str(folder), *args], env=self.env, text=True
            ).strip()

        git("init", "-q", "--template=", "-b", "release")
        git("add", ".")
        git("commit", "-qm", name, "--allow-empty")
        return folder, git("rev-parse", "HEAD")


class TestRouting(Sandbox):
    def test_match_only_registered_market_version_and_native_commits(self):
        profile = self.home / ".local/share/mobile-skills/local/test-engineer/profile.json"
        registry = {}
        expected = {}
        for market in ("domestic", "oversea"):
            ws = "projects/" + market + "/"
            tester, _ = self.repository(ws + "tester", {})
            report, _ = self.repository(ws + "report", {"index.html": market, "entries.json": "{}"})
            refs = {p: self.repository(ws + p, {})[1] for p in ("ios", "android")}
            project = "demo-" + market
            cfg = {
                "project_id": project,
                "version": "2.0.1",
                "baseline": "2.0.0",
                "refs": refs,
                "ios_repo_path": "ios",
                "android_repo_path": "android",
                "report_repo": "report",
                "source_branch": "release",
                "publish_branch": "release",
                "entries": "entries.json",
                "public_page": "index.html",
            }
            save(self.home / ws / "private/project.json", cfg)
            registry[market] = {
                "project": project,
                "repo": str(tester),
                "branch": "release",
                "note": "private-marker",
            }
            expected[market] = (tester, report, refs)
        save(profile, registry)

        def route(market="domestic", version="2.0.1", project="demo-domestic", code=0):
            return self.cli(
                ROUTE,
                "--market",
                market,
                "--version",
                version,
                "--project",
                project,
                code=code,
            )

        for market, (tester, report, refs) in expected.items():
            data = json.loads(route(market, project="demo-" + market))
            self.assertEqual(data["tester"], str(tester))
            self.assertEqual(data["prd"], str(report / "index.html"))
            self.assertEqual({k: v["commit"] for k, v in data["native"].items()}, refs)
        route("oversea", code=2)
        route(version="2.0.2", code=2)
        tester, report, _ = expected["domestic"]
        for other in (report, report.parent / "ios", report.parent / "android"):
            registry["domestic"]["repo"] = str(other)
            save(profile, registry)
            route(code=2)
        registry["domestic"]["repo"] = str(tester)
        save(profile, registry)
        profile.chmod(0o644)
        route(code=2)
        save(profile, registry)
        (expected["domestic"][1] / "index.html").unlink()
        route(code=2)
        registry["domestic"]["project"] = "demo-oversea"
        save(profile, registry)
        route("oversea", project="demo-oversea", code=2)


class TestCases(Sandbox):
    def setUp(self):
        super().setUp()
        self.repo, commit = self.repository(
            "native",
            {
                "app/Example.kt": "package demo\nfun open() {}\n\n",
                "other/Example.kt": "another file\n",
            },
        )
        (self.repo / "app/Example.kt").write_text("private-marker\n")
        self.data = {
            "market": "domestic",
            "platform": "android",
            "version": "2.0.1",
            "commit": commit,
            "groups": [1],
            "cases": [CASE],
        }
        self.path = save(self.home / "domestic/2.0.1/android/cases.json", self.data)
        self.plan = self.home / "plan.json"
        self.cli(PLAN, self.path, "--repo", self.repo, "--output", self.plan)
        self.baseline = json.loads(self.plan.read_text())

    def test_plan_pins_source_and_separates_visual_and_functional_expectations(self):
        self.assertEqual(
            [(item["id"], item["expected"]) for item in self.baseline["items"]],
            [("F-A01", CASE["function"]), ("UI-A01", CASE["ui"])],
        )
        self.assertEqual((self.repo / "app/Example.kt").read_text(), "private-marker\n")
        self.cli(PLAN, self.path, "--repo", self.repo, "--output", self.plan, code=2)
        self.assertEqual(json.loads(self.plan.read_text()), self.baseline)

    def test_plan_rejects_incomplete_groups_duplicates_and_invalid_source_lines(self):
        for change in (
            {"groups": [1, 2]},
            {"groups": [1, 1]},
            {"groups": [True]},
            {"cases": []},
            {"cases": [CASE, dict(CASE, title="另一条")]},
            {"cases": [CASE, dict(CASE, id="A02")]},
            {"cases": [dict(CASE, ui=CASE["function"])]},
            {"cases": [dict(CASE, pre=" ")]},
            *(
                {"cases": [dict(CASE, source=s)]}
                for s in (
                    "Example.kt:1",
                    "app/Example.kt:3",
                    "app/Example.kt:4",
                    "missing.kt:1",
                )
            ),
        ):
            with self.subTest(change=change):
                save(self.path, dict(self.data, **change))
                self.cli(PLAN, self.path, "--repo", self.repo, code=2)

    def evidence(self, name, value):
        (self.home / name).write_bytes(value)
        return {"path": name, "sha256": hashlib.sha256(value).hexdigest()}

    def sample(self):
        log = self.evidence("events.txt", b"fake click")
        shots = [self.evidence(f"demo-{i}.png", value) for i, value in enumerate(PNG)]
        self.fn = {"id": "F-A01", "status": "通过", "actual": "模拟事件已记录", "evidence": [log]}
        self.ui = {
            "id": "UI-A01",
            "status": "通过",
            "actual": "模拟标题居中",
            "design": "示例节点 1",
            "evidence": shots,
        }
        return dict(
            self.baseline,
            deviceType="真机",
            build="fixture",
            device="virtual test",
            os="Android mock",
            time="2026-01-02T12:00:00+08:00",
            run="synthetic",
            results=[self.fn, self.ui],
        )

    def check(self, payload, code=0, cases=None):
        out = self.cli(CHECK, cases or self.path, save(self.home / "run.json", payload), code=code)
        if code != 2:
            data = json.loads(out)
            self.assertEqual(data["complete"], code == 0)
            return data["counts"]
        return None

    def test_market_version_platform_and_revision_are_not_interchangeable(self):
        sample = self.sample()
        for alt in (
            "oversea/2.0.1/android",
            "domestic/2.0.2/android",
            "domestic/2.0.1/ios",
        ):
            with self.subTest(alt=alt):
                cases = save(self.home / alt / "cases.json", self.data)
                self.cli(PLAN, cases, "--repo", self.repo, code=2)
                self.check(sample, 2, cases)
        for field, value in (
            ("market", "oversea"),
            ("version", "2.0.2"),
            ("platform", "ios"),
            ("commit", "a" * 40),
            ("revision", "b" * 64),
        ):
            with self.subTest(field=field):
                self.check(dict(sample, **{field: value}), 2)
        save(self.path, dict(self.data, cases=[dict(CASE, steps="操作变更")]))
        self.check(sample, 2)

    def test_missing_simulated_blocked_and_failed_results_never_complete(self):
        sample = self.sample()
        self.assertEqual(self.check(sample), {"function": {"通过": 1}, "ui": {"通过": 1}})
        self.check(dict(sample, deviceType="模拟器"), 1)
        self.check(dict(sample, time="2026-01-02T04:00:00Z"))
        self.check(dict(sample, time="2026-01-02 12:00"), 2)
        self.check(dict(sample, time="2026-02-30T12:00:00+08:00"), 2)
        counts = self.check(dict(sample, results=[self.fn]), 1)
        self.assertEqual(counts["ui"], {"待测": 1})
        for status in ("待测", "阻塞", "失败"):
            item = dict(self.ui, status=status, issue="示例缺陷")
            self.assertEqual(self.check(dict(sample, results=[self.fn, item]), 1)["ui"], {status: 1})
        self.check(dict(sample, results=[self.fn, self.ui, self.fn]), 2)
        self.check(dict(sample, results=[self.fn, dict(self.ui, id="UI-A02")]), 2)

    def test_each_omitted_catalogue_item_prevents_signoff(self):
        # In-memory synthetic records exercise the gate. No test data is published.
        assess = runpy.run_path(str(CHECK))["assess"]
        plan = runpy.run_path(str(PLAN))["plan"]
        fixture = self.sample()
        for path in (ROOT / "test-cases").rglob("cases.json"):
            cases = json.loads(path.read_text(encoding="utf-8"))
            baseline = plan(cases)
            results = [dict(self.ui if item["kind"] == "ui" else self.fn, id=item["id"])
                       for item in baseline["items"]]
            sample = dict(fixture, **baseline, results=results)
            self.assertTrue(assess(cases, sample, self.home)["complete"])
            for index, item in enumerate(baseline["items"]):
                with self.subTest(path=path, missing=item["id"]):
                    partial = dict(sample, results=results[:index]+results[index+1:])
                    report = assess(cases, partial, self.home)
                    self.assertFalse(report["complete"])
                    self.assertEqual(report["counts"][item["kind"]]["待测"], 1)

    def test_results_require_distinct_readable_evidence_and_design(self):
        sample = self.sample()
        a, b = self.ui["evidence"]
        (self.home / "link.png").symlink_to(self.home / b["path"])
        fake = self.evidence("not-image.png", b"private-marker")
        for delta in (
            {"actual": " "},
            {"design": ""},
            {"status": "失败", "issue": ""},
            {"evidence": []},
            {"evidence": [a]},
            {"evidence": [a, a]},
            {"evidence": [a, fake]},
            {"evidence": [a, dict(b, sha256="0" * 64)]},
            {"evidence": [a, dict(b, path="link.png")]},
            {"evidence": [a, dict(b, path=str(self.home / b["path"]))]},
        ):
            with self.subTest(delta=delta):
                self.check(dict(sample, results=[self.fn, dict(self.ui, **delta)]), 2)
        self.check(dict(sample, results=[dict(self.fn, evidence=[]), self.ui]), 2)
