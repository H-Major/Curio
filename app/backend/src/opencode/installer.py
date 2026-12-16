"""Install a pinned release in the application directory only after verification."""

import hashlib
import os
import platform
import shutil
import tarfile
import tempfile
import time
import zipfile
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from db import Fault, require

# Size and SHA256 from github.com/anomalyco/opencode/releases/tag/v2.5.1
RELEASE = "2.5.1"
SEGMENT = 2 * 1024 * 1024
PARALLEL = 4
EXE = "opencode.exe" if os.name == "nt" else "opencode"
ARCHIVES = {
    "linux-x64.tar.gz": (
        134247627,
        "44fb9fb3de611c98ea42a1f5b5fc016952044f69afafd392b86f867b64291def",
    ),
    "linux-arm64.tar.gz": (
        132082464,
        "6afc1b953127381518082622e338aec53d4f11f4840d99c3123e3b8845f23372",
    ),
    "linux-x64-musl.tar.gz": (
        133692939,
        "f63eb18f629813fa5a79585c054964bbb85d28423a70ca2602d1949b43c16ed2",
    ),
    "linux-arm64-musl.tar.gz": (
        130989675,
        "befa94dd732dbb13cfc10c01bb5c84cba25885ee82b4fa8edf656d6958ff96d7",
    ),
    "darwin-x64.zip": (
        118561340,
        "efc0f085c91830c1de26c9022b1e0f4e620695a66f0ff4dc6070afa0236d14a2",
    ),
    "darwin-arm64.zip": (
        118286994,
        "f24bb17c7176a9064827b5098d953583aed4df89b01432ae99abfe3e6068e5ca",
    ),
    "windows-x64.zip": (
        135743746,
        "0072544b2a8bc9c8abbd866c7989bf41e70e8ff003b077acec8edbe63e7fe430",
    ),
    "windows-arm64.zip": (
        128420133,
        "a541edc0d6fd12d8ce5c3c768edbbeb92810dc0bb7b56e44b7909a2f3b8f759c",
    ),
}


def archive_name():
    system = platform.system().lower()
    arch = platform.machine().lower()
    arch = {"amd64": "x64", "x86_64": "x64", "aarch64": "arm64"}.get(arch, arch)
    suffix = ".zip"
    if system == "linux":
        musl = any(Path("/lib").glob("ld-musl-*.so.1"))
        suffix = ("-musl" if musl else "") + ".tar.gz"
    return f"{system}-{arch}{suffix}"


def progress(root: Path) -> tuple[int, int]:
    name = archive_name()
    if name not in ARCHIVES:
        return 0, 0
    size, _ = ARCHIVES[name]
    part = root / "bin" / f"{RELEASE}-{name}.part"
    try:
        return part.stat().st_size, size
    except FileNotFoundError:
        return 0, size


def segment(client: httpx.Client, url: httpx.URL, total: int, start: int) -> bytearray:
    """Fetch one bounded range, resuming the in-memory prefix on a slow link."""
    end = min(start + SEGMENT, total)
    data = bytearray()
    for _ in range(6):
        offset = start + len(data)
        headers = {"Accept-Encoding": "identity", "Range": f"bytes={offset}-{end - 1}"}
        try:
            with client.stream("GET", url, headers=headers) as res:
                res.raise_for_status()
                require(
                    res.status_code == 206
                    and res.headers.get("content-range")
                    == f"bytes {offset}-{end - 1}/{total}",
                    "OPENCODE_INSTALL",
                    503,
                )
                until = time.monotonic() + 15
                for block in res.iter_bytes():
                    require(
                        start + len(data) + len(block) <= end, "OPENCODE_INSTALL", 503
                    )
                    data.extend(block)
                    if time.monotonic() > until:
                        break
        except httpx.TransportError:
            pass
        if start + len(data) == end:
            return data
    raise httpx.ReadError("incomplete release segment")


