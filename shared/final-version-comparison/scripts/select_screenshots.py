"""Match reviewed evidence per platform, version and state without cross-platform substitution."""

import argparse
import json
from pathlib import Path

from render_report import local_image

PLATFORMS = ("iOS", "Android", "H5")
CONTEXT = ("version", "state", "scope")


def pick(request, captures, root):
    platform = request["platform"]
    if platform not in PLATFORMS or not all(
        str(request.get(k) or "").strip() for k in CONTEXT + ("revision",)
    ):
        raise ValueError("请核对平台、版本、状态、场景和提交")
    result = {key: request[key] for key in ("platform", *CONTEXT)}
    role = request.get("role", "online")
    if role not in ("online", "target", "historical"):
        raise ValueError("请区分当前线上、目标版本和历史对比")
    result["role"] = role
    if role == "online" and not str(request.get("release_id") or "").strip():
        return {**result, "issue": "当前线上版本待核，请上报并补充实际分发记录"}
    missing = request.get("missing_reason", "").strip()
    choices = []
    for image in captures:
        if image.get("verified") is not True or any(image.get(k) != request[k] for k in CONTEXT):
            continue
        source = image.get("source")
        device = image.get("device")
        if source == platform and source != "H5" and device in ("真机", "模拟器"):
            rank, label, revision = (
                (0 if device == "真机" else 1),
                "原生" + device,
                request["revision"],
            )
        elif source == platform == "H5":
            rank, label, revision = 0, "H5 实拍", request["revision"]
        elif source == "H5" and missing and not request.get("native_only"):
            rank, label, revision = 2, "H5 补图", request.get("h5_revision")
        else:
            continue
        if not revision or image.get("revision") != revision:
            continue
        if role == "online":
            if image.get("release_id") != request["release_id"]:
                continue
            if rank == 2:
                label += " · 线上画面待补"
            elif image.get("live") is True and (source == "H5" or device == "真机"):
                rank, label = -1, "当前线上实拍 · " + label
            elif image.get("reproduced") is True:
                label = "线上版本复现 · " + label
            else:
                continue
        try:
            path = local_image(root, image["src"])
        except FileNotFoundError:
            continue
        if path.stat().st_size:
            choices.append((rank, label, image))
    if not choices:
        return {**result, "issue": "待补", "reason": missing or "没有匹配的已核实图片"}
    best = min(item[0] for item in choices)
    matches = [item for item in choices if item[0] == best]
    if len(matches) > 1:
        return {**result, "issue": "同一状态存在多张候选图，请逐张核对"}
    rank, label, image = matches[0]
    if image.get("recaptured"):
        label += "（补拍）"
    caption = f"{platform} {request['version']} · {label} · {request['state']}"
    if rank == 2:
        caption += f"（{missing}）"
    if role == "online" and rank != -1:
        result["issue"] = "请上报线上实拍缺口，图仅用于参考"
    return {
        **result,
        "src": image["src"],
        "caption": caption,
        "source": image["source"],
        "revision": image["revision"],
    }


def select(manifest):
    manifest = Path(manifest).resolve()
    data = json.loads(manifest.read_text(encoding="utf-8"))
    if not data["requests"]:
        raise ValueError("缺少待核对的截图位置")
    ordered = sorted(data["requests"], key=lambda row: PLATFORMS.index(row["platform"]))
    return [pick(req, data["captures"], manifest.parent) for req in ordered]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    try:
        rows = select(parser.parse_args().manifest)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    raise SystemExit(int(any("issue" in row for row in rows)))
