"""Print one inactive launchd template without modifying the host."""

import argparse
import plistlib
import sys
from pathlib import Path


def template(mode):
    root = Path(__file__).resolve().parent
    return plistlib.dumps({
        "Label": "local.work-report." + mode,
        "WorkingDirectory": str(root),
        "ProgramArguments": [sys.executable, str(root / "run.py"), mode],
        "EnvironmentVariables": {"TZ": "Asia/Shanghai", "LANG": "en_US.UTF-8"},
        "RunAtLoad": False,
        "KeepAlive": False,
        "ThrottleInterval": 20,
    })


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="仅打印未启用的 launchd 模板，不安装、不加载。")
    parser.add_argument("mode", choices=("schedule", "listen"))
    sys.stdout.buffer.write(template(parser.parse_args().mode))
