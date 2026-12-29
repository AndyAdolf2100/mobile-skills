"""Exercise the report workflow in a disposable local Git repository only."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from prepare_version import prepare

ROOT = Path(__file__).resolve().parents[3]
DEMO = ROOT / "roles/product-manager/assets/demo"
RENDER = ROOT / "shared/final-version-comparison/scripts/render_report.py"
CHANNELS = {"dingtalk": "钉钉", "wechat": "微信"}
REQUEST = "2.1.8 把「我的清单」右上角的「＋」改成「新建」，点击不变。"
EVENT = {"group": "demo", "sender": "owner", "id": "m1", "time": 2, "text": REQUEST}


def receive(channel, event, seen):
    # Simulated, already authenticated platform events. No external input.
    if event["group"] != "demo" or event["sender"] != "owner" or event["time"] < 1:
        return False
    key = channel, event["group"], event["id"]
    if key in seen or not event["text"].strip():
        return False
    seen.add(key)
    return True


def git(repo, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    return subprocess.check_output(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=Demo",
            "-c",
            "user.email=demo@example.invalid",
            "-c",
            "core.hooksPath=" + os.devnull,
            *args,
        ],
        env=env,
    )


def manifest(folder):
    return {
        p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


def verify(site, expected):
    if not expected or manifest(site) != expected:
        raise ValueError("模拟站点内容与本次报告不一致，停止回传")


def simulate(output, channel):
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    steps = []
    trace = {"mode": "本地模拟，无真实消息或部署", "channel": CHANNELS[channel], "steps": steps}
    seen = set()
    if not receive(channel, EVENT, seen):
        raise ValueError("模拟消息未通过检查")
    steps.append({"模拟收件": REQUEST, "模拟回执": "已收到 2.1.8 的按钮调整需求。"})
    if receive(channel, EVENT, seen):
        raise ValueError("重复消息未拦截")

    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "reports"
        repo.mkdir()
        git(repo, "init", "-q", "-b", "report")
        # This fixture stands in for a reviewed baseline, not an actual app build.
        baseline = {"version": "2.1.7", "label": "＋", "destination": "create"}
        (repo / "baseline.json").write_text(json.dumps(baseline), encoding="utf-8")
        git(repo, "add", "baseline.json")
        git(repo, "commit", "-qm", "Record the fictional baseline")
        before = json.loads(git(repo, "show", "refs/heads/report:baseline.json"))
        proposed = {"version": "2.1.8", "label": "新建", "destination": "create"}
        changes = [k for k in ("label", "destination") if proposed[k] != before[k]]
        if changes != ["label"]:
            raise ValueError("模拟需求与基线差异不符，请核对")
        steps.append(
            {
                "模拟核对": "只更换按钮文案，原入口不变。实际 App 待实现。",
                "before": before,
                "proposal": proposed,
                "changed": changes,
            }
        )

        worktree = Path(tmp) / "draft"
        branch = "docs/" + proposed["version"]
        info = prepare(repo, "refs/heads/report", branch, worktree)
        steps.append({"临时文档分支": branch, "基线": info["base_commit"]})
        source = worktree / "docs" / proposed["version"]
        shutil.copytree(DEMO, source)
        route = "public/version-" + before["version"] + "-to-" + proposed["version"]
        package = worktree / route
        subprocess.run(
            [sys.executable, str(RENDER), str(source / "entries.json"), str(package)], check=True
        )
        expected = manifest(package)
        git(worktree, "add", "docs", route)
        git(worktree, "commit", "-qm", "Build the synthetic comparison")
        git(repo, "merge", "--ff-only", "-q", branch)
        revision = git(repo, "rev-parse", "refs/heads/report").decode().strip()
        steps.append({"本地报告提交": revision, "渲染器": "final-version-comparison"})

        # Export only the reviewed paths from the simulated release commit.
        site = output / "site"
        for name in expected:
            path = site / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(git(repo, "show", f"{revision}:{route}/{name}"))
        verify(site, expected)
        steps.append({"本地站点逐文件核对": expected})
        steps.append(
            {
                "模拟回传": "2.1.8 画圈文档已生成，需求待实现。",
                "会话": EVENT["group"],
                "本地链接": "site/index.html",
            }
        )
    (output / "trace.json").write_text(
        json.dumps(trace, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return trace


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", choices=CHANNELS, default="dingtalk")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        simulate(args.output, args.channel)
    except (FileExistsError, ValueError) as exc:
        parser.error(str(exc))
    print(f"本地{CHANNELS[args.channel]}模拟通过，未联网或发送消息。{args.output}/site/index.html")
