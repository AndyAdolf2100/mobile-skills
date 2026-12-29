"""Exercise the channel handoff and private preview using synthetic data only."""

import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "roles/product-manager/scripts"
sys.path.insert(0, str(SCRIPTS))
from inbox import prepare
from prd import revise
from route import locate


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    path.chmod(0o600)


class Inbox(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.ws = self.home / "board"
        self.private = self.ws / "private"
        self.private.mkdir(mode=0o700, parents=True)
        self.output = self.private / "pm-inbox"
        self.preview = self.private / "preview.json"
        self.source = self.ws / "report/entries.json"
        assets = self.source.parent / "assets"
        assets.mkdir(parents=True)
        self.notes = self.home / "channel/0.7.3.json"
        self.notes.parent.mkdir(mode=0o700)
        self.manifest = self.notes.with_suffix(".pm.json")
        self.scope = {"project_id": "demo-board", "version": "0.7.3"}
        save(
            self.private / "project.json",
            {
                **self.scope,
                "product": "演示看板",
                "report_repo": "report",
                "entries": self.source.name,
                "bot_notes": str(self.notes),
                "bots": {"dingtalk": "demo-room"},
            },
        )
        rows, self.sections = [], []
        for n in range(1, 4):
            title, text = f"栏目 {n}", f"栏目 {n} 的说明"
            points = ["点按可打开", "返回后保留位置"]
            images = []
            for side in ("before", "after"):
                image = assets / f"{n}-{side}.svg"
                image.write_text(
                    f'<svg xmlns="http://www.w3.org/2000/svg"><title>{image.stem}</title></svg>'
                )
                images.append({"src": "assets/" + image.name, "caption": side})
            rows.append(
                {
                    "number": n,
                    "title": title,
                    "id": f"section-{n}",
                    "description": text,
                    "points": points,
                    "images": images,
                    "note": "保留说明",
                }
            )
            self.sections.append({"heading": title, "body": "\n".join([text, *points])})
        self.doc = {"entries": rows, "appendix": [{"title": "保留附录"}]}
        save(self.source, self.doc)
        self.originals = {path: path.read_bytes() for path in (self.source, *assets.iterdir())}
        self.change_text = "返回后定位到上一次点开的卡片"
        self.sections[2]["body"] = "栏目 3 的说明\n点按可打开\n" + self.change_text
        self.handoff()
        self.location = locate("demo-board", "0.7.3", home=self.home)

    def tearDown(self):
        for path, original in self.originals.items():
            self.assertEqual(path.read_bytes(), original)
        self.assertFalse((self.private / "prd-history").exists())

    def handoff(self, *, sections=None, extra=None, **overrides):
        save(
            self.notes,
            {
                "sections": self.sections if sections is None else sections,
                "summary": "仅用于渠道内部核查",
                **(extra or {}),
            },
        )
        save(
            self.manifest,
            {
                **self.scope,
                "format": 1,
                "base": digest(self.originals[self.source]),
                "notes_sha256": digest(self.notes.read_bytes()),
                **overrides,
            },
        )

    def cli(self, script, *options):
        raw = subprocess.check_output(
            [
                sys.executable,
                "-B",
                "-s",
                str(SCRIPTS / script),
                "--project",
                "demo-board",
                "--version",
                "0.7.3",
                *options,
            ],
            cwd=self.ws,
            env={"HOME": str(self.home), "PM_HOME": str(self.home), "PATH": os.environ["PATH"]},
        ).decode()
        for private in ("仅用于渠道内部核查", self.change_text, str(self.home)):
            self.assertNotIn(private, raw)
        return json.loads(raw)

    def test_read_only_then_prepare_once_and_preview_one_point(self):
        files = {p: p.read_bytes() for p in (self.notes, self.manifest)}
        view = self.cli("inbox.py")
        self.assertEqual(view["items"], [3])
        self.assertNotIn("file", view)
        self.assertFalse(self.output.exists())
        result = self.cli(
            "inbox.py", "--channel", "dingtalk", "--binding", "demo-room", "--prepare"
        )
        path = self.ws / result["file"]
        self.assertEqual(path.parent, self.output)
        self.assertEqual(path.stem, digest(path.read_bytes()))
        self.assertEqual(stat.S_IMODE(self.output.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        identity = path.stat().st_ino, path.stat().st_mtime_ns
        self.assertEqual(self.cli("inbox.py", "--prepare"), result)
        self.assertEqual((path.stat().st_ino, path.stat().st_mtime_ns), identity)
        self.assertEqual(list(self.output.iterdir()), [path])
        expected = deepcopy(self.doc)
        expected["entries"][2]["points"][1] = self.change_text
        changes = json.loads(path.read_bytes())
        self.assertEqual(
            changes,
            {
                **self.scope,
                "base": digest(self.originals[self.source]),
                "notes_sha256": digest(self.notes.read_bytes()),
                "updates": [
                    {
                        "number": 3,
                        "id": "section-3",
                        "title": "栏目 3",
                        "set": {"points": expected["entries"][2]["points"]},
                    }
                ],
            },
        )
        preview = self.cli("prd.py", "--change", str(path), "--preview", str(self.preview))
        self.assertFalse(preview["applied"])
        self.assertEqual(preview["fields"], {"3": ["points"]})
        self.assertEqual(stat.S_IMODE(self.preview.stat().st_mode), 0o600)
        self.assertEqual(json.loads(self.preview.read_bytes()), expected)
        self.assertEqual({p: p.read_bytes() for p in files}, files)

    def test_appended_detail_keeps_points_and_images_intact(self):
        self.sections[2]["body"] = "栏目 3 的说明\n点按可打开\n返回后保留位置\n\n补充验收说明"
        self.handoff()
        path = self.ws / prepare(self.location, save=True)["file"]
        result = revise(self.location, json.loads(path.read_bytes()), preview=self.preview)
        self.assertEqual(result["fields"], {3: ["description"]})
        expected = deepcopy(self.doc)
        expected["entries"][2]["description"] += "\n\n补充验收说明"
        self.assertEqual(json.loads(self.preview.read_bytes()), expected)

    def test_no_change_and_unconfigured_channel_create_no_file(self):
        self.sections[2]["body"] = "栏目 3 的说明\n点按可打开\n返回后保留位置"
        self.handoff()
        self.assertEqual(prepare(self.location, save=True)["items"], [])
        self.location["report"].pop("bot_notes")
        self.assertEqual(prepare(self.location, save=True)["items"], [])
        self.assertFalse(self.output.exists())

    def reject(self):
        with self.assertRaises(ValueError):
            prepare(self.location, save=True)
        self.assertFalse(self.output.exists())

    def test_scope_revision_digest_and_missing_or_unknown_proof(self):
        for fields in (
            {"project_id": "demo-other"},
            {"version": "0.7.4"},
            {"base": "a" * 64},
            {"notes_sha256": "b" * 64},
            {"format": 2},
            {"format": True},
            {"format": 1.0},
            {"unexpected": True},
        ):
            with self.subTest(fields=fields):
                self.handoff(**fields)
                self.reject()
        self.handoff()
        self.notes.write_bytes(self.notes.read_bytes() + b" ")
        self.reject()
        self.manifest.unlink()
        self.reject()

    def test_duplicate_manifest_key_rejected(self):
        raw = self.manifest.read_text()
        self.manifest.write_text('{"format": 1,' + raw[1:])
        self.reject()

    def test_stale_source_revision_rejected_even_if_manifest_matches_it(self):
        self.location["prd"]["revision"] = "f" * 64
        self.handoff(base="f" * 64)
        self.reject()

    def test_untrusted_input_permissions_and_symlinks(self):
        for path in (self.notes, self.manifest):
            with self.subTest(path=path.name):
                path.chmod(0o644)
                self.reject()
                path.chmod(0o600)
                other = path.with_suffix(".saved")
                path.rename(other)
                path.symlink_to(other)
                self.reject()
                path.unlink()
                other.rename(path)

    def test_redirected_inbox_and_conflicting_existing_change_are_not_overwritten(self):
        unrelated = self.home / "other"
        unrelated.mkdir()
        self.output.symlink_to(unrelated)
        with self.assertRaises(ValueError):
            prepare(self.location, save=True)
        self.assertFalse(list(unrelated.iterdir()))
        self.output.unlink()
        output = self.ws / prepare(self.location, save=True)["file"]
        output.write_text("different")
        with self.assertRaises(ValueError):
            prepare(self.location, save=True)
        self.assertEqual(output.read_text(), "different")

    def test_ambiguous_structure_and_design_changes_require_manual_review(self):
        first, second, third = self.sections
        for sections in (
            [first, second],
            [first, second, third, {"heading": "新增", "body": "内容"}],
            [second, first, third],
            [first, second, {**third, "heading": "改名"}],
            [first, second, {**third, "cards": [{"title": "卡片", "text": "新增"}]}],
            [first, second, {**third, "body": third["body"] + "\n多一条"}],
            [first, second, {**third, "body": "删去子项"}],
        ):
            with self.subTest(sections=sections):
                self.handoff(sections=sections)
                self.reject()
        self.handoff(extra={"design": {"groups": [{"title": "新图组", "frames": []}]}})
        self.reject()

    def test_prepared_change_is_stale_after_valid_channel_update(self):
        path = self.ws / prepare(self.location, save=True)["file"]
        changes = json.loads(path.read_bytes())
        self.sections[2]["body"] = "栏目 3 的说明\n点按可打开\n改用新的文字"
        self.handoff()
        with self.assertRaises(ValueError):
            revise(self.location, changes, preview=self.preview)
        self.assertFalse(self.preview.exists())
        self.assertEqual(json.loads(path.read_bytes()), changes)
