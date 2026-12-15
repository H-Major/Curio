#!/usr/bin/env bash
# macOS (compatible with Bash 3.2). Supports foreground and --silent background modes.
set -euo pipefail
script_dir=$(cd -- "$(dirname -- "$0")" && pwd)
root=$(cd -- "$script_dir/../.." && pwd)
tools="$root/.local/macos"
backend_dir="$root/app/backend"
frontend_dir="$root/app/frontend"

provider="${CURIOTREE_PROVIDER:-codex}"
silent="${CURIOTREE_SILENT:-0}"

while [ $# -gt 0 ]; do
    case "$1" in
        -s|--silent)
            silent=1
            shift ;;
        --provider)
            [ $# -ge 2 ] || { echo '缺少 --provider 参数值。' >&2; exit 1; }
            provider=$2
            shift 2 ;;
        --provider=*)
            provider=${1#*=}
            shift ;;
        -h|--help)
            echo "用法: $0 [--silent|-s] [--provider codex|fake]"
            echo "  -s, --silent         后台静默运行（不占用当前终端，日志写入 .local/macos/logs/）"
            echo "  --provider <模式>    指定 Provider（默认 codex；模拟服务传 fake）"
            exit 0 ;;
        *)
            echo "未知参数: $1" >&2
            exit 1 ;;
    esac
done

case "$silent" in
    1|true|TRUE|yes|YES) silent=1 ;;
    0|false|FALSE|no|NO|'') silent=0 ;;
    *) echo "无效的 CURIOTREE_SILENT 取值: $silent" >&2; exit 1 ;;
esac

provider=$(printf '%s' "$provider" | tr '[:upper:]' '[:lower:]')
if [ "$provider" != 'codex' ] && [ "$provider" != 'fake' ]; then
    echo "不支持的 Provider: $provider（仅支持 codex 或 fake）" >&2
    exit 1
fi

export CURIOTREE_PROVIDER="$provider"
export PATH="$tools/uv:$tools/node/bin:$PATH:$backend_dir/node_modules/.bin"
export UV_PROJECT_ENVIRONMENT="$backend_dir/.venv"

if [ "${CURIOTREE_PORT:-8000}" != 8000 ]; then
    echo 'Vite 代理固定使用 8000，请取消 CURIOTREE_PORT 覆盖。' >&2
    exit 1
fi
for tool in uv node curl; do
    command -v "$tool" >/dev/null || { echo "缺少命令 $tool" >&2; exit 1; }
done
if [ ! -x "$frontend_dir/node_modules/.bin/vite" ] || [ ! -x "$backend_dir/.venv/bin/python" ]; then
    echo '请先在仓库根目录执行 ./scripts/macos/setup.sh' >&2
    exit 1
fi

for port in 8000 5173; do
    if node -e "const net=require('net');const s=net.connect($port,'127.0.0.1',()=>{s.end();process.exit(0)});s.on('error',()=>process.exit(1));setTimeout(()=>process.exit(1),500);" 2>/dev/null; then
        echo "端口 $port 已被占用，请先关闭占用它的服务（或运行 ./scripts/macos/stop.sh）。" >&2
        exit 1
    fi
done

cd -- "$backend_dir"
export CURIOTREE_LAN_ADDRESSES
CURIOTREE_LAN_ADDRESSES=$(node "$frontend_dir/dev-server.mjs" --addresses)

run_dir="$tools/run"
log_dir="$tools/logs"
pid_file="$run_dir/dev.pids"

backend=""
frontend=""
cleanup() {
    trap '' INT TERM HUP
    [ -n "$frontend" ] && kill -TERM "$frontend" 2>/dev/null || true
    [ -n "$backend" ] && kill -TERM "$backend" 2>/dev/null || true
    wait 2>/dev/null || true
    rm -f -- "$pid_file"
}

if [ "$silent" = 1 ]; then
    mkdir -p "$run_dir" "$log_dir"
    backend_log="$log_dir/backend.log"
    frontend_log="$log_dir/frontend.log"

    cleanup_silent_on_fail() {
        [ -n "$frontend" ] && kill -TERM "$frontend" 2>/dev/null || true
        [ -n "$backend" ] && kill -TERM "$backend" 2>/dev/null || true
        rm -f -- "$pid_file"
    }
    trap cleanup_silent_on_fail ERR

    nohup uv run --no-sync python src/main.py --reload </dev/null >>"$backend_log" 2>&1 &
    backend=$!

    until curl --noproxy '*' -fs --max-time 1 http://127.0.0.1:8000/api/v1/settings >/dev/null; do
        if ! kill -0 "$backend" 2>/dev/null; then
            echo "后端启动失败，日志：$backend_log" >&2
            tail -n 20 "$backend_log" >&2 || true
            exit 1
        fi
        sleep 0.2
    done

    cd -- "$frontend_dir"
    nohup node dev-server.mjs </dev/null >>"$frontend_log" 2>&1 &
    frontend=$!

    until curl --noproxy '*' -fs --max-time 1 http://127.0.0.1:5173/ >/dev/null; do
        if ! kill -0 "$frontend" 2>/dev/null; then
            echo "前端启动失败，日志：$frontend_log" >&2
            tail -n 20 "$frontend_log" >&2 || true
            exit 1
        fi
        sleep 0.2
    done

    printf 'backend=%s\nfrontend=%s\n' "$backend" "$frontend" >"$pid_file"
    trap - ERR
    echo "CurioTree 已在后台静默启动（$provider）：http://127.0.0.1:5173/"
    echo "日志文件：$log_dir"
    echo "停止服务：./scripts/macos/stop.sh"
    exit 0
fi

trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP

uv run --no-sync python src/main.py --reload &
backend=$!
until curl --noproxy '*' -fs --max-time 1 http://127.0.0.1:8000/api/v1/settings >/dev/null; do
    if ! kill -0 "$backend" 2>/dev/null; then
        echo '后端启动失败。' >&2
        exit 1
    fi
    sleep 0.2
done

cd -- "$frontend_dir"
node dev-server.mjs &
frontend=$!

while kill -0 "$backend" 2>/dev/null && kill -0 "$frontend" 2>/dev/null; do
    sleep 0.4
done
