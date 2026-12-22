#!/usr/bin/env bash
# Linux / WSL2. Only the acceptance service installer runs with system privileges.
set -euo pipefail
script_dir=$(cd -- "$(dirname -- "$0")" && pwd)
root=$(cd -- "$script_dir/../.." && pwd)
cd -- "$root"

use_cn=${CURIO_CN_MIRROR:-0}
for arg in "$@"; do
    case "$arg" in
        --cn) use_cn=1 ;;
        --fix-windows-port) echo "已改为登录时自动处理端口冲突，无需调整 Windows 网络。" ;;
        -h|--help)
            echo "用法: $0 [--cn]"
            echo "  --cn                使用中国大陆镜像源加速下载（也可直接运行 ./scripts/linux/setup-cn.sh）"
            exit 0 ;;
        *)
            echo "未知参数: $arg" >&2
            exit 1 ;;
    esac
done

if (( EUID == 0 )); then
    echo '请以运行 Curio 的普通账号配置，验收服务安装时会单独请求系统授权。' >&2
    exit 1
fi

tools="$root/.local"
export PATH="$tools/uv:$tools/node/bin:$tools/pnpm/node_modules/.bin:$PATH"
export UV_PROJECT_ENVIRONMENT="$root/app/backend/.venv"

if [[ "$use_cn" == 1 ]]; then
    export UV_DEFAULT_INDEX="${UV_DEFAULT_INDEX:-https://mirrors.aliyun.com/pypi/simple/}"
    export UV_PYTHON_INSTALL_MIRROR="${UV_PYTHON_INSTALL_MIRROR:-https://mirrors.nju.edu.cn/github-release/astral-sh/python-build-standalone}"
    export npm_config_registry="${npm_config_registry:-https://registry.npmmirror.com}"
    setup_cmd="./scripts/linux/setup-cn.sh"
    echo ">>> 已启用中国大陆镜像源加速（PyPI / Python / Node / npm）"
else
    setup_cmd="./scripts/linux/setup.sh"
fi

trap 'echo "配置失败（第 $LINENO 行），解决上方错误后可重新执行 $setup_cmd。" >&2' ERR

echo '[0/5] 检查系统基础命令与平台架构'
for tool in curl tar gzip sha256sum setsid; do
    command -v "$tool" >/dev/null || { echo "请先安装系统工具 $tool" >&2; exit 1; }
done
case "$(uname -sm)" in
    "Linux x86_64")
        node_arch=x64
        node_hash=978978a635eef872fa68beae09f0aad0bbbae6757e444da80b570964a97e62a3
        uv_hash=0bfe1e1319fcf977189b2cae1e39de6525f9412714a580b5c6d209d03e7dceab ;;
    "Linux aarch64")
        node_arch=arm64
        node_hash=b2f3a96f31486bfc365192ad65ced14833ad2a3c2e1bcefec4846902f264fa28
        uv_hash=9c7ffc5ef480251577f6388ef1c09b5d717a61df5b23bdbd03ebf63ee9102767 ;;
    *) echo '仅支持 Linux / WSL2 的 x86_64 和 aarch64。' >&2; exit 1 ;;
esac
echo "  -> 平台检查通过: $(uname -sm)"

