#!/usr/bin/env bash
set -euo pipefail
entry=$0
if [ -L "$entry" ]; then entry=$(readlink "$entry"); fi
exec "$(dirname -- "$entry")/dev.sh" --silent
