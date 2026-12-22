#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
root="$PWD"
umask 077
uv run --no-sync --project app/backend python -c 'from scripts.harness.review_service import initialize; initialize()'
units="$HOME/.config/systemd/user"
mkdir -p "$units"
cat > "$units/curio-review.service" <<UNIT
[Unit]
Description=Curio Harness project review intake
[Service]
WorkingDirectory=$root
ExecStart="$(command -v uv)" run --offline --no-sync --project app/backend python -m scripts.harness.review_service
UMask=0077
RuntimeDirectory=curio-review
RuntimeDirectoryMode=0700
Restart=on-failure
RestartSec=3
NoNewPrivileges=yes
[Install]
WantedBy=default.target
UNIT
systemctl --user daemon-reload
systemctl --user enable curio-review.service
systemctl --user restart curio-review.service
for ((i=0; i<100; i++)); do
    if [[ -S "/run/user/$UID/curio-review/control.sock" ]] && systemctl --user is-active --quiet curio-review.service; then
        echo '  -> 项目审核收件服务已启动，仅接收本机申请，不自动复验或公开发布。'
        exit 0
    fi
    sleep 0.1
done
echo '项目审核收件服务启动失败，请查看 journalctl --user -u curio-review.service。' >&2
exit 1
