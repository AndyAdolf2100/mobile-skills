"""Check platform evidence separately without changing branches or using the network."""

import argparse
import json
from pathlib import Path

from bootstrap import NATIVE, bootstrap
from prepare_version import _base_commit, _git


def inspect(workspace, ios_ref=None, android_ref=None):
    workspace = Path(workspace).expanduser().resolve()
    check = bootstrap(workspace, check=True)
    if not check["ready"]:
        raise ValueError("请先完成环境构建并检查 missing")
    config = workspace / "private/project.json"
    project = json.loads(config.read_text(encoding="utf-8")) if config.is_file() else {}
    result = {}
    for field, platform, ref, markers in (
        (NATIVE[0], "iOS", ios_ref, ("*.xcodeproj", "*.xcworkspace", "Package.swift")),
        (NATIVE[1], "Android", android_ref, ("settings.gradle*", "build.gradle*", "gradlew")),
    ):
        if field in check["native_issues"]:
            result[platform] = {"issue": check["native_issues"][field]}
            continue
        location = workspace / Path(project[field]).expanduser()
        record = result[platform] = {}
        try:
            if not any(any(location.glob(pattern)) for pattern in markers):
                record["issue"] = "未发现对应平台的工程文件，请核实项目根目录"
            record["branch"] = _git(location, "branch", "--show-current") or "detached"
            record["head"] = _git(location, "rev-parse", "--verify", "HEAD")
            record["dirty"] = bool(_git(location, "status", "--porcelain", "-z", "--", "."))
        except (OSError, ValueError):
            record["issue"] = "无法核实本地 Git 工作树"
            continue
        if ref:
            try:
                record["requested_commit"] = _base_commit(location, ref)
                record["head_matches"] = record["requested_commit"] == record["head"]
            except ValueError:
                record["issue"] = "本地缺少指定引用或提交，请核对本端版本"
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--ios-ref")
    parser.add_argument("--android-ref")
    try:
        results = inspect(**vars(parser.parse_args()))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(results, ensure_ascii=False, indent=2))
    raise SystemExit(
        int(any("issue" in r or r.get("head_matches") is False for r in results.values()))
    )
