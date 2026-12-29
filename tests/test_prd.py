"""Private workspaces, no live channel, uploader, renderer or deployment."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "roles/product-manager/scripts"
sys.path.insert(0, str(SCRIPTS))
from prd import inspect_prd, revise, sha
from route import locate


class VersionPRD(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.ws = self.base / "lists"
        self.private = self.ws / "private"
        self.private.mkdir(mode=0o700, parents=True)
        self.h5 = self.ws / "h5"
        self.h5.mkdir()
        self.pub = self.ws / "report"
        self.pub.mkdir()
        self.source = self.h5 / "entries.json"
        self.copy = self.pub / "copy.json"
        self.generator = self.h5 / "render.py"
        self.generator.write_text("raise RuntimeError('Never run on discovery')")
        self.config = {
            "project_id": "list-cn",
            "product": "清单",
            "version": "2.1.8",
            "report_repo": "report",
            "entries": "copy.json",
            "h5_repo_path": "h5",
            "prd": {"root": "h5", "entries": "entries.json", "generator": "render.py"},
            "bots": {"dingtalk": "list-team"},
        }
        self.save_config()
        rows = [
            {
                "number": i,
                "title": f"项目{i}",
                "description": "原文",
                "points": ["验收条件"],
                "images": [{"src": f"assets/{i}.png"}],
                "demo": "keep",
            }
            for i in range(1, 14)
        ]
        rows[2]["id"] = "list-detail"
        self.original = {"entries": rows, "appendix": [1, 2], "extra": {"template": "special"}}
        self.raw = json.dumps(self.original, ensure_ascii=False, indent=2).encode()
        self.source.write_bytes(self.raw)
        self.copy.write_bytes(self.raw)
        self.location = self.route()
        self.edit = {
            "number": 3,
            "id": "list-detail",
            "title": "项目3",
            "set": {"description": "新的要求"},
        }
        self.change = {
            "project_id": "list-cn",
            "version": "2.1.8",
            "base": sha(self.raw),
            "updates": [self.edit],
        }

    def route(self, **options):
        return locate("清单", "2.1.8", home=self.base, **options)

    def save_config(self):
        file = self.private / "project.json"
        file.write_text(json.dumps(self.config))
        file.chmod(0o600)

    def task_request(self):
        path = self.private / "prd-task.json"
        task = {
            "task": "a" * 64,
            "project_id": self.location["project_id"],
            "version": self.location["version"],
            "workspace": str(self.ws),
            "source": str(self.source),
            "before": sha(self.raw),
        }
        path.write_text(json.dumps(task))
        path.chmod(0o600)
        return path, task

    def test_supervised_local_edit_receipt_is_scoped_private_and_single_use(self):
        path, task = self.task_request()
        receipt = self.private / "prd-receipt.json"
        with patch.dict(os.environ, PM_PRD_TASK=str(path)), patch("sync_prd.run_sync") as run:
            revise(self.location, self.change, preview=self.private / "preview")
            self.assertFalse(receipt.exists())
            with self.assertRaises(ValueError):
                revise(self.location, self.change, apply=True)
            self.assertEqual(self.source.read_bytes(), self.raw)
            result = revise(self.location, self.change, apply=True, local_only=True)
            self.assertEqual(result["sync"]["status"], "local-only")
            self.assertEqual(receipt.stat().st_mode & 0o777, 0o600)
            self.assertEqual(
                json.loads(receipt.read_bytes()),
                {
                    **task,
                    "after": sha(self.source.read_bytes()),
                    "items": [3],
                },
            )
            self.source.write_bytes(self.raw)
            with self.assertRaises(FileExistsError):
                revise(self.location, self.change, apply=True, local_only=True)
            self.assertEqual(self.source.read_bytes(), self.raw)
            run.assert_not_called()

    def test_untrusted_or_stale_edit_task_cannot_write_or_claim_other_terminal(self):
        path, task = self.task_request()
        with patch.dict(os.environ, PM_PRD_TASK=str(path)):
            for key in task:
                with self.subTest(key=key):
                    path.write_text(json.dumps({**task, key: "other"}))
                    with self.assertRaises(ValueError):
                        revise(self.location, self.change, apply=True, local_only=True)
            path.write_text(json.dumps(task))
            path.chmod(0o644)
            with self.assertRaises(ValueError):
                revise(self.location, self.change, apply=True, local_only=True)
            self.assertEqual(self.source.read_bytes(), self.raw)
        path.chmod(0o600)
        revise(self.location, self.change, apply=True, local_only=True)
        self.assertFalse((self.private / "prd-receipt.json").exists())
        with patch.dict(os.environ, PM_PRD_TASK=str(path)):
            route = self.route()
            self.edit["set"] = {"description": "另一项修改"}
            self.change["base"] = route["prd"]["revision"]
            with self.assertRaises(ValueError):
                revise(route, self.change, apply=True, local_only=True)
            self.assertEqual(sha(self.source.read_bytes()), route["prd"]["revision"])

    def test_every_channel_reads_the_registered_source(self):
        for args in ({"channel": "chatgpt"}, {"channel": "dingtalk", "binding": "list-team"}):
            self.assertEqual(self.route(**args), self.location)
        report = self.location["report"]
        self.assertEqual(report["entries"], str(self.source))
        self.assertEqual(report["published_copy"], str(self.copy))
        self.assertEqual(self.location["prd"]["generator"], str(self.generator))
        self.assertTrue(self.location["prd"]["copy_matches"])
        self.source.unlink()
        route = self.route()
        self.assertNotIn("entries", route["report"])
        self.assertIn("prd.entries", route["missing"])
        with self.assertRaises(ValueError):
            inspect_prd(route)

    def test_redirection_and_source_outside_repository_blocked(self):
        (self.h5 / "redirect").symlink_to(self.copy)
        for value in ("../report/copy.json", str(self.copy), "redirect"):
            self.config["prd"]["entries"] = value
            self.save_config()
            with self.assertRaises(ValueError):
                self.route()

    def test_dry_run_preview_and_apply_preserve_special_content(self):
        self.assertFalse(revise(self.location, self.change)["applied"])
        self.assertEqual(self.source.read_bytes(), self.raw)
        preview = self.private / "preview.json"
        revise(self.location, self.change, preview=preview, channel="dingtalk")
        self.assertEqual(self.source.read_bytes(), self.raw)
        self.assertEqual(preview.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(FileExistsError):
            revise(self.location, self.change, preview=preview)
        self.assertTrue(revise(self.location, self.change, apply=True)["applied"])
        self.assertEqual(preview.read_bytes(), self.source.read_bytes())
        self.assertEqual(self.copy.read_bytes(), self.raw)
        self.assertFalse(self.route()["prd"]["copy_matches"])
        self.assertEqual(
            (self.private / "prd-history" / (sha(self.raw) + ".json")).read_bytes(), self.raw
        )
        self.original["entries"][2]["description"] = "新的要求"
        self.assertEqual(json.loads(preview.read_text()), self.original)
        with self.assertRaises(ValueError):
            revise(self.route(), self.change, apply=True)

    def test_stale_base_or_wrong_item_never_write(self):
        for key, value in (("base", "old"), ("version", "2.1.9"), ("project_id", "list-global")):
            with self.assertRaises(ValueError):
                revise(self.location, {**self.change, key: value}, apply=True)
        for key, value in (
            ("id", "different"),
            ("number", 2),
            ("number", True),
            ("title", "其他"),
            ("set", {"images": []}),
            ("set", {"points": ["一", "二"]}),
        ):
            with self.assertRaises(ValueError):
                revise(
                    self.location,
                    {**self.change, "updates": [{**self.edit, key: value}]},
                    apply=True,
                )
        with self.assertRaises(ValueError):
            revise(self.location, self.change, apply=True, channel="dingtalk")
        self.assertEqual(self.source.read_bytes(), self.raw)

    def test_updated_mid_review_or_write_failure_does_not_clobber_work(self):
        with (
            patch("prd.os.replace", side_effect=OSError("cannot replace")),
            self.assertRaises(OSError),
        ):
            revise(self.location, self.change, apply=True)
        self.assertEqual(self.source.read_bytes(), self.raw)
        self.assertEqual(set(self.h5.iterdir()), {self.generator, self.source})
        self.source.write_bytes(self.raw + b"\n")
        with self.assertRaises(ValueError):
            revise(self.location, self.change, apply=True)
        self.assertEqual(self.source.read_bytes(), self.raw + b"\n")

    def test_terminal_cli_reads_same_source_and_keeps_notes_private(self):
        change = self.private / "change.json"
        change.write_text(json.dumps(self.change))
        args = [sys.executable, str(SCRIPTS / "prd.py"), "--project", "清单", "--version", "2.1.8"]
        env = {**os.environ, "PM_HOME": str(self.base)}
        info = json.loads(subprocess.check_output(args, env=env))
        self.assertEqual(info["revision"], sha(self.raw))
        self.assertEqual(info["count"], 13)
        result = subprocess.check_output([*args, "--change", str(change), "--apply"], env=env)
        self.assertNotIn("新的要求", result.decode())
        self.assertEqual(json.loads(result)["fields"], {"3": ["description"]})

    def test_rebuild_one_item_preserves_other_content_and_assets(self):
        import runpy
        import shutil

        renderer = SCRIPTS.parents[2] / "shared/final-version-comparison/scripts/render_report.py"
        render = runpy.run_path(str(renderer))["render"]
        assets = self.h5 / "assets"
        shutil.copytree(SCRIPTS.parent / "assets/demo/assets", assets)
        rows = self.original["entries"]
        for row in rows:
            row.pop("demo")
            row["images"] = [{"src": "assets/before.svg", "caption": "原样"}]
        doc = {"title": "清单", "intro": "本次修订", "status": "仅为示意", "entries": rows}
        self.source.write_text(json.dumps(doc))
        self.change["base"] = sha(self.source.read_bytes())
        self.edit["set"] = {"description": "只改本项"}
        before, after = self.base / "before", self.base / "after"
        render(self.source, before)
        revise(self.route(), self.change, apply=True)
        render(self.source, after)
        for file in ("index.html", "FINAL_COMPARISON.md", "FINAL_COMPARISON_OFFLINE.html"):
            revised = (after / file).read_text()
            self.assertEqual(revised.count("只改本项"), 1)
            self.assertEqual(revised.replace("只改本项", "原文"), (before / file).read_text())
        self.assertEqual(
            (before / "assets/before.svg").read_bytes(), (after / "assets/before.svg").read_bytes()
        )
        data = json.loads(self.source.read_text())
        data["entries"][2].update(acceptance="取消后应回原位置。", note="待验收。")
        self.source.write_text(json.dumps(data))
        render(self.source, self.base / "acceptance")
        for file in ("index.html", "FINAL_COMPARISON.md", "FINAL_COMPARISON_OFFLINE.html"):
            text = (self.base / "acceptance" / file).read_text()
            self.assertIn("取消后应回原位置。", text)
            self.assertIn("待验收。", text)
        data["entries"][2]["demo"] = "keep"
        self.source.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "原生成器"):
            render(self.source, self.base / "reject")
        self.assertFalse((self.base / "reject").exists())
