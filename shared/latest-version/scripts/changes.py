"""Turn two reviewed domestic report snapshots into one event and one bounded notice."""

import hashlib
import json
import re
import unicodedata
from difflib import SequenceMatcher

ARTICLE = re.compile(r"change-[1-9]\d*")


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def counts(snapshot):
    return {
        "requirements": sum(bool(ARTICLE.fullmatch(k)) for k in snapshot["groups"]),
        "images": len(
            {url for row in snapshot["groups"].values() for url in row["images"]}
        ),
    }


def clean(text, limit=72):
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(
        r"(?:https?://|www\.|@|/Users/|/home/)\S+|[\w.-]+@[\w.-]+|\d{7,}", " ", text
    )
    text = re.sub(r"[^\w\u3400-\u9fff ，。！？：、；「」‘’（）%→·-]", " ", text)
    text = " ".join(text.replace("_", " ").split())
    return text if len(text) <= limit else text[:limit] + "…"


def _change(key, old, new):
    action = "added" if old is None else "removed" if new is None else "updated"
    row = new or old
    before, after = old or {}, new or {}
    a, b = before.get("lines", []), after.get("lines", [])
    images_a, images_b = before.get("images", {}), after.get("images", {})
    result = {
        "id": key,
        "action": action,
        "title": clean(row["title"], 48),
        "text_changed": a != b or before.get("title") != after.get("title"),
        "images_changed": sum(
            images_a.get(k) != images_b.get(k)
            for k in images_a.keys() | images_b.keys()
        ),
    }
    if action == "updated" and result["text_changed"]:
        for kind, i, j, k, end in SequenceMatcher(
            None, a, b, autojunk=False
        ).get_opcodes():
            if kind != "equal":
                result.update(
                    before=clean(" ".join(a[i:j]), 48),
                    after=clean(" ".join(b[k:end]), 48),
                )
                break
    return result


def event(old, new, sequence):
    """Do not compare item numbers across different releases."""
    if tuple(map(int, new["version"].split("."))) < tuple(
        map(int, old["version"].split("."))
    ):
        raise ValueError("目录回退，保留既有基线")
    release = new["version"] != old["version"]
    before = {} if release else old["groups"]
    after = new["groups"]
    keys = list(dict.fromkeys([*after, *before]))
    changes = [
        _change(k, before.get(k), after.get(k))
        for k in keys
        if before.get(k) != after.get(k) and (not release or ARTICLE.fullmatch(k))
    ]
    if not changes and new["baseline"] == old["baseline"] and not release:
        return None
    # Transport metadata can change without a new document revision.
    previous, revision = (
        digest({k: v for k, v in snapshot.items() if k != "image_etags"})
        for snapshot in (old, new)
    )
    return {
        "schema": 1,
        "source": "latest",
        "market": "domestic",
        "type": "version" if release else "revision",
        "sequence": sequence,
        "event_id": digest([sequence, previous, revision]),
        "previous_version": old["version"],
        "version": new["version"],
        "previous_baseline": old["baseline"],
        "baseline": new["baseline"],
        "previous_revision": previous,
        "revision": revision,
        "url": new["url"],
        **counts(new),
        "changes": changes,
    }


def _describe(item):
    word = {"added": "新增", "removed": "移除", "updated": "调整"}[item["action"]]
    label = item["title"] or "需求分组"
    text = f"• {word}「{label}」"
    if item.get("before") and item.get("after"):
        text += f"　{item['before']} → {item['after']}"
    elif item.get("before"):
        text += "　删去 " + item["before"]
    elif item.get("after"):
        text += "　补充 " + item["after"]
    if item["images_changed"]:
        text += "（含图片变化）"
    return text


def notification(change):
    title = f"爱搭衣橱国内版 {change['version']} · "
    groups = change["changes"]
    if change["type"] == "version":
        title += "新版需求文档"
        intro = f"对比版本 {change['baseline']} → {change['version']}，共 {change['requirements']} 项需求。"
        lines = ["• " + (x["title"] or "需求条目") for x in groups]
    else:
        title += "需求文档更新"
        intro = f"本次有 {len(groups)} 处变化。"
        if change["baseline"] != change["previous_baseline"]:
            intro = f"对比起点调整为 {change['baseline']}。" + (intro if groups else "")
        lines = [
            _describe(x)
            for x in sorted(groups, key=lambda x: not ARTICLE.fullmatch(x["id"]))
        ]
    link = f"[查看完整需求文档]({change['url']})"
    body = intro
    for i, line in enumerate(lines):
        if len((title + body + line + link).encode()) > 2400:
            body += f"\n\n另有 {len(lines) - i} 项，详见原文。"
            break
        body += "\n\n" + line
    return title, body + "\n\n" + link
