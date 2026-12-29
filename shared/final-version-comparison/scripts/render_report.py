"""Render a reviewed comparison with pre-annotated local illustrations."""

import argparse
import base64
import json
import shutil
from html import escape
from pathlib import Path
from string import Template
from urllib.parse import quote

TYPES = {
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}


def local_image(root, name):
    path = Path(name)
    if path.is_absolute() or path.parts[:1] != ("assets",) or ".." in path.parts:
        raise ValueError("请使用条目文件旁 assets/ 内的图片")
    original = (root / path).resolve(strict=True)
    if not original.is_relative_to(root / "assets"):
        raise ValueError("图片超出素材目录")
    if path.suffix.lower() not in TYPES or not original.is_file():
        raise ValueError(f"不支持的图片 {name}")
    return original


def markdown(text):
    return escape(text, quote=False).replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")


def render(source, output):
    source = Path(source).resolve()
    data = json.loads(source.read_text(encoding="utf-8"))
    rows = data["entries"]
    root_fields = {"title", "status", "intro", "entries"}
    row_fields = {"id", "number", "title", "description", "points", "images", "note", "acceptance"}
    if set(data) - root_fields or any(set(row) - row_fields for row in rows):
        raise ValueError("存在项目专用字段。请用原生成器保留交互示例、附录和关联内容")
    if not rows or [entry["number"] for entry in rows] != list(range(1, len(rows) + 1)):
        raise ValueError("请提供从 1 连续编号的报告条目")
    template = Template(Path(__file__).with_name("report.html").read_text(encoding="utf-8"))
    images = {}
    nav, articles = [], []
    md = ["# " + markdown(data["title"]), markdown(data["intro"]), markdown(data["status"])]
    for row in rows:
        number = row["number"]
        title = f"{number}. {row['title']}"
        nav.append(f'<a href="#change-{number}">{escape(title)}</a>')
        md.extend(["## " + markdown(title), markdown(row["description"])])
        points = [f"{number}.{i} {p}" for i, p in enumerate(row.get("points", []), 1)]
        details = ""
        if points:
            md.append("\n".join("- " + markdown(p) for p in points))
            details = "<ul>" + "".join(f"<li>{escape(p)}</li>" for p in points) + "</ul>"
        for key in ("note", "acceptance"):
            if row.get(key):
                paragraph = row[key].strip()
                md.append(markdown(paragraph))
                details += "<p>" + escape(paragraph) + "</p>"
        figures = []
        for image in row.get("images", []):
            name, caption = image["src"], image["caption"].strip()
            if not caption:
                raise ValueError("请注明平台、版本、来源和状态")
            original = local_image(source.parent, name)
            url = quote(name)
            images[url] = original, name
            md.append(f"![{markdown(caption)}]({url})")
            label = escape(caption)
            figures.append(
                f"<figure><figcaption>{label}</figcaption>"
                f'<button class="zoom" aria-label="放大 {label}">'
                f'<img src="{url}" alt="{label}"></button></figure>'
            )
        pair = '<div class="pair">' + "".join(figures) + "</div>" if figures else ""
        articles.append(
            f'<article id="change-{number}"><h2>{escape(title)}</h2>'
            f"<p>{escape(row['description'])}</p>{details}{pair}</article>"
        )
    page = template.substitute(
        title=escape(data["title"]),
        intro=escape(data["intro"]),
        status=escape(data["status"]),
        nav="".join(nav),
        articles="".join(articles),
    )
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    offline = page
    for url, (original, name) in images.items():
        target = output / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(original, target)
        mime = TYPES[target.suffix.lower()]
        payload = base64.b64encode(target.read_bytes()).decode("ascii")
        offline = offline.replace(f'src="{url}"', f'src="data:{mime};base64,{payload}"')
    (output / "index.html").write_text(page, encoding="utf-8")
    (output / "FINAL_COMPARISON_OFFLINE.html").write_text(offline, encoding="utf-8")
    (output / "FINAL_COMPARISON.md").write_text("\n\n".join(md) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="已核对的条目 JSON")
    parser.add_argument("output", type=Path, help="新建报告目录")
    args = parser.parse_args()
    render(args.source, args.output)
