#!/usr/bin/env bash
# macOS (Apple Silicon arm64 / Intel x86_64). Compatible with macOS default Bash 3.2.
# No sudo, Homebrew requirement, shell profile edits or global package installs.
set -euo pipefail
script_dir=$(cd -- "$(dirname -- "$0")" && pwd)
root=$(cd -- "$script_dir/../.." && pwd)
cd -- "$root"

use_cn=${CURIOTREE_CN_MIRROR:-0}
for arg in "$@"; do
    case "$arg" in
        --cn) use_cn=1 ;;
        -h|--help)
            echo "用法: $0 [--cn]"
            echo "  --cn  使用中国大陆镜像源加速下载（也可直接运行 ./scripts/macos/setup-cn.sh）"
            exit 0 ;;
        *)
            echo "未知参数: $arg" >&2
            exit 1 ;;
    esac
done

tools="$root/.local/macos"
export PATH="$tools/uv:$tools/node/bin:$tools/pnpm/node_modules/.bin:$PATH"
export UV_PROJECT_ENVIRONMENT="$root/app/backend/.venv"

if [ "$use_cn" = 1 ]; then
    export UV_DEFAULT_INDEX="${UV_DEFAULT_INDEX:-https://mirrors.aliyun.com/pypi/simple/}"
    export UV_PYTHON_INSTALL_MIRROR="${UV_PYTHON_INSTALL_MIRROR:-https://mirrors.nju.edu.cn/github-release/astral-sh/python-build-standalone}"
    export npm_config_registry="${npm_config_registry:-https://registry.npmmirror.com}"
    setup_cmd="./scripts/macos/setup-cn.sh"
    echo ">>> 已启用中国大陆镜像源加速（PyPI / Python / Node / npm）"
else
    setup_cmd="./scripts/macos/setup.sh"
fi

trap 'echo "配置失败（第 $LINENO 行），解决上方错误后可重新执行 $setup_cmd。" >&2' ERR

echo '[0/4] 检查系统基础命令与平台架构'
for tool in curl tar gzip shasum; do
    command -v "$tool" >/dev/null || { echo "请先安装系统工具 $tool" >&2; exit 1; }
done

case "$(uname -sm)" in
    "Darwin arm64")
        node_arch=arm64
        uv_arch=aarch64
        node_hash=db4b275b83736df67533529a18cc55de2549a8329ace6c7bcc68f8d22d3c9000
        uv_hash=fd5de59c5e2bb987ee79ecfc4176973a0ad0befa8a8833e2dbf09a17678a6c21 ;;
    "Darwin x86_64")
        node_arch=x64
        uv_arch=x86_64
        node_hash=12a6abb9c2902cf48a21120da13f87fde1ed1b71a13330712949e8db818708ba
        uv_hash=75e3ab5a3697d6dcc63c1a164d22e1737b7f3d14f81ee0a139eae6727f95def5 ;;
    *) echo '仅支持 macOS 的 Apple Silicon (arm64) 与 Intel (x86_64)。' >&2; exit 1 ;;
esac
echo "  -> 平台检查通过: $(uname -sm)"

