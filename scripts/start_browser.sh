#!/bin/sh
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
if [ -x venv/bin/python ]; then
  browser_python=venv/bin/python
else
  browser_python=python3
fi
if ! "$browser_python" -c 'import playwright' >/dev/null 2>&1; then
  echo '请先在本机 Python 环境安装 playwright，并安装 Google Chrome。'
  exit 1
fi
if [ "${1:-}" = '--configure-identity' ]; then
  echo '已有 Chrome 账号现在直接复用桌面页面。请启动连接程序，并在工作台点击核验；直接读取当前页面右上角的门店 ID。'
  echo '首次使用请在对应 Chrome 账号加载项目 chrome-extension 目录中的扩展。'
  exit 1
fi
exec "$browser_python" -m scripts.chrome_worker "$@"
