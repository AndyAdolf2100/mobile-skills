"""对照正式场景复核执行记录和本机证据。待测、阻塞及失败均不放行。"""

import argparse
import hashlib
import json
import runpy
from collections import Counter
from datetime import datetime
from pathlib import Path

plans = runpy.run_path(
    str(Path(__file__).resolve().parents[2] / "mobile-test-cases/scripts/plan.py")
)
make_plan = plans["plan"]


def assess(cases, run, root):
    baseline = make_plan(cases)
    if any(
        run[k] != baseline[k]
        for k in ("market", "platform", "version", "commit", "revision")
    ):
        raise ValueError("基线不一致")
    expected = {r["id"]: r["kind"] for r in baseline["items"]}
    counts = {k: Counter() for k in ("function", "ui")}
    for slot in ("build", "device", "os", "time", "run"):
        if not isinstance(run[slot], str) or not run[slot].strip():
            raise ValueError
    when = datetime.fromisoformat(
        run["time"].removesuffix("Z") + ("+00:00" if run["time"].endswith("Z") else "")
    )
    if when.utcoffset() is None or not isinstance(run["results"], list):
        raise ValueError
    if run["deviceType"] not in ("真机", "模拟器"):
        raise ValueError
    for r in run["results"]:
        kind = expected.pop(r["id"])
        status = r["status"]
        if status not in ("通过", "失败", "阻塞", "待测"):
            raise ValueError
        if status != "待测" and (
            not isinstance(r["actual"], str) or not r["actual"].strip()
        ):
            raise ValueError
        if status in ("通过", "失败"):
            hashes = set()
            for e in r["evidence"]:
                p = Path(e["path"])
                file = root / p
                if (
                    p.is_absolute()
                    or ".." in p.parts
                    or file.is_symlink()
                    or not file.resolve().is_relative_to(root.resolve())
                    or not file.is_file()
                    or file.stat().st_size == 0
                ):
                    raise ValueError
                raw = file.read_bytes()
                if kind == "ui" and not (
                    (
                        raw.startswith(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR")
                        and b"IDAT" in raw
                        and raw.endswith(b"IEND\xaeB\x60\x82")
                    )
                    or (
                        raw.startswith(b"\xff\xd8\xff")
                        and b"\xff\xda" in raw
                        and raw.endswith(b"\xff\xd9")
                    )
                ):
                    raise ValueError
                digest = hashlib.sha256(raw).hexdigest()
                if digest != e["sha256"]:
                    raise ValueError
                hashes.add(digest)
            if (
                not hashes
                or kind == "ui"
                and (len(hashes) < 2 or not r["design"].strip())
                or status == "失败"
                and not r["issue"].strip()
            ):
                raise ValueError
        counts[kind][status] += 1
    for kind in expected.values():
        counts[kind]["待测"] += 1
    complete = run["deviceType"] == "真机" and all(
        set(t) == {"通过"} for t in counts.values()
    )
    return {"counts": counts, "deviceType": run["deviceType"], "complete": complete}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("cases", type=Path)
    p.add_argument("run", type=Path)
    args = p.parse_args()
    try:
        result = assess(
            plans["read_cases"](args.cases),
            json.loads(args.run.read_text(encoding="utf-8")),
            args.run.resolve().parent,
        )
    except (KeyError, ValueError, TypeError, AttributeError, OSError, RuntimeError):
        p.exit(2, "请核对版本、平台、重复项、设备信息和证据摘要。\n")
    print(json.dumps(result, ensure_ascii=False))
    raise SystemExit(0 if result["complete"] else 1)
