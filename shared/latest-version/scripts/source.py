"""Collect a domestic PRD from the published index, without touching the QA service."""

import hashlib
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from html.parser import HTMLParser
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

BASE = "https://aicloset-assistant.wxbjq.top/docs/report/"
INDEX = BASE + "index.html"
OSS = "https://aicloset-test-oss.wxbjq.net.cn/"
VERSION = r"[0-9]+\.[0-9]+\.[0-9]+"
REPORT = re.compile(
    re.escape(BASE)
    + rf"([0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}})/version-({VERSION})-to-({VERSION})/index\.html"
)
OVERSEAS = re.compile("海外|国际|全球|境外|globe|global|oversea|stylift", re.IGNORECASE)
CHANGE = re.compile(r"change-[1-9][0-9]*")
PAGE_LIMIT = 8 * 1024 * 1024
IMAGE_LIMIT = 16 * 1024 * 1024
STRONG_ETAG = re.compile(r'"[a-zA-Z0-9._:+/-]{1,128}"')


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _read(url, limit, etag=""):
    if not url.startswith((BASE, OSS)) or re.search(r"[\x00-\x20\\?#]", url):
        raise ValueError("不受支持的报告资源地址")
    request = Request(url)
    if STRONG_ETAG.fullmatch(etag):
        request.add_header("If-None-Match", etag)
    try:
        with build_opener(_NoRedirect).open(request, timeout=20) as response:
            if response.status != 200:
                raise ValueError
            data = response.read(limit + 1)
            size = response.headers.get("Content-Length")
            if (
                not data
                or len(data) > limit
                or (size is not None and len(data) != int(size))
            ):
                raise ValueError
            tag = response.headers.get("ETag", "")
            return data, tag if STRONG_ETAG.fullmatch(tag) else ""
    except HTTPError as exc:
        exc.close()
        if exc.code == 304 and request.has_header("If-none-match"):
            return None, etag
        raise ValueError("报告资源下载失败") from None
    except (ValueError, OSError, HTTPException):
        raise ValueError("报告资源下载失败、不完整或过大") from None


def _image_url(page, src):
    url = urljoin(page, src)
    if (
        not src
        or not url.startswith((BASE, OSS))
        or re.search(r"[\x00-\x20\\?#]", url)
        or re.search(r"%2e|%2f|%5c", urlsplit(url).path, re.IGNORECASE)
    ):
        raise ValueError("不受支持的图片地址")
    return url


def _digest(url, cached):
    checksum, etag = cached
    data, tag = _read(url, IMAGE_LIMIT, etag if checksum else "")
    if data is None:
        return checksum, tag
    if not (
        data.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff"))
        or (data[:4] == b"RIFF" and data[8:12] == b"WEBP")
    ):
        raise ValueError("报告图片格式异常")
    return hashlib.sha256(data).hexdigest(), tag


def _number(version):
    return tuple(map(int, version.split(".")))


class _Directory(HTMLParser):
    def __init__(self):
        super().__init__()
        self.items = []
        self.href = None

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.href = dict(attrs).get("href")
            self.label = []

    def handle_data(self, text):
        if self.href:
            self.label.append(text)

    def handle_endtag(self, tag):
        if tag != "a" or not self.href:
            return
        url = urljoin(INDEX, self.href)
        self.href = None
        match = REPORT.fullmatch(url)
        if not match or OVERSEAS.search("".join(self.label)):
            return
        day, start, target = match.groups()
        if _number(start) < _number(target):
            self.items.append(
                (_number(target), date.fromisoformat(day), start, target, url)
            )


