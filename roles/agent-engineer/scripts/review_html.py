"""将标准输入中的脱敏复盘 JSON 写为本机离线 HTML。只接受统计和分析结论。"""

import fcntl
import json
import os
import re
import stat
import sys
import tempfile
from datetime import datetime, timedelta
from html import escape
from pathlib import Path

ROOT = Path.home() / "workspace/backend/agent-reviews"
FIELDS = {"end", "status", "metrics", "summary", "issues", "limits"}
HARNESS = ("工具", "循环", "记忆", "把关")
METRICS = {"inputs", "owners", "replies", "results", "empty", "repeats"}
ITEM = {"priority", "title", "evidence", "cause", "action", "check"}
STEPS = {"request": "用户需求", "observed": "实际表现", "expected": "期望表现"}
# Reject common accidental disclosures. Callers still have to paraphrase before rendering.
PRIVATE = re.compile(
    r"(?i)https?://|[\w.+-]+@[\w.-]+\.[a-z]+|\d{10,}|(?:用户\s*ID|user_?id|owner_?id)\s*[：:=]?\s*\d+|账号\s*[：:=]?\s*\d{4,}"
    r"|(?:密钥|token|password|cookie)\s*[=:：]|[\x00-\x08\x0b-\x1f\u202a-\u202e\u2066-\u2069]"
)


def require(condition):
    if not condition:
        raise ValueError("请核对脱敏字段、时段和统计口径")


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs))
    return obj


def breakdown(m):
    n, replies, results, empty = (
        m[k] for k in ("inputs", "replies", "results", "empty")
    )
    both = replies + results + empty - n
    return {
        "正文＋结果": both,
        "仅正文": replies - both,
        "仅结果": results - both,
        "均无": empty,
    }


