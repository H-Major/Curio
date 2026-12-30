#!/usr/bin/env bash
# Run only from the extracted bundle on a dedicated systemd host.
set -euo pipefail
die() { echo "$*" >&2; exit 1; }
[[ $EUID == 0 && -d /run/systemd/system ]] || die '需要 systemd 和 root 权限'
# shellcheck source=/dev/null
source /etc/os-release
case "$ID:$VERSION_ID" in
    ubuntu:22.04|ubuntu:24.04|debian:12|debian:13) ;;
    *) die '支持 Ubuntu 22.04/24.04 和 Debian 12/13，请勿重装已有服务器' ;;
esac
exec 9>/run/curio-deploy.lock
flock -n 9 || die '另一个部署正在运行'
state=/var/lib/curio-relay
config=$state/site.toml
bin=/usr/local/bin/curio-relay
marker=/etc/curio-relay/managed-deployment
domains=(curio.net.cn www.curio.net.cn chat.curio.net.cn relay.curio.net.cn)
for host in "${domains[@]}"; do
    getent ahostsv4 "$host" >/dev/null || die "$host 尚未解析，请检查 A 记录"
done
if [[ ! -f $marker ]]; then
    command -v ss >/dev/null || die '需要 iproute2'
    listeners=$(ss -Hlt '( sport = :80 or sport = :443 or sport = :9080 )')
    [[ -z $listeners ]] || die '80、443 或 9080 已被占用，请先核实已有服务'
    for path in /etc/nginx /etc/curio-relay /srv/curio-{chat,notes} "$state" "$bin" \
        /etc/systemd/system/curio-relay.service /etc/letsencrypt/live/curio.net.cn; do
        [[ ! -e $path ]] || die "已存在 $path，停止以保护现有配置"
    done
    if id curio-relay &>/dev/null; then die '已有 curio-relay 用户，请核对原站'; fi
    install -d -m 755 /etc/curio-relay
    touch "$marker"
fi
if ! command -v nginx >/dev/null || ! command -v certbot >/dev/null || ! command -v sudo >/dev/null; then
    apt-get update
    DEBIAN_FRONTEND=noninteractive apt-get install -y nginx certbot ca-certificates sudo
fi
install -d -m 755 /var/www/curio-acme
install -m 644 http.conf /etc/nginx/conf.d/curio-http.conf
nginx -t
systemctl enable --now nginx
systemctl reload nginx
echo '申请或复用四个域名的 HTTPS 证书，首次申请请按提示确认'
args=()
for host in "${domains[@]}"; do args+=(-d "$host"); done
certbot certonly --webroot -w /var/www/curio-acme --cert-name curio.net.cn \
    --keep-until-expiring "${args[@]}"
for file in fullchain.pem privkey.pem; do
    ln -sfn "/etc/letsencrypt/live/curio.net.cn/$file" "/etc/curio-relay/$file"
done
install -d /etc/letsencrypt/renewal-hooks/deploy
printf '%s\n' '#!/bin/sh' 'nginx -t && systemctl reload nginx' >/etc/letsencrypt/renewal-hooks/deploy/curio
chmod 755 /etc/letsencrypt/renewal-hooks/deploy/curio
systemctl enable --now certbot.timer

if ! id curio-relay &>/dev/null; then
    useradd --system --user-group --home-dir "$state" --shell /usr/sbin/nologin curio-relay
fi
install -d -m 700 -o curio-relay -g curio-relay "$state"
install -m 755 out/curio-relay "$bin.new"
as_relay=(sudo -u curio-relay -- "$bin.new")
if [[ ! -f $config ]]; then
    [[ ! -e $state/data ]] || die '存在数据但配置缺失，请先恢复配置'
    "${as_relay[@]}" init --config "$config" --data-dir "$state/data" \
        --origin https://relay.curio.net.cn --auth-mode invite_code \
        --tls-mode proxy --listen 127.0.0.1:9080 --trusted-proxy 127.0.0.1
fi
# Both check and serve take the same exclusive station lock.
if systemctl is-active --quiet curio-relay; then
    systemctl stop curio-relay
    trap 'systemctl start curio-relay' EXIT
fi
if [[ -f $bin ]] && ! cmp -s "$bin" "$bin.new"; then
    install -d /var/backups
    backup=$(mktemp -d /var/backups/curio.XXXXXXXX)
    echo "备份目录 $backup"
    cp -a "$state" "$backup/state"
    cp -a "$bin" "$backup/curio-relay"
fi
"${as_relay[@]}" check --config "$config"
mv "$bin.new" "$bin"
trap - EXIT
install -m 644 deploy/curio-relay.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable curio-relay
systemctl restart curio-relay

install -d -m 755 /srv/curio-{notes,chat} /usr/local/share/doc/curio
install -m 644 out/public/{index.html,desk.svg,notes.css} /srv/curio-notes/
cp -R out/chat/. /srv/curio-chat/
chmod -R a+rX /srv/curio-chat
cp -R LICENSE.txt NOTICE THIRD_PARTY_NOTICES.md license /usr/local/share/doc/curio/
install -m 644 out/curio.conf /etc/nginx/conf.d/curio.conf
nginx -t
systemctl reload nginx
systemctl is-active --quiet curio-relay
