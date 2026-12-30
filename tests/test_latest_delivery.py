"""No real credentials, group, DNS lookup or message is used."""

import base64
import hmac
import json
import os
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

MODULE = (
    Path(__file__).resolve().parents[1] / "shared/latest-version/scripts/delivery.py"
)
API = runpy.run_path(str(MODULE))
Rejected, Uncertain = API["Rejected"], API["Uncertain"]


class Delivery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        home = patch.dict(os.environ, HOME=str(self.home))
        home.start()
        self.addCleanup(home.stop)
        self.bot = self.home / ".config/latest-version-qa/bot.json"
        self.mention = self.home / ".local/share/qa-relay/mention.json"
        self.write(self.bot, {"token": "mock+token", "secret": "mock-secret"})
        self.write(self.mention, {"atUserIds": ["bound-demo"], "isAtAll": False})
        transport = patch("http.client.HTTPSConnection")
        self.http = transport.start()
        self.addCleanup(transport.stop)
        self.conn = self.http.return_value
        self.reply = self.conn.getresponse.return_value
        self.reply.status = 200
        self.reply.read.return_value = b'{"errcode":0}'

    @staticmethod
    def write(path, value):
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.write_text(json.dumps(value))
        path.chmod(0o600)

    def test_binding_is_offline_and_posts_once_to_original_recipient(self):
        self.assertIsNone(API["check_binding"]())
        self.http.assert_not_called()
        title, body = "需求更新", "调整一项。"
        with patch("time.time", return_value=1234):
            self.assertIsNone(API["send"](title, body))
        self.http.assert_called_once_with("oapi.dingtalk.com", timeout=15)
        self.conn.request.assert_called_once()
        args, kwargs = self.conn.request.call_args
        self.assertEqual(args[0], "POST")
        target = urlsplit(args[1])
        self.assertEqual(target.path, "/robot/send")
        mac = hmac.digest(b"mock-secret", b"1234000\nmock-secret", "sha256")
        self.assertEqual(
            parse_qs(target.query),
            {
                "timestamp": ["1234000"],
                "sign": [base64.b64encode(mac).decode()],
                "access_token": ["mock+token"],
            },
        )
        payload = json.loads(kwargs["body"])
        self.assertEqual(payload["at"], {"atUserIds": ["bound-demo"], "isAtAll": False})
        self.assertEqual(
            payload["markdown"]["text"], f"### {title}\n\n@bound-demo {body}"
        )
        self.conn.close.assert_called_once()

    def test_no_override_or_forged_mention(self):
        for title, body in (
            ("@other", "正文"),
            ("标题", "＠全员"),
            ("主题\n伪造", "内容"),
            ("", "内容"),
            ("标题", "  "),
            ("标题", "密" * 1000),
            ("标题", "\n" * 2400 + "内容"),
        ):
            with self.subTest(size=len(body)), self.assertRaises(Rejected):
                API["send"](title, body)
        for override in (
            {"isAtAll": True},
            {"atMobiles": ["other"]},
            {"atUserIds": []},
            {"atUserIds": ["one", "two"]},
            {"atUserIds": "x"},
            {"atUserIds": ["x @other"]},
            {"atUserIds": [None]},
        ):
            self.write(self.mention, {"atUserIds": ["demo"], **override})
            with self.assertRaises(Rejected):
                API["send"]("标题", "内容")
        self.http.assert_not_called()

    def test_private_config_integrity(self):
        self.bot.chmod(0o644)
        with self.assertRaises(Rejected):
            API["check_binding"]()
        self.bot.chmod(0o600)
        self.mention.chmod(0o666)
        with self.assertRaises(Rejected):
            API["check_binding"]()
        self.mention.chmod(0o600)
        self.mention.parent.chmod(0o777)
        with self.assertRaises(Rejected):
            API["check_binding"]()
        self.mention.parent.chmod(0o700)
        self.write(self.bot, {"token": "", "secret": "demo"})
        with self.assertRaises(Rejected):
            API["check_binding"]()
        self.bot.unlink()
        with self.assertRaises(Rejected):
            API["check_binding"]()
        original = self.home / "binding"
        self.write(original, {"token": "mock", "secret": "demo"})
        self.bot.symlink_to(original)
        with self.assertRaises(Rejected):
            API["check_binding"]()
        self.http.assert_not_called()

    def test_rejected_and_uncertain_are_distinct_without_retries(self):
        for status, data, error in [
            (200, b'{"errcode":1,"errmsg":"private-data"}', Rejected),
            (403, b'{"errcode":2}', Rejected),
            (200, b'{"errcode":"0"}', Uncertain),
            (200, b'{"errcode":false}', Uncertain),
            (200, b'{"errcode":0,"errcode":0}', Uncertain),
            (200, b'{"errcode":0.0}', Uncertain),
            (200, b"{}", Uncertain),
            (200, b"not-json", Uncertain),
            (200, b'{"errcode":0}' + b" " * 65536, Uncertain),
            (302, b'{"errcode":0}', Uncertain),
            (500, b'{"errcode":1}', Uncertain),
        ]:
            self.conn.reset_mock()
            self.reply.status = status
            self.reply.read.return_value = data
            with self.subTest(status=status), self.assertRaises(error) as exc:
                API["send"]("示例", "正文")
            self.assertNotIn("private-data", str(exc.exception))
            self.conn.request.assert_called_once()
            self.conn.close.assert_called_once()

    def test_transport_error_never_exposes_context_or_retries(self):
        self.conn.request.side_effect = TimeoutError(
            "mock+token private-data bound-demo"
        )
        with self.assertRaises(Uncertain) as exc:
            API["send"]("示例", "正文")
        for value in ("mock+token", "bound-demo", "private-data"):
            self.assertNotIn(value, str(exc.exception))
        self.conn.request.assert_called_once()
        self.conn.close.assert_called_once()
