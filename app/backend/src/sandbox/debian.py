"""Speed up an eligible APT install without changing sources or trusting a mirror.

The unprivileged downloader checks the distribution index hash and serves one
immutable archive on loopback. APT still resolves the package by name and
checks it against its own signed indices. No user-writable file or source list
is passed to a privileged process. Other transports use the system installer.
"""

import asyncio
import hashlib
import os
import platform
import re
import stat
import subprocess
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO
from urllib.parse import urlsplit

import httpx

from db import Fault, require

from .models import Installation, Source


@dataclass(frozen=True)
class Package:
    host: str
    path: str
    pool: str
    repository: str
    version: str
    arch: str
    size: int
    digest: str

    def sources(self, source: Source):
        if source == "domestic_first":
            for host in ("mirrors.tuna.tsinghua.edu.cn", "mirrors.ustc.edu.cn"):
                yield "domestic", f"https://{host}/{self.repository}/{self.pool}"
        base = {
            "ubuntu": "archive.ubuntu.com/ubuntu",
            "ubuntu-ports": "ports.ubuntu.com/ubuntu-ports",
            "debian": "deb.debian.org/debian",
        }[self.repository]
        yield "official", f"https://{base}/{self.pool}"


def package() -> Package | None:
    try:
        distro = platform.freedesktop_os_release().get("ID")
        if distro not in ("debian", "ubuntu"):
            return None

        def query(*cmd):
            return subprocess.check_output(
                cmd,
                text=True,
                timeout=8,
                cwd="/",
                stdin=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env={"PATH": "/usr/bin:/bin", "LANG": "C"},
            )

        meta = dict(
            line.split(": ", 1)
            for line in query(
                "/usr/bin/apt-cache", "--no-all-versions", "show", "bubblewrap"
            ).splitlines()
            if ": " in line and not line.startswith(" ")
        )
        # APT is the authority on the actual distribution, version and architecture.
        target = query("/usr/bin/apt-get", "--print-uris", "download", "bubblewrap")
        parsed = urlsplit(target.split("'")[1])
        host = parsed.hostname
        arch = meta["Architecture"]
        size = int(meta["Size"])
        if not (
            parsed.scheme == "http"
            and parsed.port in (None, 80)
            and not parsed.username
            and not parsed.password
            and not parsed.query
            and not parsed.fragment
            and host
            and re.fullmatch(r"[A-Za-z0-9.-]+", host)
            and re.fullmatch(r"[a-z0-9-]+", arch)
            and re.fullmatch(r"[A-Za-z0-9.+~:-]+", meta["Version"])
            and re.fullmatch(
                r"pool/[a-z-]+/b/bubblewrap", meta["Filename"].rsplit("/", 1)[0]
            )
            and meta["Filename"].endswith(f"/bubblewrap_{meta['Version']}_{arch}.deb")
            and parsed.path.endswith("/" + meta["Filename"])
            and re.fullmatch(r"[a-f0-9]{64}", meta["SHA256"])
            and 0 < size < 4_000_000
        ):
            return None
        repo = (
            "ubuntu-ports"
            if distro == "ubuntu" and arch not in ("amd64", "i386")
            else distro
        )
        return Package(
            host,
            parsed.path,
            meta["Filename"],
            repo,
            meta["Version"],
            arch,
            size,
            meta["SHA256"],
        )
    except (KeyError, IndexError, ValueError, OSError, subprocess.SubprocessError):
        return None


