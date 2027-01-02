"""Native Windows architecture and per-process resources."""

import ctypes
import os
import sys
import tempfile
from functools import cache
from importlib import import_module
from pathlib import Path

from app_paths import LaunchError, writable_tools_dir
from db import Fault, require
from node_runtime import NODE, WINDOWS_ARM64, WINDOWS_X64, valid_binary, verified_bundled_node

from ..contract import FAILURE

HERE = Path(__file__).parent


def eligible(arch: int, emulation: int) -> bool:
    # IMAGE_FILE_MACHINE_AMD64 or ARM64, with IMAGE_FILE_MACHINE_UNKNOWN for a native process.
    return arch in (0x8664, 0xAA64) and emulation == 0


@cache
def machine():
    """Execution identity depends on architecture, never Windows build or edition."""
    if sys.platform != "win32" or sys.maxsize <= 2**32:
        return None
    try:
        api = import_module("ctypes").windll.kernel32
        process, native = ctypes.c_ushort(), ctypes.c_ushort()
        if not api.IsWow64Process2(
            ctypes.c_void_p(-1), ctypes.byref(process), ctypes.byref(native)
        ):
            return None
        if eligible(native.value, process.value):
            return "windows-arm64" if native.value == 0xAA64 else "windows"
    except (OSError, AttributeError):
        pass
    return None


def node():
    expected = WINDOWS_ARM64 if machine() == "windows-arm64" else WINDOWS_X64
    if bundled := verified_bundled_node(expected):
        return bundled
    try:
        binary = writable_tools_dir() / "node" / NODE
    except LaunchError as exc:
        raise OSError("invalid Node cache location") from exc
    require(valid_binary(binary, expected), FAILURE, 503)
    return binary


def installed():
    return bool(machine() and Path(sys.executable).is_file())


def limit_exit(status):
    return status in (0xC0000017, 0xC0000044, 0xC000012D)


def trusted_file(path):
    try:
        return Path(path) == node()
    except (Fault, OSError, ValueError):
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


def host_env():
    return {
        k: os.environ[k]
        for k in (
            "SystemRoot",
            "WINDIR",
            "TEMP",
            "TMP",
            "USERPROFILE",
            "LOCALAPPDATA",
            "APPDATA",
            "ProgramData",
            "ProgramFiles",
            "SystemDrive",
            "COMSPEC",
            "PATHEXT",
        )
        if k in os.environ
    }


def system():
    return Path(os.environ["SystemRoot"]) / "System32"


def sweep():
    pass


def powershell():
    return system() / "WindowsPowerShell" / "v1.0" / "powershell.exe"
