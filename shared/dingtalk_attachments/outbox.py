"""Send only caller-approved artifacts. Never take a destination or command from chat."""

import fcntl
import hashlib
import json
import os
import re
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path

from . import bindings, transport


def fingerprint(config):
    """Opaque snapshot of the authenticated receiving channel, excluding credentials."""
    keys = ("dws", "profile", "group", "owner")
    if "channel_bot" in config:
        keys += ("channel_bot",)
    values = [config[k] for k in keys]
    if not all(isinstance(v, str) and v.strip() for v in values):
        raise ValueError("missing channel binding")
    return hashlib.sha256(json.dumps(values, separators=(",", ":")).encode()).hexdigest()


def receiver_binding(channel, *, owner, group, bot):
    """Pin a new service to the verified sender, conversation and real mention."""
    config = bindings.load(channel)
    if not config.get("channel_bot") or (owner, group, bot) != (
            config["owner"], config["group"], config["channel_bot"]):
        raise ValueError("receiver mismatch")
    return fingerprint(config)


def _binding(channel, expected=None):
    config = bindings.load(channel)
    if expected is not None and fingerprint(config) != expected:
        raise ValueError("channel changed")
    return config


def _directory():
    directory = Path.home() / ".local/state/dingtalk-attachments"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = directory.lstat()
    if (not stat.S_ISDIR(info.st_mode) or directory.resolve() != directory
            or info.st_uid != os.getuid() or info.st_mode & 0o077):
        raise ValueError("unsafe ledger")
    return directory


@contextmanager
def _journal(channel, request_id):
    if (not bindings.valid_channel(channel)
            or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_:.\-]{0,127}", request_id)):
        raise ValueError("invalid receipt key")
    root = _directory()
    key = hashlib.sha256((channel + "/" + request_id).encode()).hexdigest()
    receipt = root / (key + ".json")
    with os.fdopen(os.open(root / (key + ".lock"), os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if receipt.is_symlink():
            raise ValueError("invalid receipt")
        saved = json.loads(receipt.read_bytes()) if receipt.exists() else None
        yield receipt, saved


def _save(path, doc):
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as tmp:
        json.dump(doc, tmp)
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp.name, path)


def _stage(paths, folder):
    if not 1 <= len(paths) <= 10:
        raise ValueError("invalid attachment count")
    budget = 100 * 1024 * 1024
    snapshots = []
    for path in paths:
        if (not path.is_absolute() or path.resolve(strict=True) != path
                or path.name.startswith(".") or path.suffix.lower() not in transport.TYPES
                or re.search(r"[\x00-\x1f\x7f]", path.name)):
            raise ValueError("invalid attachment")
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as src:
            info = os.fstat(src.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid()
                    or info.st_mode & 0o022 or not 0 < info.st_size <= min(budget, 50 * 1024 * 1024)):
                raise ValueError("unsafe attachment")
            digest = hashlib.sha256(path.name.encode() + b"\0")
            dest = folder / path.name
            with os.fdopen(os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
                while chunk := src.read(1024 * 1024):
                    if out.tell() + len(chunk) > info.st_size:
                        raise ValueError("file changed")
                    digest.update(chunk)
                    out.write(chunk)
                if out.tell() != info.st_size or os.fstat(src.fileno()).st_mtime_ns != info.st_mtime_ns:
                    raise ValueError("file changed")
            budget -= info.st_size
            snapshots.append((dest, digest.hexdigest()))
    return snapshots


def _check(channel, receipt, doc):
    config = _binding(channel, doc["binding"])
    for item in doc["files"]:
        if item["state"] == "unknown" and item.get("task"):
            item["state"] = transport.query(config, item["task"])
            _save(receipt, doc)
    return [item["state"] for item in doc["files"]]


def status(channel, request_id):
    """Resolve uncertain receipts without submitting more files."""
    with _journal(channel, request_id) as (receipt, doc):
        if not doc:
            raise ValueError("missing receipt")
        return _check(channel, receipt, doc)


def deliver(channel, request_id, paths, *, dry_run=False, expected_binding=None, before_send=None):
    """Only a trusted caller can supply approved files and a stable, per-request key."""
    binding = fingerprint(_binding(channel, expected_binding))
    with _journal(channel, request_id) as (receipt, doc), tempfile.TemporaryDirectory() as tmp:
        files = _stage(paths, Path(tmp))
        if dry_run:
            return ["ready"] * len(files)
        if doc is not None:
            if (doc["binding"] != binding or [f["digest"] for f in doc["files"]] != [d for _, d in files]):
                raise ValueError("receipt conflict")
            return _check(channel, receipt, doc)
        doc = {"binding": binding, "files": [{"digest": d, "state": "skipped"} for _, d in files]}
        for (path, digest), item in zip(files, doc["files"]):
            # Store the claim before crossing the network. Replays can only check receipts.
            if before_send is not None:
                try:
                    if before_send() is not True:
                        break
                except Exception:
                    break  # No live authorization. Preserve any preceding receipt.
            try:
                config = _binding(channel, binding)
            except (OSError, ValueError):
                break
            key = hashlib.sha256((receipt.stem + binding + digest).encode()).hexdigest()[:32]
            item["state"] = "unknown"
            _save(receipt, doc)

            def remember(task):
                item["task"] = task
                _save(receipt, doc)

            item["state"] = transport.send(config, path, key, remember)
            _save(receipt, doc)
            if item["state"] != "success":
                break
        return [item["state"] for item in doc["files"]]