async def download(
    item: Package, directory: Path, source: Source, progress: Installation
) -> bytes:
    cache = directory / "sandbox-cache"
    require(not cache.is_symlink(), "INSTALL_INTEGRITY", 503)
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = hashlib.sha256(
        f"{item.version}:{item.arch}:{item.digest}".encode()
    ).hexdigest()
    # Never truncate through a link. Keep the validated descriptor for every
    # retry, including after awaiting a network read.
    folder = os.open(cache, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        fd = os.open(
            f"{key}.part",
            os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR | os.O_NONBLOCK,
            0o600,
            dir_fd=folder,
        )
    except OSError:
        raise Fault("INSTALL_INTEGRITY", 503) from None
    finally:
        os.close(folder)
    with os.fdopen(fd, "r+b") as stream:
        info = os.fstat(fd)
        require(
            stat.S_ISREG(info.st_mode)
            and info.st_nlink == 1
            and info.st_uid == os.getuid(),
            "INSTALL_INTEGRITY",
            503,
        )
        return await transfer(item, stream, source, progress)


async def transfer(
    item: Package, stream: BinaryIO, source: Source, progress: Installation
) -> bytes:
    progress.total = item.size
    progress.source = "cache"

    def verified():
        progress.downloaded = stream.seek(0, os.SEEK_END)
        if progress.downloaded < item.size:
            return None
        progress.stage = "verifying"
        progress.cancellable = False
        stream.seek(0)
        data = stream.read(item.size + 1)
        if len(data) == item.size and hashlib.sha256(data).hexdigest() == item.digest:
            return data
        stream.seek(0)
        stream.truncate()
        progress.downloaded = 0
        return None

    if data := verified():
        return data
    integrity = False
    async with httpx.AsyncClient(trust_env=False, timeout=10) as client:
        for name, url in item.sources(source):
            progress.source = name
            for _ in range(2):
                offset = stream.seek(0, os.SEEK_END)
                progress.stage = "downloading"
                progress.cancellable = True
                headers = {"Accept-Encoding": "identity"}
                if offset:
                    headers["Range"] = f"bytes={offset}-"
                try:
                    async with (
                        asyncio.timeout(25),
                        client.stream("GET", url, headers=headers) as res,
                    ):
                        if res.status_code == 200:
                            stream.seek(0)
                            stream.truncate()
                        elif res.status_code != 206 or res.headers.get(
                            "content-range"
                        ) != (f"bytes {offset}-{item.size - 1}/{item.size}"):
                            break
                        async for block in res.aiter_raw():
                            if stream.tell() + len(block) > item.size:
                                integrity = True
                                break
                            stream.write(block)
                            progress.downloaded = stream.tell()
                except (httpx.HTTPError, TimeoutError):
                    if data := verified():
                        return data
                    continue
                if data := verified():
                    return data
                if not progress.downloaded:
                    integrity = True
                    # A stale partial file may only fail once the remainder
                    # arrives. Retry from zero with the same trusted digest.
                    if not offset:
                        break
    raise Fault("INSTALL_INTEGRITY" if integrity else "INSTALL_NETWORK", 503)


@asynccontextmanager
async def serve(item: Package, directory: Path, source: Source, progress: Installation):
    data = await download(item, directory, source, progress)

    async def archive(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        # Only APT's exact package path is served. No forwarding or files.
        try:
            async with asyncio.timeout(10):
                request = (await reader.readuntil(b"\r\n\r\n")).decode("ascii")
                method, uri, _ = request.split("\r\n", 1)[0].split(" ")
                url = urlsplit(uri)
                if (
                    method != "GET"
                    or url.scheme != "http"
                    or url.username is not None
                    or url.password is not None
                    or url.port not in (None, 80)
                    or url.query
                    or url.fragment
                    or url.hostname != item.host
                    or url.path != item.path
                ):
                    writer.write(b"HTTP/1.1 404 Not Found\r\nConnection: close\r\n\r\n")
                else:
                    progress.stage = "installing"
                    writer.write(
                        f"HTTP/1.1 200 OK\r\nContent-Length: {len(data)}\r\nConnection: close\r\n\r\n".encode()
                        + data
                    )
                await writer.drain()
        except (OSError, ValueError, EOFError, asyncio.LimitOverrunError):
            pass
        finally:
            writer.close()
            with suppress(OSError):
                await writer.wait_closed()

    async with await asyncio.start_server(
        archive, "127.0.0.1", 0, limit=8192
    ) as server:
        port = server.sockets[0].getsockname()[1]
        yield f"Acquire::http::Proxy::{item.host}=http://127.0.0.1:{port}"
