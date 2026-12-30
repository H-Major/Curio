#!/usr/bin/env bash
set -euo pipefail
script_dir=$(dirname -- "$(readlink -f -- "$0")")
if (( $# == 0 )); then
    export CURIO_NO_OPEN=0
    set -- --silent --open browser --reuse-running
fi
exec "$script_dir/dev.sh" "$@"
