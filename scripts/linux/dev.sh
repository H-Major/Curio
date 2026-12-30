#!/usr/bin/env bash
set -euo pipefail
root=$(cd -- "$(dirname -- "$0")/../.." && pwd)
tools="$root/.local"
export PATH="$tools/uv:$tools/node/bin:$tools/pnpm/node_modules/.bin:$PATH:$tools/nss"
export UV_PROJECT_ENVIRONMENT="$root/app/backend/.venv"
export CURIO_PROVIDER="${CURIO_PROVIDER:-registered}"
cd -- "$root/app/backend"
if [[ "${CURIO_BUILD_REMOTE:-0}" == 1 && " $* " != *" --stop "* ]]; then
    uv run --frozen python ../remote/build_remote.py client
fi
exec uv run --frozen python src/main.py --launcher "$@"
