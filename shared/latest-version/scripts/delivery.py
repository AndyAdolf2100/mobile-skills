"""One signed notification to the locally bound domestic version channel."""

import base64
import hmac
import http.client
import json
import os
import re
import stat
import time
import unicodedata
from contextlib import closing
from pathlib import Path
from urllib.parse import urlencode


class Rejected(RuntimeError):
    """Nothing was submitted, or DingTalk explicitly refused the message."""


class Uncertain(RuntimeError):
    """Acceptance is unknown. Never resend automatically."""


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def _read(path, *, private):
    if path.resolve() != path:
        raise ValueError
    parent = path.parent.stat()
    if parent.st_uid != os.getuid() or parent.st_mode & 0o022:
        raise ValueError
    with os.fdopen(
        os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
    ) as f:
        info = os.fstat(f.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or info.st_uid != os.getuid()
            or info.st_mode & (0o077 if private else 0o022)
            or info.st_size > 65536
        ):
            raise ValueError
        return json.loads(f.read(65537), object_pairs_hook=_unique)


def _binding():
    try:
        home = Path.home()
        bot = _read(home / ".config/latest-version-qa/bot.json", private=True)
        at = _read(home / ".local/share/qa-relay/mention.json", private=False)
        token, secret = bot["token"], bot["secret"]
        users = at["atUserIds"]
        if (
            not all(
                isinstance(s, str) and s and not re.search(r"\s", s)
                for s in (token, secret)
            )
            or at.get("isAtAll", False) is not False
            or at.get("atMobiles")
            or not isinstance(users, list)
            or len(users) != 1
            or not re.fullmatch(r"[\w.+=:$-]{1,128}", users[0])
        ):
            raise ValueError
        return token, secret, users[0]
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        raise Rejected("请核对版本核验群的本机配置、文件权限和唯一提醒对象。") from None


def check_binding() -> None:
    """Validate the binding offline, without returning it."""
    _binding()


def _message(title, body, owner):
    for part in (title, body):
        if (
            not isinstance(part, str)
            or not part.strip()
            or "@" in unicodedata.normalize("NFKC", part)
        ):
            raise ValueError
    if (
        "\n" in title
        or "\r" in title
        or len(title.splitlines()) != 1
        or len((title + body).encode()) > 2800
    ):
        raise ValueError
    message = {
        "msgtype": "markdown",
        "markdown": {"title": title, "text": f"### {title}\n\n@{owner} {body}"},
        "at": {"atUserIds": [owner], "isAtAll": False},
    }
    payload = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode()
    if len(payload) > 4096:
        raise ValueError
    return payload


def send(title: str, body: str) -> None:
    """Send once. Only HTTP 200 with an integer errcode of zero proves acceptance."""
    token, secret, owner = _binding()
    try:
        payload = _message(title, body, owner)
        stamp = str(int(time.time() * 1000))
        mac = hmac.digest(secret.encode(), f"{stamp}\n{secret}".encode(), "sha256")
        query = urlencode(
            {"access_token": token, "timestamp": stamp, "sign": base64.b64encode(mac)}
        )
    except (TypeError, ValueError, OverflowError):
        raise Rejected("通知内容或签名参数未通过检查，未提交。") from None

    try:
        # Direct HTTPSConnection makes one request, with no redirects or transport retries.
        with closing(
            http.client.HTTPSConnection("oapi.dingtalk.com", timeout=15)
        ) as conn:
            conn.request(
                "POST",
                "/robot/send?" + query,
                body=payload,
                headers={"Content-Type": "application/json; charset=utf-8"},
            )
            response = conn.getresponse()
            status = response.status
            data = response.read(65537)
            if len(data) > 65536:
                raise ValueError
            code = json.loads(data, object_pairs_hook=_unique)["errcode"]
    except Exception:  # noqa: BLE001 - never expose request URLs or remote errors
        raise Uncertain("通知结果待核对，请勿重复发送。") from None
    if type(code) is int:
        if status == 200 and code == 0:
            return
        if code != 0 and (status == 200 or 400 <= status < 500):
            raise Rejected("钉钉未受理本次通知。")
    raise Uncertain("通知结果待核对，请勿重复发送。")
