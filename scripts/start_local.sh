#!/bin/sh
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
if ! command -v docker >/dev/null 2>&1; then
  echo '需要先安装并启动 Docker Desktop，然后重新执行本脚本。'
  exit 1
fi
if ! docker info >/dev/null 2>&1; then
  echo '无法连接 Docker，请检查 Docker Desktop 状态及当前终端的访问权限。可运行 docker info 查看具体原因。'
  exit 1
fi
if [ ! -f .env ]; then
  umask 077
  python3 - <<'PY'
from pathlib import Path
import os, secrets
fd = os.open('.env', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
with os.fdopen(fd, 'w') as handle:
    handle.write('POSTGRES_PASSWORD=' + secrets.token_hex(24) + '\n')
    handle.write('BOOTSTRAP_TOKEN=' + secrets.token_urlsafe(36) + '\n')
print('已生成私有 .env 配置。首次初始化口令为其中 BOOTSTRAP_TOKEN 的值。')
PY
fi
docker compose build
docker compose up -d --wait postgres redis
# Re-run migrations on every upgrade, even when the previous migrate container
# has already exited successfully. Failure stops startup before new services run.
docker compose run --rm migrate
docker compose up -d --wait
python3 scripts/verify_local_update.py
echo '更新核验通过。访问 http://127.0.0.1:8000，首次初始化需使用 .env 中的 BOOTSTRAP_TOKEN。'
echo '查看状态：docker compose ps；停止服务：docker compose stop（保留数据）。'
echo '本机 Chrome 登录绑定：另开终端运行 sh scripts/start_browser.sh，输入工作台管理员登录凭据。'
