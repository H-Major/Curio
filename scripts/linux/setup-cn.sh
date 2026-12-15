#!/usr/bin/env bash
# Linux / WSL2 中国大陆镜像加速配置脚本
set -euo pipefail
script_dir=$(cd -- "$(dirname -- "$0")" && pwd)
export CURIOTREE_CN_MIRROR=1
exec "$script_dir/setup.sh" "$@"
