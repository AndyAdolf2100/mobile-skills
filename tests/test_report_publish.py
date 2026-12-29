import base64
import importlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "shared/report-publish/scripts"))
publish = importlib.import_module("prepare_public")

DEMO = ROOT / "roles/product-manager/assets/demo/entries.json"
URL = "https://assets.example.org/version/shot.png"
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


class ReportPublishTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "entries.json"
        self.output = self.root / "public"
        self.cache = self.root / "private/cache.json"
        self.config = {"target": "demo-dev", "host": "assets.example.org", "cache": self.cache}
        self.doc = json.loads(DEMO.read_text(encoding="utf-8"))
        row = self.doc["entries"][0]
        self.image = "assets/对比 1.png"
        row["description"] = "保留正文中提到的 " + self.image
        row["images"] = [{"src": self.image, "caption": "移动端 [示意]"}] * 2
        self.source.write_text(json.dumps(self.doc))
        (self.root / "assets").mkdir()
        (self.root / self.image).write_bytes(PNG)
        (self.root / "assets/unused.png").write_bytes(b"not for publication")

        self.upload = Mock(return_value=URL)
        self.verify = Mock()
        boundary = patch.dict(publish.sync.__globals__, _upload=self.upload, _verify=self.verify)
        boundary.start()
        self.addCleanup(boundary.stop)

    def test_demo_is_offline_only(self):
        result = publish.prepare(DEMO, self.output, **self.config)
        self.assertEqual(result["pending"], 2)
        self.assertFalse(result["prepared"])
        self.assertFalse(result["verified"])
        with self.assertRaisesRegex(ValueError, "SVG"):
            publish.prepare(DEMO, self.output, upload=True, **self.config)
        self.assertFalse(self.output.exists())
        self.assertFalse(self.cache.exists())
        self.upload.assert_not_called()
        self.verify.assert_not_called()

    def test_public_copy_preserves_original_and_rechecks_cached_images(self):
        local = self.root / "local"
        publish.render(self.source, local)
        offline = local / "FINAL_COMPARISON_OFFLINE.html"
        original = offline.read_bytes()
        result = publish.prepare(self.source, self.output, upload=True, **self.config)
        self.assertTrue(result["prepared"])
        self.assertEqual(result["urls"], {self.image: URL})
        self.assertEqual(
            {p.name for p in self.output.iterdir()}, {"index.html", "FINAL_COMPARISON.md"}
        )
        for file in self.output.iterdir():
            text = file.read_text(encoding="utf-8")
            self.assertEqual(text.count(URL), 2)
            self.assertIn(self.image, text)
            self.assertNotIn("data:image", text)
        self.assertEqual(offline.read_bytes(), original)
        self.assertEqual((self.root / self.image).read_bytes(), PNG)
        second = publish.prepare(self.source, self.root / "next", upload=True, **self.config)
        self.assertEqual((second["uploaded"], second["reused"]), (0, 1))
        self.upload.assert_called_once()
        self.assertEqual(self.verify.call_count, 2)

    def test_reject_failed_verification_and_unsafe_paths(self):
        self.verify.side_effect = ValueError("模拟回验不符")
        with self.assertRaisesRegex(ValueError, "回验不符"):
            publish.prepare(self.source, self.output, upload=True, **self.config)
        self.assertFalse(self.output.exists())
        self.output.mkdir()
        with self.assertRaisesRegex(ValueError, "覆盖"):
            publish.prepare(self.source, self.output, upload=True, **self.config)
        self.upload.assert_called_once()

    def test_invalid_image_and_text_only(self):
        (self.root / self.image).write_bytes(b"mistaken file")
        with self.assertRaisesRegex(ValueError, "文件头"):
            publish.prepare(self.source, self.output, upload=True, **self.config)
        self.doc["entries"][0]["images"] = []
        self.source.write_text(json.dumps(self.doc))
        result = publish.prepare(self.source, self.output, upload=True, **self.config)
        self.assertTrue(result["prepared"])
        self.assertEqual(result["urls"], {})
        self.upload.assert_not_called()
        self.verify.assert_not_called()
