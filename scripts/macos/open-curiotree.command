#!/usr/bin/env bash
# macOS Finder 双击打开 Web App：若服务未启动则先静默拉起，随后打开默认浏览器
set -euo pipefail
script_dir=$(cd -- "$(dirname -- "$0")" && pwd)
url='http://127.0.0.1:5173/'

is_ready() {
    curl --noproxy '*' -fs --max-time 1 http://127.0.0.1:8000/api/v1/settings >/dev/null 2>&1 &&
        curl --noproxy '*' -fs --max-time 1 "$url" >/dev/null 2>&1
}

if ! is_ready; then
    if ! output=$("$script_dir/dev.sh" --silent 2>&1); then
        if command -v osascript >/dev/null 2>&1; then
            osascript -e 'display alert "CurioTree 启动失败" message "请先确认已执行 ./scripts/macos/setup.sh，并查看终端或 .local/macos/logs/ 日志。" as critical' >/dev/null 2>&1 || true
        fi
        printf '%s\n' "$output" >&2
        exit 1
    fi
fi

open "$url"
