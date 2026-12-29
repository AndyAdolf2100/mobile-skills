"""Save and read local, redacted research records. Never contacts external services."""

import argparse
import hashlib
import ipaddress
import json
import os
import re
import secrets
import stat
import sys
from contextlib import ExitStack, contextmanager
from datetime import date
from pathlib import Path
from urllib.parse import unquote, urlsplit

FIELDS = {
    "project_id",
    "market",
    "date",
    "version",
    "topic",
    "summary",
    "facts",
    "analysis",
    "open_questions",
    "sources",
}
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
DIGEST = re.compile(r"[0-9a-f]{64}")
SENSITIVE = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|\bBearer\s+\S+|\bsk-[a-z0-9_-]{16,}|"
    r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|"
    r"(?:password|passwd|token|api[ _-]?key|access[ _-]?key(?:id|secret)?|"
    r"secret(?:id|key)?|authorization|cookie|signature|sign|sig|密钥|密码|令牌)"
    r"[\"'\s]*[=：:]\s*\S|[?&](?:x-amz-|x-oss-|x-goog-|ossaccesskeyid=|expires=|key=|auth=|policy=|accesskeyid=)|"
    r"#[a-z0-9_-]{32,}|https?://[^/\s]+@",
    re.IGNORECASE,
)


def _scope(project_id, market):
    if any(not isinstance(v, str) or not SLUG.fullmatch(v) for v in (project_id, market)):
        raise ValueError("项目和市场标识只能用小写字母、数字及中间的连字符")


def _text(value, optional=False):
    if not isinstance(value, str) or (not optional and not value.strip()):
        raise ValueError("请核对调研字段，只有版本、待核项和本地依据链接可以留空")
    decoded = unquote(unquote(value))
    if SENSITIVE.search(decoded) or re.search(r"[\x00-\x09\x0b-\x1f\x7f]", value):
        raise ValueError("内容可能含凭证、签名或控制字符，请先脱敏")


def _source(url):
    _text(url, optional=True)
    if not url:
        return
    parsed = urlsplit(url)
    host = (parsed.hostname or "").rstrip(".")
    if (
        parsed.scheme != "https"
        or parsed.username is not None
        or not host
        or parsed.port not in (None, 443)
        or not url.startswith("https://")
        or re.search(r"[\\\s]", url)
        or host.endswith((".local", ".localhost", ".internal", ".lan"))
    ):
        raise ValueError("来源应填写公开 HTTPS 链接或留空")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", host):
            raise ValueError("请核对公开来源域名") from None
    else:
        if not ip.is_global:
            raise ValueError("来源不能使用内网地址")


def _validate(data):
    if not isinstance(data, dict) or set(data) != FIELDS:
        raise ValueError("调研记录的字段缺失或多余")
    _scope(data["project_id"], data["market"])
    for key in FIELDS - {"sources"}:
        _text(data[key], key in ("version", "open_questions"))
    if date.fromisoformat(data["date"]).isoformat() != data["date"]:
        raise ValueError("日期须为 YYYY-MM-DD")
    if not isinstance(data["sources"], list) or not data["sources"]:
        raise ValueError("至少提供一条调研依据")
    for source in data["sources"]:
        if not isinstance(source, dict) or set(source) != {"label", "url"}:
            raise ValueError("每条依据只包含 label 和 url")
        _text(source["label"])
        _source(source["url"])


@contextmanager
def _folder(project_id, market, create=False):
    """Anchor operations to opened directories and never follow a symlink."""
    _scope(project_id, market)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    with ExitStack() as stack:
        fd = os.open(Path.home(), flags)
        stack.callback(os.close, fd)
        for index, part in enumerate(
            (".local", "share", "product-feature-news", project_id, market)
        ):
            if create:
                try:
                    os.mkdir(part, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            fd = os.open(part, flags, dir_fd=fd)
            stack.callback(os.close, fd)
            info = os.fstat(fd)
            if index >= 2 and (info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700):
                raise ValueError("调研目录必须属于当前用户并设为 0700")
        yield fd


def _read(fd, project_id, market, record_id):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(record_id + ".json", flags, dir_fd=fd), "rb") as stream:
        info = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o600
            or info.st_nlink != 1
        ):
            raise ValueError("请核对调研记录的类型、归属和 0600 权限")
        raw = stream.read()
    if hashlib.sha256(raw).hexdigest() != record_id:
        raise ValueError("调研记录完整性校验失败")
    data = json.loads(raw)
    _validate(data)
    if (data["project_id"], data["market"]) != (project_id, market):
        raise ValueError("项目或市场与调研记录不符")
    return data


def read_record(project_id, market, record_id):
    if not isinstance(record_id, str) or not DIGEST.fullmatch(record_id):
        raise ValueError("请提供 64 位小写十六进制记录编号")
    with _folder(project_id, market) as fd:
        return _read(fd, project_id, market, record_id)


def save_record(data):
    _validate(data)
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    record_id = hashlib.sha256(raw).hexdigest()
    project_id, market = data["project_id"], data["market"]
    with _folder(project_id, market, create=True) as fd:
        temp = "." + secrets.token_hex(16)
        handle = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=fd)
        try:
            with os.fdopen(handle, "wb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.link(temp, record_id + ".json", src_dir_fd=fd, dst_dir_fd=fd)
            except FileExistsError:
                pass
        finally:
            os.unlink(temp, dir_fd=fd)
        _read(fd, project_id, market, record_id)
    return record_id


def history(project_id, market):
    rows = []
    try:
        with _folder(project_id, market) as fd:
            for name in os.listdir(fd):
                if name.endswith(".json") and DIGEST.fullmatch(name[:-5]):
                    data = _read(fd, project_id, market, name[:-5])
                    rows.append(
                        {"record_id": name[:-5], "date": data["date"], "topic": data["topic"]}
                    )
    except FileNotFoundError:
        return []
    return sorted(rows, key=lambda row: (row["date"], row["record_id"]), reverse=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("save", help="从标准输入读取脱敏 JSON")
    for command in ("history", "show"):
        sub = commands.add_parser(command)
        sub.add_argument("--project", required=True)
        sub.add_argument("--market", required=True)
        if command == "show":
            sub.add_argument("--id", required=True)
    args = parser.parse_args()
    try:
        if args.command == "save":
            result = {"record_id": save_record(json.load(sys.stdin))}
        elif args.command == "history":
            result = history(args.project, args.market)
        else:
            result = read_record(args.project, args.market, args.id)
        print(json.dumps(result, ensure_ascii=False))
    except (ValueError, OSError):
        parser.error("请核对记录格式、公开来源、脱敏情况、项目与市场、文件完整性和私有权限")
