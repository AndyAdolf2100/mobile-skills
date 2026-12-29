"""只核对本机统计项目与数据来源，不联网、不读取数据库连接信息。"""

import argparse
import json
import os
import stat
import subprocess
import sys
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

SOURCES = ("business", "ops", "prompts")
ENVIRONMENTS = ("prod", "test", "dev")
ROOT = Path.home() / ".local/share/mobile-skills/local/data-analyst"


def check_private(path, directory=False):
    info = path.lstat()
    expected_type = stat.S_ISDIR if directory else stat.S_ISREG
    if (
        not expected_type(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
    ):
        raise ValueError("请检查本机分析目录、登记文件和说明的所有者与权限")


def git(repo, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_OPTIONAL_LOCKS"] = "0"
    return subprocess.check_output(
        ["git", "-C", str(repo), "-c", "core.fsmonitor=false", *args],
        env=env,
        stderr=subprocess.DEVNULL,
        text=True,
        timeout=10,
    ).strip()


def route(project=None, market=None, environment=None, source="business", root=ROOT):
    check_private(root, directory=True)
    profile, guide = root / "profile.json", root / "statistics.md"
    check_private(profile)
    check_private(guide)
    settings = json.loads(profile.read_text(encoding="utf-8"))
    aliases = settings.get("aliases", [])
    if not isinstance(aliases, list) or not all(
        isinstance(x, str) and x.strip() for x in aliases
    ):
        raise ValueError("请核对项目别名")
    names = [settings["project"], *aliases]
    if not names[0].strip() or (
        project is not None and project.casefold() not in [x.casefold() for x in names]
    ):
        raise ValueError("本机未登记该统计项目")
    if settings["market"] != "domestic" or market not in (None, "domestic"):
        raise ValueError("本机未登记该市场")
    env = settings.get("default_environment") if environment is None else environment
    if env not in ENVIRONMENTS or source not in SOURCES:
        raise ValueError("请明确指定已登记的环境和数据来源")
    allowed = settings["sources"].get(source)
    if not isinstance(allowed, list) or env not in allowed:
        raise ValueError("该环境尚未登记此来源，不能改查其他环境")
    try:
        ZoneInfo(settings["timezone"])
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError("请核对统计时区") from None
    repo = Path(settings["repo"]).expanduser()
    if not repo.is_absolute() or not repo.is_dir() or repo.is_symlink():
        raise ValueError("请检查统计工程目录")
    if Path(git(repo, "rev-parse", "--show-toplevel")).resolve() != repo.resolve():
        raise ValueError("登记路径必须是统计仓库根目录")
    branch = git(repo, "branch", "--show-current")
    if not branch or branch != settings["branch"]:
        raise ValueError("统计工程分支与登记不符，请核对后再查询")
    return {
        "project": settings["project"],
        "market": settings["market"],
        "environment": env,
        "default_used": environment is None,
        "source": source,
        "timezone": settings["timezone"],
        "repo": str(repo),
        "branch": branch,
        "head": git(repo, "rev-parse", "--verify", "HEAD"),
        "tracked_changes": bool(
            git(repo, "status", "--porcelain", "--untracked-files=no")
        ),
        "guide": str(guide),
    }


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # Unknown arguments can contain personal data.
        super().error("请核对项目、市场、环境和来源，每项只能指定一次")


def main():
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--project")
    parser.add_argument("--market")
    parser.add_argument("--environment", choices=ENVIRONMENTS)
    parser.add_argument("--source", choices=SOURCES, default="business")
    flags = [part.split("=", 1)[0] for part in sys.argv[1:] if part.startswith("--")]
    if len(set(flags)) != len(flags):
        parser.error("请勿重复指定项目、市场、环境或来源")
    args = parser.parse_args()
    try:
        result = route(**vars(args))
    except (
        OSError,
        subprocess.SubprocessError,
        KeyError,
        AttributeError,
        TypeError,
        json.JSONDecodeError,
        UnicodeError,
    ):
        parser.exit(2, "请核对本机 profile.json、statistics.md、时区和统计工程 Git 状态\n")
    except ValueError as exc:
        parser.exit(2, f"{exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
