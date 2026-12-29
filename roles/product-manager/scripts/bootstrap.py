"""离线准备或检查产品经理工作区。不会连接报告站点、机器人或密钥服务。"""

import argparse
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

from credential_status import check_oss

MIN_PYTHON = (3, 9)
ROOT = Path(__file__).resolve().parents[3]
REQUIRED = (
    "roles/product-manager/scripts/pm_model.py",
    "roles/product-manager/references/access.md",
    "roles/product-feature-news/SKILL.md",
    "roles/product-feature-news/agents/openai.yaml",
    "roles/product-feature-news/references/delivery.md",
    "roles/product-feature-news/scripts/research.py",
    "roles/product-manager/scripts/inbox.py",
    "roles/product-manager/references/product-work.md",
    "roles/product-manager/scripts/prd.py",
    "roles/product-manager/scripts/sync_prd.py",
    "roles/product-manager/scripts/credential_status.py",
    "roles/product-manager/references/prd.md",
    "roles/product-manager/scripts/route.py",
    "roles/product-manager/references/routing.md",
    "shared/red-circle-docs/SKILL.md",
    "shared/red-circle-docs/scripts/annotate.py",
    "shared/red-circle-docs/scripts/capture_marked.cjs",
    "shared/oss-upload/SKILL.md",
    "shared/oss-upload/scripts/oss_upload.py",
    "shared/report-publish/SKILL.md",
    "shared/report-publish/scripts/prepare_public.py",
    "roles/product-manager/references/review.md",
    "roles/product-manager/references/environment.md",
    "roles/product-manager/scripts/inspect_mobile.py",
    "roles/product-manager/assets/gitlab/preview.yml",
    "roles/product-manager/assets/gitlab/package.sh",
    "roles/product-manager/assets/gitlab/activate.sh",
    "roles/product-manager/SKILL.md",
    "roles/product-manager/scripts/simulate.py",
    "roles/product-manager/scripts/prepare_version.py",
    "roles/product-manager/assets/demo/entries.json",
    "roles/product-manager/assets/demo/assets/before.svg",
    "roles/product-manager/assets/demo/assets/after.svg",
    "roles/product-manager/references/mobile-setup.md",
    "roles/product-manager/references/version-delivery.md",
    "shared/final-version-comparison/SKILL.md",
    "shared/final-version-comparison/references/screenshots.md",
    "shared/final-version-comparison/scripts/select_screenshots.py",
    "shared/final-version-comparison/scripts/render_report.py",
    "shared/final-version-comparison/scripts/report.html",
)
NATIVE = ("ios_repo_path", "android_repo_path")
FIELDS = (
    "product",
    "version",
    "platforms",
    *NATIVE,
    "report_repo",
    "source_branch",
    "publish_branch",
    "ci",
    "site",
    "reader_permissions",
    "channel",
    "inbound",
    "outbound",
    "conversation",
    "authorized_senders",
    "receive_from",
    "permissions",
    "secret_refs",
)


def git_version():
    try:
        output = subprocess.check_output(["git", "--version"], text=True, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.CalledProcessError):
        return ""
    match = re.search(r"git version (\d+)\.(\d+)", output)
    return output.strip() if match and tuple(map(int, match.groups())) >= (2, 31) else ""


def native_issues(workspace, project):
    issues = {}
    roots = []
    for key in NATIVE:
        value = project.get(key)
        if not isinstance(value, str) or not value.strip():
            issues[key] = "请提供本端项目的本地目录"
            continue
        try:
            path = workspace / Path(value).expanduser()
            if not path.is_dir():
                issues[key] = "请核对本端项目路径，未找到可用目录"
                continue
            info = path.stat()
            roots.append((info.st_dev, info.st_ino))
        except (OSError, ValueError, RuntimeError):
            issues[key] = "请核对本端项目路径及读取权限"
    if len(roots) == 2 and roots[0] == roots[1]:
        return dict.fromkeys(NATIVE, "两端指向同一目录，请分别指定 iOS 和 Android 项目子目录")
    return issues


def bootstrap(workspace, check=False):
    workspace = Path(workspace).expanduser().resolve()
    if (
        workspace == ROOT
        or ROOT in workspace.parents
        or not workspace.name
        or any((p / ".git").exists() for p in (workspace, *workspace.parents))
    ):
        raise ValueError("请在所有项目仓库之外指定独立工作区")
    missing = []
    git = git_version()
    if not git:
        missing.append("Git >= 2.31")
    if sys.version_info[:2] < MIN_PYTHON:
        missing.append("Python >= " + ".".join(map(str, MIN_PYTHON)))
    missing.extend(path for path in REQUIRED if not (ROOT / path).is_file())
    create = not check and not missing
    for name in ("private", "repos", "artifacts", "worktrees", ".venv"):
        path = workspace / name
        if path.is_symlink():
            raise ValueError(f"请核对 {name}，不能使用符号链接")
        if create and not path.exists():
            if name == ".venv":
                try:
                    import venv

                    venv.EnvBuilder(with_pip=False, symlinks=True).create(path)
                except (ImportError, OSError, ValueError, RuntimeError) as exc:
                    raise ValueError("请检查 Python venv 模块和工作区写入权限") from exc
            else:
                path.mkdir(parents=True, mode=0o700)
        if not path.is_dir():
            missing.append(name)

    env = workspace / ".venv"
    if env.is_dir():
        python = env / "bin/python"
        cfg = env / "pyvenv.cfg"
        if not (cfg.is_file() and python.is_file() and os.access(python, os.X_OK)):
            missing.append(".venv 不完整，请核对或使用新的工作区")
    private = workspace / "private"
    project = {}
    if private.is_dir() and stat.S_IMODE(private.stat().st_mode) != 0o700:
        missing.append("请核对 private 权限，要求 0700")
    elif private.is_dir():
        example = private / "project.example.json"
        config = private / "project.json"
        if example.is_symlink() or config.is_symlink():
            raise ValueError("项目配置不能使用符号链接")
        if create and not example.exists():
            with example.open("x", encoding="utf-8") as file:
                json.dump(
                    {
                        **dict.fromkeys(FIELDS),
                        "project_id": None,
                        "aliases": None,
                        "bots": None,
                        "baseline": None,
                        "h5_repo_path": None,
                        "refs": None,
                        "bot_notes": None,
                        "prd": None,
                        "entries": None,
                        "public_page": None,
                    },
                    file,
                    indent=2,
                )
                file.write("\n")
        if not example.is_file():
            missing.append("private/project.example.json")
        # 仅检查项目元数据是否填写，不解析任何密钥引用或输出配置值。
        if config.exists():
            if not config.is_file():
                raise ValueError("请核对 private/project.json 文件类型")
            try:
                project = json.loads(config.read_text(encoding="utf-8"))
            except ValueError as exc:
                raise ValueError("请检查 private/project.json 的 JSON 格式") from exc
            if not isinstance(project, dict):
                raise ValueError("private/project.json 顶层应为对象")
    issues = native_issues(workspace, project)
    clarify = [
        k for k in FIELDS if k in issues or not project.get(k) or not str(project[k]).strip()
    ]
    return {
        "workspace": str(workspace),
        "python": sys.version.split()[0],
        "git": git,
        "ready": not missing,
        "missing": missing,
        "clarify": clarify,
        "native_issues": issues,
        "oss_credentials": check_oss(workspace),
        "connections": "未验证。仅检查本地环境，缺少的接入信息需澄清。",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--check", action="store_true", help="只检查，不创建文件或目录")
    args = parser.parse_args()
    try:
        result = bootstrap(args.workspace, args.check)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    sys.exit(0 if result["ready"] else 1)
