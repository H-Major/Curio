"""Official npm archives, versioned independently from the repository's dependencies."""

import base64
import hashlib
import os
import shutil
import stat
import tarfile
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from db import require
from private_files import is_link

from .models import Target
from .paths import PACKAGE, local_path
from .probe import ADAPTER_VERSION

CLI_VERSION = "0.178.0"
# Exact tarball sizes and dist.integrity (SHA-512, base64) from registry.npmjs.org.
# Never accept a digest, package URL or destination from a client or a mirror.
PLATFORMS = {
    "darwin-arm64": (
        144187423,
        "q28a5045JXJ76XC+YkT/YdBg3Ua9VkycXxhK2YEO41FeTWoFA/Vypsd2xpfp6//+k8oQp9c+Enhkb0IesB0yQg==",
    ),
    "darwin-x64": (
        155586237,
        "mJ/DMpC5UqlqcO44b0x50dNb674Ml4UZA44b5CmqqCm+PFcHUdQLkwprXF/moj+6H0MFapPKN4DX6eF3kE65sA==",
    ),
    "linux-arm64": (
        162098182,
        "gWK0bE5DGVbjihSwp/gC60ihEdEx+Sdyth1mR8xojzFkLIjG24qP+5wKHPCm18/yYvudQKiey0z9KxC+ZsY5kQ==",
    ),
    "linux-x64": (
        159961158,
        "B/+rnXGqC65TJO29PE38R2W/q+fdUe3l/+EMtStML5l2+0RHWO++8U2nOYMz26CYIeXO4b/m6eQluGbi9Upb+g==",
    ),
    "win32-arm64": (
        157676187,
        "Jjm78BUZa0emHO1MzFsmj/8M+rsmyUWcBvBJwILosu0CIqCZ894YyxEAI7Z/8a7Eebd1RgUgLJ8yNPoKOhfxCA==",
    ),
    "win32-x64": (
        169649929,
        "/U9I4O4fMDw6NHxvFhgtWnE0LVnQHIOz/dE8ktVFCH/K6dE/3AeDTa2/02KJ9/Itle7zxIyTjYepypJJmLnzAg==",
    ),
}


@dataclass(frozen=True)
class Artifact:
    target: Target
    path: str
    size: int
    sha512: str

    @property
    def key(self):
        return base64.b64decode(self.sha512, validate=True).hex()

    def url(self, source: str):
        host = (
            "registry.npmjs.org" if source == "official" else "registry.npmmirror.com"
        )
        return f"https://{host}/{self.path}"

    def valid(self, stream: BinaryIO):
        if stream.seek(0, os.SEEK_END) != self.size:
            return False
        stream.seek(0)
        digest = hashlib.sha512()
        while chunk := stream.read(1024**2):
            digest.update(chunk)
        return digest.hexdigest() == self.key


ADAPTER = Artifact(
    "adapter",
    f"@agentclientprotocol/codex-acp/-/codex-acp-{ADAPTER_VERSION}.tgz",
    *(
        476994,
        "EMERhUTjDFSj1w/yt5f/dp3uSri+cn0qmrPpGE0ez5dDjdmDUouqGYKDJBcWwAcD1NXJ0CG4wspCilLct+hxuw==",
    ),
)


def cli_package() -> Artifact | None:
    if PACKAGE not in PLATFORMS:
        return None
    return Artifact(
        "cli", f"@openai/codex/-/codex-{CLI_VERSION}-{PACKAGE}.tgz", *PLATFORMS[PACKAGE]
    )


def private_dir(folder: Path):
    require(not is_link(folder), "INSTALL_INTEGRITY", 503)
    local_path(folder)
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


def cached_bytes(root: Path, item: Artifact) -> int:
    try:
        path = cache_file(root, item)
        local_path(path)
        info = path.lstat()
        if (
            stat.S_ISREG(info.st_mode)
            and info.st_nlink == 1
            and info.st_size <= item.size
        ):
            return info.st_size
    except (OSError, ValueError):
        pass
    return 0


def open_cache(root: Path, item: Artifact):
    path = cache_file(root, item)
    private_dir(path.parent)
    require(not is_link(path), "INSTALL_INTEGRITY", 503)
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


def extract(stream: BinaryIO, destination: Path):
    """Preserve the complete vendor tree, including helpers, manifests and licenses."""
    destination.mkdir(mode=0o700)
    stream.seek(0)
    total = 0
    with tarfile.open(fileobj=stream, mode="r|gz") as archive:
        for member in archive:
            parts = member.name.split("/")
            require(
                parts[0] == "package"
                and all(
                    p not in ("", ".", "..") and "\\" not in p and ":" not in p
                    for p in parts
                ),
                "INSTALL_INTEGRITY",
                503,
            )
            if member.isdir():
                continue
            total += member.size
            require(member.isfile() and total <= 1024**3, "INSTALL_INTEGRITY", 503)
            path = destination.joinpath(*parts)
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            src = archive.extractfile(member)
            if src is None:
                raise ValueError
            with src, path.open("xb") as target:
                shutil.copyfileobj(src, target, 1024**2)
            path.chmod(0o700 if member.mode & 0o111 else 0o600)
