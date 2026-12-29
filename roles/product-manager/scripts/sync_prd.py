"""按正式稿修订调用唯一的本机同步适配器，默认只查回执。"""

import argparse
import fcntl
import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
from contextlib import ExitStack
from pathlib import Path

from credential_status import ISSUES, check_oss, credential_message

DONE = {"verified", "local", "unchanged"}
RETRYABLE = {"未配置同步适配器", "请核对适配器权限", "适配器未启动", "适配器确认未产生外部操作"}
UNKNOWN = "同步结果未明，请先核对实际产物和发布记录，禁止重复执行"


def _pending(revision, reason):
    return {
        "status": "unconfigured" if reason == "未配置同步适配器" else "pending",
        "revision": revision,
        "reason": reason,
        "retryable": reason in RETRYABLE,
    }


def _trusted(path, directory=False):
    info = path.lstat()
    if (
        path.resolve() != path
        or info.st_uid != os.getuid()
        or stat.S_IMODE(info.st_mode) != (0o700 if directory else 0o600)
        or not (
            stat.S_ISDIR(info.st_mode)
            if directory
            else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
        )
    ):
        raise ValueError("请核对本机同步目录和记录权限")


def _current(location, expected):
    path = Path(location["prd"]["source"])
    return (
        path.is_absolute()
        and path.resolve() == path
        and path.is_file()
        and hashlib.sha256(path.read_bytes()).hexdigest() == expected
    )


def _save(path, data):
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            json.dump(data, stream)
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def _receipt(path, request):
    _trusted(path)
    receipt = json.loads(path.read_bytes())
    if (
        any(receipt["request"][k] != request[k] for k in ("project_id", "version"))
        or receipt["request"]["expected"] != path.stem
        or receipt["result"]["revision"] != path.stem
    ):
        raise ValueError
    return receipt


def _latest(marker, request):
    if not marker.exists() and not marker.is_symlink():
        return None
    _trusted(marker)
    revision = json.loads(marker.read_bytes())
    if not re.fullmatch("[0-9a-f]{64}", revision):
        raise ValueError
    return _receipt(marker.with_name(revision + ".json"), request)["result"]


def _with_warning(result, code):
    # Reconstruct messages from known codes even for previously persisted receipts.
    if isinstance(code, str) and code in ISSUES:
        return {**result, "credential_code": code, "credential_message": credential_message(code)}
    return result


def _invoke(adapter, request):
    revision = request["expected"]
    try:
        info = adapter.lstat()
    except FileNotFoundError:
        return _pending(revision, "未配置同步适配器")
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_nlink != 1
        or info.st_uid != os.getuid()
        or stat.S_IMODE(info.st_mode) != 0o700
        or adapter.resolve() != adapter
    ):
        return _pending(revision, "请核对适配器权限")
    try:
        proc = subprocess.run(
            [str(adapter)],
            cwd=adapter.parent.parent,
            input=json.dumps(request).encode(),
            env={
                k: os.environ[k]
                for k in ("PATH", "HOME", "USER", "LANG", "TMPDIR", "CODEX_HOME", "PM_HOME")
                if k in os.environ
            },
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=900,
            check=False,
        )
    except (FileNotFoundError, PermissionError):
        return _pending(revision, "适配器未启动")
    if proc.returncode == 75:
        pending = _pending(revision, "适配器确认未产生外部操作")
        if not proc.stdout.strip():
            return pending
        try:
            pairs = json.loads(proc.stdout, object_pairs_hook=tuple)
        except (ValueError, RecursionError):
            return _pending(revision, UNKNOWN)
        if isinstance(pairs, tuple) and len(pairs) == 1:
            key, code = pairs[0]
            if key == "credential_code" and isinstance(code, str) and code in ISSUES:
                return _with_warning(pending, code)
        return _pending(revision, UNKNOWN)
    if not proc.returncode:
        result = json.loads(proc.stdout)
        if (
            isinstance(result, dict)
            and set(result) == {"status", "revision"}
            and result["status"] in DONE
            and result["revision"] == revision
        ):
            return result
    return _pending(revision, UNKNOWN)


