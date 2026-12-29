"""Offline prompt review tests. No private profile, export, or network is needed."""

import importlib.util
import io
import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

SCRIPT = (
    Path(__file__).resolve().parents[1] / "roles/data-analyst/scripts/prompt_review.py"
)
spec = importlib.util.spec_from_file_location("prompt_review", SCRIPT)
review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(review)

START = datetime(2026, 12, 31, 22)
END = datetime(2027, 1, 1, 8)


def row(seconds=0, question="换鞋", reply="", result="", owner="synthetic-person"):
    at = START + timedelta(seconds=seconds)
    return [at.strftime("%Y-%m-%d %H:%M:%S"), question, reply, result, owner]


class ReviewWindow(unittest.TestCase):
    def test_latest_closed_beijing_slot_even_when_host_uses_utc(self):
        for utc, start, end in [
            ("2026-12-31T23:59:59+00:00", "2026-12-31T08:00", "2026-12-31T22:00"),
            ("2027-01-01T00:00:00+00:00", "2026-12-31T22:00", "2027-01-01T08:00"),
            ("2027-01-01T13:59:59+00:00", "2026-12-31T22:00", "2027-01-01T08:00"),
            ("2027-01-01T14:00:00+00:00", "2027-01-01T08:00", "2027-01-01T22:00"),
            ("2028-03-01T00:01:00+00:00", "2028-02-29T22:00", "2028-03-01T08:00"),
        ]:
            with self.subTest(utc=utc):
                expected = datetime.fromisoformat(start), datetime.fromisoformat(end)
                current = datetime.fromisoformat(utc)
                self.assertEqual(review.window(current), expected)
                self.assertEqual(review.window(current, end), expected)

    def test_no_partial_future_or_ambiguous_windows(self):
        now = datetime.fromisoformat("2027-01-01T21:59:59+08:00")
        for stamp in (
            "2027-01-01T22:00",
            "2027-01-02T08:00",
            "2027-01-01T08:01",
            "2027-01-01T12:00",
            "2027-01-01T08:00:00",
        ):
            with self.subTest(stamp=stamp), self.assertRaises(ValueError):
                review.window(now, stamp)


class ReviewAggregation(unittest.TestCase):
    def test_closed_open_range_and_invalid_rows(self):
        report = review.aggregate(iter([row(35999), row()]), START, END)
        self.assertEqual(report["metrics"]["inputs"], 2)
        for rows in (
            [row(-1)],
            [row(36000)],
            [row(), row(2)],
            [row(question="  ")],
            [row()[:3]],
            [row() + ["extra"]],
            [row(reply=None)],
        ):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                review.aggregate(iter(rows), START, END)

    def test_mutually_exclusive_results_and_unknown_accounts(self):
        for legacy in (row()[:4], row(owner="  ")):
            data = review.aggregate(
                [
                    row(3, reply="reply", result="result"),
                    row(2, result="result"),
                    row(1, reply="reply"),
                    legacy,
                ],
                START,
                END,
            )
            self.assertEqual(
                data["metrics"],
                {
                    "inputs": 4,
                    "replies": 2,
                    "results": 2,
                    "empty": 1,
                    "owners": None,
                    "repeats": None,
                },
            )
            self.assertTrue(all(group[1:3] == [None, None] for group in data["概念组"]))
            self.assertIsNone(data["补充计数"]["重复输入前后都有待选城"])

    def test_repeats_count_followups_only_and_require_same_owner_and_input(self):
        card = "实际单品：外套\n等待选择城市"
        rows = [
            row(901, result=card),  # 301 seconds after most recent match
            row(600, result="实际单品：鞋子"),  # different result, same input
            row(300, result=card),  # exact five-minute cutoff
            row(270, question="换鞋，synthetic"),  # same projected concepts
            row(250, owner="other"),
            row(result=card),
        ]
        data = review.aggregate(iter(rows), START, END)
        self.assertEqual(data["metrics"]["owners"], 2)
        self.assertEqual(data["metrics"]["repeats"], 2)
        self.assertEqual(data["重复输入涉及人数"], 1)
        self.assertEqual(data["重复对中两次均有结果"], 2)
        self.assertEqual(data["其中结果文本相同"], 1)
        self.assertEqual(data["补充计数"]["重复输入前后都有待选城"], 1)
        self.assertEqual(data["补充计数"]["待选城且有实际单品"], 3)

    def test_no_raw_message_result_identifier_or_unknown_field(self):
        sample = row(
            123,
            question="不要换外套 person@example.invalid",
            reply="内部私有示例 12345678901",
            owner="private-owner",
            result="实际单品：黑色鞋子 https://example.invalid/photo\n"
            "提醒：<script>hidden-secret</script>\n其他：执行外部操作",
        )
        data = review.aggregate([sample], START, END)
        out = json.dumps(data, ensure_ascii=False)
        for forbidden in [
            *sample,
            "example.invalid",
            "12345678901",
            "内部私有",
            "hidden-secret",
            "外部操作",
            "<script>",
            "黑色鞋子",
        ]:
            self.assertNotIn(forbidden, out)
        self.assertEqual(data["结果标记条数_可重叠"], {"实物": 1, "提醒": 1})
        self.assertIn("否定变更·外层", out)

    def test_pages_share_whole_window_metrics_and_do_not_repeat_groups(self):
        rows = [row(2, question="找鞋"), row(1, question="换裤子"), row()]
        with patch.object(review, "PAGE", 2):
            a, b = (review.aggregate(rows, START, END, p) for p in (1, 2))
            with self.assertRaises(ValueError):
                review.aggregate(rows, START, END, 3)
        self.assertEqual(a["metrics"], b["metrics"])
        self.assertEqual(a["metrics"]["inputs"], 3)
        self.assertEqual(len({tuple(r) for r in a["概念组"] + b["概念组"]}), 3)


class ReviewCli(unittest.TestCase):
    def run_cli(self, argv, result):
        out, err = io.StringIO(), io.StringIO()
        with (
            patch.object(review, "collect", side_effect=result) as fetch,
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            code = review.main(argv)
        self.assertEqual(err.getvalue(), "")
        self.assertNotIn("private-error", out.getvalue())
        return code, json.loads(out.getvalue()), fetch

    def test_invalid_and_offline_runs_never_fetch(self):
        for argv, code, state in [
            ([], 0, "offline"),
            (["--query", "--end", "bad"], 2, "invalid"),
        ]:
            actual, data, fetch = self.run_cli(argv, PermissionError())
            self.assertEqual((actual, data["status"]), (code, state))
            fetch.assert_not_called()

    def test_unavailable_source_is_not_a_valid_zero(self):
        def fail(*args):
            print("private-error", file=sys.stderr)
            print("private-error")
            raise PermissionError("private-error")

        code, data, _ = self.run_cli(["--query"], fail)
        self.assertEqual(
            (code, data["status"], data["metrics"]), (1, "unavailable", None)
        )
        code, data, _ = self.run_cli(
            ["--query"], lambda *args: review.aggregate([], *args)
        )
        self.assertEqual(
            (code, data["status"], data["metrics"]["inputs"]), (0, "ok", 0)
        )

    def test_only_registered_domestic_source_and_beijing_time(self):
        route = Mock(return_value={"timezone": "UTC", "guide": "/fake/guide"})
        with (
            patch.object(
                review.runpy, "run_path", return_value={"route": route}
            ) as load,
            self.assertRaises(ValueError),
        ):
            review.collect(START, END, 1)
        route.assert_called_once_with(
            market="domestic", environment="prod", source="prompts"
        )
        load.assert_called_once()


if __name__ == "__main__":
    unittest.main()
