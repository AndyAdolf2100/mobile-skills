import json
import runpy
import subprocess
import sys
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "roles/data-analyst/scripts/compare.py"
compare = runpy.run_path(str(SCRIPT))["compare"]


class DataCompareTests(unittest.TestCase):
    def cli(self, *args):
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), *args], check=False, capture_output=True, text=True
        )

    def test_single_period_preserves_counts_and_rounds_half_up(self):
        proc = self.cli("--current", "1", "32")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            json.loads(proc.stdout),
            {"current": {"numerator": 1, "denominator": 32, "percentage": "3.13%"}},
        )
        self.assertEqual(compare((0, 2))["current"]["percentage"], "0.00%")
        self.assertEqual(compare((2, 2))["current"]["percentage"], "100.00%")

    def test_changes_use_unrounded_counts(self):
        proc = self.cli("--current", "1", "3", "--previous", "1", "6")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertEqual(result["current"]["percentage"], "33.33%")
        self.assertEqual(
            result["previous"], {"numerator": 1, "denominator": 6, "percentage": "16.67%"}
        )
        self.assertEqual(result["change_pp"], "+16.67")
        self.assertEqual(result["numerator_change"], 0)
        self.assertEqual(result["denominator_change"], -3)
        self.assertEqual(compare((0, 1), (1, 32))["change_pp"], "-3.13")
        self.assertEqual(compare((0, 1), (1, 100000))["change_pp"], "0.00")

    def test_large_counts_near_rounding_boundary(self):
        scale = 10**60
        fraction = (scale - 1, 32 * scale)
        self.assertEqual(compare(fraction)["current"]["percentage"], "3.12%")
        self.assertEqual(compare((0, 1), fraction)["change_pp"], "-3.12")

    def test_empty_denominators_do_not_create_zero_rates_or_changes(self):
        self.assertEqual(compare((0, 0))["current"]["percentage"], "—")
        for pair in (((0, 0), (1, 2)), ((1, 2), (0, 0)), ((0, 0), (0, 0))):
            self.assertEqual(compare(*pair)["change_pp"], "—")

    def test_invalid_counts_are_rejected_in_either_period(self):
        for counts in ((1, 0), (3, 2), (-1, 2), (0, -1), (True, 1), (1, 2.0)):
            with self.assertRaises(ValueError):
                compare(counts)
            with self.assertRaises(ValueError):
                compare((1, 2), counts)
        for args in (
            ("--current", "1", "0"),
            ("--current", "1.0", "2"),
            ("--current", "1", "2", "--previous", "-1", "2"),
            ("--current", "1", "2", "--previous", "4", "3"),
        ):
            proc = self.cli(*args)
            self.assertEqual(proc.returncode, 2)
            self.assertFalse(proc.stdout)
