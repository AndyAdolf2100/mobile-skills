"""定位和修订同一份画圈文档。默认只读，正式写入后按已授权的项目配置同步。"""

import argparse
import fcntl
import hashlib
import json
import os
import re
import stat
import tempfile
from pathlib import Path


def sha(data):
    return hashlib.sha256(data).hexdigest()


def source_info(config, report, platforms, missing):
    """Resolve registered inputs, never execute a command from project metadata."""
    published = report.get("entries")
    source = published
    explicit = config.get("prd")
    generator = None
    if explicit is not None:
        if not isinstance(explicit, dict):
            raise ValueError("请核对 prd 配置")
        root_key = explicit.get("root")
        if root_key not in ("ios", "android", "h5", "report"):
            raise ValueError("请指定正式文档所在的工程")
        root = (
            report.get("repo") if root_key == "report" else platforms.get(root_key, {}).get("repo")
        )

        def resolve(key):
            value = explicit.get(key)
            if (
                not isinstance(value, str)
                or not value.strip()
                or Path(value).is_absolute()
                or ".." in Path(value).parts
            ):
                raise ValueError("正式稿和生成器须使用工程内的相对路径")
            if root:
                path = Path(root) / value
                if path.resolve() != path or not path.is_relative_to(root):
                    raise ValueError("正式稿和生成器路径不能重定向")
                if path.is_file():
                    return str(path)
            missing.append("prd." + key)
            return None

        source = resolve("entries")
        if "generator" in explicit:
            generator = resolve("generator")
        if published and published != source:
            report["published_copy"] = published
        # A missing configured source must never silently fall back to a published copy.
        report.pop("entries", None)
        if source:
            report["entries"] = source

    info = {"source": source, "generator": generator, "revision": None}
    if source:
        info["revision"] = sha(Path(source).read_bytes())
        if report.get("published_copy"):
            info["copy_matches"] = sha(Path(published).read_bytes()) == info["revision"]
    return info


def _object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("检测到重复字段，请先核对原稿")
    return obj


def _load(data):
    value = json.loads(data, object_pairs_hook=_object)
    if not isinstance(value, dict):
        raise TypeError("应为 JSON 对象")
    return value


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def inspect_prd(location):
    info = location["prd"]
    if not info.get("source"):
        raise ValueError("未找到正式稿。请先核实项目登记和文档生成入口")
    raw = Path(info["source"]).read_bytes()
    if sha(raw) != info["revision"]:
        raise ValueError("正式稿已变更，请重新定位")
    doc = _load(raw)
    rows = doc.get("entries")
    if not isinstance(rows, list) or not rows:
        raise ValueError("正式稿缺少需求条目")
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict) or type(row.get("number")) is not int or row["number"] != i:
            raise ValueError("请核对需求编号和顺序")
        if not _text(row.get("title")) or not isinstance(row.get("images", []), list):
            raise ValueError("请核对标题和图片字段")
    ids = [row["id"] for row in rows if row.get("id") is not None]
    if not all(_text(item) for item in ids) or len(ids) != len(set(ids)):
        raise ValueError("已有需求 ID 为空或重复")
    return raw, doc


def private_bytes(path):
    info = path.lstat()
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.getuid()
        or stat.S_IMODE(info.st_mode) & 0o077
        or path.resolve() != path
    ):
        raise ValueError("请核对交接文件的类型、归属和私有权限")
    return path.read_bytes()


def load_handoff(location):
    notes = location["report"].get("bot_notes")
    if not notes:
        return None
    path = Path(notes)
    meta = path.with_suffix(".pm.json")
    if not meta.is_file():
        raise ValueError("旧记录缺少版本交接凭据，需人工核对原稿和来源")
    info = _load(private_bytes(meta))
    raw = private_bytes(path)
    expected = {
        "format": 1,
        "project_id": location["project_id"],
        "version": location["version"],
        "base": location["prd"]["revision"],
        "notes_sha256": sha(raw),
    }
    if not expected["project_id"] or type(info.get("format")) is not int or info != expected:
        raise ValueError("项目、版本、群清单或原稿修订已变化，停止合并并核对差异")
    return _load(raw), expected


