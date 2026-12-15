#!/usr/bin/env bash
# Linux / WSL2 一键打开 Web App：若服务未启动则先静默拉起，随后打开浏览器
set -euo pipefail
script_dir=$(cd -- "$(dirname -- "$0")" && pwd)
root=$(cd -- "$script_dir/../.." && pwd)
run_dir="$root/.local/run"
pid_file="$run_dir/dev.pids"
runtime_file="$run_dir/dev.runtime"

url='http://127.0.0.1:5173/'
backend_port='8000'
backend_pid=''
frontend_pid=''

load_runtime() {
    local file=""
    url='http://127.0.0.1:5173/'
    backend_port='8000'
    backend_pid=''
    frontend_pid=''
    if [[ -f "$runtime_file" ]]; then
        file="$runtime_file"
    elif [[ -f "$pid_file" ]]; then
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
        local alive=0
        if [[ -n "$backend_pid" && "$backend_pid" =~ ^[0-9]+$ ]] && kill -0 "$backend_pid" 2>/dev/null; then
            alive=1
        fi
        if [[ -n "$frontend_pid" && "$frontend_pid" =~ ^[0-9]+$ ]] && kill -0 "$frontend_pid" 2>/dev/null; then
            alive=1
        fi
        if [[ "$alive" == 0 ]]; then
            rm -f -- "$runtime_file" "$pid_file"
            return 1
        fi
        curl --noproxy '*' -fs --max-time 1 "http://127.0.0.1:${backend_port}/api/v1/settings" >/dev/null 2>&1 &&
            curl --noproxy '*' -fs --max-time 1 "$url" >/dev/null 2>&1
        return $?
    fi

    local settings_json
    settings_json=$(curl --noproxy '*' -fs --max-time 1 http://127.0.0.1:8000/api/v1/settings 2>/dev/null || true)
    [[ "$settings_json" == *'"lan_access_enabled"'* ]] &&
        curl --noproxy '*' -fs --max-time 1 http://127.0.0.1:5173/ >/dev/null 2>&1
}

if ! is_ready; then
    "$script_dir/dev.sh" --silent
    load_runtime || true
fi

if command -v xdg-open >/dev/null 2>&1; then
    xdg-open "$url" >/dev/null 2>&1 &
elif command -v gio >/dev/null 2>&1; then
    gio open "$url" >/dev/null 2>&1 &
elif command -v sensible-browser >/dev/null 2>&1; then
    sensible-browser "$url" >/dev/null 2>&1 &
elif command -v wslview >/dev/null 2>&1; then
    wslview "$url" >/dev/null 2>&1 &
else
    echo "服务已就绪，请在浏览器打开：$url"
fi
