"""只读定位本机 Agent 工作树及同市场业务后端。无需网络或业务凭证。"""

import argparse
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path.home() / ".local/share/mobile-skills/local/agent-engineer"
MARKETS = ("domestic", "oversea")


def load_profile(root):
    file = root / "profile.json"
    for path, kind in ((root, stat.S_ISDIR), (file, stat.S_ISREG)):
        info = path.lstat()
        if not kind(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("请检查本机工程登记的类型、所有者和私有权限")
    profile = json.loads(file.read_text(encoding="utf-8"))
    if not isinstance(profile, dict) or not profile.keys() & set(MARKETS):
        raise ValueError("本机未登记 Agent 工程")
    if all(m in profile for m in MARKETS):
        for kind in ("agent", "server"):
            cn, global_ = (profile[m][kind] for m in MARKETS)
            paths = {Path(entry["path"]).expanduser().resolve() for entry in (cn, global_)}
            if cn["name"] == global_["name"] or len(paths) != 2:
                raise ValueError("请分别登记两个市场的独立主仓和后端")
    return profile


def git(repo, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1")
    return subprocess.check_output(
        ["git", "-C", str(repo), "-c", "core.fsmonitor=false", *args],
        text=True, stderr=subprocess.DEVNULL, timeout=15, env=env,
    ).rstrip("\n")


def repository(entry):
    repo = Path(entry["path"]).expanduser()
    if not repo.is_absolute() or repo.is_symlink() or not repo.is_dir():
        raise ValueError("请核对登记的本机工程目录")
    repo = repo.resolve()
    if Path(git(repo, "rev-parse", "--show-toplevel")).resolve() != repo:
        raise ValueError("登记路径必须是 Git 工作树根目录")
    remote = entry["remote"]
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", remote):
        raise ValueError("请核对本机登记的远端名称")
    url = git(repo, "remote", "get-url", remote)
    if url.rstrip("/").rsplit("/", 1)[-1].removesuffix(".git") != entry["name"]:
        raise ValueError("仓库与登记的远端项目不符，请核对工程归属")
    return repo


def common_dir(path):
    return Path(git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()


def worktree(repo, ref, head):
    raw = git(repo, "worktree", "list", "--porcelain", "-z")
    matches = [
        Path(block.split("\0", 1)[0].removeprefix("worktree "))
        for block in raw.split("\0\0")
        if "branch " + ref in block.split("\0")
    ]
    if not matches:
        return None
    if len(matches) != 1:
        raise ValueError("目标分支对应多个工作树，先确认要使用的目录")
    path = matches[0]
    if (not path.is_dir() or path.is_symlink()
            or Path(git(path, "rev-parse", "--show-toplevel")).resolve() != path.resolve()
            or common_dir(path) != common_dir(repo)
            or git(path, "symbolic-ref", "HEAD") != ref
            or git(path, "rev-parse", "HEAD") != head):
        raise ValueError("目标工作树与已登记仓库、分支或提交不符")
    return path.resolve()


def describe(entry, branch, marker=None):
    if not isinstance(branch, str) or not branch.strip():
        raise ValueError("未登记有效分支")
    repo = repository(entry)
    ref = "refs/heads/" + branch
    git(repo, "check-ref-format", ref)
    try:
        head = git(repo, "rev-parse", "--verify", ref + "^{commit}")
    except subprocess.CalledProcessError:
        raise ValueError("未找到登记的本地分支，不能用当前目录或其他版本代替") from None
    tree = worktree(repo, ref, head)
    if marker:
        target = "deploy/market"
        if git(repo, "show", head + ":" + target).strip() != marker:
            raise ValueError("目标提交的市场标识与登记的源码仓不符")
        if tree:
            file = tree / target
            if (file.is_symlink() or file.parent.is_symlink() or not file.is_file()
                    or file.read_text(encoding="utf-8").strip() != marker):
                raise ValueError("工作树市场标识与目标提交不符，请保留现场并核查")
    return {
        "repo": str(repo), "remote": entry["remote"], "branch": branch, "head": head,
        "worktree": str(tree) if tree else None,
        "dirty": bool(git(tree, "status", "--porcelain")) if tree else None,
    }


def route(market, version=None, *, root=ROOT):
    profile = load_profile(root)
    if market not in MARKETS or market not in profile:
        raise ValueError("本机未登记该业务市场")
    target = profile[market]
    source, branch = market, "main"
    server = target["server"]
    server_branch = server["branch"]
    if version is not None:
        spec = target["versions"].get(version)
        if not spec:
            raise ValueError("该市场未登记此版本，请核对版本和实际工作树")
        source, branch = spec.get("source_market", market), spec["branch"]
        server_branch = spec.get("server_branch", server_branch)
        if not isinstance(branch, str) or (market == "domestic" and branch.startswith("oversea-")):
            raise ValueError("分支与业务市场不符")
        if branch == "main" or (source != market and not (
            market == "oversea" and source == "domestic" and branch == "oversea-" + version
        )):
            raise ValueError("版本分支与市场不符，请核对登记")
    agent = profile[source]["agent"]
    result = describe(agent, branch, source)
    backend = describe(server, server_branch)
    return {
        "project": target["project"], "market": market, "version": version,
        "source_market": source, "agent": result, "server": backend,
        "shared_development": source != market,
        "main_auto_release": branch == "main",
    }


def deployment(market, environment, *, root=ROOT):
    """Expected routing only. Do not read env files or infer runtime state from Git."""
    profile = load_profile(root)
    if market not in MARKETS or market not in profile:
        raise ValueError("本机未登记该业务市场")
    target = profile[market]
    result = {"market": market, "environment": environment, "live_verified": False}
    if environment == "prod":
        agent = describe(target["agent"], "main", market)
        # Only inspect tracked paths in the selected commit, never read the private files.
        files = set(git(agent["repo"], "ls-tree", "-r", "--name-only", agent["head"],
                        "--", "Dockerfile", "deploy/docker/prod").splitlines())
        embedded = "deploy/docker/prod/embedded/"
        result.update(
            agent=agent, release="main → ACR → Kubernetes", dockerfile="Dockerfile",
            build_context=".", build_target="prod", database_environment="prod",
            root_dockerfile_present="Dockerfile" in files,
            embedded_profile_present=embedded + "env.prod" in files,
            domestic_key_present=embedded + "login-public.pem" in files,
        )
        return result
    if environment not in ("dev", "test"):
        raise ValueError("请核对目标环境")
    domestic = market == "domestic"
    result.update(
        release="paired-dev-test", dockerfile="deploy/ci/Dockerfile.offline",
        config_file=("" if domestic else "global_") + environment + ".env",
        port=(8466 if domestic else 9466) - int(environment == "test"),
        database_environment=environment if domestic else "prod",
    )
    if domestic:
        names = target["databases"]
        for engine in ("mysql", "postgresql"):
            values = [names[key][engine] for key in ("dev", "test")]
            if not all(re.fullmatch(r"[A-Za-z0-9_-]+", v) for v in values) or values[0] == values[1]:
                raise ValueError("国内 dev 和 test 的 MySQL 及 PostgreSQL 必须分库")
            result[engine] = names[environment][engine]
    return result


class Parser(argparse.ArgumentParser):
    def error(self, message):
        super().error("请指定 --list 或用 --market 选择市场，并指定 --main、--version 或 --environment")


def main():
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--market", choices=MARKETS)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--list", action="store_true")
    group.add_argument("--main", action="store_true")
    group.add_argument("--version")
    group.add_argument("--environment", choices=("dev", "test", "prod"))
    flags = [a.split("=", 1)[0] for a in sys.argv[1:] if a.startswith("--")]
    if len(flags) != len(set(flags)):
        parser.error("请勿重复指定参数")
    args = parser.parse_args()
    if args.list == bool(args.market):
        parser.error("市场参数不完整")
    try:
        if args.list:
            profile = load_profile(ROOT)
            result = {k: sorted(profile[k]["versions"]) for k in MARKETS if k in profile}
        elif args.environment:
            result = deployment(args.market, args.environment)
        else:
            result = route(args.market, args.version)
    except (OSError, subprocess.SubprocessError, KeyError, TypeError, AttributeError,
            json.JSONDecodeError, UnicodeError):
        parser.exit(2, "请核对本机登记、工作树、远端名称及 deploy/market 文件\n")
    except ValueError as exc:
        parser.exit(2, f"{exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
