"""Send a staged DingTalk attachment once and verify the asynchronous receipt."""

import json
import re
import subprocess
import time
from pathlib import Path


TYPES = frozenset({
    ".html", ".mp4", ".mov", ".pdf", ".docx", ".xlsx", ".pptx", ".csv",
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".md", ".txt",
})


def _valid_id(value):
    # DWS task and message IDs may contain standard Base64 punctuation.
    return isinstance(value, str) and bool(
        re.fullmatch(r"[A-Za-z0-9_+/][A-Za-z0-9_+./=-]{0,255}", value)
    )


def _call(config, *args, cwd=None):
    command = [config["dws"]]
    if config.get("profile"):
        command.extend(["--profile", config["profile"]])
    run = subprocess.run(
        [*command, "chat", *args, "-f", "json"],
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=120 if cwd else 15,
    )
    return run.returncode, json.loads(run.stdout)


def query(config, task_id) -> str:
    """Only read a saved task. Do not combine fields from unrelated receipts."""
    try:
        group = config["group"]
        if not _valid_id(task_id) or not _valid_id(group):
            return "unknown"
        for attempt in range(3):
            if attempt:
                time.sleep(1)
            code, data = _call(config, "+messages-query-send-status", "--open-task-id", task_id)
            if (code or data.get("success") is not True or data.get("openTaskId") != task_id
                    or data.get("contractVersion", "im.message-send-status.v1") != "im.message-send-status.v1"):
                return "unknown"
            result = data["result"]
            ref = data.get("messageRef") or {}
            if any(obj.get("openConversationId", group) != group for obj in (result, ref)):
                return "unknown"
            status = result.get("sendStatus")
            if status == "FAILED":
                return "failed"
            if status == "SUCCESS":
                message = result.get("openMessageId")
                if (result.get("openConversationId") == group and _valid_id(message)
                        and ref.get("openMessageId", message) == message):
                    return "success"
                return "unknown"
    except Exception:
        # Do not expose process output, local paths or account identifiers.
        return "unknown"
    return "unknown"


def send(config, path: Path, key: str, remember) -> str:
    """The caller owns authorization, staging, the idempotency key and journal."""
    try:
        if (not _valid_id(config.get("group")) or not callable(remember)
                or not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{32}", key)
                or path.suffix.lower() not in TYPES
                or path.is_symlink() or not path.is_file() or not path.stat().st_size):
            return "failed"
        _, data = _call(
            config, "+messages-send", "--as", "user", "--group", config["group"],
            "--file", "./" + path.name, "--idempotency-key", key, "--yes", cwd=path.parent,
        )
        task = (data.get("sendReceipt") or {}).get("openTaskId")
        alternate = ((data.get("result") or {}).get("result") or {}).get("openTaskId")
        if task is None:
            task = alternate
        if not _valid_id(task) or alternate is not None and task != alternate:
            return "unknown"
        # Even a failed CLI invocation can leave an accepted task on the server.
        if remember(task) is False:
            return "unknown"
        return query(config, task)
    except Exception:
        return "unknown"
