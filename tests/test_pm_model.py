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

SCRIPTS = Path(__file__).resolve().parents[1] / "roles/product-manager/scripts"
sys.path.insert(0, str(SCRIPTS))
pm = importlib.import_module("pm_model")


class ModelTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve() / "codex"
        self.home.mkdir(mode=0o700)
        self.config = self.home / "config.toml"
        self.cache = self.home / "models_cache.json"
        self.runtime = self.home / "pm-runtime.json"
        self.config.write_text(
            '# model = "wrong"\nmodel = "demo-a" # baseline\n'
            "model_reasoning_effort = 'high'\n[profiles.other]\n"
            'model = "nested"\nmodel_reasoning_effort = "low"\n'
        )
        self.default = {"model": "demo-a", "effort": "high"}
        first = {
            "slug": "demo-a",
            "visibility": "list",
            "supported_in_api": True,
            "supported_reasoning_levels": [{"effort": "low"}, {"effort": "high"}],
            "default_reasoning_level": "low",
        }
        self.cache.write_text(
            json.dumps(
                {
                    "models": [
                        first,
                        {
                            **first,
                            "slug": "demo-b",
                            "default_reasoning_level": "medium",
                            "supported_reasoning_levels": [{"effort": "low"}, {"effort": "medium"}],
                        },
                        {**first, "slug": "unlisted", "visibility": "hide"},
                        {**first, "slug": "disabled", "supported_in_api": False},
                        {**first, "slug": "--dangerous"},
                        {**first, "slug": "bad\nargs"},
                    ]
                }
            )
        )

    def cli(self, *args):
        output = subprocess.check_output(
            [sys.executable, "-B", str(SCRIPTS / "pm_model.py"), *args],
            text=True,
            env={**os.environ, "CODEX_HOME": str(self.home)},
        )
        return json.loads(output)

    def test_cli_selection_and_reset(self):
        original = {path: path.read_bytes() for path in self.home.iterdir()}
        self.assertEqual(self.cli("list"), {"demo-a": ["low", "high"], "demo-b": ["low", "medium"]})
        self.assertEqual(self.cli("show"), self.default)
        self.assertEqual(
            self.cli("set", "--model", "demo-b"), {"model": "demo-b", "effort": "medium"}
        )
        self.assertEqual(stat.S_IMODE(self.runtime.stat().st_mode), 0o600)
        self.assertEqual(self.cli("set", "--effort", "low"), {"model": "demo-b", "effort": "low"})
        before = self.runtime.stat().st_ino
        self.assertEqual(self.cli("once", "--model", "demo-a", "--effort", "high"), self.default)
        self.assertEqual(self.cli("show"), {"model": "demo-b", "effort": "low"})
        self.assertEqual(self.runtime.stat().st_ino, before)
        self.assertEqual(self.cli("reset"), self.default)
        self.assertEqual({p: p.read_bytes() for p in self.home.iterdir()}, original)

    def test_home_and_missing_cache(self):
        self.assertEqual(pm.settings("once", effort="low", home=self.home)["model"], "demo-a")
        self.assertFalse(self.runtime.exists())
        expected = pm.settings("set", model="demo-b", home=self.home)
        self.cache.unlink()
        self.assertFalse(pm.available(home=self.home))
        self.assertEqual(pm.settings(home=self.home), expected)
        with self.assertRaises(ValueError):
            pm.settings("set", effort="low", home=self.home)
        self.assertEqual(pm.settings(home=self.home), expected)
        self.runtime.unlink()
        self.assertEqual(pm.settings(home=self.home), self.default)
        self.config.unlink()
        blank = {"model": "", "effort": ""}
        self.assertEqual(pm.settings(home=self.home), blank)
        self.assertEqual(pm.settings(home=self.home / "absent"), blank)
        self.assertFalse((self.home / "absent").exists())

    def test_reject_unavailable_models_and_injection(self):
        for model, effort in [
            ("", ""),
            ("disabled", ""),
            ("unlisted", ""),
            ("demo-b", "high"),
            ("demo-a", "low\n--config"),
            ("--dangerous", ""),
            ("bad\nargs", ""),
            ("../demo-b", "low"),
            ("demo-a", "--enable"),
            ("demo-a", "low;foo"),
        ]:
            with self.subTest(model=model, effort=effort), self.assertRaises(ValueError):
                pm.settings("set", model, effort, home=self.home)
        self.assertFalse(self.runtime.exists())

    def test_refuse_links_and_preserve_targets(self):
        target = self.home.parent / "unchanged"
        target.write_text("unchanged")
        self.runtime.symlink_to(target)
        for action in ("set", "reset"):
            with self.assertRaises((OSError, ValueError)):
                pm.settings(action, model="demo-a" if action == "set" else "", home=self.home)
        self.assertEqual(target.read_text(), "unchanged")
        self.runtime.unlink()
        link = self.home.parent / "alias"
        link.symlink_to(self.home, target_is_directory=True)
        with self.assertRaises((OSError, ValueError)):
            pm.settings("set", model="demo-b", home=link)
        self.cache.unlink()
        self.cache.symlink_to(target)
        with self.assertRaises(ValueError):
            pm.settings("set", model="demo-b", home=self.home)
        self.assertFalse(self.runtime.exists())

    def test_atomic_failure_preserves_settings(self):
        initial = pm.settings("set", "demo-a", "low", home=self.home)
        with (
            patch.object(pm.os, "replace", side_effect=OSError("simulated failure")),
            self.assertRaises(OSError),
        ):
            pm.settings("set", "demo-b", home=self.home)
        self.assertEqual(pm.settings(home=self.home), initial)
        self.assertEqual(set(self.home.iterdir()), {self.config, self.cache, self.runtime})
