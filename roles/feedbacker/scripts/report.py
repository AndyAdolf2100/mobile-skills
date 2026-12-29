"""把已逐条核实的反馈材料渲染为独立 HTML。无网络操作，不替人判断异常。"""

import argparse
import base64
import json
import os
from html import escape
from pathlib import Path
from string import Template

ROLE = Path(__file__).resolve().parents[1]
TEMPLATE = ROLE / "assets/report.html"
STATES = {"issue": "已确认问题", "open": "待核实", "ok": "核验通过"}


def text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("缺少正文")
    return escape(value.strip())


def link(n):
    return f'<a href="#turn-{n}">第 {n} 轮</a>'


def render(case, screenshot=None):
    checks = case["checks"]
    turns = case.get("turns", [])
    if not isinstance(checks, list) or not checks or not isinstance(turns, list):
        raise ValueError("缺少核查项")
    counts = dict.fromkeys(STATES, 0)
    refs = [[] for _ in turns]
    sections, menu = [], []
    for i, check in enumerate(checks, 1):
        state = check["state"]
        label = STATES[state]
        counts[state] += 1
        title = text(check["title"])
        rounds = check.get("rounds", [])
        if (
            not isinstance(rounds, list)
            or any(type(n) is not int or not 1 <= n <= len(turns) for n in rounds)
            or len(set(rounds)) != len(rounds)
        ):
            raise ValueError("轮次引用无效")
        for n in rounds:
            refs[n - 1].append((i, state))
        links = "".join(map(link, rounds))
        menu.append(
            f'<a class="{state}" href="#item-{i}"><b>{label}</b><span>{title}</span><em>↓</em></a>'
        )
        action = {"issue": "应如何处理", "open": "还需核对", "ok": "判断边界"}[state]
        sections.append(
            f'<article class="{state}" id="item-{i}">'
            f'<div class="meta"><b>{i:02}　{label}</b><div>{links}</div></div>'
            f"<h3>{title}</h3><p>{text(check['evidence'])}</p>"
            f"<aside><strong>{action}</strong>{text(check['next'])}</aside></article>"
        )
    timeline = []
    for n, (turn, targets) in enumerate(zip(turns, refs), 1):
        links = "".join(
            f'<a class="{s}" href="#item-{i}">{STATES[s]} {i:02}</a>'
            for i, s in targets
        )
        timeline.append(
            f'<li id="turn-{n}"><div class="meta"><strong>第 {n} 轮</strong><div>{links}</div></div>'
            f"<p><b>用户</b><span>{text(turn['user'])}</span></p>"
            f"<p><b>助理</b><span>{text(turn['reply'])}</span></p></li>"
        )
    verdict = (
        "存在异常"
        if counts["issue"]
        else ("证据不足，仍需核实" if counts["open"] else "已核范围内未发现异常")
    )
    badges = "".join(
        f'<span class="{s}">{label} <b>{counts[s]}</b></span>'
        for s, label in STATES.items()
        if counts[s]
    )
    appendix = ""
    if screenshot is not None:
        if (
            screenshot.startswith(b"\xff\xd8\xff")
            and b"\xff\xda" in screenshot
            and screenshot.endswith(b"\xff\xd9")
        ):
            kind = "jpeg"
        elif (
            screenshot.startswith(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR")
            and b"IDAT" in screenshot
            and screenshot.endswith(b"IEND\xaeB\x60\x82")
        ):
            kind = "png"
        else:
            raise ValueError("请核对本地 PNG 或 JPEG")
        encoded = base64.b64encode(screenshot).decode("ascii")
        appendix = (
            '<details id="original"><summary>查看完整原图 · 仅本机</summary>'
            f'<img alt="用户提供的原始证据" src="data:image/{kind};base64,{encoded}"></details>'
        )
    return Template(TEMPLATE.read_text(encoding="utf-8")).substitute(
        scope=text(case["scope"]),
        heading=text(case["heading"]),
        summary=text(case["summary"]),
        source=text(case["source"]),
        verdict=verdict,
        badges=badges,
        menu="".join(menu),
        sections="".join(sections),
        appendix=appendix,
        nav=f'<a href="#timeline">查看 {len(turns)} 轮摘要 ↓</a>' if turns else "",
        timeline=(
            f'<h2 id="timeline">逐轮对照 <small>共 {len(turns)} 轮 · 内容为摘要</small></h2>'
            f"<ol>{''.join(timeline)}</ol>"
        )
        if turns
        else "",
        privacy="本机私有 · 含原图" if screenshot else "反馈核查",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("case", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--private-image", type=Path)
    args = parser.parse_args()
    try:
        out = args.output
        if out.suffix != ".html" or ROLE.parents[1] in out.resolve().parents:
            raise ValueError("请选仓库外的 HTML 路径")
        if args.private_image and (
            "records" not in out.resolve().parent.parts
            or out.parent.stat().st_mode & 0o077
            or out.parent.stat().st_uid != os.getuid()
        ):
            raise ValueError("原图仅保存到个人私有归档")
        content = render(
            json.loads(args.case.read_text(encoding="utf-8")),
            args.private_image.read_bytes() if args.private_image else None,
        )
        with open(
            out, "x", encoding="utf-8", opener=lambda p, flags: os.open(p, flags, 0o600)
        ) as f:
            f.write(content)
    except (KeyError, OSError, ValueError, TypeError, RuntimeError):
        parser.exit(
            2,
            "请检查核查项、轮次、私有图片及归档目录，输出须为技能仓库外的新 HTML 文件。\n",
        )
    print("已生成本地 HTML，请核对证据和可分享范围。")


if __name__ == "__main__":
    main()
