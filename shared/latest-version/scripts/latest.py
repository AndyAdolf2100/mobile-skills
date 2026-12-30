"""One domestic document feed. No client, tester, Git, or deployment operations."""

import argparse
import fcntl
import json
import os
import stat
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import changes
import delivery
import source

BEIJING = timezone(timedelta(hours=8))
ACTIVE_HOURS = (*range(8, 24), 0, 1)
ROOT = Path.home() / ".local/share/latest-version"


def now():
    return datetime.now(BEIJING)


def stamp():
    return now().isoformat(timespec="seconds")


def _private(path, directory=False):
    info = path.lstat()
    expected = (
        stat.S_ISDIR(info.st_mode)
        if directory
        else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    )
    if (
        not expected
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
        or path.resolve() != path
    ):
        raise ValueError("需核对本机私有目录")


def _save(path, payload):
    with tempfile.NamedTemporaryFile(
        "w", dir=path.parent, delete=False, encoding="utf-8"
    ) as handle:
        temp = Path(handle.name)
        try:
            json.dump(payload, handle, ensure_ascii=False, allow_nan=False)
            handle.flush()
            os.fsync(handle.fileno())
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def _load(path):
    _private(path)
    return json.loads(path.read_bytes())


def _validate(snapshot):
    match = source.REPORT.fullmatch(snapshot["url"])
    if (
        not match
        or match.groups()[1:] != (snapshot["baseline"], snapshot["version"])
        or not changes.counts(snapshot)["requirements"]
    ):
        raise ValueError("版本与文档不符")


def _state(root):
    if not os.path.lexists(root):
        return {}
    _private(root, directory=True)
    path = root / "state.json"
    if not os.path.lexists(path):
        return {}
    state = _load(path)
    if state["schema"] != 1:
        raise ValueError("未知记录格式")
    _validate(state["snapshot"])
    return state


def _status(state):
    if not state:
        return {"status": "not_initialized"}
    snapshot = state["snapshot"]
    result = {
        "status": state["result"],
        "checked_at": state["checked_at"],
        "version": snapshot["version"],
        "baseline": snapshot["baseline"],
        "url": snapshot["url"],
        "sequence": state["sequence"],
        **changes.counts(snapshot),
    }
    if state.get("pending"):
        result["pending"] = {
            key: state["pending"][key] for key in ("event_id", "attempts", "phase")
        }
    if state.get("last_event"):
        result["last_event"] = state["last_event"]["event_id"]
    return result


def _events(root, after):
    state = _state(root)
    items = []
    for i in range(after + 1, state.get("sequence", 0) + 1):
        event = _load(root / "events" / f"{i:08}.json")
        if event["sequence"] != i:
            raise ValueError("事件顺序异常")
        items.append(event)
    return {
        "source": "latest",
        "schema": 1,
        "cursor": state.get("sequence", 0),
        "events": items,
    }


def _accepted(root, state, change, receipt):
    # Save accepted events before advancing the cursor. On interruption the pending
    # marker prevents any automatic second send, including after a process restart.
    event = {**change, "receipt": receipt, "recorded_at": stamp()}
    path = root / "events" / f"{change['sequence']:08}.json"
    if os.path.lexists(path):
        existing = _load(path)
        if existing["event_id"] != change["event_id"]:
            raise ValueError("历史事件冲突")
        event = existing
    else:
        _save(path, event)
    pending = state.pop("pending")
    state.update(
        snapshot=pending["snapshot"],
        result="accepted",
        last_event=event,
        sequence=change["sequence"],
    )
    _save(root / "state.json", state)
    return {"status": "accepted", "event": event}


def _dispatch(root, state, action, event_id):
    _private(root / "events", directory=True)
    pending = state["pending"]
    candidate = pending["snapshot"]
    _validate(candidate)
    change = changes.event(state["snapshot"], candidate, state["sequence"] + 1)
    if not change or change["event_id"] != pending["event_id"]:
        raise ValueError("待处理事件已变化")
    if action in ("confirm-accepted", "confirm-unsent"):
        if not event_id or event_id != pending["event_id"]:
            raise ValueError("事件编号不匹配")
        if action == "confirm-accepted":
            return _accepted(root, state, change, "manual_confirmation")
        if (root / "events" / f"{change['sequence']:08}.json").exists():
            raise ValueError("已有受理记录")
        del state["pending"]
        state["result"] = "recheck_next_run"
        _save(root / "state.json", state)
        return _status(state)
    if pending["phase"] != "ready":
        return _status(state)
    title, body = changes.notification(change)
    pending.update(phase="unverified", attempts=pending["attempts"] + 1)
    state["result"] = "unverified"
    _save(root / "state.json", state)
    try:
        delivery.send(title, body)
    except delivery.Rejected:
        pending["phase"] = "ready" if pending["attempts"] < 3 else "rejected"
        state["result"] = "rejected"
        _save(root / "state.json", state)
        return _status(state)
    except delivery.Uncertain:
        return _status(state)
    return _accepted(root, state, change, "dingtalk_accepted")


