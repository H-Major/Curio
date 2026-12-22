"""Temporary handshake sockets. Never stage credentials in these directories."""

import asyncio
import ctypes
import os
import re
import signal
import socket
import stat
import struct
import sys
import tempfile
from contextlib import asynccontextmanager, contextmanager, suppress
from pathlib import Path
from uuid import uuid4

ROOT = Path("/tmp")
MARKER = ".curio-ipc-v1"
NAMES = re.compile(r"(?:hosts|nsswitch|parent|operations|service(?:[1-9]|1[0-2]))")
# Only the disposable acceptance interpreter sets this, before starting any work.
NAMESPACE = ""


def peer(writer):
    sock = writer.get_extra_info("socket")
    return struct.unpack(
        "3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
    )


def acceptance_namespace(folder: Path):
    if not re.fullmatch("run-[0-9a-f]{32}", folder.name):
        raise ValueError("invalid exercise")
    return "hq-" + folder.name[4:] + "-"


def scope_name():
    return f"curio-{NAMESPACE}{uuid4().hex}.scope"


def prefix(namespace=None):
    return f"ct-ipc-{os.getuid()}-{NAMESPACE if namespace is None else namespace}"


@contextmanager
def handshake():
    with tempfile.TemporaryDirectory(
        prefix=f"{prefix()}{os.getpid()}-", dir=ROOT
    ) as folder:
        root = Path(folder)
        (root / MARKER).touch(mode=0o600, exist_ok=False)
        yield root


def abandoned(root, pid):
    if pid <= 0:
        return
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        pass
    else:
        return
    # Only our private, marked, dead-owner handshakes. Do not follow a link
    # or recurse into anything, including directories created by other apps.
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            return
        marker = os.stat(MARKER, dir_fd=fd, follow_symlinks=False)
        if (
            marker.st_uid != os.getuid()
            or not stat.S_ISREG(marker.st_mode)
            or marker.st_nlink != 1
            or marker.st_size
        ):
            return
        entries = set(os.listdir(fd))
        entries.remove(MARKER)
        for name in entries:
            if not NAMES.fullmatch(name):
                return
            item = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if item.st_uid != os.getuid() or not (
                stat.S_ISSOCK(item.st_mode) or stat.S_ISREG(item.st_mode)
            ):
                return
        for name in entries:
            os.unlink(name, dir_fd=fd)
        os.unlink(MARKER, dir_fd=fd)
        if os.path.samestat(info, root.lstat()):
            root.rmdir()
    finally:
        os.close(fd)


def sweep(namespace=None):
    if sys.platform != "linux":
        return
    pattern = re.compile(prefix(namespace) + r"([1-9][0-9]{0,7})-[0-9a-z_]{8}")
    with os.scandir(ROOT) as entries:
        for entry in entries:
            match = pattern.fullmatch(entry.name)
            if match:
                with suppress(OSError, KeyError):
                    abandoned(Path(entry.path), int(match[1]))


@asynccontextmanager
async def operations(receive):
    with handshake() as root:
        path = root / "operations"
        try:
            server = await asyncio.start_unix_server(
                receive, str(path), backlog=6, limit=512 * 1024
            )
        except OSError:
            yield None
            return
        async with server:
            yield path


def begin_exercise(folder, parent):
    global NAMESPACE
    # PR_SET_PDEATHSIG. Cover a runner exit before the signal was armed.
    if (
        os.getuid() == 0
        or ctypes.CDLL(None).prctl(1, signal.SIGKILL, 0, 0, 0)
        or os.getppid() != parent
    ):
        raise ValueError("invalid exercise")
    NAMESPACE = acceptance_namespace(folder)


def exercise_clean():
    return not any(ROOT.glob(prefix() + "*"))


async def systemctl(*args):
    proc = await asyncio.create_subprocess_exec(
        "/usr/bin/systemctl",
        "--user",
        *args,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), 5)
        if proc.returncode:
            raise ValueError("systemd unavailable")
        return out
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()


async def cleanup_exercise(folder):
    """Never stop conversations or another instance's exercise on the same user bus."""
    namespace = acceptance_namespace(folder)
    pattern = "curio-" + namespace
    out = await systemctl(
        "list-units",
        "--type=scope",
        "--plain",
        "--no-legend",
        "--no-pager",
        pattern + "*.scope",
    )
    for line in out.splitlines():
        unit = line.split()[0].decode("ascii")
        if not re.fullmatch(pattern + r"[0-9a-f]{32}\.scope", unit):
            raise ValueError("invalid scope")
        await systemctl("stop", unit)
    sweep(namespace)
    if any(ROOT.glob(prefix(namespace) + "*")):
        raise ValueError("exercise still active")
