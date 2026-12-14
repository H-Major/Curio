#!/usr/bin/env bash
# Linux / WSL2. Isolate terminal signals. Each service handles its own graceful shutdown.
set -euo pipefail
cd -- "$(dirname -- "$0")/app/backend"
root=$(cd ../.. && pwd)
export PATH="$root/.local/uv:$root/.local/node/bin:$PATH:$PWD/node_modules/.bin"
export UV_PROJECT_ENVIRONMENT="$PWD/.venv"
if [[ ${CURIOTREE_PORT:-8000} != 8000 ]]; then
    echo 'Vite 代理固定使用 8000，请取消 CURIOTREE_PORT 覆盖。' >&2
    exit 1
fi
for tool in uv node setsid curl; do
    command -v "$tool" >/dev/null || { echo "缺少命令 $tool" >&2; exit 1; }
done
if [[ ! -x ../frontend/node_modules/.bin/vite ]]; then
    echo '请先在仓库根目录执行 ./setup.sh' >&2
    exit 1
fi
for port in 8000 5173; do
    if (: >"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then
        echo "端口 $port 已被占用，请先关闭占用它的服务。" >&2
        exit 1
    fi
done

export CURIOTREE_LAN_ADDRESSES
CURIOTREE_LAN_ADDRESSES=$(node ../frontend/dev-server.mjs --addresses)

services=()
cleanup() {
    trap '' INT TERM HUP
    for pid in "${services[@]}"; do
        kill -TERM -- "$pid" 2>/dev/null || true
    done
    wait || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP

setsid uv run python src/main.py --reload &
backend=$!
services+=("$backend")
# Wait for migrations and provider initialization before exposing the UI.
until curl --noproxy '*' -fs --max-time 1 http://127.0.0.1:8000/api/v1/settings >/dev/null; do
    if ! kill -0 "$backend" 2>/dev/null; then
        echo '后端启动失败。' >&2
        exit 1
    fi
    sleep 0.2
done
cd ../frontend
setsid node dev-server.mjs &
services+=("$!")
wait -n "${services[@]}"
