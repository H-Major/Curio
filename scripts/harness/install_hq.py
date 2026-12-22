"""Privileged part of Linux setup. System Python 3.8+, isolated stdlib only."""

import fcntl
import hashlib
import json
import os
import pwd
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from uuid import UUID
from zipfile import ZIP_STORED, ZipFile

ROLES = ("runner", "signer")
SYSTEM = "/usr/bin/systemctl"
UNITS = Path("/etc/systemd/system")
CONFIG = Path("/etc/curio/hq")
BASE = Path("/opt/curio-hq")
LIMIT = 1024**3


def check(ok, message):
    if not ok:
        raise SystemExit(message)


def protected(path):
    for item in (path, *path.parents):
        st = item.lstat()
        check(
            not item.is_symlink() and not st.st_uid and not st.st_mode & 0o022,
            "验收安装目录或配置权限不安全，请检查系统目录。",
        )


def write(path, content):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        stream.write(content.encode())
        stream.flush()
        os.fsync(stream.fileno())
        os.fchmod(stream.fileno(), 0o644)
    os.replace(stream.name, path)


def unpack(bundle, folder):
    """Never restore symlinks, owners, permissions, devices or archive paths outside folder."""
    total = 0
    with ZipFile(bundle) as archive:
        for entry in archive.infolist():
            name = Path(entry.filename)
            total += entry.file_size
            check(
                not name.is_absolute()
                and ".." not in name.parts
                and name.parts
                and name.parts[0] in ("bin", "lib", "app", "scripts")
                and entry.compress_type == ZIP_STORED
                and total <= LIMIT
                and stat.S_IFMT(entry.external_attr >> 16) in (0, stat.S_IFREG),
                "验收包包含不支持的路径或文件。",
            )
            dest = folder / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(entry) as source, dest.open("xb") as target:
                shutil.copyfileobj(source, target)
            dest.chmod(0o755 if str(name) in ("bin/python3.12", "bin/node") else 0o644)


def publish(base, digest):
    target = base / digest
    if target.exists():
        protected(target)
        return target
    with tempfile.TemporaryFile(dir=base) as bundle:
        checksum = hashlib.sha256()
        while True:
            chunk = sys.stdin.buffer.read(1024 * 1024)
            if not chunk:
                break
            bundle.write(chunk)
            check(bundle.tell() <= LIMIT, "验收包过大。")
            checksum.update(chunk)
        check(checksum.hexdigest() == digest, "验收包不完整，请重新运行配置脚本。")
        with tempfile.TemporaryDirectory(dir=base) as tmp:
            tree = Path(tmp) / "runtime"
            tree.mkdir()
            unpack(bundle, tree)
            tree.rename(target)
    return target


def prerequisites():
    packages = [
        package
        for path, package in (
            ("/usr/bin/setfacl", "acl"),
            ("/usr/bin/bwrap", "bubblewrap"),
            ("/lib/x86_64-linux-gnu/libseccomp.so.2", "libseccomp2"),
            ("/usr/lib/systemd/user/dbus.socket", "dbus-user-session"),
        )
        if not Path(path).exists()
    ]
    if packages:
        check(
            Path("/usr/bin/apt-get").is_file(),
            "请先安装系统组件 " + ", ".join(packages),
        )
        subprocess.run(
            [
                "/usr/bin/apt-get",
                "install",
                "--no-install-recommends",
                "--no-remove",
                "-y",
                *packages,
            ],
            check=True,
            stdin=subprocess.DEVNULL,
        )


def unit(role, uid, owner, root):
    name = f"curio-hq-{role}-{uid}"
    bus = (
        f"Wants=user@{owner}.service\nAfter=user@{owner}.service"
        if role == "runner"
        else ""
    )
    # ProtectHome=yes also hides /run/user, including the runner's own bus.
    restriction = (
        f"ProtectHome=tmpfs\nBindReadOnlyPaths=/run/user/{owner}"
        if role == "runner"
        else "ProtectHome=yes\nRestrictAddressFamilies=AF_UNIX"
    )
    return f"""[Unit]
Description=Curio Harness {role}
{bus}
[Service]
User=hq-{role}-{uid}
Group=hq-{role}-{uid}
UMask=0077
RuntimeDirectory={name}
RuntimeDirectoryMode=0700
WorkingDirectory={root}
Environment=PYTHONPATH={root}/app/backend/src:{root}
Environment=XDG_RUNTIME_DIR=/run/user/{owner}
Environment=PYTHONDONTWRITEBYTECODE=1
Environment=PATH={root}/bin:/usr/bin:/bin
ExecStart={root}/bin/python3.12 -s -m scripts.harness.hq_service {role} {uid}
ProtectSystem=strict
ReadWritePaths=/var/lib/{name}
PrivateTmp=yes
NoNewPrivileges=yes
{restriction}
Restart=on-failure
[Install]
WantedBy=multi-user.target
"""


