"""Windows host identity and guest layout. Discovery confers no permission."""

import ctypes
import os
import secrets
import shutil
import socket
import sys
import tempfile
from contextlib import asynccontextmanager
from functools import cache
from importlib import import_module
from pathlib import Path, PurePosixPath, PureWindowsPath

from db import require
from node_runtime import NODE, TOOLS, WINDOWS_X64, digest
from sandbox import windows_host

from .. import guest_target as _context
from ..catalog import WINDOWS_X64 as BUILD
from ..contract import FAILURE, Layout, Target
from .channel import request

HERE = Path(__file__).parent


def eligible(build: int, edition: str, arch: int, emulation: int) -> bool:
    return (
        22000 <= build
        and edition
        in {"Core", "CoreSingleLanguage", "CoreCountrySpecific", "Professional"}
        and arch == 0x8664
        and emulation == 0
    )


@cache
def machine():
    if sys.platform != "win32":
        return None
    import winreg

    try:
        version = sys.getwindowsversion()
        api = import_module("ctypes").windll.kernel32
        process, native = ctypes.c_ushort(), ctypes.c_ushort()
        if version.product_type != 1 or not api.IsWow64Process2(
            ctypes.c_void_p(-1), ctypes.byref(process), ctypes.byref(native)
        ):
            return None
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"
        ) as key:
            edition, _ = winreg.QueryValueEx(key, "EditionID")
        if eligible(version.build, edition, native.value, process.value):
            return "windows"
    except (OSError, AttributeError):
        pass
    return None


def node():
    binary = TOOLS / "node" / NODE
    require(
        not any(p.is_symlink() or p.is_junction() for p in [binary, *binary.parents])
        and digest(binary) == WINDOWS_X64,
        FAILURE,
        503,
    )
    return binary


def installed():
    return bool(
        machine()
        and (TOOLS / "node" / NODE).is_file()
        and windows_host.host().is_file()
    )


def target() -> Target:
    active = _context.get()
    if active:
        return active
    active = new_target()
    _context.set(active)
    return active


def new_target() -> Target:
    root = PureWindowsPath(guest_parent(_exercise)) / (
        f"curio-win-{os.getpid()}-" + secrets.token_hex(16)
    )
    # Windows shares the TCP namespace. Reserve an ephemeral candidate rather
    # than racing every other session for the same fixed Linux loopback port.
    # The guest binds exclusively *before* launch, failing closed on a conflict.
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    home = root / "run"
    python = str(root / "python" / "python.exe")
    active = Target(
        "Windows",
        BUILD.package,
        Layout(
            home=home,
            data=home / "data",
            work=str(root / "work"),
            binaries=root / "bin",
            packages=root / "packages",
            reader=(python, str(root / "reader.py"), "guest"),
            operations=(python, "-IB", str(root / "tools.py")),
            # Tool descriptions are visible to the model. Never interpolate
            # the host username or the absolute staging directory into them.
            inputs="the file named by CURIO_INPUTS",
            attachments=PurePosixPath("../inputs"),
            outputs=PurePosixPath("outputs"),
            install="python -m pip install",
            suffix=".exe",
            command_work=".",
            service_port=port,
        ),
        acp_exchange=request,
    )
    return active


def trusted_file(path):
    try:
        return Path(path) == node()
    except (OSError, ValueError):
        return False


def load_identity(context, pem):
    # The Windows TLS provider used by ssl accepts only a filename. Place it
    # under a private, unshared directory, outside every guest's ACL.
    from identity.storage import require_owned

    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        require_owned(folder)
        path = folder / "identity.pem"
        with path.open("xb") as stream:
            stream.write(pem)
        context.load_cert_chain(path)


