#!/bin/sh
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
python3 scripts/check_broadcasts.py || true
printf '按回车关闭此窗口：'
read -r broadcast_check_done
