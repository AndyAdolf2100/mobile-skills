"""Preflight reviewed files or sync them through a private OSS adapter."""

import argparse
import hashlib
import http.client
import json
import mimetypes
import os
import re
import runpy
import stat
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import unquote

CHUNK = 128 * 1024
UNKNOWN = "本次上传结果未明，请先核对远程对象，勿重复上传。"
CREDENTIAL_ISSUES = {
    "missing_env": "缺少上传环境配置",
    "wrong_env": "上传环境与目标不符",
    "missing_token": "缺少上传令牌",
    "expired": "上传凭证已过期",
    "invalid": "上传凭证无效",
    "missing_account": "缺少上传账号",
    "permissions": "凭证文件权限不符合要求",
    "unavailable": "暂时无法读取上传凭证",
    "denied": "当前账号没有上传权限",
}


def _digest(stream, limit=None):
    sha = hashlib.sha256()
    size = 0
    while True:
        chunk = stream.read(CHUNK)
        if not chunk:
            return sha.hexdigest()
        size += len(chunk)
        if limit is not None and size > limit:
            raise ValueError("远程文件超出原文件大小")
        sha.update(chunk)


def _source(root, name):
    path = root / name
    if (
        any(part.startswith(".") or not part for part in name.split("/"))
        or "\\" in name
        or path.resolve(strict=True) != path
        or not path.is_file()
    ):
        raise ValueError("仅支持根目录下明确列出的普通文件，不能含隐藏路径或符号链接")
    with path.open("rb") as stream:
        return _digest(stream)


def _public_path(url, host):
    prefix = f"https://{host}/"
    path = url[len(prefix) :] if isinstance(url, str) and url.startswith(prefix) else ""
    if not re.fullmatch(r"(?:[a-zA-Z0-9_~./+-]|%[a-fA-F0-9]{2})+", path) or any(
        p in ("", ".", "..") for p in unquote(path).split("/")
    ):
        raise ValueError("需返回指定域名的公开 HTTPS 链接，不能带签名、参数、端口或片段")
    return "/" + path


def _verify(host, url, sha, mime, size):
    path = _public_path(url, host)
    for _ in range(2):
        connection = http.client.HTTPSConnection(host, timeout=30)
        try:
            connection.request("GET", path, headers={"Cache-Control": "no-cache"})
            with connection.getresponse() as response:
                if response.status != 200:
                    raise ValueError(f"公开回读收到 HTTP {response.status}，不跟随跳转")
                actual = response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
                if actual != mime:
                    raise ValueError(f"公开回读的 MIME 与本地文件不符，预期 {mime}")
                if _digest(response, size) != sha:
                    raise ValueError(
                        "公开回读的 SHA-256 与已核验记录或源文件不符，请核对链接或转码设置"
                    )
        except (OSError, http.client.HTTPException):
            raise ValueError("公开 HTTPS 回读失败，请核对网络和远程对象") from None
        finally:
            connection.close()


def _check_private(path, mode):
    info = path.lstat()
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.getuid()
        or stat.S_IMODE(info.st_mode) != mode
    ):
        raise ValueError(f"需使用本人所有的普通文件，权限设为 {mode:04o}")


def _credential_message(code):
    if not isinstance(code, str) or code not in CREDENTIAL_ISSUES:
        return UNKNOWN
    # A standalone copy never loads code from the caller's working directory.
    shared = Path(__file__).resolve().parent.parent.parent
    helper = shared.parent / "roles/product-manager/scripts/credential_status.py"
    if shared.name == "shared" and helper.is_file() and helper.resolve() == helper:
        message = runpy.run_path(str(helper))["credential_message"](code)
        if message:
            return message
    return (
        f"{CREDENTIAL_ISSUES[code]}。请在本机上传适配器的私有配置中核对。"
        "当前新增图片未上传，已有链接仍可回读复用。"
    )


def _upload(adapter, request):
    if not adapter or not Path(adapter).is_absolute():
        raise ValueError("有新增内容，请指定已审核的私有上传适配器绝对路径")
    adapter = Path(adapter)
    try:
        _check_private(adapter, 0o700)
    except OSError:
        raise ValueError("无法读取本机私有上传适配器，请核对安装位置和权限。") from None
    try:
        result = subprocess.run(
            [str(adapter)],
            input=json.dumps(request).encode(),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=120,
            check=False,
            env={k: os.environ[k] for k in ("HOME", "PATH", "LANG", "TMPDIR") if k in os.environ},
        )
        message = UNKNOWN
        if result.returncode in (0, 75):
            # Preserve duplicate keys and distinguish a JSON object from an array.
            pairs = json.loads(result.stdout, object_pairs_hook=tuple)
            if isinstance(pairs, tuple) and len(pairs) == 1:
                key, value = pairs[0]
                if result.returncode == 0 and key == "url" and isinstance(value, str):
                    return value
                if result.returncode == 75 and key == "credential_code":
                    message = _credential_message(value)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, RuntimeError):
        message = UNKNOWN
    raise ValueError(message)


