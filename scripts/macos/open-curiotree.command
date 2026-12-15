#!/usr/bin/env bash
# macOS Finder 双击打开 Web App：若服务未启动则先静默拉起，随后打开默认浏览器
set -euo pipefail
script_dir=$(cd -- "$(dirname -- "$0")" && pwd)
root=$(cd -- "$script_dir/../.." && pwd)
run_dir="$root/.local/macos/run"
pid_file="$run_dir/dev.pids"
runtime_file="$run_dir/dev.runtime"

url='http://127.0.0.1:5173/'
backend_port='8000'
backend_pid=''
frontend_pid=''

is_numeric_pid() {
    case "$1" in
        ''|*[!0-9]*) return 1 ;;
        *) return 0 ;;
    esac
}

load_runtime() {
    file=""
    url='http://127.0.0.1:5173/'
    backend_port='8000'
    backend_pid=''
    frontend_pid=''
    if [ -f "$runtime_file" ]; then
        file="$runtime_file"
    elif [ -f "$pid_file" ]; then
        file="$pid_file"
    else
        return 1
    fi

    while IFS='=' read -r k v; do
        case "$k" in
            backend) backend_pid="$v" ;;
            frontend) frontend_pid="$v" ;;
            backend_port) backend_port="$v" ;;
            url) url="$v" ;;
        esac
    done <"$file"
    return 0
}

is_ready() {
    if load_runtime; then
        alive=0
        if is_numeric_pid "$backend_pid" && kill -0 "$backend_pid" 2>/dev/null; then
            alive=1
        fi
        if is_numeric_pid "$frontend_pid" && kill -0 "$frontend_pid" 2>/dev/null; then
            alive=1
        fi
        if [ "$alive" = 0 ]; then
            rm -f -- "$runtime_file" "$pid_file"
            return 1
        fi
        curl --noproxy '*' -fs --max-time 1 "http://127.0.0.1:${backend_port}/api/v1/settings" >/dev/null 2>&1 &&
            curl --noproxy '*' -fs --max-time 1 "$url" >/dev/null 2>&1
        return $?
    fi

    settings_json=$(curl --noproxy '*' -fs --max-time 1 http://127.0.0.1:8000/api/v1/settings 2>/dev/null || true)
    case "$settings_json" in
        *'"lan_access_enabled"'*)
            curl --noproxy '*' -fs --max-time 1 http://127.0.0.1:5173/ >/dev/null 2>&1 ;;
        *)
            return 1 ;;
    esac
}

if ! is_ready; then
    if ! output=$("$script_dir/dev.sh" --silent 2>&1); then
        if command -v osascript >/dev/null 2>&1; then
            osascript -e 'display alert "CurioTree 启动失败" message "请先确认已执行 ./scripts/macos/setup.sh，并查看终端或 .local/macos/logs/ 日志。" as critical' >/dev/null 2>&1 || true
        fi
        printf '%s\n' "$output" >&2
        exit 1
    fi
    load_runtime || true
fi

open "$url"
