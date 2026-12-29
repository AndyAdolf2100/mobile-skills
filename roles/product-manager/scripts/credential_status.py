"""PM 的离线 OSS 检查。只处理受信检查器返回的状态码。"""

import argparse
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

LOCAL = Path(".local/share/mobile-skills/local/report-publish")
CHECKER = LOCAL / "scripts/check_oss.py"
ISSUES = {
    "missing_env": "缺少 OSS 上传环境，请在本机报告发布私有目录设置 oss-upload-environment。",
    "wrong_env": "OSS 环境不匹配，请在本机核对项目的 oss-check.json 和报告发布的 oss-upload-environment。",
    "missing_token": "缺少 OSS 上传凭证，请在本机报告发布私有目录配置 oss-upload-token。",
    "expired": "OSS 上传凭证已过期，请在本机报告发布私有目录更新 oss-upload-token。",
    "invalid": "OSS 上传配置无效，请在本机报告发布私有目录核对上传凭证或备用账号文件。",
    "missing_account": "测试环境缺少 OSS 凭证和备用账号，请在本机报告发布私有目录配置上传凭证或已授权的 test-login.json。",
    "permissions": "请核对本机 PM 与报告发布的私有配置归属和权限。私有目录仅本人可访问，配置文件仅本人可读写。",
    "denied": "OSS 未接受上传授权，请在本机报告发布私有目录核对凭证、环境与上传权限。",
    "unavailable": "无法检查 OSS 凭证，请在本机恢复报告发布的离线检查工具并核对配置。",
    "unconfigured": "尚未配置 OSS 凭证检查，请在本机项目工作区设置 private/oss-check.json。",
}
INFO = {
    "ok": "本机 OSS 凭证格式与有效期检查通过，尚未验证远端上传权限。",
    "fallback": "测试环境未配置 OSS 上传凭证，已有备用账号文件。未登录，账号和上传权限待验证。",
}


def credential_message(code):
    """Never use adapter text, project metadata or the original error as a message."""
    if not isinstance(code, str):
        return ""
    if code in INFO:
        return INFO[code]
    if code not in ISSUES:
        return ""
    impact = (
        "新增图片的上传条件待核对。"
        if code in ("unconfigured", "unavailable")
        else "暂不能上传新图片。"
    )
    return ISSUES[code] + impact + "可继续本地改稿和复用已核验图片。请勿在聊天中发送凭证。"


def _secure(path, directory=False, private=True):
    info = path.lstat()
    mode = stat.S_IMODE(info.st_mode)
    return (
        path.resolve(strict=True) == path
        and info.st_uid == os.getuid()
        and (
            stat.S_ISDIR(info.st_mode)
            if directory
            else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
        )
        and (mode == (0o700 if directory else 0o600) if private else not mode & 0o022)
    )


def _inspect(workspace):
    root = Path(workspace).expanduser().absolute()
    private = root / "private"
    config = private / "oss-check.json"
    if private.is_symlink() or root.resolve() != root:
        return "permissions"
    if not private.exists():
        return "unconfigured"
    if not _secure(private, directory=True):
        return "permissions"
    if not config.exists() and not config.is_symlink():
        return "unconfigured"
    if not _secure(config):
        return "permissions"
    try:
        if config.stat().st_size > 1024:
            return "wrong_env"
        profile = json.loads(config.read_bytes())
    except ValueError:
        return "wrong_env"
    if profile not in ({"environment": "dev"}, {"environment": "test"}):
        return "wrong_env"
    # No executable path, URL or command can come from project files or chat.
    checker = Path.home() / CHECKER
    for directory in (checker.parent.parent.parent, checker.parent.parent, checker.parent):
        if not _secure(directory, directory=True, private=False):
            return "permissions"
    if not _secure(checker, private=False):
        return "permissions"
    result = subprocess.run(
        [sys.executable, "-IBS", str(checker), profile["environment"]],
        cwd=checker.parent,
        env={"HOME": str(Path.home())},
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=5,
        check=False,
    )
    if result.returncode == 0 and len(result.stdout) <= 64:
        code = result.stdout.decode("ascii").strip()
        if code in INFO or code in ISSUES:
            return code
    return "unavailable"


def check_oss(workspace):
    try:
        code = _inspect(workspace)
    except PermissionError:
        code = "permissions"
    except (OSError, RuntimeError, TypeError, ValueError, subprocess.SubprocessError):
        code = "unavailable"
    result = {"code": code, "message": credential_message(code)}
    if code in ISSUES:
        if code == "unconfigured":
            result["setup"] = "项目工作区内的 private/oss-check.json"
        elif code == "unavailable":
            result["setup"] = "~/" + CHECKER.as_posix()
        else:
            result["setup"] = "~/" + LOCAL.as_posix() + "/private/"
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--workspace", type=Path, required=True)
    args = parser.parse_args()
    check = check_oss(args.workspace)
    print(json.dumps(check, ensure_ascii=False))
    sys.exit(0 if check["code"] in INFO else 1)
