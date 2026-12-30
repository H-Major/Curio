#!/usr/bin/env python3
"""Build and publish only the Curio relay introduction page."""

import argparse
import re
import secrets
import shlex
import subprocess
import tarfile
import tempfile
from pathlib import Path
from urllib.request import Request, urlopen

FRONT = Path(__file__).resolve().parents[1] / "app/frontend"

# Linux station. Keep earlier resource URLs valid for tabs opened before the switch.
INSTALL = """
set -eu
umask 077
cd "$1"
test -f relay.sqlite3 || { echo "Wrong relay data_dir" >&2; exit 1; }
test ! -L intro
mkdir -p intro
cd intro
stage=$(mktemp -d .upload.XXXXXXXX)
trap 'rm -rf "$stage"' EXIT
cat > "$stage/site.tar.gz"
gzip -t "$stage/site.tar.gz"
mkdir "$stage/site"
tar -xzf "$stage/site.tar.gz" --no-same-owner -C "$stage/site"
test -s "$stage/site/index.html"
test -d "$stage/site/assets"
if [ "$(id -u)" = 0 ]; then
    chown --reference=.. .
    chown -R --reference=.. "$stage/site"
fi
mv -T "$stage/site" "$2"
mv -Tf "$2/index.html" index.html
"""


def matches_build(index: bytes, served: bytes) -> bool:
    # Only the relay-rendered release title may differ from the uploaded HTML.
    title = re.search(
        r'<title data-curio-release="([0-9]+\.[0-9]+\.[0-9]+)">Curio·v\1</title>'.encode(),
        served,
    )
    if title:
        index = re.sub(rb"<title>[^<]*</title>", title.group(), index, count=1)
    return served == index


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", help="SSH 主机别名或 user@host")
    parser.add_argument("origin", help="中转站公网地址，例如 https://relay.example.org")
    parser.add_argument("--data-dir", default="/var/lib/curio-relay/data", help="站点 data_dir")
    args = parser.parse_args()
    url = args.origin.rstrip("/") + "/"
    if not url.startswith("https://") or not args.data_dir.startswith("/"):
        parser.error("请指定 HTTPS 地址及绝对数据目录")
    headers = {"Cache-Control": "no-cache"}
    with urlopen(Request(url, headers=headers, method="HEAD"), timeout=20) as response:
        if response.headers.get("X-Curio-Intro") != "1":
            raise SystemExit("站点未声明支持介绍页独立发布，请先核对地址和中转版本")

    revision = secrets.token_hex(8)
    with tempfile.TemporaryDirectory() as temp:
        out = Path(temp) / "site"
        subprocess.run(
            ["node", "remoteBuild.mjs", "intro", str(out), revision], cwd=FRONT, check=True
        )
        index = (out / "index.html").read_bytes()
        if f"/intro/{revision}/assets/".encode() not in index:
            raise SystemExit("构建结果缺少介绍页资源")
        with tempfile.TemporaryFile() as archive:
            with tarfile.open(fileobj=archive, mode="w:gz") as bundle:
                bundle.add(out, arcname=".")
            archive.seek(0)
            remote = shlex.join(["sh", "-c", INSTALL, "update-intro", args.data_dir, revision])
            subprocess.run(["ssh", "--", args.host, remote], stdin=archive, check=True)

    print(f"已切换介绍页 {revision}，正在核对公网入口", flush=True)
    with urlopen(Request(url, headers=headers), timeout=20) as response:
        if not matches_build(index, response.read()):
            raise SystemExit("公网首页与构建结果不一致，请核对站点和反代缓存")
    print(f"介绍页已更新 {url}")


if __name__ == "__main__":
    main()