class Job:
    """The server holds the only handle; child processes cannot outlive it."""

    def __init__(self):
        jobs = import_module("win32job")
        self.handle = jobs.CreateJobObject(None, "")
        kind = jobs.JobObjectExtendedLimitInformation
        data = jobs.QueryInformationJobObject(self.handle, kind)
        data["BasicLimitInformation"].update(
            LimitFlags=jobs.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            | jobs.JOB_OBJECT_LIMIT_ACTIVE_PROCESS
            | jobs.JOB_OBJECT_LIMIT_JOB_MEMORY,
            ActiveProcessLimit=192,
        )
        data["JobMemoryLimit"] = 2048 * 1024**2
        jobs.SetInformationJobObject(self.handle, kind, data)
        # Hard cap at two logical CPUs, expressed in 1/100ths of one percent.
        count = os.cpu_count() or 1
        rate = (ctypes.c_uint32 * 2)(0x1 | 0x4, min(10000, 20000 // count))
        kernel = import_module("ctypes").windll.kernel32
        require(
            kernel.SetInformationJobObject(
                ctypes.c_void_p(int(self.handle)),
                15,
                ctypes.byref(rate),
                ctypes.sizeof(rate),
            ),
            FAILURE,
            503,
        )

    def attach(self, pid):
        process = import_module("win32api").OpenProcess(0x101, False, pid)
        try:
            import_module("win32job").AssignProcessToJobObject(self.handle, process)
        finally:
            process.Close()

    def close(self):
        self.handle.Close()


@asynccontextmanager
async def group():
    job = Job()
    try:
        yield job
    finally:
        job.close()


def guest_parent(folder=None):
    import hashlib

    from db import ROOT

    if folder is not None:
        return folder
    checkout = hashlib.sha256(os.fsencode(ROOT)).hexdigest()[:16]
    return Path(tempfile.gettempdir()) / ("curio-guests-" + checkout)


def exercise(folder):
    global _exercise
    _exercise = folder


_exercise: Path | None = None


def clean(folder=None):
    return not any(guest_parent(folder or _exercise).glob("curio-win-*"))


def marker(root: Path) -> bytes:
    info = root.lstat()
    return f"{root.name}:{info.st_dev}:{info.st_ino}".encode("ascii")


def discard(root: Path):
    """A guest can create descendants beyond MAX_PATH even on a default host."""
    from sandbox.windows import remove_profile
    from windows_files import checked

    checked(root)
    remove_profile(root)
    # Use the extended prefix only for removal under our verified local root.
    # Never accept device paths as input or change the system long-path policy.
    shutil.rmtree("\\\\?\\" + str(root))


def sweep(folder=None):
    """Remove only a verified dead process's own staging tree. Never kill a PID."""
    import re
    from contextlib import suppress

    from identity.storage import require_owned
    from windows_files import open_regular

    parent = guest_parent(folder or _exercise)
    if not parent.exists():
        return
    require_owned(parent)
    for path in parent.glob("curio-win-*"):
        match = re.fullmatch(r"curio-win-([1-9][0-9]{0,9})-[a-f0-9]{32}", path.name)
        if not match or path.is_symlink() or path.is_junction():
            continue
        with suppress(OSError, RuntimeError, ValueError, OverflowError):
            # The root deliberately has a read grant for its container.
            # Its private parent and the read-only marker bind this exact
            # directory identity. A copy or a renamed directory must survive.
            with os.fdopen(open_regular(path / ".curio-session"), "rb") as src:
                if src.read(256) != marker(path):
                    continue
            try:
                handle = import_module("win32api").OpenProcess(
                    0x100000, False, int(match[1])
                )
            except import_module("pywintypes").error as exc:
                if exc.winerror != 87:  # Unknown, inaccessible or protected owner.
                    continue
            else:
                try:
                    # An exited PID can remain queryable while another process
                    # holds a handle. The process object is signaled at exit.
                    if import_module("win32event").WaitForSingleObject(handle, 0) != 0:
                        continue
                finally:
                    handle.Close()
            discard(path)


def create(root: Path):
    from identity.storage import require_owned
    from windows_files import checked

    checked(root)
    require(root.parent == guest_parent(_exercise), FAILURE, 503)
    root.parent.mkdir(mode=0o700, exist_ok=True)
    require_owned(root.parent)
    root.mkdir(mode=0o700)
    (root / ".curio-session").write_bytes(marker(root))
