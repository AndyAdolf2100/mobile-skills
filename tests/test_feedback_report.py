"""Exercise the standalone feedback report using only synthetic evidence."""

import base64
import json
import os
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROLE = Path(__file__).resolve().parents[1] / "roles/feedbacker"
render = runpy.run_path(str(ROLE / "scripts/report.py"))["render"]
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)
CASE = {
    "scope": "合成演示",
    "heading": "检查记录",
    "summary": "已核对",
    "source": "离线示例",
}
ITEM = {
    "state": "ok",
    "title": "上传结果",
    "evidence": "已入柜",
    "next": "仅覆盖此任务",
}
TURN = {"user": "是否上传成功", "reply": "已完成"}


class FeedbackReport(unittest.TestCase):
    def test_verdict_precedence_and_no_spurious_timeline(self):
        for states, verdict in (
            (["ok"], "已核范围内未发现异常"),
            (["open", "ok"], "证据不足，仍需核实"),
            (["open", "issue", "ok"], "存在异常"),
        ):
            with self.subTest(states=states):
                page = render(dict(CASE, checks=[dict(ITEM, state=s) for s in states]))
                self.assertIn(f'class="verdict">{verdict}<', page)
                self.assertEqual(page.count("<article "), len(states))
                self.assertNotIn("#timeline", page)
                self.assertNotIn('id="turn-', page)

    def test_evidence_and_turns_link_both_ways_and_escape_user_text(self):
        attack = "</title><script>demo()</script><img src=x>"
        page = render(
            dict(
                CASE,
                heading=attack,
                source=attack,
                checks=[
                    dict(ITEM, state="issue", title=attack, rounds=[2]),
                    dict(ITEM, state="open", evidence=attack, rounds=[1, 2]),
                ],
                turns=[TURN, dict(TURN, user=attack, reply=attack)],
            )
        )
        self.assertIn("&lt;script&gt;demo()&lt;/script&gt;", page)
        self.assertNotIn("<script>", page)
        self.assertNotIn("<img ", page)
        for anchor in re.findall(r'href="#([^"]+)"', page):
            self.assertEqual(page.count(f'id="{anchor}"'), 1)
        self.assertIn('href="#timeline"', page)
        self.assertEqual(page.count('href="#turn-2"'), 2)
        first, second = page.split('id="turn-1"')[1].split('id="turn-2"')
        self.assertNotIn('href="#item-1"', first)
        self.assertIn('href="#item-2"', first)
        self.assertIn('href="#item-1"', second)
        self.assertIn('href="#item-2"', second)

    def test_reject_missing_checks_and_ambiguous_rounds(self):
        for checks in [[], [dict(ITEM, state="other")]] + [
            [dict(ITEM, rounds=rounds)] for rounds in ([0], [2], [True], [1, 1], "1")
        ]:
            with self.subTest(checks=checks), self.assertRaises((ValueError, KeyError)):
                render(dict(CASE, turns=[TURN], checks=checks))
        with self.assertRaises(ValueError):
            render(dict(CASE, checks=[dict(ITEM, rounds=[1])]))


class FeedbackReportFiles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.repo = self.home / "mobile-skills"
        role = shutil.copytree(ROLE, self.repo / "roles/feedbacker")
        self.script = role / "scripts/report.py"
        self.records = self.home / "records"
        self.records.mkdir(mode=0o700)
        self.case = self.records / "private-case.json"
        self.case.write_text(json.dumps(dict(CASE, checks=[ITEM])))
        self.image = self.records / "private-image.png"
        self.image.write_bytes(PNG)

    def cli(self, output, *args, code=0):
        result = subprocess.run(
            [
                sys.executable,
                "-IB",
                str(self.script),
                str(self.case),
                str(output),
                *args,
            ],
            cwd=self.home,
            env={"HOME": str(self.home), "PATH": os.environ["PATH"]},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertNotIn(str(self.home), result.stdout + result.stderr)
        if not code:
            self.assertEqual(output.stat().st_mode & 0o077, 0)
            return output.read_text(encoding="utf-8")
        return None

    def test_private_attachment_requires_opt_in_and_private_records(self):
        args = ("--private-image", str(self.image))
        private = self.cli(self.records / "local.html", *args)
        data = "data:image/png;base64," + base64.b64encode(PNG).decode("ascii")
        self.assertIn(data, private)
        share = self.home / "share.html"
        self.assertNotIn("data:image/", self.cli(share))
        outside = self.home / "outside.html"
        self.cli(outside, *args, code=2)
        self.assertFalse(outside.exists())
        self.records.chmod(0o755)
        unsafe = self.records / "unsafe.html"
        self.cli(unsafe, *args, code=2)
        self.assertFalse(unsafe.exists())

    def test_bad_attachment_does_not_leave_a_report(self):
        for i, payload in enumerate(
            (b"", b"<svg/>", PNG[:8], PNG[:-1], b"\xff\xd8\xff")
        ):
            with self.subTest(payload=payload):
                out = self.records / f"invalid-{i}.html"
                self.image.write_bytes(payload)
                self.cli(out, "--private-image", str(self.image), code=2)
                self.assertFalse(out.exists())

    def test_existing_output_and_skill_repo_are_protected(self):
        existing = self.home / "notes.html"
        existing.write_text("keep")
        self.cli(existing, code=2)
        self.assertEqual(existing.read_text(), "keep")
        alias = self.home / "linked"
        alias.symlink_to(self.repo, target_is_directory=True)
        for target in (self.repo, alias):
            out = target / "report.html"
            self.cli(out, code=2)
            self.assertFalse(out.exists())