def propose(location, change):
    """Accept an explicit, reviewed field selection only. No unstructured chat input."""
    raw, doc = inspect_prd(location)
    if not location.get("project_id") or any(
        change.get(k) != location[k] for k in ("project_id", "version")
    ):
        raise ValueError("项目或版本不匹配")
    if change.get("base") != sha(raw):
        raise ValueError("原稿已有新修订，请核对后再修改")
    keys = {"project_id", "version", "base", "updates"}
    if "notes_sha256" in change:
        current = load_handoff(location)
        if not current or current[1]["notes_sha256"] != change["notes_sha256"]:
            raise ValueError("已有更新的渠道清单，请重新核对")
        keys.add("notes_sha256")
    updates = change.get("updates")
    if set(change) != keys or not isinstance(updates, list) or not updates:
        raise ValueError("请明确指定本次要修改的字段")
    changed = {}
    for edit in updates:
        if not isinstance(edit, dict) or set(edit) - {"id", "number", "title", "set"}:
            raise ValueError("修订条目格式不符")
        n = edit.get("number")
        if type(n) is not int or not 1 <= n <= len(doc["entries"]) or n in changed:
            raise ValueError("需求序号重复或不存在")
        row = doc["entries"][n - 1]
        if row["title"] != edit.get("title") or row.get("id") != edit.get("id"):
            raise ValueError("编号、原始标题或需求 ID 不匹配")
        fields = edit.get("set")
        if (
            not isinstance(fields, dict)
            or not fields
            or set(fields) - {"title", "description", "points", "note", "short", "acceptance"}
        ):
            raise ValueError("只支持指定的文字字段，图片、附录和交互使用原项目流程")
        if "short" in fields and "short" not in row:
            raise ValueError("此模板没有简称字段，请核对原生成器")
        for key, value in fields.items():
            if key == "points":
                if (
                    not isinstance(value, list)
                    or not all(map(_text, value))
                    or len(value) != len(row.get(key, []))
                ):
                    raise ValueError("子项数有变化，请先核对图中编号")
            elif not _text(value):
                raise ValueError("修订内容不能为空")
        changed[n] = sorted(key for key, value in fields.items() if row.get(key) != value)
        if not changed[n]:
            raise ValueError("该项没有净变化")
        row.update(fields)
    proposed = json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False).encode()
    if raw.endswith(b"\n"):
        proposed += b"\n"
    return raw, proposed, changed


def _edit_task(location, before, local_only):
    """A supervised edit may write once, locally, against its original snapshot."""
    if "PM_PRD_TASK" not in os.environ:
        return None
    path = Path(os.environ["PM_PRD_TASK"])
    parent = path.parent.lstat()
    if (
        not local_only
        or path.name != "prd-task.json"
        or not path.is_absolute()
        or not stat.S_ISDIR(parent.st_mode)
        or parent.st_uid != os.getuid()
        or stat.S_IMODE(parent.st_mode) != 0o700
        or path.lstat().st_nlink != 1
    ):
        raise ValueError("受托改稿只允许在本次任务中写入本地正式稿")
    task = _load(private_bytes(path))
    if not re.fullmatch("[0-9a-f]{64}", task.get("task", "")) or task != {
        "task": task["task"],
        "project_id": location["project_id"],
        "version": location["version"],
        "workspace": location["workspace"],
        "source": location["prd"]["source"],
        "before": before,
    }:
        raise ValueError("改稿任务与本机项目或原稿不一致，请重新核对")
    return path.with_name("prd-receipt.json"), task


