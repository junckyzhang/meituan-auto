#!/bin/sh
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
echo '正在构建并更新工作台，完成后将核验运行页面和数据库版本。'
if sh scripts/start_local.sh; then
  echo '更新完成。请刷新工作台，打开 Agent 中心。'
else
  echo '更新未完成，请将本窗口中的错误信息保留下来。'
fi
printf '按回车关闭此窗口：'
read -r update_done
