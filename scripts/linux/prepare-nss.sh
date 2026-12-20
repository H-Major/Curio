#!/usr/bin/env bash
# Optional user-local NSS CLI for Chromium. Never install OS packages or trust here.
set -euo pipefail

if [[ -n "${WSL_INTEROP:-}${WSL_DISTRO_NAME:-}${CURIOTREE_TLS_CERT+x}${CURIOTREE_TLS_KEY+x}${CURIOTREE_TLS_CA+x}" ]] \
    || command -v certutil >/dev/null || command -v nsscertutil >/dev/null; then
    exit 0
fi
tools=$(cd -- "$(dirname -- "$0")/../.." && pwd)/.local
dest="$tools/nss"
if [[ -x "$dest/certutil" ]]; then
    exit 0
fi
for cmd in apt-cache apt-get dpkg-deb tar sha256sum; do
    command -v "$cmd" >/dev/null || exit 1
done

umask 077
mkdir -p "$tools"
tmp=$(mktemp -d "$tools/nss.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
cd -- "$tmp"
# Only use the configured distribution's authenticated package index. Extract
# one executable without running maintainer scripts or modifying the apt cache.
digest=$(apt-cache --no-all-versions show libnss3-tools | awk '/^SHA256: /{print $2}')
[[ "$digest" =~ ^[0-9a-f]{64}$ ]]
echo '  -> 从系统软件源准备本机浏览器证书工具（仅当前项目）...'
apt-get -q -o Acquire::Retries=1 -o Acquire::http::Timeout=15 -o Acquire::https::Timeout=15 download libnss3-tools
packages=(libnss3-tools_*.deb)
[[ ${#packages[@]} == 1 && -f "${packages[0]}" ]]
printf '%s  %s\n' "$digest" "${packages[0]}" | sha256sum --check --status -
dpkg-deb --fsys-tarfile "${packages[0]}" | tar -xOf - ./usr/bin/certutil > certutil
chmod 700 certutil
mkdir testdb
./certutil -N -d "sql:$tmp/testdb" --empty-password
mkdir -p "$dest"
mv -T certutil "$dest/certutil"
