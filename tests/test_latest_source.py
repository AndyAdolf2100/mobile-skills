"""Offline tests for the public domestic PRD parser."""

import hashlib
import importlib.util
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError

SCRIPT = Path(__file__).resolve().parents[1] / "shared/latest-version/scripts/source.py"
spec = importlib.util.spec_from_file_location("latest_version_source", SCRIPT)
src = importlib.util.module_from_spec(spec)
spec.loader.exec_module(src)

PNG = b"\x89PNG\r\n\x1a\n" + b"sample"
IMAGE = src.OSS + "example/preview.png"


def resource(start="2.1.7", end="2.1.8", day="2026-01-01"):
    return src.BASE + f"{day}/version-{start}-to-{end}/index.html"


def anchor(url, text="国内版"):
    return f'<a href="{url}"><span>{text}</span></a>'.encode()


def page(title="爱搭衣橱国内版 2.1.7 → 2.1.8 最终版本对比", body=None):
    if body is None:
        body = '<article id="change-1"><h2>1. 示例</h2>编辑后可返回。</article>'
    return f"<title>{title}</title><main>{body}</main>".encode()


class SourceTests(unittest.TestCase):
    def read(self, files):
        with patch.object(
            src, "_read", side_effect=lambda url, limit, etag="": (files[url], "")
        ):
            return src.collect()

    def test_four_domestic_title_formats(self):
        for i, title in enumerate(
            [
                "爱搭衣橱｜H5 2.1.4 → 2.1.5 需求对比",
                "爱搭衣橱 · 国内 iOS 版 2.1.5 → 2.1.6",
                "爱搭衣橱 · 国内版 2.1.6 → 2.1.7",
                "爱搭衣橱国内版 2.1.7 → 2.1.8 最终版本对比",
            ],
            4,
        ):
            with self.subTest(title=title):
                start, target = f"2.1.{i}", f"2.1.{i + 1}"
                url = resource(start, target)
                data = self.read(
                    {src.INDEX: anchor(url.removeprefix(src.BASE)), url: page(title)}
                )
                self.assertEqual(
                    (data["baseline"], data["version"], data["url"]),
                    (start, target, url),
                )
                self.assertEqual(data["groups"]["change-1"]["title"], "1. 示例")

    def test_numeric_order_then_latest_date_and_ignore_other_markets(self):
        latest = resource("2.1.9", "2.1.10", "2026-01-02")
        index = b"".join(
            [
                anchor(resource("2.1.8", "2.1.9")),
                anchor(resource("2.1.9", "2.1.10")),
                anchor(latest),
                anchor(resource("2.1.10", "2.1.11"), "海外版"),
                anchor(resource("2.1.10", "2.1.12"), "StyLift"),
                anchor(
                    resource("2.1.10", "2.1.13").replace(
                        src.BASE, "https://example.invalid/"
                    )
                ),
                anchor(resource("2.1.10", "2.1.14") + "?preview=true"),
            ]
        )
        data = self.read(
            {
                src.INDEX: index,
                latest: page("爱搭衣橱 · 国内版 2.1.9 → 2.1.10 版本需求"),
            }
        )
        self.assertEqual(data["url"], latest)

    def test_invalid_latest_never_falls_back(self):
        latest = resource()
        older = resource("2.1.6", "2.1.7")
        index = anchor(latest) + anchor(older)
        for bad in [
            page("爱搭衣橱｜全球 2.1.7 → 2.1.8"),
            page("爱搭衣橱 · 2.1.6 → 2.1.8"),
            page("爱搭衣橱 · 2.1.7 → 2.1.80"),
            page("示例 · 2.1.7 → 2.1.8"),
            page(body=""),
            page(body='<article id="change-1">还未结束'),
            page(body='<article id="change-2">编号异常</article>'),
            page(body='<article id="change-1">重复</article>' * 2),
            page(body='<article id="change-1"></article>'),
        ]:
            with self.subTest(bad=bad[:60]), self.assertRaises(ValueError):
                self.read(
                    {
                        src.INDEX: index,
                        latest: bad,
                        older: page("爱搭衣橱 2.1.6 → 2.1.7"),
                    }
                )

    def test_groups_ignore_style_and_scripts_and_hash_images_once(self):
        body = f"""
            <header><h1>对比</h1>通用规则</header>
            <article id="change-1"><h2>1. <em>预览</em></h2>
                <section>滑动调整<img src="{IMAGE}"></section>
                <script>console.log(1)</script><style>.foo {{}}</style></article>
            <aside id="appendix"><h2>附录</h2><img src="{IMAGE}"></aside>
            <footer>待核实</footer>
        """
        files = {src.INDEX: anchor(resource()), resource(): page(body=body), IMAGE: PNG}
        with patch.object(
            src, "_read", side_effect=lambda url, limit, etag="": (files[url], "")
        ) as get:
            snap = src.collect()
            self.assertEqual(get.call_count, 3)
        groups = snap["groups"]
        self.assertEqual(list(groups), ["header", "change-1", "appendix", "footer"])
        self.assertEqual(groups["change-1"]["lines"], ["1.", "预览", "滑动调整"])
        self.assertEqual(
            groups["appendix"]["images"], {IMAGE: hashlib.sha256(PNG).hexdigest()}
        )
        files[resource()] = page(
            body=body.replace("console.log(1)", "alert(1)").replace(".foo", ".bar")
        )
        self.assertEqual(self.read(files), snap)
        files[IMAGE] = PNG + b"replaced"
        self.assertNotEqual(self.read(files)["groups"]["change-1"], groups["change-1"])

    def test_conditional_image_checks_reuse_only_verified_strong_tags(self):
        tag = '"same"'
        old = hashlib.sha256(PNG).hexdigest()
        with patch.object(src, "build_opener") as opener:
            get = opener.return_value.open

            def not_modified(*args, **kwargs):
                raise HTTPError(IMAGE, 304, "Not modified", {}, BytesIO())

            get.side_effect = not_modified
            self.assertEqual(src._digest(IMAGE, (old, tag)), (old, tag))
            self.assertEqual(get.call_args.args[0].get_header("If-none-match"), tag)
            for cache in (
                (old, ""),
                (None, tag),
                (old, 'W/"weak"'),
                (old, '"x"\r\nX: foo'),
            ):
                with self.assertRaises(ValueError):
                    src._digest(IMAGE, cache)
                self.assertFalse(get.call_args.args[0].has_header("If-none-match"))
            get.side_effect = None
            response = Mock(status=200, headers={"ETag": '"changed"'})
            response.read.return_value = PNG + b"different"
            get.return_value.__enter__.return_value = response
            new, updated = src._digest(IMAGE, (old, tag))
            self.assertNotEqual(new, old)
            self.assertEqual(updated, '"changed"')

    def test_invalid_image_cannot_silently_enter_state(self):
        for url in (
            "",
            "file:///example",
            "http://example.invalid/img",
            src.OSS + "%2e%2e/image.png",
            "https://aicloset-test-oss.wxbjq.net.cn@example.invalid/i",
            IMAGE + "?token=x",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                self.read(
                    {
                        src.INDEX: anchor(resource()),
                        resource(): page(
                            body=f'<article id="change-1">图<img src="{url}"></article>'
                        ),
                    }
                )
        with self.assertRaises(ValueError):
            self.read(
                {
                    src.INDEX: anchor(resource()),
                    IMAGE: b"Not an image",
                    resource(): page(
                        body=f'<article id="change-1">图<img src="{IMAGE}"></article>'
                    ),
                }
            )

    def test_non_200_redirect_truncation_and_limit(self):
        self.assertIsNone(
            src._NoRedirect().redirect_request(
                None, None, 302, "", {}, "https://example.org"
            )
        )
        for status, size, payload in [
            (301, 2, b"ok"),
            (200, 4, b"ok"),
            (200, 3, b"bad"),
            (200, 0, b""),
        ]:
            with (
                self.subTest(status=status, size=size),
                patch.object(src, "build_opener") as opener,
            ):
                response = Mock(status=status, headers={"Content-Length": str(size)})
                response.read.return_value = payload
                opener.return_value.open.return_value.__enter__.return_value = response
                with self.assertRaises(ValueError):
                    src._read(src.INDEX, 2)
