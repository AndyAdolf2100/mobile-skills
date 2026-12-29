#!/bin/sh
set -eu
# Finder 打开时也从当前脚本定位仓库，保留命令行传入的相对目录。
exec python3 -I "$(dirname "$0")/install.py" "$@"
