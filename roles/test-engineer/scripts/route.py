"""核对指定市场和版本的原生基线与独立测试工程，不切分支、不跑 CI。"""

import argparse
import json
import runpy
import subprocess
import sys
from pathlib import Path

ROLES = Path(__file__).resolve().parents[2]


def locate(project, market, version):
    helpers = runpy.run_path(str(ROLES / "data-analyst/scripts/route.py"))
    root = Path.home() / ".local/share/mobile-skills/local/test-engineer"
    profile = root / "profile.json"
    helpers["check_private"](root, directory=True)
    helpers["check_private"](profile)
    reg = json.loads(profile.read_text(encoding="utf-8"))
    entry = reg[market]
    if entry["project"] != project or any(
        info["project"] == project for name, info in reg.items() if name != market
    ):
        raise ValueError
    repo = Path(entry["repo"]).expanduser()
    git = helpers["git"]
    if (
        not repo.is_absolute()
        or repo.is_symlink()
        or not entry["branch"]
        or Path(git(repo, "rev-parse", "--show-toplevel")).resolve() != repo.resolve()
        or git(repo, "branch", "--show-current") != entry["branch"]
    ):
        raise ValueError
    base = json.loads(
        subprocess.check_output(
            [
                sys.executable,
                "-B",
                str(ROLES / "product-manager/scripts/route.py"),
                "--project",
                project,
                "--version",
                version,
            ],
            text=True,
            timeout=30,
            stderr=subprocess.DEVNULL,
        )
    )
    if (
        base["project_id"] != project
        or base["version"] != version
        or not base["report"].get("public_page")
        or repo.resolve()
        in {
            Path(base["report"]["repo"]).resolve(),
            *(Path(base["platforms"][p]["repo"]).resolve() for p in ("ios", "android")),
        }
        or not all(base["platforms"][p]["commit"] for p in ("ios", "android"))
    ):
        raise ValueError
    return {
        "project": project,
        "market": market,
        "version": version,
        "native": {p: base["platforms"][p] for p in ("ios", "android")},
        "prd": base["report"]["public_page"],
        "tester": str(repo),
        "branch": entry["branch"],
        "head": git(repo, "rev-parse", "--verify", "HEAD"),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--project", required=True)
    parser.add_argument("--market", required=True, choices=["domestic", "oversea"])
    parser.add_argument("--version", required=True)
    opts = parser.parse_args()
    try:
        if any(
            sum(x.split("=", 1)[0] == key for x in sys.argv[1:]) != 1
            for key in ("--project", "--version", "--market")
        ):
            raise ValueError
        print(json.dumps(locate(**vars(opts)), ensure_ascii=False, indent=2))
    except (
        KeyError,
        ValueError,
        AttributeError,
        TypeError,
        RuntimeError,
        OSError,
        subprocess.SubprocessError,
    ):
        parser.exit(
            2,
            "请核对对应市场的独立项目、测试工作树、PM 版本、正式文档和两端提交。未自动回退。\n",
        )
