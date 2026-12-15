#!/usr/bin/env bash
# Linux / WSL2 一键打开 Web App：若服务未启动则先静默拉起，随后打开浏览器
set -euo pipefail
script_dir=$(cd -- "$(dirname -- "$0")" && pwd)
url='http://127.0.0.1:5173/'

is_ready() {
    curl --noproxy '*' -fs --max-time 1 http://127.0.0.1:8000/api/v1/settings >/dev/null 2>&1 &&
        curl --noproxy '*' -fs --max-time 1 "$url" >/dev/null 2>&1
}

if ! is_ready; then
    "$script_dir/dev.sh" --silent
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
