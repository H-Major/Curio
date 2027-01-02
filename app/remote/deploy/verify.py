"""Run on the relay host. Compare identities without logging private values."""

import http.client
import json
from pathlib import Path
import sqlite3
import ssl
import sys
import time
import tomllib
from urllib.parse import urlsplit


def identity(state, *, snapshot=False):
    options = "?mode=ro&immutable=1" if snapshot else "?mode=ro"
    db = sqlite3.connect((state / "data/relay.sqlite3").as_uri() + options, uri=True)
    try:
        version, site = db.execute("SELECT schema_version,site_id FROM site").fetchone()
        if version not in (3, 4, 5, 6, 7):
            raise SystemExit(
                "此版本要求 r0003 至 r0007。旧匿名站点升级会删除账号，请先按手动迁移说明处理。"
            )
        owner = db.execute("SELECT username,password FROM administrator").fetchone()
        users = set(db.execute("SELECT id,username FROM accounts"))
        return site, owner, users
    finally:
        db.close()


def ready(config, state):
    origin = urlsplit(config["public_origin"])
    address, port = config["listen"].rsplit(":", 1)
    address = address.strip("[]")
    if address in ("", "0.0.0.0"):
        address = "127.0.0.1"
    elif address == "::":
        address = "::1"
    context = None
    if config["tls_mode"] != "proxy":
        context = ssl.create_default_context()
        if config["tls_mode"] == "self_signed":
            context.load_verify_locations(cafile=state / "data/https.pem")
    for path in ("/relay/v1/meta", "/admin", "/connect"):
        conn = http.client.HTTPConnection(address, int(port), timeout=10)
        try:
            for attempt in range(30):
                try:
                    conn.connect()
                    break
                except ConnectionRefusedError:
                    if attempt == 29:
                        raise
                    time.sleep(0.2)
            if context:
                conn.sock = context.wrap_socket(
                    conn.sock, server_hostname=origin.hostname
                )
            conn.request("GET", path, headers={"Host": origin.netloc})
            res = conn.getresponse()
            if res.status != 200:
                raise SystemExit(f"{path} HTTP {res.status}")
            if path.endswith("/meta"):
                info = json.loads(res.read(65536))
                if info.get("health") != "ready" or not info.get("password_login"):
                    raise SystemExit("站点未就绪或不支持密码登录")
        finally:
            conn.close()


if __name__ == "__main__":
    state = Path("/var/lib/curio-relay")
    config = tomllib.loads((state / "site.toml").read_text())
    if Path(config["data_dir"]) != state / "data":
        raise SystemExit("数据目录不在标准备份范围内，停止更新。")
    print("中转站", config["public_origin"], flush=True)
    if sys.argv[1] == "ready":
        ready(config, state)
    current = identity(state)
    if len(sys.argv) > 2:
        old = identity(Path(sys.argv[2]), snapshot=True)
        if current[:2] != old[:2] or not old[2].issubset(current[2]):
            raise SystemExit("站点身份或账号不一致")
