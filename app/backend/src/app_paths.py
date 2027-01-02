"""Application layout shared by the launcher, version checks and Node bootstrap."""

import json
import os
import re
import stat
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from private_files import is_link

PACKAGE_MARKER = "curio-package.json"
_ROOT = Path(__file__).resolve().parents[3]
_VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")
_PACKAGE_ERROR = "Curio 安装目录或 curio-package.json 无效，请重新安装。"


class LaunchError(Exception):
    """Only static, non-sensitive diagnostics can be shown by the launcher."""


def _version(value: object) -> str:
    if not isinstance(value, str) or not _VERSION.fullmatch(value):
        raise ValueError("version")
    return value


def _layout() -> tuple[Path, dict[str, Any] | None]:
    override = os.environ.get("CURIO_APP_ROOT")
    root = Path(override) if override is not None else _ROOT
    marker = root / PACKAGE_MARKER
    try:
        if not root.is_absolute() or ".." in root.parts:
            raise ValueError
        if override is not None and (
            any(is_link(p) for p in (root, *root.parents)) or not root.is_dir()
        ):
            raise ValueError
        try:
            info = marker.lstat()
        except FileNotFoundError:
            if override is not None or os.getenv("CURIO_PACKAGED") == "1":
                raise ValueError from None
            return root, None
        if is_link(marker) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError
        with marker.open("rb") as stream:
            raw = stream.read(16 * 1024 + 1)
        if len(raw) > 16 * 1024:
            raise ValueError
        meta = json.loads(raw)
        if (
            not isinstance(meta, dict)
            or type(meta.get("schema_version")) is not int
            or meta["schema_version"] != 1
            or meta["target"] not in ("windows-x64", "windows-arm64", "linux-x64", "linux-arm64", "macos-arm64")
            or not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", meta["format"])
            or not re.fullmatch(r"3\.12\.[0-9]+", meta["python_version"])
            or not re.fullmatch(r"[0-9a-f]{64}", meta["node_sha256"])
            or not meta["built_at"].endswith("Z")
        ):
            raise ValueError
        datetime.fromisoformat(meta["built_at"])
        _version(meta["version"])
        return root, meta
    except (AttributeError, KeyError, OSError, ValueError, TypeError):
        raise LaunchError(_PACKAGE_ERROR) from None


def packaged() -> bool:
    return package_meta() is not None


def app_root() -> Path:
    return _layout()[0]


def package_meta() -> dict[str, Any] | None:
    return _layout()[1]


def app_version() -> str:
    root, meta = _layout()
    if meta is not None:
        return meta["version"]
    return _version(
        json.loads((root / "app/frontend/package.json").read_bytes())["version"]
    )


def frontend_dist() -> Path:
    return app_root() / "app/frontend/dist"


def bundled_node() -> Path | None:
    root, meta = _layout()
    if meta is None:
        return None
    folder = root / "runtime/node"
    names = ("node.exe",) if sys.platform == "win32" else ("node", "bin/node")
    for name in names:
        path = folder / name
        if (
            not any(is_link(p) for p in (path, *path.parents) if p.is_relative_to(root))
            and path.is_file()
        ):
            return path
    return None


def _env_dir(name: str, default: Path) -> Path:
    path = Path(os.getenv(name, ""))
    return path if path.is_absolute() else default


def default_data_root() -> Path:
    home = Path.home()
    if not packaged():
        return home / ".curio-local"
    if sys.platform == "win32":
        return _env_dir("LOCALAPPDATA", home / "AppData/Local") / "Curio"
    if sys.platform == "darwin":
        return home / "Library/Application Support/Curio"
    return _env_dir("XDG_DATA_HOME", home / ".local/share") / "curio"


def default_instance_dir() -> Path:
    return default_data_root() / "instance"


def default_https_root() -> Path:
    return default_data_root() / "https"


def check_writable_path(path: Path):
    """Reject links and installation paths before creating writable directories."""
    invalid = "请使用安装目录之外、不含链接的本地绝对目录。"
    if not path.is_absolute() or ".." in path.parts or path.is_relative_to(app_root()):
        raise LaunchError(invalid)
    if sys.platform == "win32":
        from windows_files import local

        if not local(path):
            raise LaunchError(invalid)
    if any(is_link(p) for p in (path, *path.parents)):
        raise LaunchError(invalid)


def writable_tools_dir(data: Path | None = None) -> Path:
    root, meta = _layout()
    if meta is None:
        return (
            root
            / ".local"
            / {"win32": "windows", "darwin": "macos"}.get(sys.platform, "")
        )
    home = Path.home()
    if sys.platform == "win32":
        folder = default_data_root() / "runtime-cache"
    elif sys.platform == "darwin":
        folder = home / "Library/Caches/Curio/runtime"
    else:
        folder = _env_dir("XDG_CACHE_HOME", home / ".cache") / "curio/runtime"
    check_writable_path(folder)
    instance = (
        data
        if data is not None
        else Path(os.getenv("CURIO_DATA") or default_instance_dir())
    )
    if folder.is_relative_to(instance) or instance.is_relative_to(folder):
        raise LaunchError("运行时缓存目录与实例数据目录不能相互包含。")
    return folder


def desktop_command() -> list[str]:
    root, meta = _layout()
    desktop = root / "app/desktop"
    if meta is not None:
        if sys.platform == "darwin":
            python = root.parent / "Helpers/Curio.app/Contents/MacOS/Curio"
        else:
            python = sys.executable
    elif sys.platform == "win32":
        python = desktop / ".venv/Scripts/python.exe"
    else:
        return [str(root / ".local/macos/Curio.app/Contents/MacOS/Curio"), "--attach"]
    return [str(python), "-I", "-B", str(desktop / "start.py"), "--attach"]


def desktop_env_overlay() -> dict[str, str]:
    root, meta = _layout()
    if meta is None:
        return {}
    return {
        "CURIO_APP_ROOT": str(root),
        "CURIO_DESKTOP_SITE": str(root / "desktop-site"),
    }


def desktop_icon() -> Path:
    root, meta = _layout()
    return root / (
        "assets/curio.ico" if meta is not None else ".local/windows/curio.ico"
    )
