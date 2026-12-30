#!/usr/bin/env bash
# Private implementation of deploy.py, run by root in the uploaded directory.
set -euo pipefail
fail() { printf '%s\n' "$*" >&2; exit 1; }
[[ $EUID == 0 && -d /run/systemd/system ]] || fail '需要 root 或 sudo 和 systemd。'
origin=${1:?}
mode=${2:?}
host=${origin#https://}
port=443
if [[ $host =~ :([0-9]+)$ ]]; then port=${BASH_REMATCH[1]}; fi
state=/var/lib/curio-relay
config=$state/site.toml
bin=/usr/local/bin/curio-relay
unit=/etc/systemd/system/curio-relay.service
docs=/usr/local/share/doc/curio-relay
exec 9>/run/curio-deploy.lock
flock -n 9 || fail '另一项部署正在运行。'
python3 -c 'import tomllib' 2>/dev/null || fail '需 Python 3.11+，推荐 Ubuntu 24.04 或 Debian 12。'
for cmd in ss runuser useradd systemctl systemd-run openssl getent; do
    command -v "$cmd" >/dev/null || fail "服务器缺少 $cmd"
done
for path in "$state" "$bin" "$unit" "$docs" /etc/curio-relay /opt/curio-relay-acme \
    /etc/systemd/system/curio-relay-renew.{service,timer}; do
    [[ ! -e $path && ! -L $path ]] || fail "发现已有路径 $path。已停止，请按升级文档备份并更新。"
done
if id curio-relay &>/dev/null || getent group curio-relay >/dev/null || systemctl cat curio-relay.service &>/dev/null; then
    fail '已有中转站用户、组或服务，未覆盖。'
fi
free_port() {
    local listeners
    listeners=$(ss -Hlt "sport = :$1")
    [[ -z $listeners ]] || fail "TCP $1 已被占用，请检查已有服务。"
}
free_port "$port"
case "$mode" in
    acme)
        getent ahosts "$host" >/dev/null || fail "域名尚未解析：$host"
        ;;
    ip)
        free_port 80
        bash ip-cert.sh setup "${host%:"$port"}"
        ;;
    files)
        [[ -f $3 && -f $4 ]] || fail '服务器上找不到证书或私钥。'
        openssl x509 -in "$3" -noout -checkend 0
        openssl x509 -in "$3" -noout -pubkey >cert.pub
        openssl pkey -in "$4" -passin pass: -pubout | cmp -s - cert.pub || fail '证书与私钥不匹配，或私钥已加密。'
        ;;
    self_signed) ;;
    *) fail '证书方式无效。' ;;
esac

useradd --system --user-group --home-dir "$state" --shell /usr/sbin/nologin curio-relay
install -d -m 700 -o curio-relay -g curio-relay "$state"
install -m 755 curio-relay "$bin"
install -d -m 755 "$docs"
cp -R LICENSE.txt NOTICE THIRD_PARTY_NOTICES.md license "$docs/"
tls=(--tls-mode "$mode")
if [[ $mode == files || $mode == ip ]]; then
    if [[ $mode == ip ]]; then
        bash ip-cert.sh sync
    else
        install -o curio-relay -g curio-relay -m 600 "$3" "$state/fullchain.pem"
        install -o curio-relay -g curio-relay -m 600 "$4" "$state/privkey.pem"
    fi
    tls=(--tls-mode files --cert-file "$state/fullchain.pem" --key-file "$state/privkey.pem")
fi
runuser -u curio-relay -- "$bin" init --config "$config" --data-dir "$state/data" \
    --origin "$origin" --auth-mode invite_code "${tls[@]}" >/dev/null
if [[ $mode == self_signed ]]; then
    openssl x509 -in "$state/data/https.pem" -outform DER | sha256sum | cut -d' ' -f1 >fingerprint
    chmod 644 fingerprint
fi
# check binds the listener, so give it the same service user and capability as serve.
systemd-run --quiet --wait --pipe --collect --uid=curio-relay --gid=curio-relay \
    -p AmbientCapabilities=CAP_NET_BIND_SERVICE -p CapabilityBoundingSet=CAP_NET_BIND_SERVICE \
    "$bin" check --config "$config" >/dev/null
install -m 644 curio-relay.service "$unit"
systemctl daemon-reload
systemctl enable --now curio-relay
if [[ $mode == ip ]]; then systemctl enable --now curio-relay-renew.timer; fi
for _ in {1..20}; do
    if systemctl is-active --quiet curio-relay && [[ -S $state/data/admin.sock ]]; then
        echo "服务已启动 $origin"
        exit 0
    fi
    sleep .5
done
fail '启动未就绪。请检查 systemctl status curio-relay，勿重新初始化。'
