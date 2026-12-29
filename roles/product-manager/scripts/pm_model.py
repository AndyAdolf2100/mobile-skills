"""Read Codex model choices and manage only the PM worker's local defaults."""

import argparse
import json
import os
import re
import secrets
import stat
from contextlib import contextmanager
from pathlib import Path

RUNTIME = "pm-runtime.json"
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
LEVEL = re.compile(r"[a-z][a-z0-9_-]{0,31}")
TOP = re.compile(r"""(model|model_reasoning_effort)\s*=\s*(["'])([^"']*)\2\s*(?:#.*)?""")


def _valid(pattern, value):
    return isinstance(value, str) and bool(pattern.fullmatch(value))


@contextmanager
def _directory(home):
    path = Path(home or os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
    if not path.is_absolute() or ".." in path.parts or path.is_symlink():
        raise ValueError("请提供真实、绝对的 Codex 主目录")
    try:
        directory = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except FileNotFoundError:
        yield None
        return
    try:
        info = os.fstat(directory)
        if info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise ValueError("请先核对 Codex 主目录的归属和写入权限")
        yield directory
    finally:
        os.close(directory)


@contextmanager
def _file(directory, name):
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=directory)
    except FileNotFoundError:
        yield None
        return
    with os.fdopen(fd, "r", encoding="utf-8") as stream:
        info = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_nlink != 1
            or (name == RUNTIME and stat.S_IMODE(info.st_mode) != 0o600)
        ):
            raise ValueError("请核对模型配置文件的归属、权限及链接")
        yield stream


def _defaults(directory):
    # Only simple, top-level strings are needed, including on Python without tomllib.
    values = {"model": "", "effort": ""}
    try:
        with _file(directory, "config.toml") as stream:
            for line in stream or ():
                line = line.strip()
                if line.startswith("#"):
                    continue
                if line.startswith("[") or '"""' in line or "'''" in line:
                    break
                match = TOP.fullmatch(line)
                if match:
                    model = match[1] == "model"
                    if _valid(NAME if model else LEVEL, match[3]):
                        values["model" if model else "effort"] = match[3]
    except (OSError, ValueError):
        pass
    return values


def _models(directory):
    try:
        with _file(directory, "models_cache.json") as stream:
            data = json.load(stream) if stream else {}
    except (OSError, ValueError):
        return {}
    result = {}
    if not isinstance(data, dict) or not isinstance(data.get("models"), list):
        return result
    for entry in data["models"]:
        if (
            not isinstance(entry, dict)
            or entry.get("visibility") != "list"
            or entry.get("supported_in_api") is not True
        ):
            continue
        slug, default = entry.get("slug"), entry.get("default_reasoning_level")
        items = entry.get("supported_reasoning_levels")
        if not _valid(NAME, slug) or not isinstance(items, list):
            continue
        levels = [
            item["effort"]
            for item in items
            if isinstance(item, dict) and _valid(LEVEL, item.get("effort"))
        ]
        if default in levels:
            result[slug] = (list(dict.fromkeys(levels)), default)
    return result


def available(*, home=None):
    with _directory(home) as directory:
        if directory is None:
            return {}
        return {slug: pair[0] for slug, pair in _models(directory).items()}


def _write(directory, values):
    temp = "." + RUNTIME + "." + secrets.token_hex(12)
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            os.fchmod(stream.fileno(), 0o600)
            json.dump(values, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, RUNTIME, src_dir_fd=directory, dst_dir_fd=directory)
    finally:
        try:
            os.unlink(temp, dir_fd=directory)
        except FileNotFoundError:
            pass


def settings(action="show", model="", effort="", *, home=None):
    if action not in ("show", "set", "once", "reset"):
        raise ValueError("未知操作")
    if (model != "" and not _valid(NAME, model)) or (effort != "" and not _valid(LEVEL, effort)):
        raise ValueError("模型或思考等级格式无效")
    if (action in ("set", "once")) != bool(model or effort):
        raise ValueError("仅 set 或 once 接受模型和思考等级，至少指定一项")
    with _directory(home) as directory:
        if directory is None:
            if action == "show":
                return {"model": "", "effort": ""}
            raise ValueError("未找到 Codex 主目录")
        with _file(directory, RUNTIME) as stream:
            overridden = stream is not None
            current = (
                json.load(stream) if overridden and action != "reset" else _defaults(directory)
            )
        if (
            action != "reset"
            and overridden
            and (
                not isinstance(current, dict)
                or set(current) != {"model", "effort"}
                or not _valid(NAME, current["model"])
                or not _valid(LEVEL, current["effort"])
            )
        ):
            raise ValueError("PM 模型设置无效，请核对后重置")
        if action == "show":
            return current
        models = _models(directory)
        if not models:
            raise ValueError("缺少有效的本地模型缓存，未修改 PM 设置")
        if action == "reset":
            if overridden:
                os.unlink(RUNTIME, dir_fd=directory)
            return current
        selected = model or current["model"]
        if selected not in models:
            raise ValueError("请从 list 指定可用模型")
        levels, default = models[selected]
        if not effort:
            effort = (
                current["effort"] if selected == current["model"] and current["effort"] else default
            )
        if effort not in levels:
            raise ValueError("该模型不支持此思考等级，请先查看 list")
        result = {"model": selected, "effort": effort}
        if action == "set":
            _write(directory, result)
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("action", choices=["list", "show", "set", "once", "reset"])
    parser.add_argument("--model", default="")
    parser.add_argument("--effort", default="")
    args = parser.parse_args()
    try:
        if args.action == "list":
            if args.model or args.effort:
                parser.error("list 不接受设置参数")
            result = available()
        else:
            result = settings(**vars(args))
        print(json.dumps(result))
    except ValueError as error:
        parser.error(str(error))
    except OSError:
        parser.error("请检查本机 Codex 目录和文件权限，禁止使用链接")