def _locked(root, action, event_id):
    paused = os.path.lexists(root / "paused")
    if action == "scheduled" and (paused or now().hour not in ACTIVE_HOURS):
        return {"status": "paused" if paused else "outside_window"}
    state = _state(root)
    if action == "init" and state:
        return _status(state)
    if action.startswith("confirm-") or state.get("pending"):
        if not state.get("pending"):
            raise ValueError("缺少待核对事件")
        return _dispatch(root, state, action, event_id)
    if not state and action != "init":
        raise ValueError("需先建立初始基线")
    if not state:
        delivery.check_binding()
        archives = root / "events"
        archives.mkdir(mode=0o700, exist_ok=True)
        _private(archives, directory=True)
        if any(archives.iterdir()):
            raise ValueError("保留历史，先恢复原基线")
    _private(root / "events", directory=True)
    try:
        snapshot = source.collect(state.get("snapshot"))
        _validate(snapshot)
        change = (
            changes.event(state["snapshot"], snapshot, state["sequence"] + 1)
            if state
            else None
        )
    except Exception:  # noqa: BLE001 - preserve the baseline and avoid logging remote data
        if state:
            state.update(result="check_failed", checked_at=stamp())
            _save(root / "state.json", state)
        return {"status": "check_failed"}
    if not state:
        state = {
            "schema": 1,
            "snapshot": snapshot,
            "sequence": 0,
            "result": "initialized",
        }
    elif change:
        state["pending"] = {
            "event_id": change["event_id"],
            "attempts": 0,
            "phase": "ready",
            "snapshot": snapshot,
        }
    else:
        state.update(snapshot=snapshot, result="unchanged")
    state["checked_at"] = stamp()
    if change:
        return _dispatch(root, state, action, event_id)
    _save(root / "state.json", state)
    return _status(state)


def execute(action="status", *, root=None, after=0, event_id=None):
    root = root or ROOT
    if action == "status":
        return {**_status(_state(root)), "paused": os.path.lexists(root / "paused")}
    if action == "events":
        if after < 0:
            raise ValueError("游标不能小于 0")
        return _events(root, after)
    if action == "check":
        state = _state(root)
        snapshot = source.collect(state.get("snapshot"))
        _validate(snapshot)
        change = (
            changes.event(state["snapshot"], snapshot, state["sequence"] + 1)
            if state
            else None
        )
        return {
            "status": "preview",
            "version": snapshot["version"],
            "url": snapshot["url"],
            "baseline": snapshot["baseline"],
            "checked_at": stamp(),
            **changes.counts(snapshot),
            "event": change,
            "pending": bool(state.get("pending")),
        }
    if action not in (
        "init",
        "scheduled",
        "notify",
        "confirm-accepted",
        "confirm-unsent",
    ):
        raise ValueError("未知操作")
    if action == "init":
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
    _private(root, directory=True)
    fd = os.open(root / "run.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {"status": "busy"}
        return _locked(root, action, event_id)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=[
            "status",
            "check",
            "events",
            "init",
            "notify",
            "scheduled",
            "confirm-accepted",
            "confirm-unsent",
        ],
        nargs="?",
        default="status",
    )
    parser.add_argument("--after", type=int, default=0)
    parser.add_argument("--event-id")
    args = parser.parse_args()
    try:
        result = execute(args.action, after=args.after, event_id=args.event_id)
    except delivery.Rejected:
        result = {"status": "binding_unavailable"}
    except Exception:  # noqa: BLE001 - only generic state errors may reach the CLI
        result = {
            "status": "check_failed" if args.action == "check" else "check_local_state"
        }
    print(json.dumps(result, ensure_ascii=False))
    return (
        1
        if result.get("status")
        in {
            "rejected",
            "unverified",
            "check_failed",
            "binding_unavailable",
            "check_local_state",
        }
        else 0
    )


if __name__ == "__main__":
    sys.exit(main())
