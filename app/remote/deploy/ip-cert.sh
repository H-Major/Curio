#!/usr/bin/env bash
# Standalone IP certificates need HTTP-01 and the shortlived profile.
set -euo pipefail
base=/opt/curio-relay-acme
state=/var/lib/curio-relay
live=$base/config/live/curio-relay
certbot=("$base/venv/bin/certbot" --config-dir "$base/config" --work-dir "$base/work" --logs-dir "$base/logs")
case "$1" in
    setup)
        ip=${2#\[}
        ip=${ip%\]}
        if ! command -v python3 >/dev/null || ! python3 -c 'import venv, ensurepip' 2>/dev/null; then
            apt-get update
            DEBIAN_FRONTEND=noninteractive apt-get install -y python3-venv ca-certificates
        fi
        python3 -c 'import sys,ipaddress; assert ipaddress.ip_address(sys.argv[1]).is_global' "$ip"
        install -d -m 700 "$base"
        python3 -m venv "$base/venv"
        "$base/venv/bin/pip" install 'certbot>=5.4,<6'
        "${certbot[@]}" certonly --non-interactive --agree-tos --register-unsafely-without-email \
            --standalone --preferred-profile shortlived --ip-address "$ip" --cert-name curio-relay
        install -m 700 "$0" "$base/ip-cert.sh"
        cat >/etc/systemd/system/curio-relay-renew.service <<UNIT
[Unit]
Description=Renew Curio relay IP certificate
After=network-online.target
[Service]
Type=oneshot
ExecStart=$base/ip-cert.sh renew
UNIT
        cat >/etc/systemd/system/curio-relay-renew.timer <<'UNIT'
[Unit]
Description=Check Curio relay IP certificate twice daily
[Timer]
OnCalendar=*-*-* 00,12:00:00
RandomizedDelaySec=1h
Persistent=true
[Install]
WantedBy=timers.target
UNIT
        ;;
    sync)
        for file in fullchain.pem privkey.pem; do
            # $1 is the path passed to the child shell.
            # shellcheck disable=SC2016
            runuser -u curio-relay -- sh -c 'umask 077; cat > "$1.new" && mv -f "$1.new" "$1"' sh "$state/$file" <"$live/$file"
        done
        ;;
    renew)
        "${certbot[@]}" renew --quiet
        if ! cmp -s "$live/fullchain.pem" "$state/fullchain.pem" || ! cmp -s "$live/privkey.pem" "$state/privkey.pem"; then
            "$base/ip-cert.sh" sync
            systemctl reload curio-relay
        fi
        ;;
    *) exit 2 ;;
esac
