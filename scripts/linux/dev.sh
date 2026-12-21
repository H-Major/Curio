#!/usr/bin/env bash
set -euo pipefail
root=$(cd -- "$(dirname -- "$0")/../.." && pwd)
tools="$root/.local"
case " $* " in
    *" --stop "*|*" --help "*|*" -h "*) ;;
    *) "$root/scripts/linux/prepare-nss.sh" || echo '请检查浏览器 NSS 工具，见 app/backend/README.md。' >&2 ;;
esac
export PATH="$tools/uv:$tools/node/bin:$tools/pnpm/node_modules/.bin:$PATH:$tools/nss"
export UV_PROJECT_ENVIRONMENT="$root/app/backend/.venv"
export CURIOTREE_PROVIDER="${CURIOTREE_PROVIDER:-registered}"
cd -- "$root/app/backend"
exec uv run --frozen python src/main.py --build "$@"
