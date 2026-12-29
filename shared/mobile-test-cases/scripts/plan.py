"""核对固定提交的源码锚点，将分端场景拆成独立功能和 UI 用例。"""

import argparse
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path


def plan(data):
    cases = data["cases"]
    market, version, platform, commit = (
        data[k] for k in ("market", "version", "platform", "commit")
    )
    if (
        market not in ("domestic", "oversea")
        or platform not in ("ios", "android")
        or not re.fullmatch(r"[0-9]+(?:\.[0-9]+){2,3}", version)
        or not re.fullmatch(r"[0-9a-f]{40}", commit)
        or not cases
        or not isinstance(cases, list)
    ):
        raise ValueError("版本或场景有误")
    seen = set()
    titles = set()
    groups = set()
    items = []
    for c in cases:
        if any(
            not isinstance(c[k], str) or not c[k].strip()
            for k in ("id", "title", "pre", "steps", "function", "ui", "source")
        ):
            raise ValueError("用例信息不完整")
        key = c["id"]
        if (
            not re.fullmatch(r"[A-Za-z0-9_-]+", key)
            or key in seen
            or c["title"] in titles
            or c["priority"] not in ("P0", "P1", "P2")
            or type(c["group"]) is not int
            or c["group"] <= 0
            or not re.fullmatch(r"[^:\n]+:[1-9][0-9]*", c["source"])
            or c["function"] == c["ui"]
        ):
            raise ValueError("编号、分组、断言或证据无效")
        seen.add(key)
        titles.add(c["title"])
        groups.add(c["group"])
        for kind, label in (("function", "F"), ("ui", "UI")):
            items.append(
                {
                    "id": label + "-" + key,
                    "title": c["title"],
                    "kind": kind,
                    "expected": c[kind],
                    "pre": c["pre"],
                    "steps": c["steps"],
                    "priority": c["priority"],
                    "group": c["group"],
                    "source": c["source"],
                }
            )
    if (
        not isinstance(data["groups"], list)
        or any(type(g) is not int or g <= 0 for g in data["groups"])
        or len(groups) != len(data["groups"])
        or groups != set(data["groups"])
    ):
        raise ValueError("存在缺失或越界的需求组")
    revision = hashlib.sha256(
        json.dumps(data, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()
    return {
        "market": market,
        "version": version,
        "platform": platform,
        "commit": commit,
        "revision": revision,
        "items": items,
    }


def verify_sources(result, repo):
    def git(*args):
        return subprocess.check_output(
            ["git", "-C", str(repo), *args],
            timeout=30,
            stderr=subprocess.DEVNULL,
            env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
        )

    cache = {}
    files = git("ls-tree", "-rz", "--name-only", result["commit"]).decode().split("\0")
    for row in result["items"]:
        name, line = row["source"].rsplit(":", 1)
        if name not in cache:
            matches = [f for f in files if f == name or f.endswith("/" + name)]
            if len(matches) != 1:
                raise ValueError("无法唯一定位 " + row["id"])
            cache[name] = (
                git("show", result["commit"] + ":" + matches[0]).decode().splitlines()
            )
        lines = cache[name]
        if int(line) > len(lines) or not lines[int(line) - 1].strip():
            raise ValueError("无法核实行号 " + row["id"])


def read_cases(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    if path.resolve().parts[-4:-1] != (
        data["market"],
        data["version"],
        data["platform"],
    ):
        raise ValueError("文件夹和市场、版本、平台不符")
    return data


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("cases", type=Path)
    p.add_argument("--repo", required=True, type=Path)
    p.add_argument("--output", type=Path)
    args = p.parse_args()
    try:
        data = read_cases(args.cases)
        result = plan(data)
        verify_sources(result, args.repo)
        if args.output:
            with args.output.open("x", encoding="utf-8") as f:
                json.dump(result, f, ensure_ascii=False, indent=2)
    except (
        KeyError,
        TypeError,
        ValueError,
        OSError,
        subprocess.SubprocessError,
    ) as exc:
        p.exit(
            2,
            "请核对基线、来源、编号、场景完整性或新文件路径。"
            + (str(exc) if type(exc) is ValueError else "")
            + "\n",
        )
    print(
        result["market"],
        result["version"],
        result["platform"],
        len(data["cases"]),
        "场景，",
        len(result["items"]),
        "条待测。源码位置已核对。",
    )
