import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "shared/final-version-comparison/scripts"))
from select_screenshots import pick, select

SAMPLE = ROOT / "roles/product-manager/assets/demo"
CASE = {
    "role": "target",
    "platform": "Android",
    "revision": "a-new",
    "version": "2.1.8",
    "scope": "中文·浅色",
    "state": "分享预览",
    "h5_revision": "h-new",
    "missing_reason": "缺该状态的原生图",
}
NATIVE = {
    **CASE,
    "source": "Android",
    "src": "assets/after.svg",
    "verified": True,
    "device": "模拟器",
}
H5 = {**NATIVE, "source": "H5", "revision": "h-new"}


class Selection(unittest.TestCase):
    def test_current_release_requires_matching_distribution_and_live_capture(self):
        req = {**CASE, "role": "online", "release_id": "store-123"}
        live = {**NATIVE, "device": "真机", "live": True, "release_id": "store-123"}
        for changed in ({"device": "模拟器"}, {"release_id": "other"}, {"live": False}):
            self.assertIn("issue", pick(req, [{**live, **changed}], SAMPLE))
        self.assertIn("issue", pick({**req, "release_id": ""}, [live], SAMPLE))
        self.assertIn("当前线上实拍", pick(req, [live], SAMPLE)["caption"])

    def test_reproduction_or_h5_reference_alerts_even_when_image_is_usable(self):
        req = {**CASE, "role": "online", "release_id": "store-123"}
        for shot in (H5, {**NATIVE, "reproduced": True}):
            result = pick(req, [{**shot, "release_id": "store-123"}], SAMPLE)
            self.assertIn("issue", result)
            self.assertIn("src", result)
            self.assertNotIn("当前线上实拍", result["caption"])

    def test_independent_slots_in_capture_order(self):
        ios = {**CASE, "platform": "iOS", "revision": "i-new"}
        old = {**CASE, "version": "2.1.7", "revision": "a-old"}
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "assets").mkdir()
            for name in ("before.svg", "after.svg"):
                (folder / "assets" / name).write_bytes((SAMPLE / "assets" / name).read_bytes())
            source = folder / "evidence.json"
            source.write_text(
                json.dumps(
                    {
                        "requests": [old, CASE, ios],
                        "captures": [
                            H5,
                            {**NATIVE, **old, "src": "assets/before.svg"},
                            {**NATIVE, **ios, "source": "iOS", "device": "真机"},
                        ],
                    }
                )
            )
            rows = select(source)
        self.assertEqual([r["platform"] for r in rows], ["iOS", "Android", "Android"])
        self.assertEqual([r["source"] for r in rows], ["iOS", "Android", "H5"])
        self.assertIn("H5 补图", rows[-1]["caption"])
        self.assertIn(CASE["missing_reason"], rows[-1]["caption"])

    def test_native_priority_before_fallback_and_ambiguous_candidates(self):
        device = {**NATIVE, "device": "真机", "recaptured": True}
        self.assertIn("真机（补拍）", pick(CASE, [H5, NATIVE, device], SAMPLE)["caption"])
        self.assertIn("原生模拟器", pick(CASE, [H5, NATIVE], SAMPLE)["caption"])
        self.assertIn("issue", pick(CASE, [NATIVE, NATIVE, H5], SAMPLE))

    def test_wrong_endpoint_state_market_source_or_unreviewed_never_substitutes(self):
        for change in [
            {"source": "iOS"},
            {"state": "保存结果"},
            {"version": "2.1.7"},
            {"scope": "英文·浅色"},
            {"revision": "old"},
            {"verified": False},
            {"source": "目标示意"},
            {"src": "assets/absent.png"},
        ]:
            self.assertEqual(pick(CASE, [{**NATIVE, **change}], SAMPLE)["issue"], "待补")

    def test_h5_requires_reason_and_exact_revision_and_cannot_prove_native_result(self):
        for change in [{"native_only": True}, {"missing_reason": ""}, {"h5_revision": "other"}]:
            self.assertIn("issue", pick({**CASE, **change}, [H5], SAMPLE))
        own = pick({**CASE, "platform": "H5", "revision": "h-new"}, [H5], SAMPLE)
        self.assertIn("H5 实拍", own["caption"])