def revise(location, change, *, preview=None, apply=False, channel="terminal", local_only=False):
    if local_only and not apply:
        raise ValueError("仅正式写入时可指定只保存本地")
    if apply and (preview or channel not in ("terminal", "chatgpt")):
        raise ValueError("群消息仅生成待审修改。核实授权后从本机写入")
    if apply and "prd.generator" in location.get("missing", []):
        raise ValueError("缺少已登记的生成器，请先核对项目文件")
    raw, new, changed = propose(location, change)
    result = {"before": sha(raw), "after": sha(new), "fields": changed, "applied": False}
    if preview:
        with os.fdopen(
            os.open(preview, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb"
        ) as stream:
            stream.write(new)
    if apply:
        from sync_prd import run_sync

        task = _edit_task(location, result["before"], local_only)
        source = Path(location["prd"]["source"])
        private = Path(location["workspace"]) / "private"
        with (private / "prd.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            backup = private / "prd-history"
            if backup.is_symlink():
                raise ValueError("备份目录不能重定向")
            backup.mkdir(mode=0o700, exist_ok=True)
            original = backup / (sha(raw) + ".json")
            if original.exists():
                if original.is_symlink() or original.read_bytes() != raw:
                    raise ValueError("备份内容异常")
            else:
                with os.fdopen(
                    os.open(original, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb"
                ) as stream:
                    stream.write(raw)
            with tempfile.NamedTemporaryFile(dir=source.parent, delete=False) as stream:
                temp = Path(stream.name)
                try:
                    stream.write(new)
                    stream.flush()
                    os.fsync(stream.fileno())
                    temp.chmod(stat.S_IMODE(source.stat().st_mode) & 0o666)
                    if source.resolve() != source or source.read_bytes() != raw:
                        raise ValueError("正式稿已变化，已保留原稿和备份")
                    if "notes_sha256" in change:
                        current = load_handoff(location)
                        if not current or current[1]["notes_sha256"] != change["notes_sha256"]:
                            raise ValueError("渠道清单已变化，请重新核对")
                    if task is None:
                        os.replace(temp, source)
                    else:
                        receipt, request = task
                        # Reserve a single receipt before replacing the file. An empty
                        # or partial receipt can never authorize the outer sync.
                        with os.fdopen(
                            os.open(receipt, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w"
                        ) as out:
                            os.replace(temp, source)
                            json.dump(
                                {**request, "after": result["after"], "items": sorted(changed)}, out
                            )
                            out.flush()
                            os.fsync(out.fileno())
                finally:
                    temp.unlink(missing_ok=True)
        result["applied"] = True
        result["sync"] = (
            {"status": "local-only", "revision": result["after"]}
            if local_only
            else run_sync(location, previous=result["before"], expected=result["after"])
        )
    return result


def main():
    from route import locate

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--channel", default="terminal")
    parser.add_argument("--binding")
    parser.add_argument("--change", type=Path, help="已核对的文字修改单")
    parser.add_argument(
        "--local-only", action="store_true", help="配合 --apply 使用，只保存本地正式稿"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--preview", type=Path, help="新建私有预览 JSON")
    mode.add_argument("--apply", action="store_true", help="备份并写入已确认的本地正式稿")
    args = parser.parse_args()
    if args.local_only and not args.apply:
        parser.error("--local-only 只与 --apply 一起使用")
    try:
        result = locate(args.project, args.version, args.channel, args.binding)
        if args.change:
            data = args.change.read_bytes()
            change = _load(data)
            if "notes_sha256" in change and private_bytes(args.change.absolute()) != data:
                raise ValueError("渠道修改单已变化，请重新核对")
            output = revise(
                result,
                change,
                preview=args.preview,
                apply=args.apply,
                channel=args.channel,
                local_only=args.local_only,
            )
        else:
            if args.apply or args.preview:
                parser.error("请提供 --change")
            _, doc = inspect_prd(result)
            output = {
                "project_id": result["project_id"],
                "version": result["version"],
                **result["prd"],
                "count": len(doc["entries"]),
                "images": sum(len(r.get("images", [])) for r in doc["entries"]),
                "missing": result["missing"],
            }
        print(json.dumps(output, ensure_ascii=False, indent=2))
    except (ValueError, OSError, TypeError, AttributeError) as exc:
        parser.error(str(exc) if isinstance(exc, ValueError) else "请核对文件、字段和访问权限")


if __name__ == "__main__":
    main()
