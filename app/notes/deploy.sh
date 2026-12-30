#!/usr/bin/env bash
# Run from the development machine. Keep deployment inputs out of the repo.
set -euo pipefail
cd "$(dirname "$0")"
target=${1:-}
if [[ -z $target ]]; then read -rp 'SSH 地址（用户名@公网IP 或 SSH 别名）: ' target; fi
if [[ $target != --pack && ! $target =~ ^[a-zA-Z0-9_][a-zA-Z0-9_.@-]*$ ]]; then
    echo '请使用 SSH 地址或 ~/.ssh/config 中的别名' >&2
    exit 1
fi
read -rp '江苏网站备案号（含末尾序号）: ' filing
python=(python3)
if command -v uv >/dev/null; then python=(uv run --no-project --python 3.12 python); fi
"${python[@]}" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else "请安装 uv 或 Python 3.12+")'
"${python[@]}" prepare.py "$filing"

arch=${2:-amd64}
if [[ $target != --pack ]]; then
    stage=
    socket_dir=$(mktemp -d)
    socket=$socket_dir/control
    close_session() {
        if [[ ${stage:-} =~ ^/tmp/curio\.[[:alnum:]]{8}$ ]]; then
            ssh -o BatchMode=yes -S "$socket" "$target" "find $stage -depth -delete" || true
        fi
        ssh -S "$socket" -O exit "$target" 2>/dev/null || true
        rmdir "$socket_dir" || true
    }
    trap close_session EXIT
    echo '1/4 连接服务器并检查架构'
    ssh -M -S "$socket" -o ControlPersist=15m -fnNT "$target"
    case $(ssh -S "$socket" "$target" 'uname -sm') in
        'Linux x86_64') arch=amd64 ;;
        'Linux aarch64') arch=arm64 ;;
        *) echo '需要 Linux x86_64 或 arm64' >&2; exit 1 ;;
    esac
fi
[[ $arch == amd64 || $arch == arm64 ]] || exit 1
echo "2/4 本地构建 Linux $arch 中转程序和静态页"
pnpm --dir ../frontend install --frozen-lockfile
GOOS=linux GOARCH="$arch" "${python[@]}" build.py "$filing"
tar -czf out/bundle.tar.gz install.sh http.conf \
    out/curio.conf out/chat out/curio-relay out/public/{index.html,notes.css,desk.svg} \
    -C "$PWD/../remote" deploy/curio-relay.service \
    -C "$PWD/../.." LICENSE.txt NOTICE THIRD_PARTY_NOTICES.md license
if [[ $target == --pack ]]; then echo "$PWD/out/bundle.tar.gz"; exit 0; fi

echo '3/4 上传并安装服务'
# Extract as the SSH user. Allocate a terminal only for sudo and Certbot.
stage=$(ssh -S "$socket" "$target" 'mktemp -d /tmp/curio.XXXXXXXX')
[[ $stage =~ ^/tmp/curio\.[[:alnum:]]{8}$ ]] || exit 1
ssh -S "$socket" "$target" "tar -xzf - -C $stage" <out/bundle.tar.gz
ssh -t -S "$socket" "$target" "cd $stage && if [ \$(id -u) = 0 ]; then bash install.sh; else sudo bash install.sh; fi"

echo '4/4 从本机检查公网 HTTPS'
trap 'echo "公网验证失败，请检查 DNS、443 端口和服务状态" >&2' ERR
curl -fsS --max-time 20 https://curio.net.cn/ | grep -F "$filing" >/dev/null
[[ $(curl -sS --max-time 20 -o /dev/null -w '%{redirect_url}' https://www.curio.net.cn/) == https://curio.net.cn/ ]]
curl -fsS --max-time 20 https://chat.curio.net.cn/ -o /dev/null
for path in connect admin; do
    curl -fsSL --max-time 20 "https://relay.curio.net.cn/$path" -o /dev/null
done
trap - ERR
echo '网站和中转入口可访问。首次建号请在自己的终端执行以下命令，密钥请勿转发。'
echo "ssh -t $target 'sudo -u curio-relay /usr/local/bin/curio-relay admin claim --config /var/lib/curio-relay/site.toml'"
echo '管理页面 https://relay.curio.net.cn/admin'
