"""Resolve trusted local receivers. Never infer a destination from a sender account."""

import json
import os
import re
import stat
from datetime import datetime
from pathlib import Path


_QA = ".local/share/qa-relay/group.json"
_GROUPS = {
    "product-rd": "workspace/backend/product-rd/private/group.json",
    "work-report": "workspace/backend/work-report-bot/var/group.json",
    "qa": _QA,
    "fixqa": _QA,
    "monitor": _QA,
    "adviser": _QA,
}
_VERSION = ".config/latest-version-qa/group.json"
_PMO = ".config/my_assistants/dingtalk"
_LIMIT = 65536
_STANDARD = Path(".config/dingtalk-bots")
BUILTIN = tuple(sorted((*_GROUPS, "pmo", "latest-version")))


def valid_channel(name):
    return isinstance(name, str) and re.fullmatch(r"[a-z][a-z0-9-]{0,48}", name) is not None


class BindingError(ValueError):
    """A binding is absent, inconsistent or unsafe. Never expose its contents."""


def _require(condition):
    if not condition:
        raise ValueError


def _unique(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result)
        result[key] = value
    return result


def _trusted_parents(home, path):
    _require(path.is_absolute() and path.resolve(strict=True) == path)
    path.relative_to(home)
    for directory in path.parents:
        attrs = directory.stat()
        _require(attrs.st_uid == os.getuid() and not attrs.st_mode & 0o022)
        if directory == home:
            return
    raise ValueError


def _read(home, relative):
    path = home / relative
    _trusted_parents(home, path)
    _require(not path.parent.stat().st_mode & 0o077)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        info = os.fstat(f.fileno())
        _require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                 and info.st_nlink == 1 and stat.S_IMODE(info.st_mode) in (0o400, 0o600)
                 and 0 < info.st_size <= _LIMIT)
        raw = f.read(_LIMIT + 1)
    _require(len(raw) == info.st_size)
    doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    _require(isinstance(doc, dict))
    return doc


def _identifier(value):
    _require(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_+/][A-Za-z0-9_+./=-]{0,255}", value))
    return value


def _check_executable(home, program):
    _trusted_parents(home, program)
    info = program.stat()
    _require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
             and not info.st_mode & 0o022 and os.access(program, os.X_OK))


def _binding(home, dws, profile, group, owner):
    # DWS profiles can contain a colon. Never omit --profile or rely on the CLI default.
    _require(isinstance(profile, str) and re.fullmatch(r"[\w][\w.:@+-]{0,255}", profile))
    _require(isinstance(dws, str) and dws.isprintable())
    program = Path(dws)
    _require(program.is_absolute() and program.name == "dws")
    if program.is_symlink():
        # npm's launcher passes argv through to its own vendor/dws. Verify both
        # executables and keep the configured path for the receiver fingerprint.
        _require(program.parts[-3:] == ("node_modules", ".bin", "dws"))
        _trusted_parents(home, program.parent)
        _require(program.lstat().st_uid == program.parent.stat().st_uid == os.getuid()
                 and not program.parent.stat().st_mode & 0o022)
        package = program.parent.parent / "dingtalk-workspace-cli"
        launcher = package / "bin/dws.js"
        _require(program.resolve(strict=True) == launcher)
        _check_executable(home, launcher)
        _check_executable(home, package / "vendor/dws")
    else:
        _check_executable(home, program)
    return dict(dws=str(program), profile=profile, group=_identifier(group), owner=_identifier(owner))


def _pmo(home):
    # One OAuth identity and group for the five PMO roles. No webhook profiles here.
    media = _read(home, _PMO + "/media-channel.json")
    bridge = _read(home, _PMO + "/bridge-config.json")
    _require(media["send_as"] == "user")
    name = media["group_name"]
    _require(isinstance(name, str) and name.isprintable() and name.strip())
    verified = datetime.fromisoformat(media["verified_at"].replace("Z", "+00:00"))
    _require(verified.tzinfo is not None)
    for key in ("open_conversation_id", "group_name", "profile", "dws_path", "send_as"):
        _require(key not in bridge or bridge[key] == media[key])

    # Match dingtalk_bridge.py's owner-only default for legacy *authorized* senders.
    # Delegated project_requests may never become owners, even if listed first.
    senders = bridge["authorized_sender_ids"]
    grants = bridge.get("sender_authorizations", {})
    _require(isinstance(senders, list) and isinstance(grants, dict))
    _require(len(set(senders)) == len(senders) and set(grants).issubset(senders))
    owners = []
    for sender in senders:
        _identifier(sender)
        if sender not in grants:
            owners.append(sender)
            continue
        grant = grants[sender]
        _require(isinstance(grant, dict) and grant["scope"] in ("owner", "project_requests"))
        if grant["scope"] == "owner":
            owners.append(sender)
    _require(len(owners) == 1)
    for obj in (bridge, media):
        _require(obj.get("owner", owners[0]) == owners[0])
        _require(obj.get("group", media["open_conversation_id"]) == media["open_conversation_id"])
    return _binding(home, media["dws_path"], media["profile"], media["open_conversation_id"], owners[0])


