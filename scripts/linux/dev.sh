#!/usr/bin/env bash
set -euo pipefail
root=$(cd -- "$(dirname -- "$0")/../.." && pwd)
tools="$root/.local"
export PATH="$tools/uv:$tools/node/bin:$tools/pnpm/node_modules/.bin:$PATH:$tools/nss"
export UV_PROJECT_ENVIRONMENT="$root/app/backend/.venv"
export CURIOTREE_PROVIDER="${CURIOTREE_PROVIDER:-registered}"
cd -- "$root/app/backend"
exec uv run --frozen python src/main.py --launcher "$@"