def account(name):
    try:
        return pwd.getpwnam(name)
    except KeyError:
        return None


def provision(uid, instance, digest):
    base = BASE / str(uid)
    config = CONFIG / f"{uid}.json"
    marker = base / "version"
    pending = base / "initializing"
    names = [f"hq-{role}-{uid}" for role in ROLES]
    units = [f"curio-{name}.service" for name in names]
    if config.exists():
        protected(config)
        record = json.loads(config.read_bytes())
        check(
            record["instance"] == instance and record["service_uid"] == uid,
            "此账号已绑定其他实例，禁止替换签发身份。",
        )
    else:
        record = {"instance": instance, "service_uid": uid}
        if not pending.exists():
            for name, service in zip(names, units):
                check(
                    not account(name)
                    and not (UNITS / service).exists()
                    and not (Path("/var/lib") / ("curio-" + name)).exists(),
                    "发现已有验收身份但缺少原配置，请恢复原绑定。",
                )
            write(pending, instance)
        check(pending.read_text() == instance, "另一实例正在初始化，无法覆盖。")

    root = publish(base, digest)
    prerequisites()
    for role, name in zip(ROLES, names):
        data = Path("/var/lib") / ("curio-" + name)
        existing = account(name)
        if not existing and not config.exists():
            subprocess.run(
                [
                    "/usr/sbin/useradd",
                    "--system",
                    "--user-group",
                    "--home-dir",
                    data,
                    "--no-create-home",
                    "--shell",
                    "/usr/sbin/nologin",
                    name,
                ],
                check=True,
            )
            existing = account(name)
        check(
            existing
            and existing.pw_dir == str(data)
            and existing.pw_uid not in (0, uid)
            and existing.pw_uid == record.get(role + "_uid", existing.pw_uid)
            and existing.pw_shell == "/usr/sbin/nologin",
            "原验收系统账号不匹配。",
        )
        owner = existing.pw_uid
        if not data.exists() and not config.exists():
            data.mkdir(mode=0o700)
            os.chown(data, owner, -1)
        check(
            not data.is_symlink()
            and data.is_dir()
            and data.stat().st_uid == owner
            and not data.stat().st_mode & 0o077,
            "原验收服务目录缺失或权限不匹配。",
        )
        if role == "runner":
            subprocess.run(["/usr/bin/loginctl", "enable-linger", name], check=True)
        # Only the service account touches its own private key and state.
        public = subprocess.check_output(
            [
                "/usr/sbin/runuser",
                "-u",
                name,
                "--",
                root / "bin/python3.12",
                "-sB",
                "-m",
                "scripts.harness.hq_service",
                role,
                str(uid),
                "verify" if config.exists() else "initialize",
            ],
            stdin=subprocess.DEVNULL,
            cwd=root,
            text=True,
            timeout=30,
            env={
                "PATH": "/usr/bin:/bin",
                "PYTHONPATH": f"{root}/app/backend/src:{root}",
            },
        ).strip()
        check(
            re.fullmatch("[0-9a-f]{64}", public) and record.get(role, public) == public,
            "原签发或验收密钥不匹配，停止更新。",
        )
        record[role + "_uid"] = owner
        record[role] = public
    check(
        record["runner"] != record["signer"]
        and record["runner_uid"] != record["signer_uid"],
        "验收与签发身份必须独立。",
    )
    if not config.exists():
        write(config, json.dumps(record))
    pending.unlink(missing_ok=True)
    previous = marker.read_text() if marker.exists() else None
    for service, role in zip(units, ROLES):
        write(UNITS / service, unit(role, uid, record[role + "_uid"], root))
    subprocess.run([SYSTEM, "daemon-reload"], check=True)
    subprocess.run([SYSTEM, "enable", *units], check=True)
    subprocess.run([SYSTEM, "restart", *units], check=True)
    write(marker, digest)
    if previous and previous != digest and re.fullmatch("[0-9a-f]{64}", previous):
        shutil.rmtree(base / previous, ignore_errors=True)


def main(user, instance, digest):
    uid = int(user)
    check(
        os.geteuid() == 0
        and uid > 0
        and os.environ.get("SUDO_UID") == str(uid)
        and str(UUID(instance)) == instance
        and re.fullmatch("[0-9a-f]{64}", digest),
        "请通过普通用户的 Curio 配置脚本安装验收服务。",
    )
    os.environ.clear()
    os.environ.update(
        PATH="/usr/sbin:/usr/bin:/sbin:/bin", LANG="C.UTF-8", HOME="/root"
    )
    os.umask(0o022)
    for folder in (BASE / user, CONFIG, UNITS, Path("/var/lib")):
        folder.mkdir(exist_ok=True, parents=True)
        protected(folder)
    with (BASE / user / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        provision(uid, instance, digest)


if __name__ == "__main__":
    main(*sys.argv[1:])
