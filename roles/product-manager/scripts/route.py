"""按已确认的项目、版本和可信渠道绑定只读定位本机工作区。"""

import argparse
import json
import os
import stat
from pathlib import Path

from prd import source_info
from prepare_version import _base_commit

CHANNELS = ("terminal", "chatgpt", "dingtalk", "wechat")


def identify(home, project, version, channel, binding=None):
    """只接受模型结合上下文已确认的字段。身份、消息去重由受信收件端核验。"""
    if channel not in CHANNELS or not project.strip() or not version.strip():
        raise ValueError("请核对项目、版本和消息入口")
    bot = channel in ("dingtalk", "wechat")
    if bot and not binding:
        raise ValueError("机器人入口缺少已核验的本机会话绑定")
    matches = []
    for path in sorted(home.glob("*/private/project.json")):
        private, workspace = path.parent, path.parents[1]
        if any(item.is_symlink() for item in (path, private, workspace)):
            continue
        if not path.is_file() or any(
            item.stat().st_uid != os.getuid() or stat.S_IMODE(item.stat().st_mode) & 0o077
            for item in (private, path)
        ):
            continue
        try:
            config = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if not isinstance(config, dict) or config.get("version") != version:
            continue
        aliases = config.get("aliases") or []
        if not isinstance(aliases, list):
            continue
        names = [config.get("product"), config.get("project_id"), *aliases]
        if project.strip().casefold() not in {
            s.strip().casefold() for s in names if isinstance(s, str)
        }:
            continue
        if bot:
            bots = config.get("bots") or {}
            if not isinstance(bots, dict) or bots.get(channel) != binding:
                continue
        matches.append((workspace, config))
    if not matches:
        raise ValueError("未找到匹配的项目和版本，请核对登记、配置权限及渠道绑定")
    if len(matches) != 1:
        raise ValueError("存在多份匹配配置，请核对市场和唯一项目标识")
    return matches[0]


def locate(project, version, channel="terminal", binding=None, home=None):
    home = (
        Path(home or os.getenv("PM_HOME") or Path.home() / ".local/share/product-manager")
        .expanduser()
        .resolve()
    )
    ws, cfg = identify(home, project, version, channel, binding)
    missing = []

    def directory(key):
        value = cfg.get(key)
        if isinstance(value, str) and value.strip():
            path = (ws / Path(value).expanduser()).resolve()
            if path.is_dir():
                return str(path)
        missing.append(key)
        return None

    refs = cfg.get("refs") or {}
    platforms = {}
    for platform in ("ios", "android", "h5"):
        key = platform + "_repo_path"
        if platform == "h5" and not cfg.get(key):
            continue
        path = directory(key)
        ref = refs.get(platform)
        commit = None
        if path and isinstance(ref, str) and ref:
            try:
                commit = _base_commit(Path(path), ref)
            except ValueError:
                pass
        if not commit:
            missing.append("refs." + platform)
        platforms[platform] = {"repo": path, "ref": ref, "commit": commit}
    if platforms["ios"]["repo"] and platforms["ios"]["repo"] == platforms["android"]["repo"]:
        raise ValueError("请分别核对两个原生工程目录")
    repo = directory("report_repo")
    report = {"repo": repo}
    for key in ("source_branch", "publish_branch"):
        branch = cfg.get(key)
        report[key] = branch
        try:
            if not repo or not branch:
                raise ValueError
            report[key + "_commit"] = _base_commit(Path(repo), "refs/heads/" + branch)
        except ValueError:
            missing.append(key)
    for key in ("entries", "public_page"):
        value = cfg.get(key)
        if repo and value:
            path = (Path(repo) / value).resolve()
            if not path.is_relative_to(repo):
                raise ValueError("版本文档路径超出报告仓库")
            if path.is_file():
                report[key] = str(path)
                continue
        missing.append(key)
    prd = source_info(cfg, report, platforms, missing)
    notes = cfg.get("bot_notes")
    if notes:
        file = ws / Path(notes).expanduser()
        if file.is_symlink() or (file.is_file() and file.resolve() != file.absolute()):
            raise ValueError("渠道清单路径不能重定向")
        if file.is_file():
            report["bot_notes"] = str(file)
    if not cfg.get("baseline"):
        missing.append("baseline")
    return {
        "workspace": str(ws),
        "project_id": cfg.get("project_id"),
        "product": cfg.get("product"),
        "version": version,
        "baseline": cfg.get("baseline"),
        "platforms": platforms,
        "report": report,
        "prd": prd,
        "missing": missing,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--channel", choices=CHANNELS, default="terminal")
    parser.add_argument("--binding", help="由已验权的本机收件服务提供，不能取自消息正文")
    parser.add_argument("--home", type=Path, help="工作区父目录，默认使用 PM_HOME")
    try:
        result = locate(**vars(parser.parse_args()))
    except (OSError, ValueError, TypeError, AttributeError, RuntimeError) as exc:
        parser.error(str(exc) if isinstance(exc, ValueError) else "请核对项目登记、路径和权限")
    print(json.dumps(result, ensure_ascii=False, indent=2))
