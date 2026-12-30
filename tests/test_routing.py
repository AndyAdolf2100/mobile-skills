"""Exercise installation and routing with disposable local homes and no Git transport."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / "install.py"
ROUTE = ROOT / "roles/product-manager/scripts/route.py"
ROLES = {
    "product-manager", "product-feature-news", "data-analyst",
    "agent-engineer", "feedbacker", "test-engineer",
}
TEST_TOOLS = {"mobile-test-cases", "mobile-test-acceptance"}
SKILLS = ROLES | TEST_TOOLS | {
    "final-version-comparison",
    "latest-version",
    "daily-work-report",
    "stylist-weekly-report",
    "red-circle-docs",
    "oss-upload",
    "report-publish",
}


class Sandbox(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.codex = self.home / "test codex"
        self.skills = self.codex / "skills"
        self.rules = self.codex / "AGENTS.md"
        self.projects = self.home / "projects"
        self.env = {
            "PATH": os.environ["PATH"],
            "HOME": str(self.home),
            "CODEX_HOME": str(self.codex),
            "PM_HOME": str(self.projects),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CEILING_DIRECTORIES": str(self.home),
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_ALLOW_PROTOCOL": "",
            "GIT_AUTHOR_NAME": "Example",
            "GIT_COMMITTER_NAME": "Example",
            "GIT_AUTHOR_EMAIL": "demo@example.invalid",
            "GIT_COMMITTER_EMAIL": "demo@example.invalid",
        }

    def cli(self, script, *args, code=0):
        result = subprocess.run(
            [sys.executable, "-B", "-s", str(script), *args],
            cwd=self.home,
            env=self.env,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, code, result.stderr or result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        return result


class Installation(Sandbox):
    def test_default_launcher_installs_personal_skills_and_creates_missing_rules_directory(self):
        del self.env["CODEX_HOME"]
        subprocess.run(
            [str(ROOT / "install.command")],
            cwd=self.home,
            env=self.env,
            capture_output=True,
            check=True,
        )
        personal = self.home / ".agents/skills"
        self.assertEqual({p.name for p in personal.iterdir()}, SKILLS)
        self.assertFalse((self.home / ".codex/skills").exists())
        rules = self.home / ".codex/AGENTS.md"
        previous = rules.read_bytes()
        self.assertEqual(rules.stat().st_mode & 0o777, 0o600)
        self.assertIn("$data-analyst", previous.decode())
        self.assertIn("$agent-engineer", previous.decode())
        self.assertIn("$feedbacker", previous.decode())
        for name in {"test-engineer", *TEST_TOOLS}:
            self.assertIn(f"${name}", previous.decode())
        self.assertIn("$final-version-comparison", previous.decode())
        self.assertIn("正式版本 PRD", previous.decode())
        self.env["CODEX_HOME"] = str(self.home / ".codex")
        self.cli(INSTALL)
        self.assertEqual(rules.read_bytes(), previous)
        self.assertFalse((self.home / ".codex/skills").exists())

    def test_default_target_skips_legacy_installations_without_repointing_links(self):
        del self.env["CODEX_HOME"]
        legacy = self.home / ".codex/skills"
        legacy.mkdir(parents=True)
        existing = self.home / "existing project"
        existing.mkdir()
        (existing / "SKILL.md").write_text("---\nname: product-manager\n---\n")
        alias = legacy / "custom-pm"
        alias.symlink_to(existing, target_is_directory=True)
        self.cli(INSTALL)
        personal = self.home / ".agents/skills"
        self.assertEqual({p.name for p in personal.iterdir()}, SKILLS - {"product-manager"})
        self.assertEqual(alias.resolve(), existing)

    def test_feedbacker_coexists_with_existing_user_feedback_project_link(self):
        del self.env["CODEX_HOME"]
        project = self.home / "feedback project"
        project.mkdir()
        skill = project / "SKILL.md"
        original = "---\nname: user-feedback\n---\nLocal workflow\n"
        skill.write_text(original)
        link = self.home / ".codex/skills/user-feedback"
        link.parent.mkdir(parents=True)
        link.symlink_to(project, target_is_directory=True)
        inode = link.lstat().st_ino
        self.cli(INSTALL)
        rules = self.home / ".codex/AGENTS.md"
        first = rules.read_bytes()
        self.cli(INSTALL)
        self.assertEqual(rules.read_bytes(), first)
        self.assertEqual(first.count(b"<!-- mobile-skills:feedbacker -->"), 1)
        self.assertEqual(link.lstat().st_ino, inode)
        self.assertEqual(link.resolve(), project)
        self.assertEqual(skill.read_text(), original)
        personal = self.home / ".agents/skills"
        self.assertEqual({p.name for p in personal.iterdir()}, SKILLS)
        self.assertEqual((personal / "feedbacker").resolve(), ROOT / "roles/feedbacker")

    def test_rules_symlink_blocks_install_before_creating_skills(self):
        self.codex.mkdir()
        other = self.home / "unrelated"
        other.write_text("keep")
        self.rules.symlink_to(other)
        self.cli(INSTALL, code=2)
        self.assertFalse(self.skills.exists())
        self.assertEqual(other.read_text(), "keep")

    def test_clean_install_and_repeat_leave_links_and_rules_in_place(self):
        self.cli(INSTALL)
        self.assertEqual({item.name for item in self.skills.iterdir()}, SKILLS)
        for name in SKILLS:
            link = self.skills / name
            self.assertTrue(link.is_symlink())
            group = "roles" if name in ROLES else "shared"
            self.assertEqual(link.resolve(), ROOT / group / name)
            self.assertTrue((link / "SKILL.md").is_file())
        rules = self.rules.read_text()
        self.assertIn("$product-manager", rules)
        self.assertEqual(rules.count("<!-- mobile-skills:data-analyst -->"), 1)
        self.assertEqual(rules.count("$agent-engineer"), 1)
        self.assertEqual(rules.count("$feedbacker"), 1)
        self.assertEqual(rules.count("<!-- mobile-skills:test-engineer -->"), 1)
        self.assertIn("scripts/route.py", rules)
        links = {item: item.lstat().st_ino for item in self.skills.iterdir()}
        self.cli(INSTALL)
        self.assertEqual(self.rules.read_text(), rules)
        self.assertEqual({item: item.lstat().st_ino for item in self.skills.iterdir()}, links)

    def test_skills_by_declared_name_and_personal_instructions_are_preserved(self):
        local = self.skills / "local-docs"
        global_skill = self.home / ".agents/skills/organization"
        legacy = self.home / ".codex/skills/legacy"
        sources = {
            local: "final-version-comparison",
            self.home / ".codex/skills/local-prd-watch": "latest-version",
            global_skill: "report-publish",
            legacy: "red-circle-docs",
            self.home / ".agents/skills/local-statistics": "data-analyst",
            self.home / ".codex/skills/local-engineer": "agent-engineer",
            self.home / ".agents/skills/local-feedback": "feedbacker",
            self.home / ".codex/skills/local-tester": "test-engineer",
            self.home / ".agents/skills/local-cases": "mobile-test-cases",
            self.skills / "local-acceptance": "mobile-test-acceptance",
        }
        for folder, name in sources.items():
            folder.mkdir(parents=True)
            (folder / "SKILL.md").write_text(f"---\nname: '{name}'\n---\nPersonal copy\n")
        before = {p: (p / "SKILL.md").read_bytes() for p in sources}
        previous = "## My instructions\n\n保留已有规则，PM 使用 $product-manager。"
        self.rules.write_text(previous)
        self.cli(INSTALL)
        updated = self.rules.read_text()
        self.assertTrue(updated.startswith(previous + "\n"))
        self.assertIn("scripts/route.py", updated)
        self.cli(INSTALL)
        self.assertEqual(self.rules.read_text(), updated)
        for folder, name in sources.items():
            self.assertEqual((folder / "SKILL.md").read_bytes(), before[folder])
            self.assertFalse((self.skills / name).exists())
        self.assertTrue((self.skills / "product-manager").is_symlink())

    def test_upgrade_keeps_version_rules_and_adds_missing_roles_once(self):
        self.codex.mkdir()
        original = "<!-- pm-skill:version-routing -->\n- PM 使用 $product-manager。\n"
        self.rules.write_text(original)
        self.cli(INSTALL)
        updated = self.rules.read_text()
        self.assertTrue(updated.startswith(original))
        self.assertEqual(updated.count("$product-feature-news"), 1)
        self.assertEqual(updated.count("<!-- mobile-skills:data-analyst -->"), 1)
        self.assertEqual(updated.count("$agent-engineer"), 1)
        self.assertEqual(updated.count("$feedbacker"), 1)
        self.assertEqual(updated.count("$test-engineer"), 1)
        self.assertEqual(updated.count("pm-skill:version-routing"), 1)
        self.assertIn("原群", updated)
        self.cli(INSTALL)
        self.assertEqual(self.rules.read_text(), updated)

    def check_single_role_upgrade(self, role, original, missing_tools=()):
        self.skills.mkdir(parents=True)
        for name in SKILLS - {role, *missing_tools}:
            target = ROOT / ("roles" if name in ROLES else "shared") / name
            (self.skills / name).symlink_to(target, target_is_directory=True)
        self.rules.write_text(original)
        self.rules.chmod(0o600)
        links = {item: item.lstat().st_ino for item in self.skills.iterdir()}
        self.cli(INSTALL)
        self.assertEqual({p.name for p in self.skills.iterdir()}, SKILLS)
        self.assertTrue((self.skills / role).is_symlink())
        self.assertEqual((self.skills / role).resolve(), ROOT / "roles" / role)
        for tool in missing_tools:
            self.assertEqual((self.skills / tool).resolve(), ROOT / "shared" / tool)
        self.assertEqual({item: item.lstat().st_ino for item in links}, links)
        updated = self.rules.read_text()
        self.assertTrue(updated.startswith(original))
        added = updated[len(original):]
        self.assertTrue(added.lstrip().startswith(f"<!-- mobile-skills:{role} -->"))
        self.assertEqual(added.count("<!--"), 1)
        self.assertEqual(updated.count(f"${role}"), 1)
        self.cli(INSTALL)
        self.assertEqual(self.rules.read_text(), updated)
        self.assertEqual(self.rules.stat().st_mode & 0o777, 0o600)
        return added

    def test_upgrade_existing_roles_adds_only_analyst_and_preserves_private_rules(self):
        original = (
            "个人指令\n<!-- pm-skill:version-routing -->\n- 使用 $product-manager。\n"
            "<!-- pm-skill:feature-news -->\n- 使用 $product-feature-news。\n"
            "<!-- mobile-skills:agent-engineer -->\n- 使用 $agent-engineer。\n"
            "<!-- mobile-skills:feedbacker -->\n- 使用 $feedbacker。\n"
            "<!-- mobile-skills:test-engineer -->\n- 使用 $test-engineer。"
        )
        added = self.check_single_role_upgrade("data-analyst", original)
        self.assertTrue(added.startswith("\n\n<!--"))
        for phrase in (
            "数据分析师", "data（大小写不限）", "问 data", "让 data 查", "仅打招呼", "简短回应",
            "英文句子、变量、代码或字段名中的普通 data 不触发", "业务统计", "漏斗", "留存", "付费分析",
            "点名 PM", "正式产品决策", "单独使用", "scripts/route.py", "统计工程",
            "渠道授权", "国内正式（prod）、test、dev", "只读指定环境", "不跨环境回退", "脱敏", "不触发发布或部署",
        ):
            self.assertIn(phrase, added)

    def test_upgrade_with_analyst_adds_only_engineer_and_keeps_private_rules(self):
        original = (
            "本机个人指令\n<!-- pm-skill:version-routing -->\n- 使用 $product-manager。\n"
            "<!-- pm-skill:feature-news -->\n- 使用 $product-feature-news。\n"
            "<!-- mobile-skills:data-analyst -->\n- 使用 $data-analyst。\n"
            "<!-- mobile-skills:feedbacker -->\n- 使用 $feedbacker。\n"
            "<!-- mobile-skills:test-engineer -->\n- 使用 $test-engineer。\n"
        )
        added = self.check_single_role_upgrade("agent-engineer", original)
        self.assertTrue(added.startswith("\n<!--"))

    def test_upgrade_installs_feedbacker_only_and_routes_follow_up_analysis_to_data(self):
        original = (
            "保留项目规则\n<!-- pm-skill:version-routing -->\n- 使用 $product-manager。\n"
            "<!-- pm-skill:feature-news -->\n- 使用 $product-feature-news。\n"
            "<!-- mobile-skills:data-analyst -->\n- 使用 $data-analyst。\n"
            "<!-- mobile-skills:agent-engineer -->\n- 使用 $agent-engineer。\n"
            "<!-- mobile-skills:test-engineer -->\n- 使用 $test-engineer。\n"
        )
        added = self.check_single_role_upgrade("feedbacker", original)
        self.assertIn("$data-analyst", added)

    def test_upgrade_from_feedbacker_adds_test_engineer_and_both_tools_once(self):
        original = (
            "保留原项目验收约定\n<!-- pm-skill:version-routing -->\n- 使用 $product-manager。\n"
            "<!-- pm-skill:feature-news -->\n- 使用 $product-feature-news。\n"
            "<!-- mobile-skills:data-analyst -->\n- 使用 $data-analyst。\n"
            "<!-- mobile-skills:agent-engineer -->\n- 使用 $agent-engineer。\n"
            "<!-- mobile-skills:feedbacker -->\n- 使用 $feedbacker。\n"
        )
        added = self.check_single_role_upgrade("test-engineer", original, TEST_TOOLS)
        for tool in TEST_TOOLS:
            self.assertEqual(added.count(f"${tool}"), 1)

    def test_missing_acceptance_tool_is_restored_without_rewriting_tester_rules(self):
        self.cli(INSTALL)
        rules = self.rules.read_bytes()
        acceptance = self.skills / "mobile-test-acceptance"
        acceptance.unlink()
        self.cli(INSTALL)
        self.assertEqual(acceptance.resolve(), ROOT / "shared/mobile-test-acceptance")
        self.assertEqual(self.rules.read_bytes(), rules)

    def test_latest_version_upgrade_only_adds_the_missing_link(self):
        self.cli(INSTALL)
        monitor = self.skills / "latest-version"
        monitor.unlink()
        rules = self.rules.read_bytes()
        previous = {p: p.lstat().st_ino for p in self.skills.iterdir()}
        self.cli(INSTALL)
        self.assertEqual(monitor.resolve(), ROOT / "shared/latest-version")
        self.assertEqual({p: p.lstat().st_ino for p in previous}, previous)
        inode = monitor.lstat().st_ino
        self.cli(INSTALL)
        self.assertEqual(monitor.lstat().st_ino, inode)
        self.assertEqual(self.rules.read_bytes(), rules)
        self.assertNotIn(b"$latest-version", rules)
        self.assertFalse((self.home / "Library/LaunchAgents").exists())

    def test_late_path_conflict_blocks_partial_install(self):
        self.skills.mkdir(parents=True)
        conflict = self.skills / "report-publish"
        conflict.write_text("local file")
        self.cli(INSTALL, code=2)
        self.assertEqual(conflict.read_text(), "local file")
        self.assertEqual(list(self.skills.iterdir()), [conflict])
        self.assertFalse(self.rules.exists())
        conflict.unlink()
        conflict.symlink_to(self.home / "missing")
        self.cli(INSTALL, code=2)
        self.assertTrue(conflict.is_symlink())
        self.assertEqual(list(self.skills.iterdir()), [conflict])

    def test_custom_destination_and_rules_opt_out_do_not_write_personal_instructions(self):
        custom = self.home / "custom"
        self.cli(INSTALL, "--skills-dir", custom)
        self.assertEqual({p.name for p in custom.iterdir()}, SKILLS)
        self.assertFalse(self.codex.exists())
        self.cli(INSTALL, "--without-rules")
        self.assertFalse(self.rules.exists())
        dest = self.home / "untouched"
        dest.write_text("personal")
        self.rules.symlink_to(dest)
        self.cli(INSTALL, code=2)
        self.assertTrue(self.rules.is_symlink())
        self.assertEqual(dest.read_text(), "personal")


class Routing(Sandbox):
    def setUp(self):
        super().setUp()
        self.workspace = self.projects / "demo-cn"
        self.report = self.workspace / "report"
        self.report.mkdir(parents=True)
        self.config = {
            "project_id": "demo-cn",
            "product": "示例应用",
            "aliases": ["Example"],
            "version": "2.1.8",
            "baseline": "2.1.7",
            "bots": {"dingtalk": "demo-ding", "wechat": "demo-chat"},
            "ios_repo_path": "ios",
            "android_repo_path": str(self.workspace / "android"),
            "refs": {"ios": "refs/tags/release", "android": "refs/heads/release"},
            "report_repo": "report",
            "source_branch": "docs/2.1.8",
            "publish_branch": "report",
            "entries": "entries.json",
            "public_page": "index.html",
            "private_note": "never-echo-me",
        }
        self.record = self.save(self.workspace, self.config)

    @staticmethod
    def save(workspace, config):
        path = workspace / "private/project.json"
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.write_text(json.dumps(config))
        path.chmod(0o600)
        return path

    def git(self, repo, *args):
        return subprocess.check_output(
            ["git", "-C", str(repo), *args], env=self.env, text=True
        ).strip()

    def repository(self, folder, branch):
        repo = self.workspace / folder
        repo.mkdir(exist_ok=True)
        self.git(repo, "init", "--template=", "-q", "-b", "report")
        self.git(repo, "commit", "-qm", folder, "--allow-empty")
        base = self.git(repo, "rev-parse", "HEAD")
        self.git(repo, "tag" if folder == "ios" else "branch", branch)
        self.git(repo, "commit", "-qm", "other work", "--allow-empty")
        return base

    def route(self, project="demo-cn", version="2.1.8", channel="terminal", binding=None, code=0):
        args = ["--project", project, "--version", version, "--channel", channel]
        if binding:
            args.extend(["--binding", binding])
        result = self.cli(ROUTE, *args, code=code)
        for private in ("never-echo-me", "demo-ding", "demo-chat"):
            self.assertNotIn(private, result.stdout + result.stderr)
        if code:
            self.assertEqual(result.stdout, "")
            return None
        return json.loads(result.stdout)

    def test_terminal_chatgpt_and_both_bot_bindings_resolve_same_release(self):
        ios = self.repository("ios", "release")
        android = self.repository("android", "release")
        docs = self.repository("report", "docs/2.1.8")
        for name in ("entries.json", "index.html"):
            (self.report / name).write_text("{}")
        terminal = self.route()
        self.assertEqual(terminal, self.route("示例应用", channel="chatgpt"))
        self.assertEqual(terminal, self.route("EXAMPLE", channel="dingtalk", binding="demo-ding"))
        self.assertEqual(terminal, self.route("demo-cn", channel="wechat", binding="demo-chat"))
        self.assertEqual(terminal["workspace"], str(self.workspace))
        self.assertEqual(terminal["missing"], [])
        self.assertEqual(terminal["baseline"], "2.1.7")
        self.assertEqual(terminal["platforms"]["ios"]["commit"], ios)
        self.assertEqual(terminal["platforms"]["android"]["commit"], android)
        self.assertNotIn("h5", terminal["platforms"])
        report = terminal["report"]
        self.assertEqual(report["entries"], str(self.report / "entries.json"))
        self.assertEqual(report["public_page"], str(self.report / "index.html"))
        self.assertEqual(report["source_branch_commit"], docs)
        self.assertEqual(
            report["publish_branch_commit"], self.git(self.report, "rev-parse", "HEAD")
        )
        self.assertEqual(self.git(self.report, "branch", "--show-current"), "report")

    def test_shared_version_requires_unique_project_or_trusted_binding(self):
        other = dict(self.config, project_id="demo-global", bots={"dingtalk": "other-group"})
        self.save(self.projects / "demo-global", other)
        self.route("示例应用", code=2)
        self.route("example", channel="chatgpt", code=2)
        self.route("demo-cn", version="2.1.7", code=2)
        self.route("demo", code=2)
        self.assertEqual(self.route()["workspace"], str(self.workspace))
        scoped = self.route("示例应用", channel="dingtalk", binding="demo-ding")
        self.assertEqual(scoped["workspace"], str(self.workspace))

    def test_wrong_missing_or_cross_channel_bindings_fail_closed(self):
        for channel, binding in (
            ("dingtalk", None),
            ("dingtalk", "not-authorized"),
            ("dingtalk", "demo-chat"),
            ("wechat", "demo-ding"),
        ):
            with self.subTest(channel=channel, binding=binding):
                self.route(channel=channel, binding=binding, code=2)

    def test_loose_permissions_and_redirected_project_registration_are_rejected(self):
        self.record.chmod(0o644)
        self.route(code=2)
        self.record.chmod(0o600)
        private = self.record.parent
        private.chmod(0o755)
        self.route(code=2)
        private.chmod(0o700)
        original = self.home / "outside.json"
        self.record.rename(original)
        self.record.symlink_to(original)
        self.route(code=2)
        self.record.unlink()
        original.rename(self.record)
        relocated = self.home / "private"
        private.rename(relocated)
        private.symlink_to(relocated)
        self.route(code=2)

    def test_document_paths_cannot_escape_report_via_parent_absolute_or_symlink(self):
        outside = self.workspace / "outside"
        outside.write_text("private")
        (self.report / "link").symlink_to(outside)
        for key in ("entries", "public_page"):
            for value in ("../outside", str(outside), "link"):
                with self.subTest(key=key, value=value):
                    self.save(self.workspace, {**self.config, key: value})
                    self.route(code=2)

    def test_missing_or_unknown_android_ref_never_uses_head(self):
        self.repository("android", "release")
        head = self.git(self.workspace / "android", "rev-parse", "HEAD")
        for refs in ({}, {"android": "HEAD"}, {"android": "refs/heads/missing"}):
            self.save(self.workspace, dict(self.config, refs=refs))
            result = self.route()
            self.assertIn("refs.android", result["missing"])
            self.assertIsNone(result["platforms"]["android"]["commit"])
            self.assertNotIn(head, json.dumps(result))
        self.save(self.workspace, dict(self.config, ios_repo_path="android"))
        self.route(code=2)
