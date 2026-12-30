"""Resolve report instructions using only fixture trees."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import compose


class ReportSkills(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        root = self.home / "repo/services/work-report-bot"
        root.mkdir(parents=True)
        (root / "AGENTS.md").write_text("test")
        for setting in (patch.object(compose, "ROOT", root),
                        patch.dict(os.environ, {"HOME": str(self.home)}, clear=True)):
            setting.start()
            self.addCleanup(setting.stop)
        self.name = "daily-work-report"

    def skill(self, base, name=None):
        path = self.home / base / (name or self.name) / "SKILL.md"
        path.parent.mkdir(parents=True)
        path.write_text("fixture " + base)
        return path

    def test_priority_and_default_installer_link(self):
        bundled = self.skill("repo/shared")
        self.assertEqual(compose.report_skill(self.name), bundled)
        directory = self.home / ".agents/skills"
        directory.mkdir(parents=True)
        (directory / self.name).symlink_to(bundled.parent, target_is_directory=True)
        self.assertEqual(compose.report_skill(self.name), bundled)
        local = self.skill(".codex/skills")
        self.assertEqual(compose.report_skill(self.name), local)
        custom = self.skill("custom/skills")
        os.environ["CODEX_HOME"] = str(self.home / "custom")
        self.assertEqual(compose.report_skill(self.name), custom)

    def test_compose_uses_installed_weekly_skill_body_and_path(self):
        skill = self.skill(".agents/skills", "stylist-weekly-report")
        with patch.object(compose, "sources", return_value={}), \
                patch.object(compose, "pictures", return_value={}), \
                patch.object(compose, "model", return_value={}) as model:
            compose.compose("weekly", compose.dt.date(2026, 12, 18))
        prompt = model.call_args.args[0]
        self.assertIn(str(skill), prompt)
        self.assertIn(skill.read_text(), prompt)

    def test_untrusted_sources_cannot_override(self):
        with self.assertRaises(FileNotFoundError):
            compose.report_skill(self.name)
        with self.assertRaises(ValueError):
            compose.report_skill("../daily-work-report")
        external = self.skill("other")
        directory = self.home / ".agents/skills"
        directory.mkdir(parents=True)
        (directory / self.name).symlink_to(external.parent, target_is_directory=True)
        with self.assertRaises(ValueError):
            compose.report_skill(self.name)
        local = self.skill(".codex/skills")
        local.chmod(0o666)
        with self.assertRaises(ValueError):
            compose.report_skill(self.name)
