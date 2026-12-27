"""Windows host identity and guest layout. Discovery confers no permission."""

import ctypes
import os
import sys
import tempfile
from functools import cache
from importlib import import_module
from pathlib import Path

from db import require
from node_runtime import NODE, TOOLS, WINDOWS_X64, digest

from ..contract import FAILURE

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
    return bool(machine() and Path(sys.executable).is_file())


def limit_exit(status):
    return status in (0xC0000017, 0xC0000044, 0xC000012D)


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