def parse(raw):
    def text(s):
        require(isinstance(s, str) and s.strip() and not PRIVATE.search(s))

    require(len(raw) <= 131072)
    data = json.loads(raw, object_pairs_hook=unique)
    require(isinstance(data, dict) and data.keys() in (FIELDS, FIELDS | {"harness"}))
    if "harness" in data:
        checks = data["harness"]
        require(isinstance(checks, dict) and checks.keys() == set(HARNESS))
        for value in checks.values():
            text(value)
    require(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T(?:08|22):00", data["end"]))
    datetime.fromisoformat(data["end"])
    text(data["summary"])
    text(data["limits"])
    m, issues = data["metrics"], data["issues"]
    require(isinstance(issues, list))
    if data["status"] == "unavailable":
        require(m is None and not issues)
        return data
    require(data["status"] == "ok" and isinstance(m, dict) and m.keys() == METRICS)
    for key, value in m.items():
        if key in {"owners", "repeats"} and value is None:
            continue
        require(type(value) is int and value >= 0)
    n, users, repeats = m["inputs"], m["owners"], m["repeats"]
    require(not issues or n > 0)
    require(min(breakdown(m).values()) >= 0)
    require((users is None) == (repeats is None))
    if users is not None:
        require((n == 0 or users > 0) and users + repeats <= n)
    for issue in issues:
        require(isinstance(issue, dict) and issue.keys() in (ITEM, ITEM | {"example"}))
        require(issue["priority"] in ("P0", "P1", "P2"))
        for key in ITEM:
            text(issue[key])
        if "example" in issue:
            example = issue["example"]
            require(isinstance(example, dict) and example.keys() == STEPS.keys())
            for value in example.values():
                text(value)
    return data


CSS = """
*{box-sizing:border-box}
body{margin:0;background:#f5f6f2;color:#18352f;font:16px/1.7 -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif;overflow-wrap:anywhere}
main{max-width:960px;margin:auto;padding:30px 20px 60px}
nav,.line{display:flex;gap:8px 16px;flex-wrap:wrap;align-items:center}
.unit{display:inline-block}nav{justify-content:space-between;margin-bottom:24px;font-size:14px;color:#456159}
nav b:before{content:"";display:inline-block;background:#147564;border-radius:50%;width:10px;height:10px;margin-right:9px}
h1,h2,h3,p,figure,dl,dd{margin:0}
h1{font-size:30px;line-height:1.3;letter-spacing:-.5px}h2{font-size:20px;line-height:1.5}p{margin-top:8px}
article,section,.entry{background:white;padding:24px;border:1px solid #dce3de;border-radius:18px;margin-top:16px}
a{color:#006653;text-underline-offset:4px}a:focus-visible{outline:3px solid #297bdf;outline-offset:2px}
.entry{display:block;text-decoration:none;position:relative;padding-right:48px;color:inherit}
.entry:after{content:"→";position:absolute;top:20px;right:20px;color:#147564;font-size:20px}
.entry:hover{border-color:#147564;background:#fafefc}
.tag{color:#0d6655;background:#dff3e9;padding:2px 10px;font-size:14px;font-weight:600;border-radius:8px}
.pm{color:#4e4e90;background:#eeedfe}.P1{color:#864708;background:#fff1da}.P0{color:#a1282d;background:#ffeaec}
small,figcaption,footer,dt,.note{font-size:14px;color:#536960}
footer{margin-top:24px;padding:0 4px}
.intro{background:#104c42;color:#fff;border:0}.intro small{color:#d4e8df}.intro p{font-size:20px;font-weight:600}
.stats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px;margin-bottom:20px}
.stats dd{font-size:26px;font-weight:600;line-height:1.4}
figure{padding-top:18px;border-top:1px solid #dde4de}
.bar{display:grid;align-items:center;grid-template-columns:6em 1fr 6em 4em;gap:8px;font-size:14px;margin-top:12px}
.bar b,.bar small{text-align:right;font-variant-numeric:tabular-nums}.bar svg{width:100%;height:12px}
figcaption{margin-top:16px}
article .line{margin-bottom:16px}
article dl{display:grid;grid-template-columns:5em 1fr;gap:12px;margin-top:16px}article dt{padding-top:2px;font-weight:600}
.flow{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:24px;margin-top:10px}
.flow div{position:relative;background:#f4f6f4;border-radius:12px;padding:12px}.flow div:last-child{background:#e9f6ef}
.flow div+div:before{content:"→";position:absolute;left:-20px;top:calc(50% - 14px);color:#537069}
.flow dt{font-weight:600}
@media(max-width:620px){
 main{padding:18px 12px 36px}nav{margin-bottom:16px}h1{font-size:24px}h2,.intro p{font-size:18px}
 article,section,.entry{padding:16px;border-radius:14px}.entry{padding-right:34px}.entry:after{right:12px;top:14px}
 .stats{grid-template-columns:repeat(2,minmax(0,1fr))}
 .bar{grid-template-columns:5em 1fr 3.6em 3.8em;gap:4px}
 article dl,.flow{grid-template-columns:1fr}article dl{gap:2px}article dt{margin-top:8px}
 .flow{gap:24px}.flow div+div:before{content:"↓";left:50%;top:-26px}
}
@media print{body{background:#fff}.intro,.intro small{background:#fff;color:inherit}article,figure{break-inside:avoid}nav a{display:none}}
"""


def page(title, body, detail=False):
    link = '<a href="../index.html">← 全部复盘</a>' if detail else "本地归档"
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} · 穿搭 Agent 使用复盘</title><style>{CSS}</style></head>
<body><main><nav><b>爱搭衣橱 · Agent 工程</b>{link}</nav>{body}
<footer>数据来源为 data · 爱搭衣橱国内正式 · 用户输入导出，按北京时间记录时间，剔除测试账号和已删除会话。
只统计已保存的非空输入，含起点、不含终点。此页仅供本机查看。</footer></main></body></html>"""


def period(end):
    stamp = datetime.fromisoformat(end)
    start = stamp - timedelta(hours=10 if stamp.hour == 8 else 14)
    return f"{start:%Y-%m-%d %H:%M} 至 {stamp:%Y-%m-%d %H:%M}<span class=unit>（北京时间）</span>"


def chart(m):
    n = m["inputs"]
    tiles = ""
    for key, name in (
        ("inputs", "用户输入"),
        ("owners", "去重账号"),
        ("replies", "有回复正文"),
        ("repeats", "5 分钟内重复输入"),
    ):
        value = "—" if m[key] is None else f"{m[key]:,}"
        tiles += f"<div><dt>{name}</dt><dd>{value}</dd></div>"
    bars = ""
    for (name, value), color in zip(
        breakdown(m).items(), ("#147564", "#637bb5", "#aa7722", "#bf5555")
    ):
        pct = value * 100 / n if n else 0
        label = f"{pct:.1f}%" if n else "—"
        bars += f"""<div class="bar"><span>{name}</span><svg aria-hidden="true">
<rect width="100%" height="12" rx="5" fill="#edf1ee"/>
<rect width="{pct:.5f}%" height="12" rx="5" fill="{color}"/></svg><b>{value:,}</b><small>{label}</small></div>"""
    return f"""<section><dl class="stats">{tiles}</dl>
<figure><h2>图 1　首次回复与返回结果</h2>
<small>共 {n:,} 条输入，每条只计入一类。其中 {m["results"]:,} 条有返回结果。</small>
{bars}<figcaption>条长表示占全部输入的比例，颜色只区分四类记录。正文取首次保存的回复。返回结果含搭配、提醒、快捷追问和待确认等标记，不能证明送达或任务完成。
均无表示导出两栏为空，不能直接认定失败。重复输入只统计本时段同一账号 5 分钟内再次发送相同内容的后续记录，可能包括主动重试或正常换搭。账号信息不全或比例分母为零时，相应数值显示为「—」。</figcaption></figure></section>"""


def finding(i, item):
    priority = item["priority"]
    body = f"""<article><div class="line"><span class="tag {priority}">{priority}</span>
