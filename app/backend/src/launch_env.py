"""Read optional, allowlisted configuration from a private packaged instance."""

import os
import re
import stat
from collections.abc import MutableMapping
from pathlib import Path

from app_paths import LaunchError
from identity.storage import StorageError, require_owned

ALLOWED_KEYS = frozenset(
    {
        "CURIO_HTTPS",
        "CURIO_PORT",
        "CURIO_STRICT_PORT",
        "CURIO_TUNNEL_PORT",
        "CURIO_NO_OPEN",
        "CURIO_TLS_CERT",
        "CURIO_TLS_KEY",
        "CURIO_TLS_CA",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "NO_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
        "no_proxy",
        "CURIO_REQUIRE_HARNESS_ACCEPTANCE",
        "CURIO_CN_MIRROR",
    }
)
_LIMIT = 16 * 1024
_INVALID = "launch.env 必须是当前用户所有、大小不超过 16 KiB 的普通 UTF-8 文件。"


def _valid(info: os.stat_result) -> bool:
    return (
        stat.S_ISREG(info.st_mode)
        and info.st_nlink == 1
        and info.st_size <= _LIMIT
        and (
            os.name == "nt"
            or (info.st_uid == os.geteuid() and not info.st_mode & 0o022)
        )
    )


def _read(path: Path) -> str:
    try:
        initial = path.lstat()
    except FileNotFoundError:
        return ""
    except OSError:
        raise LaunchError(_INVALID) from None
    try:
        if not _valid(initial):
            raise ValueError
        require_owned(path)
        if os.name == "nt":
            from windows_files import open_regular

            fd = open_regular(path)
        else:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            current = os.fstat(stream.fileno())
            if not _valid(current) or not os.path.samestat(initial, current):
                raise ValueError
            raw = stream.read(_LIMIT + 1)
        if len(raw) > _LIMIT:
            raise ValueError
        return raw.decode("utf-8-sig")
    except (OSError, ValueError, StorageError):
        raise LaunchError(_INVALID) from None


def load_launch_env(
    data_dir: Path, environ: MutableMapping[str, str] | None = None
) -> dict[str, str]:
    """Validate the entire file before setting keys that the caller did not supply."""
    env = os.environ if environ is None else environ
    parsed: dict[str, str] = {}
    seen = set()
    for number, line in enumerate(_read(data_dir / "launch.env").splitlines(), start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if not separator or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            raise LaunchError(f"launch.env 第 {number} 行须使用 KEY=VALUE 格式。")
        if key not in ALLOWED_KEYS:
            raise LaunchError(f"launch.env 第 {number} 行不支持配置键 {key}。")
        identity = key.upper() if os.name == "nt" else key
        if identity in seen:
            raise LaunchError(f"launch.env 第 {number} 行重复配置 {key}。")
        if value.startswith(("'", '"')):
            if len(value) < 2 or value[-1] != value[0] or value[0] in value[1:-1]:
                raise LaunchError(f"launch.env 第 {number} 行的 {key} 引号无效。")
            value = value[1:-1]
        elif value.endswith(("'", '"')):
            raise LaunchError(f"launch.env 第 {number} 行的 {key} 引号无效。")
        if "\0" in value:
            raise LaunchError(f"launch.env 第 {number} 行的 {key} 含无效字符。")
        seen.add(identity)
        parsed[key] = value
    added = {key: value for key, value in parsed.items() if key not in env}
    env.update(added)
    return added
