#!/usr/bin/env bash
# 停止由 ./scripts/macos/dev.sh --silent 启动的后台服务
set -euo pipefail
script_dir=$(cd -- "$(dirname -- "$0")" && pwd)
root=$(cd -- "$script_dir/../.." && pwd)
pid_file="$root/.local/macos/run/dev.pids"
runtime_file="$root/.local/macos/run/dev.runtime"

if [ ! -f "$pid_file" ]; then
    echo '未发现后台运行记录（.local/macos/run/dev.pids 不存在）。'
    exit 0
fi

pids=""
while IFS='=' read -r k pid; do
    case "$k" in
        backend|frontend)
            case "$pid" in
                ''|*[!0-9]*) ;;
                *) pids="$pids $pid" ;;
            esac ;;
    esac
done <"$pid_file"

for pid in $pids; do
    pkill -TERM -P "$pid" 2>/dev/null || true
    kill -TERM "$pid" 2>/dev/null || true
done

i=0
while [ "$i" -lt 25 ]; do
    alive=0
    for pid in $pids; do
        if kill -0 "$pid" 2>/dev/null; then
            alive=1
            break
        fi
    done
    [ "$alive" = 0 ] && break
    sleep 0.2
    i=$((i + 1))
done

for pid in $pids; do
    pkill -KILL -P "$pid" 2>/dev/null || true
    kill -KILL "$pid" 2>/dev/null || true
done

rm -f -- "$pid_file" "$runtime_file"
echo '已停止 CurioTree 后台服务。'
