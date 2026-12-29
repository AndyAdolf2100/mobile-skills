"""核对本机已验权渠道交来的需求，准备 PM 私有文字修改单。不会修改 PRD 或对外发送。"""

import argparse
import json
import os
from pathlib import Path

from prd import inspect_prd, load_handoff, private_bytes, propose, sha
from route import locate


def _fields(row, section):
    # 控制范围。只映射原有标题下能唯一对应的文字，不猜测删项、调序和重命名。
    if (
        not isinstance(section, dict)
        or section.get("heading") != row["title"]
        or any(section.get(k) for k in ("cards", "images", "design"))
    ):
        raise ValueError("标题、顺序或卡片有变化，请由 PM 按原编号核对")
    body = section.get("body")
    original = [row["description"], *row.get("points", [])]
    if not isinstance(body, str) or not all(isinstance(x, str) for x in original):
        raise ValueError("群清单格式不完整，请核对原文")
    baseline = "\n".join(original)
    if body == baseline:
        return {}
    if body.startswith(baseline + "\n\n"):
        extra = body[len(baseline) :].strip()
        if not extra:
            raise ValueError("请核对补充内容")
        return {"description": original[0].rstrip() + "\n\n" + extra}
    lines = body.split("\n")
    if any("\n" in x for x in original) or len(lines) != len(original):
        raise ValueError("子项数量或格式变化，请核对文字、编号和图片")
    fields = {}
    if lines[0] != original[0]:
        fields["description"] = lines[0]
    if lines[1:] != original[1:]:
        fields["points"] = lines[1:]
    return fields


def prepare(location, *, save=False):
    handoff = load_handoff(location)
    if handoff is None:
        return {"status": "未找到本版渠道清单", "items": []}
    doc, info = handoff
    _, prd = inspect_prd(location)
    sections = doc.get("sections")
    if not isinstance(sections, list) or len(sections) != len(prd["entries"]) or doc.get("design"):
        raise ValueError("涉及需求增删或设计稿，需由 PM 核对条目和图组")
    if len({row["title"] for row in prd["entries"]}) != len(sections):
        raise ValueError("标题重复，需由 PM 逐项核对")
    updates = []
    for row, section in zip(prd["entries"], sections):
        fields = _fields(row, section)
        if fields:
            update = {"number": row["number"], "title": row["title"], "set": fields}
            if "id" in row:
                update["id"] = row["id"]
            updates.append(update)
    if not updates:
        return {"status": "文字一致", "items": []}
    change = {k: info[k] for k in ("project_id", "version", "base")}
    change.update(updates=updates, notes_sha256=info["notes_sha256"])
    propose(location, change)
    result = {"status": "待 PM 核对", "items": [edit["number"] for edit in updates]}
    if save:
        folder = Path(location["workspace"]) / "private" / "pm-inbox"
        if folder.is_symlink():
            raise ValueError("交接目录不能重定向")
        folder.mkdir(mode=0o700, exist_ok=True)
        raw = json.dumps(change, indent=2, ensure_ascii=False).encode()
        output = folder / (sha(raw) + ".json")
        try:
            with os.fdopen(
                os.open(output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb"
            ) as stream:
                stream.write(raw)
        except FileExistsError:
            if private_bytes(output) != raw:
                raise ValueError("已有同名修改单内容不同，保留原件并核对") from None
        result["file"] = str(output.relative_to(location["workspace"]))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--channel", default="terminal")
    parser.add_argument("--binding")
    parser.add_argument("--prepare", action="store_true", help="在本机私有目录生成待审修改单")
    args = parser.parse_args()
    try:
        location = locate(args.project, args.version, args.channel, args.binding)
        result = prepare(location, save=args.prepare)
    except (OSError, TypeError, ValueError, KeyError, AttributeError) as exc:
        parser.error(str(exc) if isinstance(exc, ValueError) else "请在本机核对交接文件和权限")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
