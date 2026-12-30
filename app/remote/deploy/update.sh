#!/usr/bin/env bash
# Launched from the private upload directory. Never initialize an existing site.
set -euo pipefail
state=/var/lib/curio-relay
bin=/usr/local/bin/curio-relay
config=$state/site.toml
unit=/etc/systemd/system/curio-relay.service
fail() { echo "$*" >&2; exit 1; }
exec 9>/run/curio-deploy.lock
flock -n 9 || fail '另一项部署正在运行。'
[[ $EUID == 0 && -f $config && -f $bin && ! -L $bin && ! -L $state && ! -L $state/data ]] || fail '未找到标准安装，停止更新。'
systemctl is-active --quiet curio-relay || fail '旧服务未运行，请先核实。'
cmp -s curio-relay.service "$unit" || fail '服务单元有定制，请先核对差异。'
[[ -z $(systemctl show curio-relay --property=DropInPaths --value) ]] || fail '检测到自定义服务覆盖配置。'
python3 -I -B verify.py preflight
install -d /var/backups
[[ $(stat -c %d "$state") == "$(stat -c %d /var/backups)" ]] || fail '数据与备份目录需要位于同一个文件系统。'
if cmp -s curio-relay "$bin"; then
    python3 -I -B verify.py ready
    echo '已运行相同程序，无需重启。'
    exit 0
fi
backup=$(mktemp -d /var/backups/curio.XXXXXXXX)
echo "更新前备份 $backup"
cp -a "$bin" "$backup/curio-relay"
next=$(mktemp "$bin.XXXXXXXX")
install -m 755 curio-relay "$next"
switched=false
restore() {
    trap - EXIT
    set -e
    echo '更新未通过，恢复旧服务。' >&2
    if [[ $switched == true ]]; then
        systemctl stop curio-relay
        # Preserve ownership and keep the failed copy for investigation.
        mv -T "$state" "$backup/failed-state"
        cp -a "$backup/state" "$state"
        cp -a "$backup/curio-relay" "$next"
        mv -T "$next" "$bin"
    fi
    if [[ -f $next ]]; then unlink "$next"; fi
    systemctl start curio-relay
    systemctl is-active --quiet curio-relay
    echo '旧服务已重新启动。' >&2
    exit 1
}
systemctl stop curio-relay
trap restore EXIT
cp -a "$state" "$backup/state"
diff -qr "$state" "$backup/state" >/dev/null
systemd-run --quiet --wait --pipe --collect --uid=curio-relay --gid=curio-relay \
    -p AmbientCapabilities=CAP_NET_BIND_SERVICE -p CapabilityBoundingSet=CAP_NET_BIND_SERVICE \
    "$next" check --config "$config" >/dev/null
mv -T "$next" "$bin"
switched=true
systemctl start curio-relay
python3 -I -B verify.py ready "$backup/state"
systemctl is-active --quiet curio-relay
trap - EXIT
echo '更新完成。站点身份、管理账号、普通账号与服务入口核对通过。'
