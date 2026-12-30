import unittest
import tempfile
from unittest.mock import patch
from pathlib import Path
import run
from run import dt, due, render, authorized

day = dt.date(2026, 12, 18)
daily = dict(
    kind="daily",
    start=str(day),
    end=str(day),
    items=[dict(topic="研发类·测试", text="核对测试", units=22)],
    plans=["复核"],
)


class Test(unittest.TestCase):
    def test_time(self):
        self.assertEqual(list(due(dt.datetime(2026, 12, 16, 21, 59))), [])
        self.assertEqual(
            list(due(dt.datetime(2026, 12, 18, 22))), [("usage", day), ("daily", day), ("weekly", day)]
        )
        self.assertEqual(
            list(due(dt.datetime(2026, 12, 19, 8))),
            [("daily", day), ("weekly", day)],
        )

    def test_hours(self):
        self.assertIn("11h", render(daily))
        with self.assertRaises(ValueError):
            render(dict(daily, items=[dict(daily["items"][0], units=21)]))

    def test_privacy(self):
        with self.assertRaises(ValueError):
            render(dict(daily, plans=["https://example.invalid/"]))

    def test_week(self):
        d = dict(
            daily,
            kind="weekly",
            items=[dict(version="2.1.5", text="设置")],
            pictures=[dict(label="界面", url="url")] * 3,
        )
        s = render(d)
        self.assertEqual(s.count("![界面]"), 3)
        self.assertIn("2.1.5 ——\n\n1. 设置", s)
        self.assertIn("下周计划", s)

    def test_at(self):
        c = dict(group="g", owner="o", bot="b")
        m = dict(
            senderOpenDingTalkId="o",
            openConversationId="g",
            atOpenDingTalkIds=["b"],
            text="调整明日计划",
        )
        self.assertTrue(authorized(m, c))
        for change in [
            dict(senderOpenDingTalkId="x"),
            dict(openConversationId="x"),
            dict(atOpenDingTalkIds=[]),
            dict(messageAiSendFlag=True),
        ]:
            self.assertFalse(authorized(dict(m, **change), c))

    def test_revision(self):
        with (
            tempfile.TemporaryDirectory() as t,
            patch.object(run, "VAR", Path(t)),
            patch.object(run, "post", return_value=0) as send,
            patch.object(
                run,
                "model",
                return_value=dict(
                    target="daily" + str(day), items=daily["items"], plans=["核对首页"]
                ),
            ),
        ):
            run.deliver("original", daily)
            run.revise("edit", "改为核对首页")
            run.revise("edit", "改为核对首页")
            self.assertEqual(send.call_count, 2)
            self.assertIn("1. 核对首页", send.call_args.args[0])

    def test_unknown(self):
        with (
            tempfile.TemporaryDirectory() as t,
            patch.object(run, "VAR", Path(t)),
            patch.object(run, "post", side_effect=TimeoutError) as send,
        ):
            with self.assertRaises(TimeoutError):
                run.deliver("test", daily)
            run.deliver("test", daily)
            self.assertEqual(send.call_count, 1)

    def test_morning(self):
        self.assertNotIn(("usage", day), list(due(dt.datetime(2026, 12, 18, 9, 59))))
        self.assertIn(("usage", day), list(due(dt.datetime(2026, 12, 18, 10))))
        with (
            tempfile.TemporaryDirectory() as t,
            patch.object(run, "VAR", Path(t)),
            patch.object(run, "post", side_effect=[0, TimeoutError, 0, 0, 0]) as send,
            patch.object(run.usage, "query", return_value=dict(
                queriedAt="2026-12-18T02:00:00Z",
                usage=dict(dailyUsageBuckets=[], summary=dict(lifetimeTokens=123)),
                rateLimits=dict(rateLimits=dict(primary=dict(usedPercent=0))),
            )) as query,
        ):
            run.generate(("usage", day))
            (Path(t) / f"usage-{day}.retry").unlink()
            run.generate(("usage", day))
            run.generate(("usage", day))
            self.assertEqual(query.call_count, 2)
            self.assertEqual(send.call_count, 5)
            for i, call in enumerate(send.call_args_list, 13):
                self.assertIn(f"2026-12-{i}", call.args[2])
                for word in ("尚未入账", "前一日", "当月累计", "历史累计", "0%"):
                    self.assertIn(word, call.args[0])
            self.assertFalse(list(Path(t).glob("*.report")))
            self.assertEqual(run.read(Path(t) / f"usage-{day}.receipt")["reports"]["2026-12-14"], "unknown")

    def test_month(self):
        values = [("2026-12-31", 10), ("2027-01-01", 0), ("2027-01-02", 1),
                  ("2027-01-02", 1), ("2027-01-03", 123456), ("2027-01-04", 2)]
        rows = run.usage.token_rows(
            dict(dailyUsageBuckets=[dict(startDate=d, tokens=n) for d, n in values]),
            dt.date(2027, 1, 3), dt.date(2027, 1, 5))
        self.assertIn("重复账单", rows[3])
        self.assertIn("2/3 天） | 123,456 | 12.3456", rows[4])
        self.assertIn("接口未提供", rows[5])
