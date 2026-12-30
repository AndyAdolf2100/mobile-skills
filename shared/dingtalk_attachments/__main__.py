"""Local operator interface. Never pass untrusted chat text as arguments."""

import argparse
import sys
from pathlib import Path

from .outbox import deliver, status


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "参数有误，请用 --help 查看用法。\n")


def run(channel, request_id, paths, *, dry_run=True, status_only=False):
    """Display results in input order without exposing filenames or receipt data."""
    labels = {
        "ready": "预检通过，未发送",
        "success": "已确认送达目标群",
        "failed": "发送失败",
        "unknown": "送达待核实，请查询原请求回执",
        "skipped": "未发送",
    }
    try:
        if status_only:
            states = status(channel, request_id)
        else:
            states = deliver(channel, request_id, paths, dry_run=dry_run)
        if not states or (not status_only and len(states) != len(paths)):
            raise RuntimeError
        for index, state in enumerate(states, 1):
            print(f"附件 {index}  {labels[state]}")
        expected = "ready" if dry_run and not status_only else "success"
        return 0 if all(state == expected for state in states) else 3
    except (ValueError, OSError):
        print("请核对已绑定的通道、原请求号和附件，送达情况以原请求回执为准。", file=sys.stderr)
        return 2
    except Exception:
        print("附件处理异常，送达情况待核实，请勿重复发送。", file=sys.stderr)
        return 3


def main(argv=None):
    parser = Parser(
        prog="python3 -m dingtalk_attachments",
        description="仅供可信本机调用。默认只做预检，请勿使用群消息作为命令参数。",
        allow_abbrev=False,
    )
    parser.add_argument("--channel", required=True, action="append", help="已绑定的本机通道名称")
    parser.add_argument("--request-id", required=True, action="append", help="不含隐私的固定请求号")
    parser.add_argument("--file", action="append", type=Path, help="已核准附件的绝对路径，可重复")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--deliver", action="store_true", help="按授权发送并核对回执")
    mode.add_argument("--status", action="store_true", help="仅查原请求回执，不附文件")
    args = parser.parse_args(argv)
    if len(args.channel) != 1 or len(args.request_id) != 1 or bool(args.file) == args.status:
        parser.error("invalid arguments")
    return run(args.channel[0], args.request_id[0], args.file or [],
               dry_run=not args.deliver, status_only=args.status)


if __name__ == "__main__":
    sys.exit(main())
