"""Local, read-only diagnostics. Does not invoke DingTalk, open receipts or send files."""

import argparse
import sys

from . import bindings


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--channel", help="只核对指定通道的本机授权配置")
    args = parser.parse_args(argv)
    if args.channel is not None and not bindings.valid_channel(args.channel):
        print("请核对通道名。", file=sys.stderr)
        return 2
    try:
        names = [args.channel] if args.channel else bindings.channels()
    except bindings.BindingError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    errors = 0
    for name in names:
        try:
            bindings.load(name)
            print(name, "本机配置有效")
        except bindings.BindingError as exc:
            print(name, str(exc))
            errors += 1
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
