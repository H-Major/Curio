"""Extract one OpenCode executable. Launch and profile changes belong to the provider."""

import os
import shutil
import stat
import tarfile
import zipfile
from pathlib import Path
from typing import BinaryIO

from db import require
from harness_versions import files, metadata

EXE = "opencode.exe" if os.name == "nt" else "opencode"


def archive_name():
    return files.archive_name(metadata.system())


def extract(stream: BinaryIO, folder: Path, item: files.Artifact):
    folder.mkdir(mode=0o700)
    destination = folder / EXE
    stream.seek(0)
    expected = "package/bin/" + EXE if item.package.origin == "npm" else EXE
    limit = 1024**3
    if item.package.origin == "github" and archive_name().endswith(".zip"):
        with zipfile.ZipFile(stream) as z:
            require(len(z.infolist()) == 1, "INSTALL_INTEGRITY", 503)
            member = z.infolist()[0]
            require(
                member.filename == expected
                and 0 < member.file_size <= limit
                and not stat.S_ISLNK(member.external_attr >> 16),
                "INSTALL_INTEGRITY",
                503,
            )
            with z.open(member) as src, destination.open("xb") as dest:
                shutil.copyfileobj(src, dest, 1024**2)
    else:
        with tarfile.open(fileobj=stream, mode="r|gz") as archive:
            for part in archive:
                name = part.name.removeprefix("./")
                # macOS and Windows npm tarballs explicitly list these two
                # directories. Never materialize a directory supplied by the archive.
                if part.isdir() and item.package.origin == "npm":
                    require(
                        name in ("package", "package/bin") and part.size == 0,
                        "INSTALL_INTEGRITY",
                        503,
                    )
                    continue
                require(
                    part.isfile() and 0 < part.size <= limit, "INSTALL_INTEGRITY", 503
                )
                limit -= part.size
                if name == expected:
                    output = destination
                else:
                    require(
                        name
                        in (
                            "package/package.json",
                            "package/README.md",
                            "package/LICENSE",
                        ),
                        "INSTALL_INTEGRITY",
                        503,
                    )
                    output = folder / name.split("/")[1]
                require(not output.exists(), "INSTALL_INTEGRITY", 503)
                data = archive.extractfile(part)
                if data is None:
                    raise ValueError
                with data, output.open("xb") as dest:
                    shutil.copyfileobj(data, dest, 1024**2)
    require(destination.is_file(), "INSTALL_INTEGRITY", 503)
    destination.chmod(0o700)
