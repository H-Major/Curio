"""Interactive deployment of a standalone Curio relay via the local OpenSSH client."""

import argparse
import hashlib
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import shlex
import ssl
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
REMOTE = HERE.parent
ROOT = REMOTE.parents[1]


def endpoint(raw):
    raw = raw.strip()
    if any(c.isspace() or ord(c) < 32 for c in raw) or any(c in raw for c in "@?#%"):
        raise ValueError("请填写域名或 IP，不含账号、路径或参数")
    u = urlsplit(raw if "://" in raw else "https://" + raw)
    if (
        u.scheme != "https"
        or not u.hostname
        or u.path not in ("", "/")
        or u.netloc.endswith(":")
    ):
        raise ValueError("只支持 HTTPS 根地址")
    host = u.hostname.encode("idna").decode("ascii")
    port = u.port if u.port is not None else 443
    if not 1 <= port <= 65535:
        raise ValueError("HTTPS 端口无效")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if (
            len(host) > 253
            or "." not in host
            or host.split(".")[-1].isdigit()
            or not all(
                re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                for label in host.split(".")
            )
        ):
            raise ValueError("请填写完整域名或有效 IP") from None
        address = None
    else:
        host = f"[{address}]" if address.version == 6 else str(address)
    return "https://" + host + (f":{port}" if port != 443 else ""), address


def ssh_command(destination, auth, key, control):
    if not re.fullmatch(
        r"(?:[\w.-]+@)?(?:[\w.-]+|\[[\da-fA-F:]+\])(?::\d+)?", destination, re.ASCII
    ) or destination.startswith("-"):
        raise ValueError("SSH 地址格式应为 用户@主机[:端口] 或 SSH 别名")
    name, sep, host = destination.rpartition("@")
    parsed = urlsplit("//" + host)
    if not parsed.hostname or parsed.hostname.startswith("-") or parsed.port == 0:
        raise ValueError("SSH 地址无效")
    cmd = [
        "ssh",
        "-S",
        str(control),
        "-o",
        "StrictHostKeyChecking=ask",
        "-o",
        "ForwardAgent=no",
        "-o",
        "ClearAllForwardings=yes",
        "-o",
        "ConnectTimeout=15",
    ]
    if parsed.port:
        cmd.extend(["-p", str(parsed.port)])
    if auth == "password":
        cmd.extend(
            [
                "-o",
                "PreferredAuthentications=password,keyboard-interactive",
                "-o",
                "PubkeyAuthentication=no",
            ]
        )
    else:
        cmd.extend(["-o", "PreferredAuthentications=publickey"])
        if key:
            path = Path(key).expanduser().resolve(strict=True)
            if not path.is_file():
                raise ValueError("密钥路径应指向本机文件")
            cmd.extend(["-o", "IdentitiesOnly=yes", "-i", str(path)])
    return cmd, name + sep + (
        parsed.hostname if host.startswith("[") else host.split(":")[0]
    )


def build(arch, archive):
    subprocess.run(
        ["pnpm", "install", "--frozen-lockfile"], cwd=ROOT / "app/frontend", check=True
    )
    subprocess.run(
        [sys.executable, REMOTE / "build_remote.py", "site"],
        check=True,
        env=os.environ | {"GOOS": "linux", "GOARCH": arch},
    )
    with tarfile.open(archive, "w:gz") as bundle:
        for source in (
            REMOTE / "bin/curio-relay",
            HERE / "install.sh",
            HERE / "update.sh",
            HERE / "verify.py",
            HERE / "curio-relay.service",
            HERE / "ip-cert.sh",
            ROOT / "LICENSE.txt",
            ROOT / "NOTICE",
            ROOT / "THIRD_PARTY_NOTICES.md",
            ROOT / "license",
        ):
            bundle.add(source, arcname=source.name)


