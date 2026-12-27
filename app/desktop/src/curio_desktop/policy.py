"""Small, platform-independent rules shared by the two native adapters."""

import hashlib
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

ID = r"[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}"
ROUTE = re.compile(rf"/(?:projects/{ID}|trees/{ID}/branches/{ID})")
HOSTS = {"production": "localhost", "development": "curio-dev.localhost"}


@dataclass(frozen=True)
class Launch:
    run: Path
    id: str
    mode: str
    port: int
    https: bool

    @classmethod
    def parse(cls, line: bytes):
        data = json.loads(line)
        run = Path(data["run"])
        # Launchers predating the protocol flag always served HTTPS.
        https = data.get("https", True)
        if (
            not run.is_absolute()
            or run.name != ".launcher"
            or ".." in run.parts
            or not re.fullmatch("[a-f0-9]{32}", data["id"])
            or data["mode"] not in HOSTS
            or type(data["port"]) is not int
            or not 1 <= data["port"] <= 65535
            or type(https) is not bool
        ):
            raise ValueError("Invalid launch")
        return cls(run, data["id"], data["mode"], data["port"], https)

    @property
    def origin(self):
        scheme, default = ("https", 443) if self.https else ("http", 80)
        suffix = "" if self.port == default else f":{self.port}"
        return f"{scheme}://{HOSTS[self.mode]}{suffix}"

    @property
    def key(self) -> str:
        identity = os.fsencode(os.path.normcase(self.run.parent.resolve()))
        return hashlib.sha256(
            identity + b"\0" + self.origin.encode("ascii")
        ).hexdigest()

    @property
    def identifier(self) -> str:
        # Stable WebKit identifier. No machine path, token or account data.
        return str(UUID(hex=self.key[:32], version=4))

    def owns(self, url: str) -> bool:
        return (
            url.startswith(self.origin + "/")
            and "\\" not in url
            and not any(ord(c) < 32 for c in url)
        )

    def browser_url(self, url: str) -> str:
        # Reconstruct from the two allowlisted routes; never forward raw URLs.
        if self.owns(url):
            path = urlsplit(url).path
            if ROUTE.fullmatch(path):
                return self.origin + path
        return self.origin + "/app"

    def current(self, *, ready: bool = False) -> bool:
        try:
            state = json.loads((self.run / "runtime.json").read_bytes())
            return (
                isinstance(state, dict)
                and state.get("id") == self.id
                and state.get("mode", "production") == self.mode
                and state.get("port") == self.port
                and state.get("https", True) is self.https
                and (not ready or state.get("ready", True) is True)
            )
        except (OSError, ValueError):
            return False


def external(url: str) -> bool:
    if not url or "\\" in url or any(ord(c) <= 32 for c in url):
        return False
    try:
        parts = urlsplit(url)
        if parts.scheme == "mailto":
            return bool(parts.path) and not parts.netloc
        return bool(
            parts.scheme in {"http", "https"}
            and parts.hostname
            and parts.username is None
            and parts.password is None
        )
    except ValueError:
        return False


def private(path: Path) -> Path:
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.is_symlink() or path.is_junction() or not path.is_dir():
        raise ValueError("Invalid local directory")
    if os.name != "nt" and (
        path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077
    ):
        raise ValueError("Insecure local directory")
    return path


def profile(launch: Launch) -> Path:
    base = (
        Path(os.environ["LOCALAPPDATA"])
        if sys.platform == "win32"
        else Path.home() / "Library/Application Support"
    )
    for name in ("Curio", "Desktop", "profiles", launch.key):
        base = private(base / name)
    return base


def geometry(saved, screens):
    """Use only a reachable rectangle, even after changing displays or DPI."""
    x, y, w, h = screens[0]
    if (
        isinstance(saved, list)
        and len(saved) == 4
        and all(type(n) is int for n in saved)
    ):
        left, top, width, height = saved
        for sx, sy, sw, sh in screens:
            if (
                sx <= left < sx + sw
                and sy <= top < sy + sh
                and 760 <= width <= sw
                and 560 <= height <= sh
            ):
                return (
                    min(left, sx + sw - width),
                    min(top, sy + sh - height),
                    width,
                    height,
                )
    width, height = min(w, 1280), min(h, 840)
    return x + (w - width) // 2, y + (h - height) // 2, width, height
