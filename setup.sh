#!/usr/bin/env bash
# Linux / WSL2. No sudo, shell profile edits or global package installs.
set -euo pipefail
cd -- "$(dirname -- "$0")"
root=$PWD
tools="$root/.local"
export PATH="$tools/uv:$tools/node/bin:$tools/pnpm/node_modules/.bin:$PATH"
export UV_PROJECT_ENVIRONMENT="$root/app/backend/.venv"
trap 'echo "配置失败（第 $LINENO 行），解决上方错误后可重新执行 ./setup.sh。" >&2' ERR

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

mkdir -p "$tools"
tmp=$(mktemp -d "$tools/setup.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
install_archive() {
    local name=$1 url=$2 digest=$3
    curl --proto '=https' --proto-redir '=https' -fsSL --retry 3 "$url" -o "$tmp/archive.tar.gz"
    echo "$digest  $tmp/archive.tar.gz" | sha256sum --check -
    mkdir "$tmp/$name"
    tar -xzf "$tmp/archive.tar.gz" --strip-components=1 -C "$tmp/$name"
    mv -T "$tmp/$name" "$tools/$name"
}

echo '[1/4] 检查开发工具'
if ! command -v uv >/dev/null; then
    install_archive uv "https://github.com/astral-sh/uv/releases/download/0.13.15/uv-$(uname -m)-unknown-linux-gnu.tar.gz" "$uv_hash"
fi
if ! command -v npm >/dev/null || ! node -e 'const [m,n]=process.versions.node.split(".").map(Number);process.exit(m>22 || (m===22 && n>=12) ? 0 : 1)' 2>/dev/null; then
    install_archive node "https://nodejs.org/dist/v22.22.2/node-v22.22.2-linux-$node_arch.tar.gz" "$node_hash"
fi
hash -r
pnpm_spec=$(node -p 'require("./app/frontend/package.json").packageManager')
if [[ $(pnpm --version 2>/dev/null || true) != "${pnpm_spec#pnpm@}" ]]; then
    npm install --prefix "$tools/pnpm" --no-save --no-package-lock --no-audit --no-fund "$pnpm_spec"
    hash -r
fi
uv --version
node --version
pnpm --version

echo '[2/4] 同步后端并检查 SQLite'
(
    cd app/backend
    uv sync --locked --managed-python --python 3.12
    uv run --locked python - <<'PY'
import sqlite3
import sys
sys.path.insert(0, "src")
from db import guard
guard()
print("Python", sys.version.split()[0], "SQLite", sqlite3.sqlite_version)
PY
)

echo '[3/4] 安装前端依赖'
pnpm --dir app/frontend install --frozen-lockfile
app/frontend/node_modules/.bin/vite --version

echo '[4/4] 配置 Codex ACP'
adapter=app/backend/node_modules/@agentclientprotocol/codex-acp
if [[ ! -x app/backend/node_modules/.bin/codex-acp || ! -x app/backend/node_modules/.bin/codex ]] ||
    [[ $(node -p "require('./$adapter/package.json').version" 2>/dev/null || true) != 2.14.1 ]]; then
    npm install --prefix app/backend --no-save --no-package-lock --no-audit --no-fund @agentclientprotocol/codex-acp@2.14.1
fi
test -x app/backend/node_modules/.bin/codex-acp
node --check "$adapter/dist/index.js"
app/backend/node_modules/.bin/codex --version
echo '配置完成。运行 ./dev.sh 启动模拟服务，或登录 Codex 后运行 CURIOTREE_PROVIDER=codex ./dev.sh。'