def transfer(package: Path, name: str, total: int, start: int) -> None:
    url = f"https://github.com/anomalyco/opencode/releases/download/v{RELEASE}/opencode-{name}"
    end = min(start + SEGMENT, total)
    headers = {"Accept-Encoding": "identity"}
    if end < total:
        headers["Range"] = f"bytes={start}-{end - 1}"
    elif start:
        headers["Range"] = f"bytes={start}-"
    with httpx.stream(
        "GET", url, headers=headers, follow_redirects=True, timeout=20
    ) as res:
        res.raise_for_status()
        asset = res.url
        require(asset.scheme == "https", "OPENCODE_INSTALL", 503)
        partial = res.status_code == 206
        if partial:
            require(
                res.headers.get("content-range") == f"bytes {start}-{end - 1}/{total}",
                "OPENCODE_INSTALL",
                503,
            )
        else:
            require(res.status_code == 200, "OPENCODE_INSTALL", 503)
            end = total
        with package.open("ab" if partial else "wb") as out:
            until = time.monotonic() + 15
            for part in res.iter_bytes():
                require(out.tell() + len(part) <= end, "OPENCODE_INSTALL", 503)
                out.write(part)
                if partial and time.monotonic() > until:
                    break
            end = out.tell()
    if not partial or end >= total:
        return
    # Only append in byte order. At most PARALLEL chunks are ever buffered and
    # a failed or interrupted install leaves a contiguous prefix for next time.
    # Reuse the resolved release URL and connections for this transfer only.
    with (
        package.open("ab") as out,
        httpx.Client(timeout=15) as client,
        ThreadPoolExecutor(max_workers=PARALLEL) as pool,
    ):
        pending = deque()
        for offset in range(end, total, SEGMENT):
            pending.append(pool.submit(segment, client, asset, total, offset))
            if len(pending) == PARALLEL:
                out.write(pending.popleft().result())
        for future in pending:
            out.write(future.result())


def download(package: Path, name: str) -> None:
    total, expected = ARCHIVES[name]
    require(not package.is_symlink(), "OPENCODE_INSTALL", 503)
    package.touch(mode=0o600, exist_ok=True)
    if package.stat().st_size > total:
        package.write_bytes(b"")
    # Only the public release download can be resumed automatically. Preserve
    # progress across transient network failures and manual retries.
    failures = 0
    for _ in range(12):
        start = package.stat().st_size
        if start == total:
            break
        try:
            transfer(package, name, total, start)
        except httpx.TransportError:
            pass
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in (408, 500, 502, 503, 504):
                raise
        if package.stat().st_size > start:
            failures = 0
        else:
            failures += 1
            require(failures < 3, "OPENCODE_INSTALL", 503)
            time.sleep(failures)
    require(package.stat().st_size == total, "OPENCODE_INSTALL", 503)
    with package.open("rb") as archive:
        digest = hashlib.file_digest(archive, "sha256").hexdigest()
    if digest != expected:
        package.unlink()
        raise Fault("OPENCODE_INSTALL", 503)


def install(root: Path) -> Path:
    name = archive_name()
    require(name in ARCHIVES, "OPENCODE_INSTALL", 503)
    dest = root / "bin" / EXE
    dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    package = dest.parent / f"{RELEASE}-{name}.part"
    download(package, name)
    with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
        binary = Path(temp) / EXE
        if name.endswith(".zip"):
            with (
                zipfile.ZipFile(package) as z,
                z.open(EXE) as src,
                binary.open("wb") as out,
            ):
                shutil.copyfileobj(src, out)
        else:
            with tarfile.open(package, "r:gz") as t, binary.open("wb") as out:
                item = next(m for m in t if m.isfile() and m.name.lstrip("./") == EXE)
                extracted = t.extractfile(item)
                if extracted is None:
                    raise Fault("OPENCODE_INSTALL", 503)
                with extracted as src:
                    shutil.copyfileobj(src, out)
        binary.chmod(0o700)
        binary.replace(dest)
    package.unlink(missing_ok=True)
    return dest
