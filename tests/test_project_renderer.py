"""Exercise both APIs against a temporary home without any project files."""

import json
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "shared/final-version-comparison/scripts/render_report.py"
render = runpy.run_path(str(SCRIPT))["render"]
DEMO = ROOT / "roles/product-manager/assets/demo/entries.json"


class ProjectRenderer(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        env = patch.dict(os.environ, HOME=str(self.home))
        env.start()
        self.addCleanup(env.stop)
        base = self.home / ".local/share/mobile-skills/local"
        self.adapter = base / "final-version-comparison/scripts/render_report.py"
        self.adapter.parent.mkdir(parents=True)
        for directory in (base, self.adapter.parent.parent, self.adapter.parent):
            directory.chmod(0o700)
        self.out = self.home / "result"
        self.out.mkdir()

    def install(self):
        self.adapter.write_text(
            """def render(data, folder, html_name="index.html", md_name="FINAL_COMPARISON.md"):
    (folder / html_name).write_text(data["project_note"])
    (folder / md_name).write_text(data["project_note"])
    return len(data["entries"])
"""
        )
        self.adapter.chmod(0o600)

    def test_legacy_api_and_custom_names_use_only_local_adapter(self):
        self.install()
        data = {"project_note": "Example", "entries": [{}]}
        self.assertEqual(render(data, self.out, "old.html", md_name="old.md"), 1)
        self.assertEqual((self.out / "old.html").read_text(), "Example")
        source = self.home / "entries.json"
        source.write_text(json.dumps(data))
        subprocess.run(
            [sys.executable, str(SCRIPT), str(source), str(self.out), "--md-name", "special.md"],
            check=True,
        )
        self.assertEqual((self.out / "special.md").read_text(), "Example")

    def test_file_mode_does_not_load_or_pick_an_adapter_from_content(self):
        self.install()
        self.adapter.write_text("raise AssertionError('unexpected adapter')")
        render(DEMO, self.home / "new")
        self.assertTrue((self.home / "new/FINAL_COMPARISON_OFFLINE.html").is_file())
        source = self.home / "entries.json"
        source.write_text(json.dumps({**json.loads(DEMO.read_bytes()), "edition": "custom"}))
        with self.assertRaises(ValueError):
            render(source, self.home / "custom")
        self.assertFalse((self.home / "custom").exists())

    def test_missing_insecure_or_redirected_adapter_preserves_existing_report(self):
        saved = self.out / "index.html"
        saved.write_text("existing")
        with self.assertRaises(ValueError):
            render({}, self.out)
        self.install()
        self.adapter.chmod(0o666)
        with self.assertRaises(ValueError):
            render({}, self.out)
        self.adapter.unlink()
        self.adapter.symlink_to(SCRIPT)
        with self.assertRaises(ValueError):
            render({}, self.out)
        self.assertEqual(saved.read_text(), "existing")
