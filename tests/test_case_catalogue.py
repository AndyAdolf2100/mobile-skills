"""Validate every checked-in scenario; the native repos are only used on the QA host."""

import runpy
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
module = runpy.run_path(str(ROOT / "shared/mobile-test-cases/scripts/plan.py"))


class CaseCatalogue(unittest.TestCase):
    def test_every_published_case_has_two_assertions_and_a_readable_entry(self):
        files = list((ROOT / "test-cases").rglob("cases.json"))
        expected = {"ios": 46, "android": 40}
        current = set()
        for file in files:
            with self.subTest(file=file.relative_to(ROOT)):
                data = module["read_cases"](file)
                result = module["plan"](data)
                rows = data["cases"]
                self.assertEqual(len(result["items"]), 2 * len(rows))
                doc = (file.parent / "README.md").read_text(encoding="utf-8")
                self.assertIn(data["commit"], doc)
                for row in rows:
                    self.assertNotIn("finding", row)
                    for field in (
                        "id",
                        "title",
                        "function",
                        "ui",
                        "steps",
                        "pre",
                        "source",
                    ):
                        self.assertIn(row[field], doc)
                if (data["market"], data["version"]) == ("domestic", "2.1.7"):
                    side = data["platform"]
                    current.add(side)
                    self.assertEqual(len(rows), expected[side])
                    self.assertEqual(
                        set(data["groups"]),
                        set(range(1, 10)) - ({4} if side == "android" else set()),
                    )
        self.assertEqual(current, set(expected))
