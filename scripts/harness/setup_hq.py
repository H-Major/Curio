"""Prepare the local acceptance services as the Curio user, never as root."""

import asyncio
import hashlib
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path
from uuid import UUID
from zipfile import ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "app/backend"
sys.path.insert(0, str(BACKEND / "src"))

from account_programs import helpers
from account_programs.qualification import NODE_22_22_2
from account_programs.receipts import SUITE
from harness_versions import metadata as md
from identity.storage import SystemStore, require_owned
from isolation.process import installed, machine
from local_https import launch_settings


def binding(data):
    """Use normal first-start initialization. Read a live instance without taking its lock."""
    store = SystemStore(data)
    if not data.is_absolute() or data.resolve() != data or ".." in data.parts:
        sys.exit("请检查实例目录，须为无链接的绝对路径。")
    if not store.path.exists():
        with closing(store.open()):
            pass
    for item in (data, store.path):
        require_owned(item)
        if item.stat().st_mode & 0o077:
            sys.exit("请先将实例目录和系统库权限收紧为仅当前用户可访问。")
    with closing(sqlite3.connect(store.path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        instance, issuer = db.execute(
            "SELECT instance_uuid,issuer FROM hq_instance WHERE id=1"
        ).fetchone()
        busy = db.execute(
            """SELECT EXISTS(SELECT 1 FROM hq_jobs WHERE state='running')
               OR EXISTS(SELECT 1 FROM hq_publications WHERE scope='instance' AND state IN ('pending','signing','committed'))"""
        ).fetchone()[0]
    trust = helpers.installed()
    if trust and trust.instance != instance:
        sys.exit(
            "此系统账号已绑定另一 Curio 实例。请使用原实例或独立系统账号，未更换绑定。"
        )
    if issuer and (not trust or md.digest(trust.signer) != issuer):
        sys.exit("原签发身份无法核实。请恢复原服务及签发记录，不能重新生成密钥。")
    return str(UUID(instance)), busy


def snapshot(stream, packages, node, installer):
    """Ship only the runtime, locked wheels and source needed by the isolated suite."""
    base = Path(sys.base_prefix)
    stdlib = Path("lib/python3.12")
    with ZipFile(stream, "w") as archive:

        def add(path, name):
            if path.is_symlink() or not path.is_file():
                raise ValueError("not a regular file")
            with path.open("rb") as src, archive.open(ZipInfo(str(name)), "w") as out:
                shutil.copyfileobj(src, out)

        def tree(source, target, extensions=None):
            for path in sorted(source.rglob("*")):
                relative = path.relative_to(source)
                if (
                    "__pycache__" in relative.parts
                    or path.suffix == ".pyc"
                    or path.name == "RECORD"
                ):
                    continue
                if source == base / stdlib and relative.parts[0] == "site-packages":
                    continue
                if path.is_file() and (not extensions or path.suffix in extensions):
                    add(path, target / relative)

        add(node.resolve(strict=True), "bin/node")
        add(Path(sys.executable).resolve(strict=True), "bin/python3.12")
        add(base / "lib/libpython3.12.so.1.0", "lib/libpython3.12.so.1.0")
        tree(base / stdlib, stdlib)
        tree(packages, stdlib / "site-packages")
        for name in ("src", "migrations", "system_migrations", "tests"):
            tree(BACKEND / name, Path("app/backend") / name, {".py", ".mjs"})
        tree(ROOT / "scripts/harness", Path("scripts/harness"), {".py"})
        for name in ("app/frontend/package.json", "app/backend/alembic.ini"):
            add(ROOT / name, name)
        tree(
            BACKEND / "src/harness_versions",
            Path("app/backend/src/harness_versions"),
            {".json", ".pub"},
        )
        archive.comment = hashlib.sha256(installer).digest()
    stream.seek(0)
    digest = hashlib.file_digest(stream, "sha256").hexdigest()
    stream.seek(0)
    return digest


async def ready(instance):
    try:
        trust = helpers.installed()
        if not trust or trust.instance != instance:
            return False
        for role in ("runner", "signer"):
            result = await helpers.call(trust, role, "status")
            if result.get("dirty"):
                sys.exit("请先在「Harness 版本验收」清理上次的临时环境。")
            if (
                not result["ready"]
                or (role == "runner" and not result.get("component_targets"))
                or result["machine"] != machine()
                or result["suite"] != SUITE
            ):
                return False
        return True
    except helpers.FAILURES:
        return False


def main(packages):
    if not os.getuid():
        sys.exit("请使用运行 Curio 的普通用户启动配置脚本。仅安装系统服务时需要 sudo。")
    if (
        not Path("/run/systemd/system").is_dir()
        or not Path("/sys/fs/cgroup/cgroup.controllers").is_file()
    ):
        sys.exit("验收需要 systemd 和 cgroup v2，请启用后重新运行配置脚本。")
    node = Path(shutil.which("node") or "")
    with node.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != NODE_22_22_2:
            sys.exit("验收所需的 Node.js 与受审版本不符。")
    instance, busy = binding(launch_settings().data)
    installer = Path(__file__).with_name("install_hq.py").read_bytes()
    version = Path(f"/opt/curio-hq/{os.getuid()}/version")
    with tempfile.TemporaryFile() as bundle:
        digest = snapshot(bundle, Path(packages), node, installer)
        if (
            version.is_file()
            and version.read_text() == digest
            and installed()
            and asyncio.run(ready(instance))
        ):
            print("  -> 已核对本机验收服务，保留现有版本、密钥和发布记录。")
            return
        if busy:
            sys.exit("有验收或发布正在处理，完成后请重新运行配置脚本。")
        print(
            "  -> 需要系统授权以安装或更新本机验收服务，保留现有签发身份。", flush=True
        )
        # The elevated process uses only the OS Python and stdlib. Never import
        # the writable checkout, venv or bundle with administrator privileges.
        status = subprocess.run(
            [
                "/usr/bin/sudo",
                "--",
                "/usr/bin/python3",
                "-IS",
                "-c",
                installer,
                str(os.getuid()),
                instance,
                digest,
            ],
            check=False,
            cwd="/",
            stdin=bundle,
        )
        if status.returncode:
            sys.exit("本机验收服务安装未完成。请在服务电脑的交互终端重新运行配置脚本。")
    for _ in range(30):
        if installed() and asyncio.run(ready(instance)):
            print("  -> 本机验收和签发服务均已就绪。")
            return
        time.sleep(0.5)
    sys.exit("验收自检未通过，请检查系统用户总线、沙箱组件和 curio-hq 服务日志。")


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except sqlite3.Error:
        sys.exit("请先用当前版本启动一次 Curio 完成系统库升级，再运行配置脚本。")
    except (OSError, ValueError, RuntimeError):
        sys.exit("无法准备本机验收，请检查系统工具、实例目录权限和原服务配置。")
