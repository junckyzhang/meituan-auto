#!/bin/sh
cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)" || exit 1
python3 scripts/check_promotion_collection.py
printf '按回车关闭此窗口：'
read -r promotion_diagnostic_done
