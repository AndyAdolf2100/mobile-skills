import hashlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "shared/oss-upload/scripts"
sys.path.insert(0, str(SCRIPTS))
import oss_upload


class Download(io.BytesIO):
    def __init__(self, content, status=200, mime="text/plain; charset=utf-8"):
        super().__init__(content)
        self.status = status
        self.mime = mime

    def getheader(self, name, default=None):
        return self.mime if name == "Content-Type" else default


class Sync(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.root = base / "files"
        self.root.mkdir()
        for name in ("a.txt", "同一文件.txt", "b.txt"):
            (self.root / name).write_bytes(b"two" if name == "b.txt" else b"one")
        self.cache = base / "local/cache.json"
        self.adapter = base / "adapter"
        self.adapter.write_text(
            """#!/usr/bin/env python3
import json, sys
from hashlib import sha256
from pathlib import Path
item = json.load(sys.stdin)
assert sha256(Path(item['path']).read_bytes()).hexdigest() == item['sha256']
assert item['mime'] == 'text/plain'
with Path(__file__).with_name('calls').open('a') as log:
    print(item['target'], file=log)
print(json.dumps({'url': 'https://' + item['host'] + '/' + item['sha256']}))
"""
        )
        self.adapter.chmod(0o700)
        self.calls = base / "calls"
        self.options = {
            "target": "demo-dev",
            "host": "assets.example.org",
            "cache": self.cache,
            "adapter": self.adapter,
        }
        mock = patch.object(oss_upload.http.client, "HTTPSConnection")
        self.https = mock.start()
        self.addCleanup(mock.stop)
        self.responses = []
        self.https.return_value.getresponse.side_effect = lambda: self.responses.pop(0)

    def twice(self, content):
        self.responses.extend([Download(content), Download(content)])

    def sync(self, *paths, **options):
        return oss_upload.sync(self.root, list(paths), upload=True, **{**self.options, **options})

    def test_cli_defaults_to_offline_without_executing_adapter_or_creating_cache(self):
        raw = subprocess.check_output(
            [
                sys.executable,
                str(SCRIPTS / "oss_upload.py"),
                str(self.root),
                "a.txt",
                "同一文件.txt",
                "--host",
                "assets.example.org",
                "--target",
                "demo-dev",
                "--cache",
                str(self.cache),
                "--adapter",
                str(self.adapter),
            ]
        )
        result = json.loads(raw)
        self.assertFalse(result["verified"])
        self.assertEqual(result["urls"], {})
        self.assertEqual(result["pending"], 1)
        self.assertFalse(self.cache.parent.exists())
        self.assertFalse(self.calls.exists())

    def test_unique_content_only_recheck_cached_urls_and_upload_changes(self):
        names = ["a.txt", "同一文件.txt", "b.txt"]
        self.twice(b"one")
        self.twice(b"two")
        first = self.sync(*names)
        self.assertTrue(first["verified"])
        self.assertEqual(first["uploaded"], 2)
        self.assertEqual(first["urls"]["a.txt"], first["urls"]["同一文件.txt"])
        self.assertEqual(self.cache.stat().st_mode & 0o777, 0o600)
        dry = oss_upload.sync(self.root, names, **self.options)
        self.assertEqual((dry["reused"], dry["pending"], dry["urls"]), (2, 0, {}))
        self.twice(b"one")
        self.twice(b"two")
        second = self.sync(*names, adapter=None)
        self.assertEqual(second["uploaded"], 0)
        self.assertEqual(second["urls"], first["urls"])
        (self.root / "b.txt").write_bytes(b"changed")
        self.twice(b"one")
        self.twice(b"changed")
        changed = self.sync(*names)
        self.assertEqual((changed["uploaded"], changed["reused"]), (1, 1))
        self.assertEqual(changed["urls"]["a.txt"], first["urls"]["a.txt"])
        self.assertNotEqual(changed["urls"]["b.txt"], first["urls"]["b.txt"])
        self.assertEqual(len(self.calls.read_text().splitlines()), 3)
        self.assertEqual(self.https.call_count, 12)
        self.assertEqual(self.https.call_args.args, ("assets.example.org",))
        for request in self.https.return_value.request.call_args_list:
            self.assertEqual(request.args[0], "GET")
            self.assertEqual(request.kwargs["headers"], {"Cache-Control": "no-cache"})

    def test_project_and_host_isolation(self):
        for overrides in ({}, {"target": "demo-test"}, {"host": "img.example.org"}):
            self.twice(b"one")
            self.assertEqual(self.sync("a.txt", **overrides)["uploaded"], 1)

    def test_failed_second_read_keeps_prior_progress_and_never_overwrites_drift(self):
        self.twice(b"one")
        self.responses.extend([Download(b"two"), Download(b"bad")])
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.sync("a.txt", "b.txt")
        saved = self.cache.read_bytes()
        self.assertEqual(len(json.loads(saved)["targets"]["demo-dev@assets.example.org"]), 1)
        self.responses.append(Download(b"bad"))
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.sync("b.txt", "a.txt")
        self.assertEqual(self.cache.read_bytes(), saved)
        self.assertEqual(len(self.calls.read_text().splitlines()), 2)
        self.twice(b"one")
        self.twice(b"two")
        resumed = self.sync("b.txt", "a.txt")
        self.assertEqual((resumed["uploaded"], resumed["reused"]), (1, 1))

    def test_reject_redirect_unexpected_mime_and_size(self):
        for response in (
            Download(b"one", 302),
            Download(b"one", mime="text/html"),
            Download(b"longer"),
        ):
            self.responses.append(response)
            with self.assertRaises(ValueError):
                self.sync("a.txt")
            self.assertFalse(self.cache.exists())
        self.assertEqual(self.https.call_count, 3)

    def test_unsafe_urls_are_never_requested_or_saved(self):
        for url in (
            "http://assets.example.org/a",
            "https://assets.example.org.other.example/a",
            "https://assets.example.org@other.example/a",
            "https://assets.example.org:443/a",
            "https://assets.example.org/a?signature=EXAMPLE",
            "https://assets.example.org/a#x",
            "https://assets.example.org/%2e./a",
            "https://assets.example.org//other.example/a",
        ):
            with patch.object(oss_upload, "_upload", return_value=url):
                with self.assertRaises(ValueError) as error:
                    self.sync("a.txt")
                self.assertNotIn("EXAMPLE", str(error.exception))
        self.https.assert_not_called()
        self.assertFalse(self.cache.exists())

    def test_reject_paths_and_private_adapter_before_upload(self):
        (self.root / "alias").symlink_to(self.adapter)
        for name in ("alias", "../adapter", str(self.adapter), ".hidden", "a/../a.txt"):
            with self.assertRaises((ValueError, OSError)):
                self.sync("a.txt", name)
        for options in ({"host": "*.example.org"}, {"adapter": None}, {"target": ""}):
            with self.assertRaises(ValueError):
                self.sync("a.txt", **options)
        self.adapter.chmod(0o755)
        with self.assertRaises(ValueError):
            self.sync("a.txt")
        with self.assertRaises(ValueError) as error:
            self.sync("a.txt", adapter=self.adapter.with_name("EXAMPLE"))
        self.assertNotIn("EXAMPLE", str(error.exception))
        self.assertFalse(self.calls.exists())
        self.https.assert_not_called()

    def test_adapter_failure_does_not_disclose_output(self):
        self.adapter.write_text("#!/bin/sh\necho EXAMPLE\necho EXAMPLE >&2\nexit 1\n")
        with self.assertRaises(ValueError) as error:
            self.sync("a.txt")
        self.assertNotIn("EXAMPLE", str(error.exception))
        self.https.assert_not_called()
        self.assertFalse(self.cache.exists())

    def test_confirmed_credential_issue_gives_only_local_guidance(self):
        for code in (
            "missing_env",
            "wrong_env",
            "missing_token",
            "expired",
            "invalid",
            "missing_account",
            "permissions",
            "unavailable",
            "denied",
        ):
            with self.subTest(code=code):
                output = json.dumps({"credential_code": code}).encode()
                proc = subprocess.CompletedProcess([], 75, output, b"/private/EXAMPLE")
                with patch.object(oss_upload.subprocess, "run", return_value=proc) as run:
                    with self.assertRaises(ValueError) as error:
                        self.sync("a.txt", "b.txt")
                    run.assert_called_once()
                text = str(error.exception)
                for word in ("本机", "图片", "复用"):
                    self.assertIn(word, text)
                for word in (code, "/private", "EXAMPLE", str(self.adapter)):
                    self.assertNotIn(word, text)
                if code == "missing_token":
                    self.assertIn("oss-upload-token", text)
        self.https.assert_not_called()
        self.assertFalse(self.cache.exists())

    def test_unknown_results_never_become_credential_advice_or_retry(self):
        code = b'{"credential_code":"expired"}'
        for status, output in (
            (0, code),
            (1, code),
            (75, b'{"credential_code":"ok"}'),
            (75, b'{"credential_code":"EXAMPLE"}'),
            (75, b'{"credential_code":"expired","secret":"/private/EXAMPLE"}'),
            (75, b'{"credential_code":"EXAMPLE","credential_code":"expired"}'),
            (75, b'{"credential_code":["expired"]}'),
            (75, b'[["credential_code","expired"]]'),
            (75, code + b"\nEXAMPLE"),
            (75, b"\xff"),
            (0, b'{"url":"https://assets.example.org/test","credential_code":"denied"}'),
        ):
            with self.subTest(status=status, output=output):
                proc = subprocess.CompletedProcess([], status, output)
                with patch.object(oss_upload.subprocess, "run", return_value=proc) as run:
                    with self.assertRaises(ValueError) as error:
                        self.sync("a.txt", "b.txt")
                    run.assert_called_once()
                self.assertEqual(str(error.exception), oss_upload.UNKNOWN)
        timeout = subprocess.TimeoutExpired("EXAMPLE", 120, output=code)
        with patch.object(oss_upload.subprocess, "run", side_effect=timeout) as run:
            with self.assertRaises(ValueError) as error:
                self.sync("a.txt")
            run.assert_called_once()
            self.assertEqual(str(error.exception), oss_upload.UNKNOWN)
        self.https.assert_not_called()
        self.assertFalse(self.cache.exists())

    def test_standalone_credential_issue_keeps_verified_images_reusable(self):
        self.twice(b"one")
        self.sync("a.txt")
        saved = self.cache.read_bytes()
        self.adapter.write_text(
            '#!/bin/sh\necho \'{"credential_code":"missing_token"}\'\n'
            "echo /private/EXAMPLE >&2\nexit 75\n"
        )
        self.twice(b"one")
        standalone = self.root / "oss-upload/scripts/oss_upload.py"
        standalone_module = patch.object(oss_upload, "__file__", str(standalone))
        with standalone_module, self.assertRaisesRegex(ValueError, "令牌.*本机.*新增图片") as error:
            self.sync("b.txt", "a.txt")
        self.assertNotIn("EXAMPLE", str(error.exception))
        self.assertEqual(self.cache.read_bytes(), saved)
        self.twice(b"one")
        with patch.object(oss_upload, "_upload") as upload:
            result = self.sync("a.txt", adapter=None)
            upload.assert_not_called()
        self.assertTrue(result["verified"])
        self.assertEqual((result["reused"], result["uploaded"]), (1, 0))

    def test_cached_url_cannot_be_reused_for_different_content_or_host(self):
        self.twice(b"one")
        first = self.sync("a.txt")
        saved = self.cache.read_bytes()
        same = patch.object(oss_upload, "_upload", return_value=first["urls"]["a.txt"])
        with same, self.assertRaisesRegex(ValueError, "既有链接"):
            self.sync("b.txt")
        self.assertEqual(saved, self.cache.read_bytes())
        self.cache.write_bytes(saved.replace(b"https://assets.", b"https://other."))
        with self.assertRaises(ValueError):
            self.sync("a.txt")
        self.assertEqual(self.https.call_count, 2)

    def test_change_during_verification_blocks_public_results(self):
        with patch.object(oss_upload, "_verify") as check:
            check.side_effect = lambda *args: (self.root / "a.txt").write_bytes(b"new")
            with self.assertRaisesRegex(ValueError, "回读期间"):
                self.sync("a.txt")
        result = oss_upload.sync(self.root, ["a.txt"], **self.options)
        self.assertEqual((result["pending"], result["urls"]), (1, {}))

    def test_preapproved_smaller_variant_is_read_only_and_must_still_match(self):
        self.cache.parent.mkdir()
        sha = hashlib.sha256(b"one").hexdigest()
        obj = {
            "url": "https://assets.example.org/small.txt",
            "oss_sha256": hashlib.sha256(b"1").hexdigest(),
        }
        self.cache.write_text(
            json.dumps({"version": 1, "targets": {"demo-dev@assets.example.org": {sha: obj}}})
        )
        self.cache.chmod(0o600)
        before = self.cache.read_bytes()
        self.twice(b"1")
        result = oss_upload.sync(self.root, ["a.txt"], verify_only=True, **self.options)
        self.assertEqual(result["urls"], {"a.txt": obj["url"]})
        self.assertEqual(result["uploaded"], 0)
        self.twice(b"2")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.sync("a.txt")
        with self.assertRaisesRegex(ValueError, "未登记"):
            oss_upload.sync(self.root, ["b.txt"], verify_only=True, **self.options)
        with self.assertRaises(ValueError):
            self.sync("b.txt", verify_only=True)
        self.assertFalse(self.calls.exists())
        self.assertEqual(self.cache.read_bytes(), before)
