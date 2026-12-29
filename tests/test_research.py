import importlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "roles/product-feature-news/scripts"
sys.path.insert(0, str(SCRIPTS))
research = importlib.import_module("research")


class ResearchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        env = patch.dict(os.environ, HOME=str(self.home))
        env.start()
        self.addCleanup(env.stop)
        self.root = self.home / ".local/share/product-feature-news"
        self.folder = self.root / "lists-cn/cn"
        self.data = {
            "project_id": "lists-cn",
            "market": "cn",
            "date": "2026-12-28",
            "version": "",
            "topic": "入口核查",
            "summary": "示例摘要",
            "facts": "已知事实",
            "analysis": "待验证推断",
            "open_questions": "",
            "sources": [
                {"label": "脱敏截图", "url": ""},
                {"label": "发布记录", "url": "https://example.org/apps?id=demo"},
            ],
        }

    def cli(self, *args, data=None, code=0):
        result = subprocess.run(
            [sys.executable, "-B", str(SCRIPTS / "research.py"), *args],
            check=False,
            text=True,
            input=json.dumps(data),
            capture_output=True,
        )
        self.assertEqual(result.returncode, code, result.stderr)
        if code:
            return result
        return json.loads(result.stdout)

    def test_save_show_history_and_permissions(self):
        args = ["--project", "lists-cn", "--market", "cn"]
        self.assertEqual(self.cli("history", *args), [])
        self.assertFalse(self.root.exists())
        output = self.cli("save", data=self.data)
        self.assertEqual(set(output), {"record_id"})
        key = output["record_id"]
        self.assertRegex(key, r"^[0-9a-f]{64}$")
        path = self.folder / (key + ".json")
        first = path.stat()
        self.assertEqual(stat.S_IMODE(first.st_mode), 0o600)
        for part in (self.folder, self.folder.parent, self.root):
            self.assertEqual(stat.S_IMODE(part.stat().st_mode), 0o700)
        self.assertEqual(research.save_record(dict(reversed(list(self.data.items())))), key)
        self.assertEqual(path.stat().st_ino, first.st_ino)
        self.assertEqual(path.stat().st_mtime_ns, first.st_mtime_ns)
        self.assertEqual(self.cli("show", *args, "--id", key), self.data)
        self.assertEqual(
            self.cli("history", *args),
            [{"record_id": key, "date": self.data["date"], "topic": self.data["topic"]}],
        )
        newer = research.save_record({**self.data, "date": "2026-12-29"})
        self.assertEqual(research.history("lists-cn", "cn")[0]["record_id"], newer)
        self.assertEqual(research.history("lists-cn", "global"), [])
        self.assertEqual(research.history("other", "cn"), [])

    def test_reject_malformed_data_and_urls(self):
        for change in [
            {"date": "2026-02-30"},
            {"date": "20261228"},
            {"version": 1},
            {"facts": []},
            {"extra": "value"},
            {"project_id": "../other"},
            {"market": "/cn"},
            {"market": "CN"},
            {"topic": "  "},
            {"sources": []},
            {"sources": [{"label": "A", "url": "", "extra": 1}]},
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                research.save_record({**self.data, **change})
        for url in (
            "http://example.com/a",
            "https://localhost/x",
            "https://127.0.0.1/",
            "https://192.168.1.10/x",
            "https://[::1]/",
            "https://demo@example.org/a",
            "https://example.com/?X-Amz-Signature=demo",
            "https://example.org/?%73ig=demo",
            "https://example.org/?access_token=demo",
            "https://example.org/?sign=demo",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                research.save_record({**self.data, "sources": [{"label": "example", "url": url}]})
        self.assertFalse(self.root.exists())

    def test_invalid_input_does_not_echo_content(self):
        for field in ("token=", "api_key: ", "密码：", "Bearer "):
            proc = self.cli(
                "save", data={**self.data, "summary": field + "value-not-to-log"}, code=2
            )
            self.assertEqual(proc.stdout, "")
            self.assertNotIn("value-not-to-log", proc.stderr)

    def test_integrity_scope_and_private_mode(self):
        key = research.save_record(self.data)
        path = self.folder / (key + ".json")
        other = self.root / "lists-cn/global"
        other.mkdir(mode=0o700)
        copy = other / path.name
        copy.write_bytes(path.read_bytes())
        copy.chmod(0o600)
        with self.assertRaises(ValueError):
            research.read_record("lists-cn", "global", key)
        with self.assertRaises(ValueError):
            research.read_record("lists-cn", "cn", "../" + key)
        for item, mode in ((self.root, 0o700), (self.folder, 0o700), (path, 0o600)):
            item.chmod(mode | 0o044)
            with self.assertRaises(ValueError):
                research.read_record("lists-cn", "cn", key)
            item.chmod(mode)
        path.write_text("{}")
        with self.assertRaises(ValueError):
            research.read_record("lists-cn", "cn", key)
        with self.assertRaises(ValueError):
            research.save_record(self.data)
        self.assertEqual(path.read_text(), "{}")

    def test_reject_linked_directory_or_file(self):
        key = research.save_record(self.data)
        original = self.folder / (key + ".json")
        outside = self.home / "outside"
        original.rename(outside)
        original.symlink_to(outside)
        with self.assertRaises((OSError, ValueError)):
            research.read_record("lists-cn", "cn", key)
        with self.assertRaises((OSError, ValueError)):
            research.save_record(self.data)
        original.unlink()
        self.folder.rmdir()
        self.folder.symlink_to(self.home)
        with self.assertRaises((OSError, ValueError)):
            research.save_record(self.data)
        self.assertFalse((self.home / original.name).exists())