<h2>{escape(item["title"])}</h2></div><p><b>证据 {i:02d}　</b>{escape(item["evidence"])}</p>"""
    if "example" in item:
        steps = "".join(
            f"<div><dt>{label}</dt><dd>{escape(item['example'][key])}</dd></div>"
            for key, label in STEPS.items()
        )
        body += f'<p class="note">场景示意 · 脱敏概括</p><dl class="flow">{steps}</dl>'
    fields = (("cause", "可能原因"), ("action", "优化建议"), ("check", "验证方法"))
    return (
        body
        + "<dl>"
        + "".join(
            f"<dt>{label}</dt><dd>{escape(item[key])}</dd>" for key, label in fields
        )
        + "</dl></article>"
    )


def label(d):
    return "早报" if d["end"].endswith("08:00") else "晚报"


def overview(d):
    if d["status"] == "unavailable":
        return "数据未取得"
    return f"{d['metrics']['inputs']:,} 条输入 · {len(d['issues'])} 项观察"


def detail(d):
    end = d["end"]
    title = f"{end[:10]}　{label(d)}"
    body = f"""<h1>{title}</h1><p class="note">{period(end)}</p>
<section class="intro"><small class="line"><span>穿搭 Agent 使用复盘</span><span>{overview(d)}</span></small><p>{escape(d["summary"])}</p></section>"""
    if d["metrics"]:
        body += chart(d["metrics"])
    if d["issues"]:
        body += '<p class="note">优先级按建议处理顺序排列。红色 P0 需优先排查，橙色 P1 建议近期处理，绿色 P2 可排期优化。箭头表示场景对照顺序。</p>'
    for i, item in enumerate(sorted(d["issues"], key=lambda x: x["priority"]), 1):
        body += finding(i, item)
    if "harness" in d:
        checks = "".join(
            f"<dt>{k}</dt><dd>{escape(d['harness'][k])}</dd>" for k in HARNESS
        )
        body += f"<article><h2>Harness 检查</h2><dl>{checks}</dl></article>"
    body += f"<section><h2>分析范围与局限</h2><p>{escape(d['limits'])}</p></section>"
    return page(title, body, detail=True)


def index(reports):
    body = f"""<h1>穿搭 Agent 使用复盘</h1><p class="note">每天 08:00 和 22:00 更新　·　北京时间　·　共 {len(reports)} 期</p>"""
    for end, d in sorted(reports.items(), reverse=True):
        night = "pm" if label(d) == "晚报" else ""
        body += f"""<a class="entry" href="{location(end)}.html">
<div class="line"><span class="tag {night}">{label(d)}</span>
<b>{end.replace("T", " ")}</b><small>{overview(d)}</small></div><p>{escape(d["summary"])}</p></a>"""
    return page("本地归档", body)


def location(end):
    return f"{end[:10]}/{end[11:13]}00"


def private_directory(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.lstat()
    require(
        stat.S_ISDIR(info.st_mode)
        and info.st_uid == os.getuid()
        and not info.st_mode & 0o077
    )


def atomic(path, content):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(content.encode("utf-8"))
            stream.flush()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def save(report, root=ROOT):
    data = parse(report)
    end = data["end"]
    private_directory(root)
    fd = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        path = root / location(end)
        private_directory(path.parent)
        reports = {}
        for day in root.iterdir():
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day.name):
                continue
            private_directory(day)
            for slot in ("0800.json", "2200.json"):
                item = day / slot
                if not item.exists() and not item.is_symlink():
                    continue
                info = item.lstat()
                require(
                    stat.S_ISREG(info.st_mode)
                    and info.st_uid == os.getuid()
                    and not info.st_mode & 0o077
                )
                old = parse(item.read_bytes())
                require(item == root / (location(old["end"]) + ".json"))
                reports[old["end"]] = old
        if (
            data["status"] == "unavailable"
            and reports.get(end, {}).get("status") == "ok"
        ):
            raise ValueError("保留已成功时段")
        reports[end] = data
        html, archive = detail(data), index(reports)
        encoded = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        require(len(encoded.encode("utf-8")) <= 131072)
        atomic(path.with_suffix(".json"), encoded)
        atomic(path.with_suffix(".html"), html)
        atomic(root / "index.html", archive)
        return path.with_suffix(".html")
    finally:
        os.close(fd)


if __name__ == "__main__":
    try:
        require(len(sys.argv) == 1)
        print(save(sys.stdin.buffer.read(131073)))
    except (OSError, ValueError, TypeError, RecursionError):
        sys.exit("未生成复盘。请核对脱敏字段、时段、数据口径、已有成功记录与目录权限。")
