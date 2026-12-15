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

for tool in uv node curl; do
    command -v "$tool" >/dev/null || { echo "缺少命令 $tool" >&2; exit 1; }
done
if [ ! -x "$frontend_dir/node_modules/.bin/vite" ] || [ ! -x "$backend_dir/.venv/bin/python" ]; then
    echo '请先在仓库根目录执行 ./scripts/macos/setup.sh' >&2
    exit 1
fi

run_dir="$tools/run"
log_dir="$tools/logs"
pid_file="$run_dir/dev.pids"
runtime_file="$run_dir/dev.runtime"

is_numeric_pid() {
    case "$1" in
        ''|*[!0-9]*) return 1 ;;
        *) return 0 ;;
    esac
}

read_state_file() {
    state_backend=""
    state_frontend=""
    state_backend_port=""
    state_frontend_port=""
    state_url=""
    while IFS='=' read -r k v; do
        case "$k" in
            backend) state_backend="$v" ;;
            frontend) state_frontend="$v" ;;
            backend_port) state_backend_port="$v" ;;
            frontend_port) state_frontend_port="$v" ;;
            url) state_url="$v" ;;
        esac
    done <"$1"
}

check_existing_instance() {
    check_file=""
    if [ -f "$runtime_file" ]; then
        check_file="$runtime_file"
    elif [ -f "$pid_file" ]; then
        check_file="$pid_file"
    else
        return 0
    fi

    read_state_file "$check_file"
    alive=0
    if is_numeric_pid "$state_backend" && kill -0 "$state_backend" 2>/dev/null; then
        alive=1
    fi
    if is_numeric_pid "$state_frontend" && kill -0 "$state_frontend" 2>/dev/null; then
        alive=1
    fi

    if [ "$alive" = 1 ] && [ -n "$state_backend_port" ] && [ -n "$state_url" ] &&
        curl --noproxy '*' -fs --max-time 1 "http://127.0.0.1:${state_backend_port}/api/v1/settings" >/dev/null 2>&1 &&
        curl --noproxy '*' -fs --max-time 1 "$state_url" >/dev/null 2>&1; then
        echo "CurioTree 已在运行：$state_url（后端端口 $state_backend_port）"
        exit 0
    fi

    if [ "$alive" = 0 ]; then
        rm -f -- "$runtime_file" "$pid_file"
    else
        echo "检测到残留或未就绪的 CurioTree 进程，请先运行 ./scripts/macos/stop.sh 后重试。" >&2
        exit 1
    fi
}

check_existing_instance

port_info=$(node "$frontend_dir/dev-server.mjs" --pick-ports)
port_lines=$(printf '%s' "$port_info" | node -e "const d=JSON.parse(require('fs').readFileSync(0,'utf8'));console.log(JSON.stringify(d.addresses));console.log(d.backendPort);console.log(d.frontendPort);console.log(d.preferredBackendPort);console.log(d.preferredFrontendPort);console.log(d.codexCallbackPortFree ? '1' : '0')")
{
    IFS= read -r CURIOTREE_LAN_ADDRESSES
    IFS= read -r backend_port
    IFS= read -r frontend_port
    IFS= read -r pref_backend_port
    IFS= read -r pref_frontend_port
    IFS= read -r codex_port_free
} <<EOF
$port_lines
EOF

export CURIOTREE_LAN_ADDRESSES
export CURIOTREE_PORT="$backend_port"
export CURIOTREE_FRONTEND_PORT="$frontend_port"
app_url="http://127.0.0.1:${frontend_port}/"

if [ "$backend_port" != "$pref_backend_port" ] || [ "$frontend_port" != "$pref_frontend_port" ]; then
    echo "提示：默认端口已被占用，已自动切换为后端 ${backend_port}、前端 ${frontend_port}。"
fi
if [ "$provider" = 'codex' ] && [ "$codex_port_free" != 1 ]; then
    echo "警告：Codex 登录回调端口 1455 当前被占用，若需新登录 Codex 将自动回退设备代码授权（或先关闭占用 1455 的进程）。"
fi

write_state_file() {
    mkdir -p "$run_dir"
    printf 'backend=%s\nfrontend=%s\nbackend_port=%s\nfrontend_port=%s\nurl=%s\nprovider=%s\n' \
        "$backend" "$frontend" "$backend_port" "$frontend_port" "$app_url" "$provider" >"$1"
}

cd -- "$backend_dir"

backend=""
frontend=""
cleanup() {
    trap '' INT TERM HUP
    [ -n "$frontend" ] && kill -TERM "$frontend" 2>/dev/null || true
    [ -n "$backend" ] && kill -TERM "$backend" 2>/dev/null || true
    wait 2>/dev/null || true
    rm -f -- "$runtime_file"
}

if [ "$silent" = 1 ]; then
    mkdir -p "$run_dir" "$log_dir"
    backend_log="$log_dir/backend.log"
    frontend_log="$log_dir/frontend.log"

    cleanup_silent_on_fail() {
        [ -n "$frontend" ] && kill -TERM "$frontend" 2>/dev/null || true
        [ -n "$backend" ] && kill -TERM "$backend" 2>/dev/null || true
        rm -f -- "$pid_file" "$runtime_file"
    }
    trap cleanup_silent_on_fail ERR

    nohup uv run --no-sync python src/main.py --reload </dev/null >>"$backend_log" 2>&1 &
    backend=$!

    until curl --noproxy '*' -fs --max-time 1 "http://127.0.0.1:${backend_port}/api/v1/settings" >/dev/null; do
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

    until curl --noproxy '*' -fs --max-time 1 "$app_url" >/dev/null; do
        if ! kill -0 "$frontend" 2>/dev/null; then
            echo "前端启动失败，日志：$frontend_log" >&2
            tail -n 20 "$frontend_log" >&2 || true
            exit 1
        fi
        sleep 0.2
    done

    write_state_file "$pid_file"
    write_state_file "$runtime_file"
    trap - ERR
    echo "CurioTree 已在后台静默启动（$provider）：$app_url"
    echo "日志文件：$log_dir"
    echo "停止服务：./scripts/macos/stop.sh"
    exit 0
fi

trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP

uv run --no-sync python src/main.py --reload &
backend=$!
until curl --noproxy '*' -fs --max-time 1 "http://127.0.0.1:${backend_port}/api/v1/settings" >/dev/null; do
    if ! kill -0 "$backend" 2>/dev/null; then
        echo '后端启动失败。' >&2
        exit 1
    fi
    sleep 0.2
done

cd -- "$frontend_dir"
node dev-server.mjs &
frontend=$!
until curl --noproxy '*' -fs --max-time 1 "$app_url" >/dev/null; do
    if ! kill -0 "$frontend" 2>/dev/null; then
        echo '前端启动失败。' >&2
        exit 1
    fi
    sleep 0.2
done
write_state_file "$runtime_file"

while kill -0 "$backend" 2>/dev/null && kill -0 "$frontend" 2>/dev/null; do
    sleep 0.4
done
