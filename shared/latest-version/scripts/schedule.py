"""Manage only the signed-in user's independent domestic PRD watcher on macOS."""

import fcntl
import json
import os
import plistlib
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import delivery
from latest import ACTIVE_HOURS

LABEL = "com.aicloset.latest-version"
PAUSED = (LABEL + "\n").encode()


class Refused(Exception):
    """Only constant, non-sensitive status codes cross the CLI boundary."""


def definition():
    # launchd uses the host calendar, regardless of TZ in the child. Elsewhere
    # let scheduled's Beijing-time gate handle time zone and DST differences.
    slots = [{"Minute": m} for m in range(0, 60, 5)]
    if time.timezone == -8 * 3600 and not time.daylight:
        slots = [dict(slot, Hour=h) for h in ACTIVE_HOURS for slot in slots]
    return {
        "Label": LABEL,
        "WorkingDirectory": str(HERE),
        "ProgramArguments": [
            sys.executable,
            "-I",
            "-B",
            str(HERE / "latest.py"),
            "scheduled",
        ],
        "RunAtLoad": True,
        "StartCalendarInterval": slots,
        "ProcessType": "Background",
        "StandardOutPath": "/dev/null",
        "StandardErrorPath": "/dev/null",
    }


def _check(path, *, private=False, directory=False):
    info = path.lstat()
    valid = (
        stat.S_ISDIR(info.st_mode)
        if directory
        else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    )
    if (
        not valid
        or info.st_uid != os.getuid()
        or info.st_mode & (0o077 if private else 0o022)
        or path.resolve() != path
    ):
        raise Refused("unsafe_path")


def _create(path, content):
    # Publish complete files without replacing a concurrent or unrelated job.
    _check(path.parent, directory=True)
    with tempfile.NamedTemporaryFile(dir=path.parent) as f:
        f.write(content)
        f.flush()
        os.fsync(f.fileno())
        os.link(f.name, path)


def _ready(root):
    path = root / "state.json"
    if not os.path.lexists(path):
        raise Refused("not_initialized")
    _check(root, private=True, directory=True)
    fd = os.open(root / "run.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused("busy") from None
        _check(path, private=True)
        state = json.loads(path.read_bytes())
        snapshot = state.get("snapshot")
        if not isinstance(snapshot, dict) or not all(
            snapshot.get(k) for k in ("version", "baseline", "url", "groups")
        ):
            raise Refused("not_initialized")
        if state.get("pending"):
            raise Refused("pending")
        if not (HERE / "latest.py").is_file():
            raise Refused("missing_script")
        delivery.check_binding()


def _launch(*args):
    return subprocess.run(
        ["/bin/launchctl", *args],
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
        timeout=15,
    )


def _status(plist, marker, domain):
    installed = os.path.lexists(plist)
    if installed:
        _check(plist)
        if plistlib.loads(plist.read_bytes()) != definition():
            raise Refused("plist_conflict")
    paused = os.path.lexists(marker)
    if paused:
        _check(marker, private=True)
        if marker.read_bytes() != PAUSED:
            raise Refused("pause_conflict")
    query = _launch("print", domain + "/" + LABEL)
    loaded = query.returncode == 0
    if loaded:
        lines = {line.strip() for line in query.stdout.splitlines()}
        if not installed or f"path = {plist}" not in lines:
            raise Refused("service_conflict")
    elif query.returncode != 113 and "Could not find service" not in query.stderr:
        raise Refused("launchctl_unavailable")
    return {"status": "ok", "installed": installed, "loaded": loaded, "paused": paused}


def manage(action):
    if action not in ("install", "status", "pause", "resume"):
        raise Refused("invalid_action")
    if sys.platform != "darwin":
        raise Refused("macos_required")
    home = Path.home().resolve()
    domain = f"gui/{os.getuid()}"
    plist = home / "Library/LaunchAgents" / (LABEL + ".plist")
    root = home / ".local/share/latest-version"
    marker = root / "paused"
    current = _status(plist, marker, domain)
    if action == "status":
        return current
    if not current["installed"] and action != "install":
        raise Refused("not_installed")
    if action == "pause":
        # Do not bootout or kill a process that could be awaiting delivery.
        if not current["paused"]:
            _check(root, private=True, directory=True)
            _create(marker, PAUSED)
    elif current["loaded"] and (action == "install" or not current["paused"]):
        return current
    else:
        _ready(root)
        if not current["installed"]:
            if plist.parent.resolve() != plist.parent:
                raise Refused("unsafe_path")
            plist.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            _create(plist, plistlib.dumps(definition()))
        if not current["loaded"]:
            if _launch("bootstrap", domain, str(plist)).returncode:
                raise Refused("bootstrap_failed")
            if not _status(plist, marker, domain)["loaded"]:
                raise Refused("load_unverified")
        if action == "resume" and current["paused"]:
            marker.unlink()
    verified = _status(plist, marker, domain)
    if (action == "pause" and not verified["paused"]) or (
        action == "resume" and (verified["paused"] or not verified["loaded"])
    ):
        raise Refused("change_unverified")
    return verified


def main(args):
    try:
        result = manage(args[0] if len(args) == 1 else "status" if not args else "")
    except Refused as exc:
        result = {"status": str(exc)}
    except delivery.Rejected:
        result = {"status": "binding_unavailable"}
    except Exception:  # noqa: BLE001 - never print launchd output or local environment data
        result = {"status": "check_local_schedule"}
    print(json.dumps(result, ensure_ascii=False))
    return int(result["status"] != "ok")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