def _read(cache):
    if cache.is_symlink():
        raise ValueError("缓存不能是符号链接")
    if not cache.exists():
        return {"version": 1, "targets": {}}
    _check_private(cache, 0o600)
    try:
        data = json.loads(cache.read_bytes())
        if data["version"] == 1 and isinstance(data["targets"], dict):
            return data
    except (KeyError, TypeError, ValueError):
        pass
    raise ValueError("OSS 缓存格式错误，请核对后重试")


def _save(cache, data):
    with tempfile.NamedTemporaryFile("w", dir=cache.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            json.dump(data, stream, indent=2, sort_keys=True)
            stream.close()
            os.replace(temp, cache)
        finally:
            temp.unlink(missing_ok=True)


def sync(root, paths, *, target, host, cache, adapter=None, upload=False, verify_only=False):
    """Only return public URLs when every selected file has passed verification."""
    if type(upload) is not bool or type(verify_only) is not bool or (upload and verify_only):
        raise ValueError("请明确上传开关")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}", target):
        raise ValueError("请明确目标标识，可含字母、数字、点、短横线和下划线")
    if len(host) > 253 or any(
        not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
        for label in host.split(".")
    ):
        raise ValueError("请指定精确的小写域名")
    root = Path(root).resolve(strict=True)
    cache = Path(cache)
    data = _read(cache)
    records = data["targets"].setdefault(f"{target}@{host}", {})
    if not isinstance(records, dict) or any(
        not re.fullmatch(r"[a-f0-9]{64}", sha) for sha in records
    ):
        raise ValueError("目标缓存格式错误")
    # Previously approved resized files have distinct local and remote hashes.
    # Never learn a new remote hash from an untrusted upload response.
    urls, transformed = {}, {}
    for sha, record in records.items():
        if isinstance(record, dict):
            remote = record.get("oss_sha256")
            if not isinstance(remote, str) or not re.fullmatch(r"[a-f0-9]{64}", remote):
                raise ValueError("请核对已审核的远程文件哈希")
            transformed[sha] = remote
            record = record.get("url")
        _public_path(record, host)
        urls[sha] = record
    private = {cache.resolve()}
    if adapter:
        private.add(Path(adapter).resolve())
    hashes, by_hash = {}, {}
    for name in paths:
        if not isinstance(name, str) or not name:
            raise ValueError("请提供相对路径字符串")
        path = root / name
        if path in private:
            raise ValueError("不能选取缓存或适配器")
        sha = hashes[name] = _source(root, name)
        mime = mimetypes.guess_type(path.name, strict=False)[0] or "application/octet-stream"
        if sha in by_hash and by_hash[sha]["mime"] != mime:
            raise ValueError("相同内容的文件类型不一致，请核对扩展名")
        by_hash[sha] = {
            "path": str(path),
            "target": target,
            "host": host,
            "sha256": sha,
            "mime": mime,
        }
    if not hashes:
        raise ValueError("请明确选择至少一个文件")

    existing = [sha for sha in by_hash if sha in records]
    pending = [sha for sha in by_hash if sha not in records]
    result = {
        "verified": False,
        "urls": {},
        "sha256": hashes,
        "uploaded": 0,
        "reused": len(existing),
        "pending": len(pending),
    }
    if not upload and not verify_only:
        return result
    if verify_only and pending:
        raise ValueError("存在未登记的文件，只读回验不会上传")

    if pending:
        cache.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    for sha in existing + pending:
        item = by_hash[sha]
        path = Path(item["path"])
        if _source(root, path.relative_to(root).as_posix()) != sha:
            raise ValueError("文件在预检后已变更，请重新审核")
        new = sha not in records
        url = _upload(adapter, item) if new else urls[sha]
        _public_path(url, host)
        if new and url in urls.values():
            raise ValueError("新内容返回了既有链接，请核对远程对象，禁止覆盖历史版本")
        _verify(host, url, transformed.get(sha, sha), item["mime"], path.stat().st_size)
        if new:
            urls[sha] = records[sha] = url
            _save(cache, data)

    if any(_source(root, name) != sha for name, sha in hashes.items()):
        raise ValueError("源文件在回读期间已变更，请重新审核")
    urls = {name: urls[sha] for name, sha in hashes.items()}
    return dict(result, verified=True, urls=urls, uploaded=len(pending), pending=0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("paths", nargs="+")
    parser.add_argument("--target", required=True, help="项目、环境及存储空间标识")
    parser.add_argument("--host", required=True, help="允许返回的精确域名")
    parser.add_argument("--cache", type=Path, required=True, help="仓库外的独立缓存文件")
    parser.add_argument("--adapter", type=Path, help="授权的本机私有适配器")
    parser.add_argument(
        "--verify-only", action="store_true", help="只读回验已登记对象，不上传或写缓存"
    )
    parser.add_argument("--upload", action="store_true", help="执行已授权的上传和公开回读")
    try:
        print(json.dumps(sync(**vars(parser.parse_args())), ensure_ascii=False))
    except ValueError as error:
        parser.error(str(error))
    except OSError:
        parser.error("请核对本地文件、权限和缓存目录")