def check_https(origin, fingerprint=""):
    u = urlsplit(origin)
    ctx = ssl.create_default_context()
    if fingerprint:
        if not re.fullmatch("[a-f0-9]{64}", fingerprint):
            raise ValueError("无效的自签证书指纹")
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    for path in ("/relay/v1/meta", "/admin", "/connect"):
        conn = http.client.HTTPSConnection(
            u.hostname, u.port or 443, timeout=60, context=ctx
        )
        try:
            conn.connect()
            if (
                fingerprint
                and hashlib.sha256(conn.sock.getpeercert(True)).hexdigest()
                != fingerprint
            ):
                raise ValueError("公网证书与 SSH 核对的自签证书不一致")
            conn.request("GET", path)
            res = conn.getresponse()
            if res.status != 200:
                raise ValueError(f"{path} 返回 HTTP {res.status}")
            if path.endswith("/meta"):
                info = json.loads(res.read(65536))
                if info.get("health") != "ready" or not info.get("password_login"):
                    raise ValueError("中转站尚未就绪或版本不匹配")
        finally:
            conn.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--update", action="store_true", help="更新已有标准中转站，保留原站配置与身份"
    )
    parser.add_argument("--ssh", help="user@host[:port] 或 SSH 别名")
    parser.add_argument("--origin", help="中转域名或公网 IP，可带 https://")
    parser.add_argument("--auth", choices=["key", "password"])
    parser.add_argument("--identity", help="本机 SSH 密钥路径")
    parser.add_argument("--tls", choices=["auto", "files", "self_signed"])
    args = parser.parse_args()
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        parser.error("请在私人交互终端运行")
    target = args.ssh or input("SSH 地址（用户名@主机[:端口] 或别名）：").strip()
    if args.update:
        if args.origin or args.tls:
            parser.error("更新时从原站读取域名及证书，不允许换站")
    else:
        origin, ip = endpoint(args.origin or input("中转站域名或公网 IP："))
    auth = args.auth or input("SSH 登录方式 [1 密钥 / 2 密码，默认 1]：").strip() or "1"
    auth = {"1": "key", "2": "password"}.get(auth, auth)
    if auth not in ("key", "password"):
        parser.error("请选择密钥或密码")
    key = args.identity
    if auth == "key" and not key and not args.auth:
        key = input("本机密钥文件（回车沿用 SSH 默认配置）：").strip()
    if not args.update:
        tls = (
            args.tls
            or input("HTTPS [1 自动申请 / 2 已有证书 / 3 自签，默认 1]：").strip()
            or "1"
        )
        tls = {"1": "auto", "2": "files", "3": "self_signed"}.get(tls, tls)
        if tls not in ("auto", "files", "self_signed"):
            parser.error("证书方式无效")
        files = []
        if tls == "auto":
            if ip is None and urlsplit(origin).port:
                parser.error("域名自动签发需要公网 443，请去掉自定义端口或使用已有证书")
            if ip is not None and (not ip.is_global or urlsplit(origin).port == 80):
                parser.error("自动 IP 证书需要公网 IP 和独立的 TCP 80")
            print(
                "将通过 Let's Encrypt 申请并自动续期。条款 https://letsencrypt.org/repository/"
            )
            if ip is not None:
                print("公网 IP 将安装独立 Certbot 环境，需允许 TCP 80 和 HTTPS 端口。")
            if input("同意订阅协议并申请证书？[y/N] ").lower() != "y":
                return
            tls = "acme" if ip is None else "ip"
        elif tls == "files":
            files = [
                input(f"服务器上{label}的绝对路径：").strip()
                for label in ("证书链", "私钥")
            ]
            if not all(p.startswith("/") for p in files):
                parser.error("证书与私钥须已保存在服务器上")
    with tempfile.TemporaryDirectory(prefix="curio-", dir="/tmp") as temp:
        ssh, dest = ssh_command(target, auth, key, Path(temp) / "ssh")
        print("1/4 核对 SSH 主机指纹及系统架构")
        subprocess.run([*ssh, "-MNf", "-o", "ControlPersist=15m", dest], check=True)
        stage = None
        try:

            def run(command, **kwargs):
                return subprocess.run(
                    [*ssh, "-t" if kwargs.pop("tty", False) else "-T", dest, command],
                    text=True,
                    check=True,
                    **kwargs,
                )

            system = run("uname -sm", stdout=subprocess.PIPE).stdout.strip()
            arch = {"Linux x86_64": "amd64", "Linux aarch64": "arm64"}.get(system)
            if not arch:
                raise ValueError("目标需要 Linux x86_64 或 ARM64")
            print(f"2/4 为 linux/{arch} 构建独立站点")
            archive = Path(temp) / "relay.tgz"
            build(arch, archive)
            print("3/4 上传并安装")
            folder = run(
                "mktemp -d /tmp/curio.XXXXXXXX", stdout=subprocess.PIPE
            ).stdout.strip()
            if not re.fullmatch(r"/tmp/curio\.[a-zA-Z0-9]{8}", folder):
                raise ValueError("服务器临时目录无效")
            stage = folder
            with archive.open("rb") as src:
                run(f"tar -xzf - -C {stage}", stdin=src)
            if args.update:
                print("4/4 停服备份、更新中转程序并验证站点")
                run(
                    f'cd {stage} && if [ "$(id -u)" = 0 ]; then bash update.sh; else sudo bash update.sh; fi',
                    tty=True,
                )
                return
            params = shlex.join([origin, tls, *files])
            run(
                f'cd {stage} && if [ "$(id -u)" = 0 ]; then bash install.sh {params}; else sudo bash install.sh {params}; fi',
                tty=True,
            )
            print("4/4 核对 HTTPS、管理页和连接入口")
            fp = ""
            if tls == "self_signed":
                fp = run(
                    f"cat {stage}/fingerprint", stdout=subprocess.PIPE
                ).stdout.strip()
                print("自签证书 SHA-256 指纹", fp)
            check_https(origin, fp)
            print(f"管理后台 {origin}/admin\n连接入口 {origin}/connect")
            print(
                "首次启动 24 小时内领取一次性密钥，在管理页设置管理员用户名和密码，然后生成邀请码。"
            )
            claim = "runuser -u curio-relay -- /usr/local/bin/curio-relay admin claim --config /var/lib/curio-relay/site.toml"
            if input("在当前私人终端领取首次密钥？[y/N] ").lower() == "y":
                run(
                    f'cd / && if [ "$(id -u)" = 0 ]; then {claim}; else sudo {claim}; fi',
                    tty=True,
                )
            else:
                print("稍后在服务器 root 终端运行", claim)
        finally:
            if stage:
                subprocess.run(
                    [*ssh, "-o", "BatchMode=yes", dest, f"find {stage} -depth -delete"]
                )
            subprocess.run([*ssh, "-O", "exit", dest], stderr=subprocess.DEVNULL)


if __name__ == "__main__":
    try:
        main()
    except (
        ValueError,
        OSError,
        http.client.HTTPException,
        subprocess.CalledProcessError,
    ) as exc:
        sys.exit(f"部署未完成：{exc}")
