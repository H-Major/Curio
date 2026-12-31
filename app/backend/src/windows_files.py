"""Local Windows paths. Check drive type before inspecting any path component."""

import os
import re
from contextlib import ExitStack, contextmanager, suppress
from importlib import import_module
from pathlib import Path, PureWindowsPath


def component(name: str) -> bool:
    return bool(
        name
        and not name.endswith((" ", "."))
        and not re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
        and not PureWindowsPath(name).is_reserved()
    )


def local(path: PureWindowsPath) -> bool:
    # Reject UNC, device namespaces and drive-relative paths before any I/O.
    if not re.fullmatch(r"[A-Za-z]:\\", path.anchor) or not all(
        component(name) for name in path.parts[1:]
    ):
        return False
    return import_module("win32file").GetDriveType(path.anchor) == 3  # DRIVE_FIXED


def checked(path: Path):
    if not local(PureWindowsPath(path)):
        raise ValueError("Expected a local path")


def extended(path: Path) -> Path:
    """Internal Win32 spelling only, never an input accepted by checked()."""
    checked(path)
    return Path("\\\\?\\" + str(path))


def io_path(path: Path) -> Path:
    # Account for surrogate pairs and the legacy directory creation limit.
    if os.name == "nt" and len(str(path).encode("utf-16-le")) >= 2 * 240:
        return extended(path)
    return path


def installed_apps(name: str):
    """Read only the named installation from the standard uninstall registers."""
    winreg = import_module("winreg")

    def value(key, field):
        with suppress(OSError):
            result, kind = winreg.QueryValueEx(key, field)
            if kind == winreg.REG_SZ and isinstance(result, str):
                return result.strip()
        return ""

    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        with (
            suppress(OSError),
            winreg.OpenKey(hive, r"Software\Microsoft\Windows\CurrentVersion\Uninstall") as root,
        ):
            for index in range(winreg.QueryInfoKey(root)[0]):
                with (
                    suppress(OSError, ValueError),
                    winreg.OpenKey(root, winreg.EnumKey(root, index)) as key,
                ):
                    if value(key, "DisplayName") != name:
                        continue
                    folder = value(key, "InstallLocation")
                    if folder:
                        yield Path(folder.strip('"'))
                    elif icon := value(key, "DisplayIcon"):
                        yield Path(re.sub(r",\s*-?\d+$", "", icon).strip('"')).parent


def _pin(stack, path, directory):
    api = import_module("win32file")
    # Pin every parent against rename/replacement. Deny writers on the leaf.
    flags = 0x00200000 | (0x02000000 if directory else 0)
    handle = api.CreateFile(
        str(io_path(path)),
        0x80 if directory else api.GENERIC_READ,
        api.FILE_SHARE_READ | (api.FILE_SHARE_WRITE if directory else 0),
        None,
        api.OPEN_EXISTING,
        flags,
        None,
    )
    stack.callback(handle.Close)
    info = api.GetFileInformationByHandle(handle)
    if (
        info[0] & 0x400
        or bool(info[0] & 0x10) != directory
        or (not directory and info[7] != 1)
    ):
        raise ValueError("Unexpected file type or link")
    return handle


@contextmanager
def pinned(path: Path, *, directory=False, package: Path | None = None):
    """Retain no-delete handles while the caller uses the verified path."""
    checked(path)
    if package is not None and (
        directory
        or package not in path.parents
        or package.parent.parts[1:]
        not in (("WindowsApps",), ("Program Files", "WindowsApps"))
    ):
        raise ValueError("invalid Store package root")
    api = import_module("pywintypes")
    with ExitStack() as stack:
        try:
            for parent in reversed(path.parents):
                if parent.name and (package is None or parent.is_relative_to(package)):
                    _pin(stack, parent, True)
            handle = _pin(stack, path, directory)
            if package is not None:
                # WindowsApps can deny even attribute handles. The package and
                # children are pinned. Check the actual kernel target as well.
                actual = import_module("win32file").GetFinalPathNameByHandle(handle, 0)
                if Path(actual.removeprefix("\\\\?\\")) != path:
                    raise ValueError("unexpected package resolution")
        except api.error as exc:
            if exc.winerror in (2, 3):
                raise FileNotFoundError(str(path)) from None
            raise PermissionError("Cannot pin local file") from None
        yield handle


def open_regular(path: Path, *, package: Path | None = None):
    """Transfer a pinned read handle to the CRT without reopening the name."""
    with pinned(path, package=package) as handle:
        fd = import_module("msvcrt").open_osfhandle(
            int(handle),
            os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0),
        )
        handle.Detach()
        return fd


def publish(temp: Path, path: Path):
    """The file has already been flushed. Request write-through on replacement."""
    if temp.parent != path.parent:
        raise ValueError("Unexpected staging directory")
    api = import_module("win32file")
    with pinned(path.parent, directory=True):
        try:
            api.MoveFileEx(str(temp), str(path), 0x1 | 0x8)
        except import_module("pywintypes").error as exc:
            raise OSError("Cannot commit Windows file") from exc


def current_sid():
    api = import_module("win32api")
    security = import_module("win32security")
    token = security.OpenProcessToken(api.GetCurrentProcess(), 8)  # TOKEN_QUERY
    try:
        sid = security.GetTokenInformation(token, security.TokenUser)[0]
        return security.ConvertSidToStringSid(sid)
    finally:
        token.Close()


@contextmanager
def pin_tree():
    """Keep common ancestors pinned for one synchronous, bounded package scan."""
    api = import_module("pywintypes")
    directories = set()
    with ExitStack() as stack:

        @contextmanager
        def stream(path: Path):
            checked(path)
            with ExitStack() as leaf:
                try:
                    for parent in reversed(path.parents):
                        if parent.name and str(parent) not in directories:
                            _pin(stack, parent, True)
                            directories.add(str(parent))
                    handle = _pin(leaf, path, False)
                    fd = import_module("msvcrt").open_osfhandle(
                        int(handle), os.O_RDONLY | getattr(os,"O_BINARY",0) | getattr(os,"O_NOINHERIT",0)
                    )
                    handle.Detach()
                except api.error as exc:
                    raise PermissionError("Cannot pin package file") from exc
                with os.fdopen(fd, "rb") as src:
                    yield src

        yield stream