mkdir -p "$tools"
tmp=$(mktemp -d "$tools/setup.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT

install_archive() {
    local name=$1 digest=$2
    shift 2
    local downloaded=0
    for url in "$@"; do
        rm -f -- "$tmp/archive.tar.gz"
        echo "  -> 下载 $name: $url"
        if curl --proto '=https' --proto-redir '=https' -fL -# --retry 2 "$url" -o "$tmp/archive.tar.gz"; then
            echo "  -> 校验 $name SHA-256..."
            if echo "$digest  $tmp/archive.tar.gz" | sha256sum --check -; then
                downloaded=1
                break
            fi
        fi
        echo "  -> 下载或校验失败，尝试备用源: $url" >&2
    done
    if [[ "$downloaded" != 1 ]]; then
        echo "无法下载或校验 $name。" >&2
        return 1
    fi
    echo "  -> 解压安装 $name 到 $tools/$name"
    rm -rf -- "${tmp:?}/${name:?}" "${tools:?}/${name:?}"
    mkdir "$tmp/$name"
    tar -xzf "$tmp/archive.tar.gz" --strip-components=1 -C "$tmp/$name"
    mv -T "$tmp/$name" "$tools/$name"
}

echo '[1/5] 检查并准备开发工具（uv / Node.js / pnpm）'
"$script_dir/prepare-nss.sh" || echo '未能准备浏览器证书工具，请安装 libnss3-tools 或 nss-tools，或手动配置证书。' >&2
if ! command -v uv >/dev/null; then
    uv_official="https://github.com/astral-sh/uv/releases/download/0.13.15/uv-$(uname -m)-unknown-linux-gnu.tar.gz"
    if [[ "$use_cn" == 1 ]]; then
        install_archive uv "$uv_hash" "https://gh-proxy.org/$uv_official" "$uv_official"
    else
        install_archive uv "$uv_hash" "$uv_official"
    fi
else
    echo "  -> uv 已就绪，跳过下载: $(command -v uv)"
fi
# Acceptance must use the reviewed runtime, even when a newer frontend Node is present.
reviewed_node() {
    [[ "$node_arch" != x64 ]] && return 0
    local node_path
    node_path=$(command -v node) || return 1
    [[ "$(sha256sum -- "$node_path" | cut -d' ' -f1)" == 81925c0995b5c1427b5d538e6a90ca2fdc4daffb786b09af749beaf7369d4e90 ]]
}
if ! reviewed_node || ! command -v npm >/dev/null || ! node -e 'const [m,n]=process.versions.node.split(".").map(Number);process.exit(m>22 || (m===22 && n>=12) ? 0 : 1)' 2>/dev/null; then
    node_official="https://nodejs.org/dist/v22.22.2/node-v22.22.2-linux-$node_arch.tar.gz"
    if [[ "$use_cn" == 1 ]]; then
        install_archive node "$node_hash" \
            "https://registry.npmmirror.com/-/binary/node/v22.22.2/node-v22.22.2-linux-$node_arch.tar.gz" \
            "$node_official"
    else
        install_archive node "$node_hash" "$node_official"
    fi
else
    echo "  -> Node.js 已满足要求，跳过下载: $(node --version)"
fi
hash -r

npm_extra_flags=()
pnpm_extra_flags=()
if [[ -n "${npm_config_registry:-}" ]]; then
    npm_extra_flags+=("--registry=$npm_config_registry")
    pnpm_extra_flags+=("--registry=$npm_config_registry")
fi

pnpm_spec=$(node -p 'require("./app/frontend/package.json").packageManager')
if [[ $(pnpm --version 2>/dev/null || true) != "${pnpm_spec#pnpm@}" ]]; then
    echo "  -> 安装指定版本 $pnpm_spec..."
    npm install --prefix "$tools/pnpm" --no-save --no-package-lock --no-audit --no-fund "${npm_extra_flags[@]}" "$pnpm_spec"
    hash -r
else
    echo "  -> pnpm 已满足版本要求（${pnpm_spec#pnpm@}），跳过安装"
fi
echo "  -> 工具版本: uv $(uv --version | awk '{print $2}'), node $(node --version), pnpm $(pnpm --version)"

echo '[2/5] 同步后端环境（Python 3.12）并检查 SQLite'
(
    cd app/backend
    if [[ "$use_cn" == 1 ]]; then
        echo '  -> 准备 Python 3.12（使用国内镜像）并导出锁定依赖清单...'
        uv python install --managed-python 3.12
        uv venv --allow-existing --managed-python --python 3.12 "$UV_PROJECT_ENVIRONMENT"
        uv export -q --frozen --no-emit-project --format requirements.txt -o "$tmp/requirements.txt"
        echo "  -> 从国内 PyPI 镜像下载并校验依赖包体（$UV_DEFAULT_INDEX）..."
        uv pip install --python "$UV_PROJECT_ENVIRONMENT" --require-hashes --default-index "$UV_DEFAULT_INDEX" -r "$tmp/requirements.txt"
        echo '  -> 校验 SQLite WAL 版本兼容性...'
        uv run --no-sync python - <<'PY'
import sqlite3
import sys
sys.path.insert(0, "src")
from db import guard
guard()
print("  -> Python", sys.version.split()[0], "SQLite", sqlite3.sqlite_version, "校验通过")
PY
    else
        echo '  -> 执行 uv sync 同步 Python 3.12 与后端依赖...'
        uv sync --locked --managed-python --python 3.12
        echo '  -> 校验 SQLite WAL 版本兼容性...'
        uv run --locked python - <<'PY'
import sqlite3
import sys
sys.path.insert(0, "src")
from db import guard
guard()
print("  -> Python", sys.version.split()[0], "SQLite", sqlite3.sqlite_version, "校验通过")
PY
    fi
)

echo '[3/5] 安装前端依赖并检查 Vite'
echo '  -> 执行 pnpm install...'
pnpm --dir app/frontend install --frozen-lockfile "${pnpm_extra_flags[@]}"
echo "  -> Vite 就绪: $(app/frontend/node_modules/.bin/vite --version)"

echo '[4/5] 离线校验各 Harness 的内置签名资料，不检测或安装问答程序'
if ! (cd app/backend && uv run --no-sync python src/prepare_harnesses.py); then
    echo '  -> 资料校验失败，仍可启动。请检查时间和应用版本，交由管理员在设置中复核。' >&2
fi
echo '[5/5] 准备 Harness 验收、签发和项目收件服务'
if [[ "$node_arch" == x64 ]]; then
    (
        cd app/backend
        if [[ "$use_cn" == 1 ]]; then
            packages="$tmp/packages"
            uv pip install --target "$packages" --python "$UV_PROJECT_ENVIRONMENT/bin/python" \
                --require-hashes --only-binary :all: --default-index "$UV_DEFAULT_INDEX" -r "$tmp/requirements.txt"
        else
            UV_PROJECT_ENVIRONMENT="$tmp/runtime" uv sync --locked --managed-python --python 3.12 \
                --no-install-package ruff --no-install-package pyright --no-install-package nodeenv
            packages="$tmp/runtime/lib/python3.12/site-packages"
        fi
        uv run --no-sync python -I ../../scripts/harness/setup_hq.py "$packages"
    )
    if [[ ! -e app/backend/src/harness_versions/execution-authority.json ]]; then
        ./scripts/linux/setup-review.sh
    fi
else
    echo '  -> 当前平台暂不支持本机版本验收，未注册系统服务。'
fi
echo '环境配置完成。首次在交互终端运行 ./scripts/linux/dev.sh 认领管理员。默认自动配置和续签 localhost 证书，手动配置见 app/backend/README.md。'
