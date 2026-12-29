"""Only synthetic summaries and temporary archives, no data source or network."""

import json
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[1] / "roles/agent-engineer/scripts/review_html.py"
)
review = runpy.run_path(str(SCRIPT))
METRICS = {
    "inputs": 10,
    "replies": 7,
    "results": 6,
    "owners": 4,
    "empty": 2,
    "repeats": 3,
}
HARNESS = {key: "仅有合成统计" for key in ("工具", "循环", "记忆", "把关")}
EXAMPLE = {
    "request": "希望只换鞋",
    "observed": "还更换了背包",
    "expected": "其余单品不变",
}
ITEM = {
    "priority": "P1",
    "title": "局部编辑",
    "evidence": "合成对照",
    "example": EXAMPLE,
    "cause": "待查约束",
    "action": "核对保留清单",
    "check": "对照前后卡片",
}
DATA = {
    "end": "2026-01-01T08:00",
    "status": "ok",
    "summary": "合成",
    "limits": "仅限测试",
    "metrics": METRICS,
    "issues": [ITEM],
    "harness": HARNESS,
}
FAILED = {
    "status": "unavailable",
    "summary": "导出暂不可用",
    "metrics": None,
    "issues": [],
}


class ReportTest(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.home = Path(sandbox.name)
        self.root = self.home / "workspace/backend/agent-reviews"
        self.index = self.root / "index.html"

    def save(self, **updates):
        return review["save"](json.dumps({**DATA, **updates}), self.root)

    def test_roundtrip_private_html(self):
        path = self.save()
        self.assertEqual(path.relative_to(self.root).as_posix(), "2026-01-01/0800.html")
        self.assertEqual(json.loads(path.with_suffix(".json").read_text()), DATA)
        html = path.read_text()
        for text in (
            "2025-12-31 22:00 至 2026-01-01 08:00",
            "证据 01",
            "场景示意",
            "Harness 检查",
            *HARNESS,
            *EXAMPLE.values(),
            'href="../index.html"',
        ):
            self.assertIn(text, html)
        self.assertEqual(html.count("<svg "), 4)
        self.assertEqual(list(review["breakdown"](METRICS).values()), [5, 2, 1, 2])
        for pct in ("50.0%", "20.0%", "10.0%"):
            self.assertIn(pct, html)
        for file in [
            path,
            path.parent,
            self.index,
            self.root,
            path.with_suffix(".json"),
        ]:
            self.assertEqual(file.stat().st_mode & 0o077, 0)

    def test_archive_update_and_failure(self):
        evening = self.save(end="2026-01-01T22:00", **FAILED)
        self.assertIn("数据未取得", evening.read_text())
        self.assertNotIn("<svg ", evening.read_text())
        self.save(end="2026-01-01T22:00")
        self.assertIn("2026-01-01 08:00 至 2026-01-01 22:00", evening.read_text())
        path = self.save()
        self.save(summary="修订")
        archive = self.index.read_text()
        self.assertLess(archive.index("2200.html"), archive.index("0800.html"))
        self.assertEqual(archive.count("0800.html"), 1)
        self.assertIn("修订", archive)
        with self.assertRaises(ValueError):
            self.save(**FAILED)
        self.assertIn("修订", path.read_text())
        self.assertEqual(self.index.read_text(), archive)

    def test_unknown_accounts_empty_period_and_escaping(self):
        html = self.save(
            metrics=dict(METRICS, owners=None, repeats=None),
            summary='<script>"X"</script>',
            issues=[],
        ).read_text()
        self.assertNotIn("<script>", html + self.index.read_text())
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("<dd>—</dd>", html)
        html = self.save(metrics=dict.fromkeys(METRICS, 0), issues=[]).read_text()
        self.assertIn("共 0 条", html)
        self.assertNotIn("0.0%", html)

    def test_reject_invalid_without_writing(self):
        for update in (
            {"end": "2026-02-30T22:00"},
            {"end": "2026-01-01T08:01"},
            {"status": "unavailable"},
            {"user_id": "synthetic"},
            {"summary": "用户ID 12345"},
            {"issues": [dict(ITEM, prompt="raw")]},
            {"issues": [dict(ITEM, example=dict(EXAMPLE, email="private"))]},
            {"issues": [dict(ITEM, priority="P3")]},
            {"harness": {"工具": "无"}},
            {"harness": dict(HARNESS, 记忆=" ")},
            {"metrics": dict.fromkeys(METRICS, 0)},
            *(
                {"metrics": dict(METRICS, **delta)}
                for delta in [
                    {"empty": 4},
                    {"owners": None},
                    {"owners": 9},
                    {"replies": 0},
                    {"results": True},
                    {"inputs": -1},
                ]
            ),
        ):
            with self.subTest(update=update), self.assertRaises(ValueError):
                self.save(**update)
        self.assertFalse(self.root.exists())
        with self.assertRaises(ValueError):
            review["parse"]('{"status":"ok","status":"ok"}')

    def test_no_directory_redirection(self):
        self.root.mkdir(mode=0o700, parents=True)
        (self.root / "2026-01-01").symlink_to(self.home)
        with self.assertRaises(ValueError):
            self.save()
        self.assertFalse((self.home / "0800.json").exists())

    def test_cli_accepts_optional_fields_omitted_and_redacts_errors(self):
        data = dict(DATA, issues=[])
        del data["harness"]
        for status, updates in ((1, {"secret": "private_marker"}), (0, {})):
            result = subprocess.run(
                [sys.executable, "-IB", str(SCRIPT)],
                env=dict(os.environ, HOME=str(self.home)),
                input=json.dumps(dict(data, **updates)),
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(result.returncode, status)
            self.assertNotIn("private_marker", result.stderr + result.stdout)
            self.assertEqual(self.index.exists(), status == 0)


if __name__ == "__main__":
    unittest.main()
