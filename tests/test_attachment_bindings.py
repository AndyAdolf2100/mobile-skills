"""Offline binding checks with isolated, synthetic accounts and groups."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "shared"))
from dingtalk_attachments.bindings import BindingError, load


class AttachmentBindingsTest(unittest.TestCase):
    qa = ".local/share/qa-relay/group.json"
    prod = "workspace/backend/product-rd/private/group.json"
    work = "workspace/backend/work-report-bot/var/group.json"
    version = ".config/latest-version-qa/group.json"
    media = ".config/my_assistants/dingtalk/media-channel.json"
    bridge = ".config/my_assistants/dingtalk/bridge-config.json"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.cli = self.home / "dws"
        self.cli.touch(mode=0o700)
        self.base = dict(dws=str(self.cli), profile="unit:test", group="qa-group==", owner="owner1")
        self.verified = dict(dws_path=str(self.cli), profile="pmo:user", group_name="unit test",
                             send_as="user", open_conversation_id="pmo-group",
                             verified_at="2026-12-01T10:00:00+08:00")
        self.access = dict(authorized_sender_ids=["peer", "owner1"],
                           sender_authorizations={"peer": {"scope": "project_requests"}})

    def put(self, name, **data):
        path = self.home / name
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.write_text(json.dumps(data))
        path.chmod(0o600)
        return path

    def reject(self, channel):
        with self.assertRaises(BindingError) as caught:
            load(channel, home=self.home)
        self.assertNotIn("owner1", str(caught.exception))
        self.assertNotIn(str(self.home), str(caught.exception))

    def test_only_fixed_channels_and_exact_fields(self):
        self.put(self.qa, **self.base, extra="unused")
        for role in ("qa", "fixqa", "monitor", "adviser"):
            self.assertEqual(load(role, home=self.home), self.base)
        for name in ("", "latest-version-qa", "qa ", "QA", "../qa", "designer", "product-rd",
                     "pmo", "latest-version", "work-report", None):
            self.reject(name)
        product = dict(self.base, group="prod", owner="other", profile="product")
        self.put(self.prod, **product)
        self.assertEqual(load("product-rd", home=self.home), product)
        work = dict(self.base, group="report", profile="report")
        self.put(self.work, **work)
        self.reject("work-report")
        self.put(self.work, **work, bot="robot")
        self.assertEqual(load("work-report", home=self.home), work)

    def test_version_uses_own_destination_and_same_owner_relay(self):
        dest = dict(group="version", bot="bot", owner="owner1")
        self.put(self.version, **dest)
        self.reject("latest-version")
        self.put(self.qa, **self.base)
        self.assertEqual(load("latest-version", home=self.home), dict(self.base, group="version"))
        for changes in (dict(owner="other"), dict(profile="other"), dict(bot=""), dict(dws="/dws")):
            self.put(self.version, **dict(dest, **changes))
            self.reject("latest-version")

    def test_pmo_authorized_legacy_and_explicit_owner_without_qa(self):
        self.put(self.media, **self.verified)
        for explicit in (False, True):
            if explicit:
                self.access["sender_authorizations"]["owner1"] = {"scope": "owner"}
            self.put(self.bridge, **self.access)
            self.assertEqual(load("pmo", home=self.home),
                             dict(self.base, group="pmo-group", profile="pmo:user"))

    def test_pmo_rejects_conflicting_grants_and_targets(self):
        self.put(self.media, **self.verified)
        for changes in (dict(authorized_sender_ids=["peer"]), dict(sender_authorizations={}),
                        dict(authorized_sender_ids=["peer", "owner1", "owner1"]),
                        dict(sender_authorizations={"peer": {"scope": "other"}}),
                        dict(owner="peer"), dict(group_name="other"), dict(profile="other"),
                        dict(open_conversation_id="other")):
            self.put(self.bridge, **dict(self.access, **changes))
            self.reject("pmo")
        self.put(self.bridge, **self.access)
        for changes in (dict(group_name=" "), dict(send_as="bot"), dict(verified_at=""),
                        dict(verified_at="2026-01-01"), dict(profile=""), dict(open_conversation_id="")):
            self.put(self.media, **dict(self.verified, **changes))
            self.reject("pmo")

    def test_malformed_and_unsafe_config_rejected(self):
        for changes in (dict(group="--flag"), dict(owner=1), dict(owner=" "), dict(profile=""),
                        dict(profile=None), dict(profile="--option"), dict(dws="dws")):
            self.put(self.qa, **dict(self.base, **changes))
            self.reject("qa")
        path = self.put(self.qa, **self.base)
        path.chmod(0o644)
        self.reject("qa")
        path.chmod(0o600)
        path.write_text('{"owner":"other",' + json.dumps(self.base)[1:])
        self.reject("qa")
        path.unlink()
        path.symlink_to(self.put(self.prod, **self.base))
        self.reject("qa")

    def test_only_trusted_executable_or_official_npm_launcher(self):
        self.put(self.qa, **self.base)
        for mode in (0o600, 0o777):
            self.cli.chmod(mode)
            self.reject("qa")
        modules = self.home / "node_modules"
        program = modules / ".bin/dws"
        launcher = modules / "dingtalk-workspace-cli/bin/dws.js"
        vendor = modules / "dingtalk-workspace-cli/vendor/dws"
        program.parent.mkdir(parents=True)
        for executable in (launcher, vendor):
            executable.parent.mkdir(parents=True)
            executable.touch(mode=0o700)
        self.put(self.qa, **dict(self.base, dws=str(program)))
        program.symlink_to("../dingtalk-workspace-cli/bin/dws.js")
        self.assertEqual(load("qa", home=self.home)["dws"], str(program))
        vendor.chmod(0o777)
        self.reject("qa")
        program.unlink()
        program.symlink_to(self.cli)
        self.cli.chmod(0o700)
        self.reject("qa")


if __name__ == "__main__":
    unittest.main()