mkdir -p "$tools"
tmp=$(mktemp -d "$tools/setup.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT

install_archive() {
    local name=$1
    local digest=$2
    shift 2
    local downloaded=0
    local url
    for url in "$@"; do
        rm -f -- "$tmp/archive.tar.gz"
        echo "  -> 下载 $name: $url"
        if curl --proto '=https' --proto-redir '=https' -fL -# --retry 2 "$url" -o "$tmp/archive.tar.gz"; then
            echo "  -> 校验 $name SHA-256..."
            if echo "$digest  $tmp/archive.tar.gz" | shasum -a 256 -c -; then
                downloaded=1
                break
            fi
        fi
        echo "  -> 下载或校验失败，尝试备用源: $url" >&2
    done
    if [ "$downloaded" != 1 ]; then
        echo "无法下载或校验 $name。" >&2
        return 1
    fi
    echo "  -> 解压安装 $name 到 $tools/$name"
    rm -rf -- "$tmp/$name" "$tools/$name"
    mkdir -p "$tmp/$name"
    tar -xzf "$tmp/archive.tar.gz" --strip-components=1 -C "$tmp/$name"
    mv -- "$tmp/$name" "$tools/$name"
}

echo '[1/4] 检查并准备开发工具（uv / Node.js / pnpm）'
if ! command -v uv >/dev/null; then
    uv_official="https://github.com/astral-sh/uv/releases/download/0.13.15/uv-${uv_arch}-apple-darwin.tar.gz"
    if [ "$use_cn" = 1 ]; then
        install_archive uv "$uv_hash" "https://gh-proxy.org/$uv_official" "$uv_official"
    else
        install_archive uv "$uv_hash" "$uv_official"
    fi
else
    echo "  -> uv 已就绪，跳过下载: $(command -v uv)"
fi
if ! command -v npm >/dev/null || ! node -e 'const [m,n]=process.versions.node.split(".").map(Number);process.exit(m>22 || (m===22 && n>=12) ? 0 : 1)' 2>/dev/null; then
    node_official="https://nodejs.org/dist/v22.22.2/node-v22.22.2-darwin-${node_arch}.tar.gz"
    if [ "$use_cn" = 1 ]; then
        install_archive node "$node_hash" \
            "https://registry.npmmirror.com/-/binary/node/v22.22.2/node-v22.22.2-darwin-${node_arch}.tar.gz" \
            "$node_official"
    else
        install_archive node "$node_hash" "$node_official"
    fi
else
    echo "  -> Node.js 已满足要求，跳过下载: $(node --version)"
fi
hash -r

pnpm_spec=$(node -p 'require("./app/frontend/package.json").packageManager')
current_pnpm=$(pnpm --version 2>/dev/null || true)
if [ "$current_pnpm" != "${pnpm_spec#pnpm@}" ]; then
    echo "  -> 安装指定版本 $pnpm_spec..."
    if [ -n "${npm_config_registry:-}" ]; then
        npm install --prefix "$tools/pnpm" --no-save --no-package-lock --no-audit --no-fund --registry="$npm_config_registry" "$pnpm_spec"
    else
        npm install --prefix "$tools/pnpm" --no-save --no-package-lock --no-audit --no-fund "$pnpm_spec"
    fi
    hash -r
else
    echo "  -> pnpm 已满足版本要求（${pnpm_spec#pnpm@}），跳过安装"
fi
echo "  -> 工具版本: uv $(uv --version | awk '{print $2}'), node $(node --version), pnpm $(pnpm --version)"

echo '[2/4] 同步后端环境（Python 3.12）并检查 SQLite'
(
    cd app/backend
    if [ "$use_cn" = 1 ]; then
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

echo '[3/4] 安装前端依赖并检查 Vite'
echo '  -> 执行 pnpm install...'
if [ -n "${npm_config_registry:-}" ]; then
    pnpm --dir app/frontend install --frozen-lockfile --registry="$npm_config_registry"
else
    pnpm --dir app/frontend install --frozen-lockfile
fi
echo "  -> Vite 就绪: $(app/frontend/node_modules/.bin/vite --version)"

echo '[4/4] 安装并校验 Codex ACP'
adapter=app/backend/node_modules/@agentclientprotocol/codex-acp
adapter_ver=$(node -p "try{require('./$adapter/package.json').version}catch{''}" 2>/dev/null || true)
if [ ! -x app/backend/node_modules/.bin/codex-acp ] || [ ! -x app/backend/node_modules/.bin/codex ] || [ "$adapter_ver" != 2.14.1 ]; then
    echo '  -> 安装 @agentclientprotocol/codex-acp@2.14.1...'
    if [ -n "${npm_config_registry:-}" ]; then
        npm install --prefix app/backend --no-save --no-package-lock --no-audit --no-fund --registry="$npm_config_registry" @agentclientprotocol/codex-acp@2.14.1
    else
        npm install --prefix app/backend --no-save --no-package-lock --no-audit --no-fund @agentclientprotocol/codex-acp@2.14.1
    fi
else
    echo '  -> Codex ACP 2.14.1 已就绪，跳过安装'
fi
echo '  -> 校验 codex-acp 与 codex CLI 可执行状态...'
test -x app/backend/node_modules/.bin/codex-acp
node --check "$adapter/dist/index.js"
app/backend/node_modules/.bin/codex --version
echo '配置完成。运行 ./scripts/macos/dev.sh 启动服务，或双击 scripts/macos/open-curiotree.command 直接打开 Web App。'
