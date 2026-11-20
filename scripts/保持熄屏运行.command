#!/bin/sh
set -eu
if [ "$(uname -s)" != 'Darwin' ] || [ ! -x /usr/bin/caffeinate ]; then
  echo '此脚本仅适用于 macOS。'
  exit 1
fi
echo '运行期间阻止系统休眠，允许屏幕熄灭和锁定。'
echo '此窗口只提供防休眠保护，请保持 Chrome、Docker 和连接程序运行。'
echo '关闭此窗口或按 Control+C 即可停止保护，不会更改系统电源设置。'
exec /usr/bin/caffeinate -is
