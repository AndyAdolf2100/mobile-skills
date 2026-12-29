"""从已核实的本地基线准备独立的版本文档工作树。"""

import argparse
import json
import os
import re
import subprocess
from pathlib import Path


def _git(repo, *args):
    # 避免调用方的工作树变量、Git 钩子或部分克隆触发意外修改或下载。
    env = os.environ.copy()
    for name in (
        "GIT_DIR",
        "GIT_COMMON_DIR",
        "GIT_WORK_TREE",
        "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    ):
        env.pop(name, None)
    env.update(GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0", GIT_NO_REPLACE_OBJECTS="1")
    result = subprocess.run(
        ["git", "-C", str(repo), "-c", "core.hooksPath=" + os.devnull, *args],
        env=env,
        capture_output=True,
        check=False,
    )
    if args[0] == "merge-base" and result.returncode == 1:
        raise ValueError("两条历史没有可核实的共同提交，请核对基线、分支或浅克隆范围")
    if result.returncode:
        reason = os.fsdecode(result.stderr).strip() or "请核对 Git 参数和本地引用"
        raise ValueError(f"git {args[0]} 失败。{reason}")
    return os.fsdecode(result.stdout).rstrip("\n")


def _base_commit(repo, base):
    if base.startswith(("refs/heads/", "refs/remotes/", "refs/tags/")):
        _git(repo, "check-ref-format", base)
        oid = _git(repo, "show-ref", "--hash", "--verify", base)
        return _git(repo, "rev-parse", "--verify", oid + "^{commit}")
    if re.fullmatch(r"(?:[a-fA-F0-9]{40}|[a-fA-F0-9]{64})", base):
        oid = _git(repo, "rev-parse", "--verify", base + "^{commit}")
        if oid == base.lower():
            return oid
    raise ValueError("基线必须是完整分支、远端跟踪或标签引用，或完整提交号")


def prepare(repo: Path, base: str, branch: str, worktree: Path) -> dict:
    """只使用本地引用。created 表示本次是否新增工作树。"""
    if any(re.search(r"[\x00-\x1f\x7f]", str(v)) for v in (repo, base, branch, worktree)):
        raise ValueError("路径、基线及分支名不能包含控制字符")
    if branch.startswith(("-", "refs/")) or branch in ("HEAD", "@"):
        raise ValueError("请提供本地目标分支短名，例如 docs/2.1.8")
    repo = repo.expanduser().resolve(strict=True)
    if Path(_git(repo, "rev-parse", "--show-toplevel")).resolve() != repo:
        raise ValueError("请指定原工作树根目录")
    if worktree.expanduser().is_symlink():
        raise ValueError("目标目录不能是符号链接")
    target = worktree.expanduser().resolve()
    if repo == target or repo in target.parents or target in repo.parents:
        raise ValueError("请在原工作树外指定独立目录")
    ref = "refs/heads/" + branch
    _git(repo, "check-ref-format", ref)
    commit = _base_commit(repo, base)
    refs = {}
    for line in _git(
        repo, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads", "refs/remotes"
    ).split("\n"):
        if line:
            key, value = line.split(" ")
            refs[key] = value
    head = refs.get(ref)
    tracked = {f"refs/remotes/{remote}/{branch}" for remote in _git(repo, "remote").splitlines()}
    for key, remote in refs.items():
        same_name = key.startswith("refs/remotes/") and key.split("/", 3)[-1] == branch
        if (key in tracked or same_name) and (
            not head or _git(repo, "merge-base", remote, head) != remote
        ):
            raise ValueError(f"请先核对同名远端跟踪分支 {key}，本地缺失、落后或已分叉")
    if head and _git(repo, "merge-base", commit, head) != commit:
        raise ValueError("目标分支未包含当前基线，请先核对基线更新或分叉情况")
    existing = False
    for entry in _git(repo, "worktree", "list", "--porcelain", "-z").split("\0\0"):
        if not entry:
            continue
        name, *fields = entry.split("\0")
        path = Path(name[len("worktree ") :]).resolve()
        owns_branch = "branch " + ref in fields
        if path == target and owns_branch:
            if any(f.startswith(("locked", "prunable")) for f in fields):
                raise ValueError("目标工作树已锁定或失效，请核对")
            existing = True
        elif path == target or owns_branch or path in target.parents:
            raise ValueError(f"目录或分支已被其他工作树占用，请核对 {path}")
    if not existing:
        if target.exists() and (not target.is_dir() or any(target.iterdir())):
            raise ValueError("目标目录已被占用，请提供空目录或新路径")
        if head:
            _git(repo, "worktree", "add", str(target), branch)
        else:
            _git(repo, "worktree", "add", "-b", branch, str(target), commit)
    if (
        Path(_git(target, "rev-parse", "--show-toplevel")).resolve() != target
        or _git(target, "symbolic-ref", "HEAD") != ref
        or _git(target, "rev-parse", "HEAD") != (head or commit)
        or _git(target, "rev-parse", "--path-format=absolute", "--git-common-dir")
        != _git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
    ):
        raise ValueError("目标目录与预期仓库、分支或提交不一致，请核对")
    if _git(target, "status", "--porcelain", "-z", "--untracked-files=all"):
        raise ValueError("目标工作树有未提交的改动，请核对并保留现有内容")
    return {
        "base_commit": commit,
        "head_commit": head or commit,
        "branch": branch,
        "worktree": str(target),
        "created": not existing,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True, help="原工作树根目录")
    parser.add_argument("--base", required=True, help="完整引用或完整提交号")
    parser.add_argument("--branch", required=True, help="目标分支短名")
    parser.add_argument("--worktree", type=Path, required=True, help="独立工作树路径")
    try:
        print(json.dumps(prepare(**vars(parser.parse_args())), ensure_ascii=False))
    except (OSError, ValueError) as error:
        parser.error(str(error))
