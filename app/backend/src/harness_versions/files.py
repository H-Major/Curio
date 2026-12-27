"""Only client-defined locations. Keep resumable files under their content digest."""

import hashlib
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from codex_programs.paths import local_path
from db import Fault, require
from private_files import is_link
from windows_files import io_path

from . import layout
from .metadata import Component, Package


def archive_name(platform: str) -> str:
    return platform + (".tar.gz" if platform.startswith("linux-") else ".zip")


def google_path(platform: str, version: str, build: str) -> str:
    folder = platform.replace("arm64", "arm")
    name = platform.replace("darwin", "mac").replace("-", "_")
    ext = ".exe" if platform.startswith("windows-") else ".tar.gz"
    return f"https://storage.googleapis.com/antigravity-public/antigravity-cli/{version}-{build}/{folder}/cli_{name}{ext}"


def registry_path(target: Component, platform: str, version: str) -> str:
    if target == "cli":
        package = platform.removesuffix("-musl").replace("windows-", "win32-")
        return f"@openai/codex/-/codex-{version}-{package}.tgz"
    if target == "adapter":
        return f"@agentclientprotocol/codex-acp/-/codex-acp-{version}.tgz"
    return f"@opencode/cli-{platform}/-/cli-{platform}-{version}.tgz"


@dataclass(frozen=True)
class Artifact:
    target: Component
    package: Package
    platform: str

    @property
    def size(self):
        return self.package.size

    @property
    def key(self):
        return self.package.key

    def url(self, source: str):
        version = self.package.version
        profile = layout.profile(self.target)
        if profile == "wheel" or self.package.origin == "pypi":
            wheel = self.package.wheel
            if (
                not wheel
                or profile != "wheel"
                or (source != "official" and not self.package.mirror)
            ):
                raise Fault("INSTALL_INTEGRITY", 503)
            root = (
                "https://files.pythonhosted.org"
                if source == "official"
                else "https://mirrors.aliyun.com/pypi"
            )
            return f"{root}/packages/{wheel.location}/{wheel.filename}"
        if profile == "google_cli" and self.package.origin == "github":
            from harness_plugins.antigravity.releases import archive_url

            require(
                source == "official" and self.platform == "linux-x64",
                "INSTALL_INTEGRITY",
                503,
            )
            return archive_url(self.platform, version)
        if self.package.origin == "google" or profile == "google_cli":
            require(
                profile == "google_cli"
                and source == "official"
                and self.package.origin == "google"
                and self.package.build,
                "INSTALL_INTEGRITY",
                503,
            )
            assert self.package.build
            return google_path(self.platform, version, self.package.build)
        if self.package.origin == "github":
            require(
                profile == "github_cli" and source == "official",
                "INSTALL_INTEGRITY",
                503,
            )
            return f"https://github.com/anomalyco/opencode/releases/download/v{version}/opencode-{archive_name(self.platform)}"
        host = (
            "registry.npmjs.org" if source == "official" else "registry.npmmirror.com"
        )
        return f"https://{host}/{registry_path(self.target, self.platform, version)}"

    def valid(self, stream: BinaryIO):
        if stream.seek(0, os.SEEK_END) != self.size:
            return False
        stream.seek(0)
        digest = (
            hashlib.sha512()
            if self.package.origin in ("npm", "google")
            else hashlib.sha256()
        )
        while chunk := stream.read(1024**2):
            digest.update(chunk)
        return digest.hexdigest() == self.key


def entry_digest(path: Path) -> str:
    require(
        not is_link(path) and path.is_file() and path.stat().st_nlink == 1,
        "INSTALL_INTEGRITY",
        503,
    )
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def private_dir(folder: Path):
    require(not is_link(folder), "INSTALL_INTEGRITY", 503)
    local_path(folder)
    folder = io_path(folder)
    folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    require(folder.is_dir() and not is_link(folder), "INSTALL_INTEGRITY", 503)
    if os.name == "posix":
        st = folder.stat()
        require(
            st.st_uid == os.getuid() and not st.st_mode & 0o022,
            "INSTALL_PERMISSION",
            503,
        )


def cache_file(root: Path, item: Artifact) -> Path:
    return root / "cache" / f"{item.key}.part"


def existing(root: Path, item: Artifact) -> Path:
    path = cache_file(root, item)
    if (
        item.package.origin == "github"
        and layout.profile(item.target) == "github_cli"
        and not io_path(path).exists()
    ):
        previous = (
            root / "bin" / f"{item.package.version}-{archive_name(item.platform)}.part"
        )
        if (
            not is_link(io_path(previous.parent))
            and not is_link(io_path(previous))
            and io_path(previous).is_file()
        ):
            return previous
    return path


def cached_bytes(root: Path, item: Artifact) -> int:
    try:
        path = existing(root, item)
        local_path(path)
        path = io_path(path)
        info = path.lstat()
        if (
            stat.S_ISREG(info.st_mode)
            and not is_link(path.parent)
            and not is_link(path)
            and info.st_nlink == 1
            and info.st_size <= item.size
        ):
            return info.st_size
    except (OSError, ValueError):
        pass
    return 0


def open_cache(root: Path, item: Artifact):
    private_dir(root / "cache")
    path = io_path(cache_file(root, item))
    require(not is_link(path), "INSTALL_INTEGRITY", 503)
    old = io_path(existing(root, item))
    if old != path and cached_bytes(root, item):
        # Claim the old GitHub prefix only on an explicit install. Verify the
        # whole archive before extracting, even if it looks complete.
        old.rename(path)
    flags = (
        os.O_CREAT
        | os.O_RDWR
        | getattr(os, "O_BINARY", 0)
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
    )
    fd = os.open(path, flags, 0o600)
    try:
        info = os.fstat(fd)
        require(
            stat.S_ISREG(info.st_mode)
            and info.st_nlink == 1
            and (os.name == "nt" or info.st_uid == os.getuid()),
            "INSTALL_INTEGRITY",
            503,
        )
        if os.name == "posix":
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        else:
            import msvcrt

            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        return os.fdopen(fd, "r+b")
    except BaseException:
        os.close(fd)
        raise


def remove_complete(root: Path, item: Artifact):
    """Only prune a complete, known digest. Never adopt an old path or truncate a partial."""
    path = io_path(cache_file(root, item))
    if not path.is_file() or cached_bytes(root, item) != item.size:
        return
    with open_cache(root, item) as stream:
        stamp = os.fstat(stream.fileno())
        if not item.valid(stream):
            return
    current = path.lstat()
    if (
        os.path.samestat(stamp, current)
        and current.st_size == stamp.st_size
        and current.st_mtime_ns == stamp.st_mtime_ns
        and current.st_nlink == 1
    ):
        path.unlink()
