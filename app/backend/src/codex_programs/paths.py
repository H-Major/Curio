"""Resolve only programs belonging to the operating system serving this library."""

import hashlib
import os
import platform
import re
import sys
from pathlib import Path

from app_paths import app_root

WSL = sys.platform == "linux" and (
    "microsoft" in platform.release().lower() or "WSL_DISTRO_NAME" in os.environ
)
PLATFORM = (
    "wsl2"
    if WSL
    else {"win32": "windows", "darwin": "macos"}.get(sys.platform, sys.platform)
)
ARCH = {"amd64": "x64", "x86_64": "x64", "aarch64": "arm64"}.get(
    platform.machine().lower(), platform.machine().lower()
)
PACKAGE = f"{sys.platform}-{ARCH}"
CLI = "codex.exe" if os.name == "nt" else "codex"
TRIPLE = {"x64": "x86_64", "arm64": "aarch64"}.get(ARCH, ARCH) + {
    "linux": "-unknown-linux-musl",
    "darwin": "-apple-darwin",
    "win32": "-pc-windows-msvc",
}.get(sys.platform, "-unsupported")


def _wsl_forbidden(path: Path) -> bool:
    return (
        bool(re.match(r"^/(mnt|proc|dev|sys|run/desktop/mnt)(/|$)", str(path)))
        or "\\" in str(path)
        or path.suffix.lower() in {".exe", ".ps1", ".cmd", ".bat", ".com"}
    )


def local_path(path: Path) -> Path:
    """Reject Windows paths before looking for files, including PATH and symlinks."""
    if not path.is_absolute() or "\0" in str(path) or ".." in path.parts:
        raise ValueError("invalid path")
    if not WSL:
        if os.name == "nt":
            from private_files import is_link
            from windows_files import checked

            checked(path)
            for part in [*reversed(path.parents), path]:
                if is_link(part):
                    raise ValueError("indirect path")
        resolved = path.resolve()
        if os.name == "nt":
            checked(resolved)
        return resolved
    root = Path("/")
    device = root.stat().st_dev
    # Walk links without ever following a link into /mnt, another distribution,
    # a custom DrvFS mount, or a dynamic /proc/.../fd descriptor.
    for _ in range(40):
        if _wsl_forbidden(path):
            raise ValueError("outside distribution")
        current = root
        for index, part in enumerate(path.parts[1:], 2):
            current /= part
            try:
                st = current.lstat()
            except FileNotFoundError:
                return path
            if st.st_dev != device:
                raise ValueError("outside distribution")
            if current.is_symlink():
                dest = current.parent / current.readlink()
                path = Path(os.path.normpath(dest.joinpath(*path.parts[index:])))
                break
        else:
            return path
    raise ValueError("symlink loop")


def allowed(path: Path) -> bool:
    try:
        local_path(path)
        return True
    except (OSError, RuntimeError, ValueError):
        return False


def host_codex_home() -> Path:
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
    return home if allowed(home) else Path.home() / ".codex"


def host_auth_file() -> Path:
    return host_codex_home() / "auth.json"


def data_root(data: Path) -> Path:
    suffix = f"{PLATFORM}-{ARCH}"
    if WSL:
        distro = os.environ.get("WSL_DISTRO_NAME", "")
        suffix += "-" + hashlib.sha256(distro.encode()).hexdigest()[:12]
    return data.absolute() / "codex-programs" / suffix


def search_dirs():
    root = app_root()
    excluded = {
        root / "app/backend/node_modules/.bin",
        root / "experiments/acp-verify/node_modules/.bin",
    }
    for folder in dict.fromkeys(os.get_exec_path()):
        directory = Path(folder)
        if directory not in excluded and allowed(directory):
            yield directory


def environment_path():
    return os.pathsep.join(map(str, search_dirs()))


def windows_npm_dirs(*, include_path=False):
    """Windows global npm prefixes. A user installation can predate a PATH refresh."""
    if sys.platform != "win32":
        return
    dirs = list(search_dirs()) if include_path else []
    if appdata := os.getenv("APPDATA"):
        dirs.append(Path(appdata) / "npm")
    for folder in dict.fromkeys(dirs):
        if allowed(folder):
            yield folder


def fingerprint(path: Path):
    actual = local_path(path)
    st = actual.stat()
    return hashlib.sha256(
        os.fsencode(str(actual))
        + str(
            (
                st.st_dev,
                st.st_ino,
                st.st_mode,
                st.st_size,
                st.st_mtime_ns,
                st.st_ctime_ns,
            )
        ).encode()
    ).hexdigest()


def unchanged(path: Path, expected: str) -> bool:
    try:
        return fingerprint(path) == expected
    except (OSError, ValueError, RuntimeError):
        return False


def safe_file(path: Path, *, executable=True) -> Path:
    path = local_path(path)
    info = path.stat()
    if not path.is_file() or (executable and not os.access(path, os.X_OK)):
        raise PermissionError
    if os.name == "posix" and (
        info.st_uid not in {os.getuid(), 0} or info.st_mode & 0o6002
    ):
        raise PermissionError
    return path


def isolated_env():
    allowed = {
        "HOME",
        "USER",
        "LANG",
        "SYSTEMROOT",
        "SSL_CERT_FILE",
        "NODE_EXTRA_CA_CERTS",
    }
    if os.name == "nt":
        allowed.update(
            (
                "TEMP",
                "TMP",
                "USERPROFILE",
                "LOCALAPPDATA",
                "APPDATA",
                "COMSPEC",
                "PATHEXT",
            )
        )
    return {
        "PATH": environment_path(),
        **{
            k: v
            for k, v in os.environ.items()
            if k.lower().endswith("_proxy") or k.upper() in allowed
        },
    }
