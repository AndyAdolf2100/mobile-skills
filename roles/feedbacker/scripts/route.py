"""定位已登记的反馈工程及本次需要的 data 来源。只读本机登记和 Git 状态。"""

import argparse
import json
import os
import runpy
import subprocess
import sys
from pathlib import Path

ROOT = Path.home() / ".local/share/mobile-skills/local/feedbacker"
ANALYST = Path(__file__).resolve().parents[2] / "data-analyst/scripts/route.py"


def locate(project, market, environment, source):
    # Reuse the installed team's ownership checks and statistics routing. Loading
    # the module alone neither requires a data profile nor performs a query.
    data = runpy.run_path(str(ANALYST))
    profile = ROOT / "profile.json"
    data["check_private"](ROOT, directory=True)
    data["check_private"](profile)
    cfg = json.loads(profile.read_text(encoding="utf-8"))
    if (
        not isinstance(cfg["project"], str)
        or not cfg["project"].strip()
        or (project is not None and project != cfg["project"])
        or (market, environment) != (cfg["market"], cfg["environment"])
        or (market, environment) != ("domestic", "prod")
    ):
        raise ValueError("反馈项目、市场或环境不符")
    git = data["git"]
    repo = Path(cfg["repo"]).expanduser()
    python = Path(cfg["python"]).expanduser()
    if (
        not repo.is_absolute()
        or repo.is_symlink()
        or not repo.is_dir()
        or Path(git(repo, "rev-parse", "--show-toplevel")).resolve() != repo.resolve()
        or not cfg["branch"]
        or git(repo, "branch", "--show-current") != cfg["branch"]
        or not python.is_absolute()
        or not python.is_file()
        or not os.access(python, os.X_OK)
    ):
        raise ValueError("请核对反馈工程和解释器")
    lookup = repo / "scripts/lookup_feedback.py"
    guide = repo / "SKILL.md"
    records = repo / "records"
    for path in (lookup, guide):
        if (
            not path.is_file()
            or path.is_symlink()
            or repo.resolve() not in path.resolve().parents
        ):
            raise ValueError("未找到本机反馈入口")
    git(repo, "ls-files", "--error-unmatch", "scripts/lookup_feedback.py", "SKILL.md")
    if git(repo, "status", "--porcelain", "--", "scripts/lookup_feedback.py"):
        raise ValueError("本机查询脚本有改动，请先核对")
    if records.is_symlink() or git(repo, "ls-files", "--", "records"):
        raise ValueError("反馈归档目录不能为链接或纳入 Git")
    git(repo, "check-ignore", "--", "records/")
    if records.exists():
        data["check_private"](records, directory=True)
    routes = {}
    for name in source:
        if (
            name not in data["SOURCES"]
            or name in routes
            or not cfg["statistics_project"]
        ):
            raise ValueError("请核对 data 来源")
        result = data["route"](
            project=cfg["statistics_project"],
            market=market,
            environment=environment,
            source=name,
        )
        if result["timezone"] != "Asia/Shanghai":
            raise ValueError("请先核对反馈和统计的时区")
        routes[name] = result
    return {
        "project": cfg["project"],
        "market": market,
        "environment": environment,
        "timezone": "Asia/Shanghai",
        "repo": str(repo),
        "branch": cfg["branch"],
        "head": git(repo, "rev-parse", "--verify", "HEAD"),
        "guide": str(guide),
        "lookup": str(lookup),
        "python": str(python),
        "records": str(records),
        "data": routes,
    }


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # Never reflect unrecognized input, which may contain account identifiers.
        super().error("只接受项目、市场、环境和必要的数据来源，不传反馈内容或账号")


def main():
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--project")
    parser.add_argument("--market", required=True, choices=["domestic"])
    parser.add_argument("--environment", required=True, choices=["prod"])
    parser.add_argument(
        "--source", action="append", default=[], choices=["business", "ops", "prompts"]
    )
    flags = [arg.split("=", 1)[0] for arg in sys.argv[1:] if arg.startswith("--")]
    if any(
        flags.count(flag) > 1 for flag in ("--project", "--market", "--environment")
    ):
        parser.error("重复参数")
    args = parser.parse_args()
    try:
        result = locate(**vars(args))
    except (
        OSError,
        RuntimeError,
        ValueError,
        KeyError,
        AttributeError,
        TypeError,
        subprocess.SubprocessError,
    ):
        parser.exit(
            2,
            "无法核对本机反馈登记、分支、只读脚本、私有归档目录或所选 data 来源。"
            "先单独核对反馈入口，再按来源核查登记。未执行查询。\n",
        )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