def _sync(location, previous, expected, retry, inspect):
    if not _current(location, expected):
        return _pending(expected, "正式稿已变化，请核对当前修订")
    request = {
        "project_id": location["project_id"],
        "version": location["version"],
        "previous": previous,
        "expected": expected,
    }
    private = Path(location["workspace"]) / "private"
    _trusted(private, directory=True)
    adapter = private / "sync-prd"
    folder = private / "prd-sync"
    if not inspect:
        folder.mkdir(mode=0o700, exist_ok=True)
    if not folder.exists():
        return _pending(expected, "当前修订没有同步记录")
    _trusted(folder, directory=True)
    path = folder / (expected + ".json")
    marker = folder / "latest.json"
    # A workspace is bound to one project and version. Directory locks leave no lock file.
    with ExitStack() as cleanup:
        lock = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        cleanup.callback(os.close, lock)
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not _current(location, expected):
            return _pending(expected, "正式稿已变化，请核对当前修订")
        latest = _latest(marker, request)
        if latest and latest["revision"] == expected:
            receipt = _receipt(path, request)
            if previous is None:
                request["previous"] = receipt["request"]["previous"]
            if request != receipt["request"]:
                return _pending(expected, "修订与既有同步记录冲突，请核对")
            result = receipt["result"]
            if result["status"] in DONE:
                return _with_warning(
                    {"status": result["status"], "revision": expected},
                    result.get("credential_code"),
                )
            if not retry or result.get("reason") not in RETRYABLE:
                reason = result.get("reason")
                return _with_warning(
                    _pending(expected, reason if reason in RETRYABLE else UNKNOWN),
                    result.get("credential_code"),
                )
        elif inspect or retry:
            return _pending(expected, "当前修订没有同步记录")
        elif path.exists() or path.is_symlink():
            # A historical receipt cannot prove current delivery. Only a verified
            # intervening revision permits an explicit new transition back to it.
            old = _receipt(path, request)["result"]
            if (
                not latest
                or latest["revision"] != previous
                or latest["status"] != "verified"
                or old["status"] not in DONE
            ):
                return _pending(expected, "历史回执与当前同步进度不连续，请先核对")
        elif latest and latest["status"] not in DONE and latest.get("reason") not in RETRYABLE:
            return _pending(expected, UNKNOWN)
        if not re.fullmatch("[0-9a-f]{64}", request["previous"]):
            raise ValueError
        if request["previous"] == expected:
            return {"status": "unchanged", "revision": expected}
        # Existing images and text-only revisions can still be published. The
        # adapter decides whether this revision needs an actual file upload.
        warning = check_oss(location["workspace"])["code"]
        if not _current(location, expected):
            return _pending(expected, "检查期间正式稿已变化，请核对当前修订")
        # Fail closed across interruption or an invalid adapter receipt.
        _save(path, {"request": request, "result": _pending(expected, UNKNOWN)})
        _save(marker, expected)
        result = _invoke(adapter, request)
        if warning != "unconfigured" and "credential_code" not in result:
            result = _with_warning(result, warning)
        if not _current(location, expected):
            return _pending(expected, "执行期间正式稿已变化，请核对同步结果")
        _save(path, {"request": request, "result": result})
        return result


def run_sync(location, *, previous, expected, retry=False):
    """previous=None reads the current receipt. Retry only confirmed safe failures."""
    if not isinstance(expected, str) or not re.fullmatch("[0-9a-f]{64}", expected):
        return _pending("", "请核对正式稿修订")
    try:
        return _sync(location, previous, expected, retry, previous is None)
    except (
        OSError,
        ValueError,
        KeyError,
        AttributeError,
        TypeError,
        RuntimeError,
        subprocess.SubprocessError,
    ):
        return _pending(expected, UNKNOWN)


if __name__ == "__main__":
    from route import locate

    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--project", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--previous")
    parser.add_argument("--expected")
    parser.add_argument("--retry", action="store_true", help="只恢复已确认可重试的同步")
    args = parser.parse_args()
    if (args.previous is None) != (args.expected is None):
        parser.error("首次同步请同时提供 --previous 和 --expected")
    try:
        location = locate(args.project, args.version)
        result = run_sync(
            location,
            previous=args.previous,
            expected=args.expected if args.expected is not None else location["prd"]["revision"],
            retry=args.retry,
        )
    except (OSError, TypeError, ValueError, KeyError, AttributeError, RuntimeError):
        parser.error("请核对已登记的项目、版本和正式稿")
    print(json.dumps(result, ensure_ascii=False))
