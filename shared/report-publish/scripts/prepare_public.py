"""预检画圈文档，授权后仅生成引用已核实图片的网页和 Markdown。"""

import argparse
import json
import re
import runpy
import tempfile
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[2]
render = runpy.run_path(str(ROOT / "final-version-comparison/scripts/render_report.py"))["render"]
sync = runpy.run_path(str(ROOT / "oss-upload/scripts/oss_upload.py"))["sync"]
HTML = "index.html"
MD = "FINAL_COMPARISON.md"
# 只处理同仓渲染器生成的图片目标，不修改正文或图注中提到的文件名。
HTML_IMAGE = re.compile(r'(<img src=")([^"]+)"')
MD_IMAGE = re.compile(r"(?<!\\)\]\(([^)]+)\)")


def check_image(path, upload):
    extension = path.suffix.lower()
    if extension == ".svg":
        if upload:
            raise ValueError("SVG 仅用于离线演练，请改用已审核的位图")
        return
    with path.open("rb") as stream:
        head = stream.read(12)
    allowed = {
        ".png": head.startswith(b"\x89PNG\r\n\x1a\n"),
        ".gif": head.startswith((b"GIF87a", b"GIF89a")),
        ".jpg": head.startswith(b"\xff\xd8\xff"),
        ".jpeg": head.startswith(b"\xff\xd8\xff"),
        ".webp": head.startswith(b"RIFF") and head[8:] == b"WEBP",
    }
    if not allowed.get(extension):
        raise ValueError("图片文件头与扩展名不符，请检查已审核的位图")


def prepare(source, output, *, target, host, cache, adapter=None, upload=False):
    """预检时不发布。确认上传并逐图核验成功后再生成新的发布目录。"""
    output = Path(output)
    if output.exists() or output.is_symlink():
        raise ValueError("请指定尚不存在的发布目录，避免覆盖已有报告")
    if Path(cache).resolve().is_relative_to(output.resolve()):
        raise ValueError("请将 OSS 缓存放在发布目录之外")
    with tempfile.TemporaryDirectory() as tmp:
        local = Path(tmp) / "local"
        render(source, local)
        page = (local / HTML).read_text(encoding="utf-8")
        md = (local / MD).read_text(encoding="utf-8")
        links = [m.group(2) for m in HTML_IMAGE.finditer(page)]
        if links != MD_IMAGE.findall(md):
            raise ValueError("网页和 Markdown 中的图片引用不一致，请核对渲染器")
        paths = list(dict.fromkeys(unquote(link) for link in links))
        for name in paths:
            check_image(local / name, upload)
        result = {
            "verified": upload,
            "urls": {},
            "sha256": {},
            "uploaded": 0,
            "reused": 0,
            "pending": 0,
        }
        if paths:
            result = sync(
                local, paths, target=target, host=host, cache=cache, adapter=adapter, upload=upload
            )
        if not upload:
            return dict(result, prepared=False)
        urls = result["urls"]
        if not result["verified"] or result["pending"] or set(urls) != set(paths):
            raise ValueError("图片尚未全部回验，请先核对 OSS 结果")
        page = HTML_IMAGE.sub(lambda m: f'<img src="{urls[unquote(m[2])]}"', page)
        md = MD_IMAGE.sub(lambda m: f"]({urls[unquote(m[1])]})", md)

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as scratch:
        public = Path(scratch) / "public"
        public.mkdir()
        (public / HTML).write_text(page, encoding="utf-8")
        (public / MD).write_text(md, encoding="utf-8")
        public.rename(output)
    return dict(result, prepared=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="已审核的 entries.json")
    parser.add_argument("output", type=Path, help="新建发布目录")
    parser.add_argument("--target", required=True, help="项目、环境和存储空间标识")
    parser.add_argument("--host", required=True, help="允许的图片域名")
    parser.add_argument("--cache", type=Path, required=True, help="仓库外的私有 OSS 缓存")
    parser.add_argument("--adapter", type=Path, help="已审核的本机上传适配器绝对路径")
    parser.add_argument("--upload", action="store_true", help="执行已授权的上传、回验和打包")
    try:
        print(json.dumps(prepare(**vars(parser.parse_args())), ensure_ascii=False))
    except ValueError as error:
        parser.error(str(error))
    except (OSError, KeyError, TypeError):
        parser.error("请检查源文件格式、路径、权限和缓存目录")