class _Document(HTMLParser):
    """Nested sections belong to their enclosing requirement, not separate notices."""

    blocks = ("article", "header", "aside", "section", "footer")

    def __init__(self, url):
        super().__init__()
        self.url = url
        self.groups = {}
        self.stack = []
        self.numbers = []
        self.title = []
        self.header = None
        self.in_title = False
        self.ignore = None
        self.heading = None

    def handle_starttag(self, tag, attrs):
        if self.ignore:
            return
        attrs = dict(attrs)
        if tag in ("style", "script", "template"):
            self.ignore = tag
        elif tag == "title":
            self.in_title = True
        elif tag in self.blocks:
            if not self.stack:
                self.key = attrs.get("id") or tag
                if self.key in self.groups:
                    if attrs.get("id"):
                        raise ValueError("报告条目标识重复")
                    self.key = f"{tag}-{len(self.groups) + 1}"
                if tag == "header" and not self.header:
                    self.header = self.key
                if CHANGE.fullmatch(self.key):
                    if tag != "article":
                        raise ValueError("需求分组结构异常")
                    self.numbers.append(int(self.key[7:]))
                self.group = {"title": "", "lines": [], "images": {}}
                self.groups[self.key] = self.group
            self.stack.append(tag)
        elif self.stack:
            if tag in ("h1", "h2", "h3") and not self.group["title"]:
                self.heading = tag
            if tag == "img":
                url = _image_url(self.url, attrs.get("src") or "")
                self.group["images"][url] = None

    def handle_data(self, text):
        line = " ".join(text.split())
        if self.ignore or not line:
            return
        if self.in_title:
            self.title.append(line)
        elif self.stack:
            self.group["lines"].append(line)
            if self.heading:
                self.group["title"] += line

    def handle_endtag(self, tag):
        if self.ignore:
            if tag == self.ignore:
                self.ignore = None
        elif tag == "title":
            self.in_title = False
        elif tag == self.heading:
            self.heading = None
        elif tag in self.blocks:
            if not self.stack or self.stack.pop() != tag:
                raise ValueError("报告分组不完整")
            if not self.stack:
                self.heading = None
                lines = self.group["lines"]
                if CHANGE.fullmatch(self.key) and not lines:
                    raise ValueError("需求条目为空")
                if not self.group["title"]:
                    self.group["title"] = lines[0][:80] if lines else self.key

    def validate(self, start, target):
        title = re.sub(r"\s+", "", "".join(self.title)).replace("H5", "")
        # Verify product, market and both endpoints without freezing the wording of the title.
        pairs = re.findall(rf"(?<![0-9.])({VERSION})→({VERSION})(?![0-9.])", title)
        if (
            not title.startswith("爱搭衣橱")
            or OVERSEAS.search(title)
            or pairs != [(start, target)]
        ):
            raise ValueError("最新报告的产品、市场或版本与目录不一致")
        if (
            self.stack
            or self.ignore
            or not self.numbers
            or self.numbers != list(range(1, len(self.numbers) + 1))
        ):
            raise ValueError("最新报告缺少连续的完整需求条目")


def collect(previous=None):
    """Read the latest known report in full. A broken new report never selects an older one."""
    catalog = _Directory()
    catalog.feed(_read(INDEX, PAGE_LIMIT)[0].decode("utf-8"))
    catalog.close()
    if not catalog.items:
        raise ValueError("报告目录没有国内版本")
    _, _, start, version, page = max(catalog.items)
    doc = _Document(page)
    doc.feed(_read(page, PAGE_LIMIT)[0].decode("utf-8"))
    doc.close()
    doc.validate(start, version)
    if doc.header:
        doc.groups[doc.header]["lines"].insert(0, "".join(doc.title))
    images = dict.fromkeys(
        src for group in doc.groups.values() for src in group["images"]
    )
    if len(images) > 256:
        raise ValueError("报告图片数量异常")
    # Revalidate every URL. Only a 304 for a known strong ETag reuses the prior hash.
    previous = previous or {}
    tags = previous.get("image_etags", {})
    known = {
        k: v
        for g in previous.get("groups", {}).values()
        for k, v in g["images"].items()
    }
    cache = ((known.get(url), tags.get(url, "")) for url in images)
    with ThreadPoolExecutor(max_workers=5) as pool:
        hashes = dict(zip(images, pool.map(_digest, images, cache)))
    for group in doc.groups.values():
        group["images"] = {src: hashes[src][0] for src in group["images"]}
    return {
        "version": version,
        "baseline": start,
        "url": page,
        "groups": doc.groups,
        "image_etags": {key: tag for key, (_, tag) in hashes.items() if tag},
    }
