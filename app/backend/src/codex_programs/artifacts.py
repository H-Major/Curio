"""Extract a Codex CLI or ACP npm package without running its install scripts."""

import shutil
import tarfile
from pathlib import Path
from typing import BinaryIO

from db import require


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