def _account(home, owner):
    # One hop only. A newly added service cannot supply authority to another.
    accounts = set()
    for name in BUILTIN:
        try:
            config = load(name, home=home)
        except BindingError:
            continue
        if config["owner"] == owner:
            accounts.add((config["dws"], config["profile"]))
    if len(accounts) != 1:
        raise BindingError("没有唯一可复用的本人授权账号，请在本机绑定中同时指定 dws 和 profile。")
    return accounts.pop()


def _standard(channel, home):
    config = _read(home, _STANDARD / channel / "group.json")
    missing = [key for key in ("owner", "bot", "group") if not config.get(key)]
    if missing:
        raise BindingError("原群绑定缺少 " + "、".join(missing) + "。")
    owner, bot, group = (_identifier(config[key]) for key in ("owner", "bot", "group"))
    _require(len({owner, bot, group}) == 3 and config.get("channel", channel) == channel)
    _require(config.get("send_as", "user") == "user")
    _require(config.get("enabled", True) is True and config.get("attachments", True) is True)
    if ("dws" in config) != ("profile" in config):
        raise BindingError("原群绑定中的 dws 和 profile 必须同时配置或同时省略。")
    if "dws" in config:
        dws, profile = config["dws"], config["profile"]
    else:
        dws, profile = _account(home, owner)
    return dict(_binding(home, dws, profile, group, owner), channel_bot=bot)


def channels(*, home=None):
    """Enumerate names only. Resolving each binding remains mandatory."""
    root = (Path.home() if home is None else Path(home)).resolve(strict=True)
    directory = root / _STANDARD
    if not directory.exists() and not directory.is_symlink():
        return BUILTIN
    try:
        _trusted_parents(root, directory)  # validate ancestors without following links
        info = directory.stat()
        _require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o022)
        return tuple(sorted(set(BUILTIN).union(p.name for p in directory.iterdir()
                            if valid_channel(p.name) and (p.is_dir() or p.is_symlink()))))
    except (OSError, RuntimeError, ValueError):
        raise BindingError("请核对本机机器人目录的所有者和权限。") from None


def _load(channel, home):
    _require(valid_channel(channel))
    if channel not in BUILTIN:
        return _standard(channel, home)
    if channel == "pmo":
        return _pmo(home)
    if channel == "latest-version":
        # latest-version-qa/inbox.py uses the relay CLI only after matching owners.
        # The destination always comes from the version service's private binding.
        dest = _read(home, _VERSION)
        relay = _read(home, _QA)
        _require(_identifier(dest["bot"]) != dest["owner"])
        _require(dest["owner"] == relay["owner"])
        for key in ("dws", "profile"):
            _require(key not in dest or dest[key] == relay[key])
        return _binding(home, relay["dws"], relay["profile"], dest["group"], dest["owner"])
    config = _read(home, _GROUPS[channel])
    if channel == "work-report":
        _require(_identifier(config["bot"]) != config["owner"])
    return _binding(home, config["dws"], config["profile"], config["group"], config["owner"])


def load(channel: str, *, home: Path = None) -> dict:
    """Load the receiver's identity. The caller still verifies each request."""
    try:
        root = Path.home() if home is None else Path(home)
        _require(root.is_absolute() and not root.is_symlink())
        return _load(channel, root.resolve(strict=True))
    except BindingError:
        raise
    except (AttributeError, OSError, TypeError, ValueError, KeyError, RuntimeError):
        # Never put private paths, identifiers, or an untrusted channel in a notice.
        raise BindingError("未能核实原群的附件发送配置，未发送。") from None
