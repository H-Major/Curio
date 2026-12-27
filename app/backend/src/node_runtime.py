"""Node bootstrap shared by setup and the launcher. Standard library only."""

import hashlib
import os
import platform
import shutil
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from uuid import uuid4

VERSION = "22.22.2"
LINUX_X64 = "81925c0995b5c1427b5d538e6a90ca2fdc4daffb786b09af749beaf7369d4e90"
WINDOWS_X64 = "ae1a50511be58e987483fdbc12125407443926d2d394669ade2352776e920dd3"
DARWIN_ARM64 = "5c899797c4eb8f1db5563eea56538342ddb3e9276ee1b04a5a1f0f1023d2b011"
DARWIN_X64 = "c2e43022d8903698377cc7ae8bb71db2d227990d089cad2237f60a0f60756ff8"
ARCHIVES = {
    "linux-x64": "978978a635eef872fa68beae09f0aad0bbbae6757e444da80b570964a97e62a3",
    "linux-arm64": "b2f3a96f31486bfc365192ad65ced14833ad2a3c2e1bcefec4846902f264fa28",
    "darwin-arm64": "db4b275b83736df67533529a18cc55de2549a8329ace6c7bcc68f8d22d3c9000",
    "darwin-x64": "12a6abb9c2902cf48a21120da13f87fde1ed1b71a13330712949e8db818708ba",
    "win-x64": "7c93e9d92bf68c07182b471aa187e35ee6cd08ef0f24ab060dfff605fcc1c57c",
    "win-arm64": "380d375cf650c5a7f2ef3ce29ac6ea9a1c9d2ec8ea8e8391e1a34fd543886ab3",
}
ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / ".local" / {"win32": "windows", "darwin": "macos"}.get(sys.platform, "")
NODE = Path("node.exe" if os.name == "nt" else "bin/node")
NPM = Path("npm.cmd" if os.name == "nt" else "bin/npm")


def _member_digest(stream):
    result = hashlib.sha256()
    while block := stream.read(1024 * 1024):
        result.update(block)
    return result.hexdigest()


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def download(url, target, expected):
    # No proxy credentials, npm configuration, postinstall scripts or global installs.
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with client.open(url, timeout=25) as stream, target.open("wb") as out:
        if not stream.geturl().startswith("https://"):
            raise OSError("invalid Node source")
        while chunk := stream.read(1024 * 1024):
            if out.tell() + len(chunk) > 128 * 1024**2:
                raise OSError("oversized Node package")
            out.write(chunk)
    if digest(target) != expected:
        raise OSError("invalid Node package")


def _internal(path: Path) -> Path:
    """Bootstrap uses only the stdlib. Appending archive members can exceed MAX_PATH."""
    if os.name == "nt" and path.is_absolute() and len(path.drive) == 2:
        return Path("\\\\?\\" + str(path))
    return path


def ensure(*, cn=False):
    arch = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64"}.get(
        platform.machine().lower()
    )
    system = "win" if os.name == "nt" else sys.platform
    target = f"{system}-{arch}"
    if target not in ARCHIVES:
        raise OSError("unsupported Node platform")
    folder = TOOLS / "node"
    binary = folder / NODE
    archive = ARCHIVES[target]
    cache = _internal(TOOLS / (archive + ".archive"))
    TOOLS.mkdir(mode=0o700, parents=True, exist_ok=True)
    if any(
        p.is_symlink() or p.is_junction()
        for p in (TOOLS, folder, binary.parent, binary, cache)
    ):
        raise OSError("invalid Node path")
    if target == "linux-x64":
        if (
            binary.is_file()
            and os.access(binary, os.X_OK)
            and digest(binary) == LINUX_X64
            and ((folder / NPM).is_file() or shutil.which("npm"))
        ):
            return binary
        # Use an exact local executable without borrowing its global npm tree.
        for directory in os.get_exec_path():
            source = Path(directory) / "node"
            if (
                not source.is_absolute()
                or not source.is_file()
                or not shutil.which("npm")
            ):
                continue
            if digest(source) == LINUX_X64:
                binary.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory(dir=TOOLS) as work:
                    stage = Path(work) / "node"
                    shutil.copyfile(source, stage)
                    if digest(stage) != LINUX_X64:
                        raise OSError("Node changed")
                    stage.chmod(0o755)
                    stage.replace(binary)
                return binary
    name = f"node-v{VERSION}-{target}"
    suffix = ".zip" if system == "win" else ".tar.gz"
    with tempfile.TemporaryDirectory(dir=_internal(TOOLS)) as work:
        tmp = Path(work)
        if not cache.is_file() or digest(cache) != archive:
            sources = ["https://nodejs.org/dist"]
            if cn or os.getenv("CURIO_CN_MIRROR") == "1":
                sources.insert(0, "https://registry.npmmirror.com/-/binary/node")
            for origin in sources:
                try:
                    download(
                        f"{origin}/v{VERSION}/{name}{suffix}", tmp / "download", archive
                    )
                    (tmp / "download").replace(cache)
                    break
                except OSError:
                    if origin == sources[-1]:
                        raise
        member = f"{name}/{NODE.as_posix()}"
        if system == "win":
            with zipfile.ZipFile(cache) as z:
                with z.open(member) as stream:
                    expected = _member_digest(stream)
                if target == "win-x64" and expected != WINDOWS_X64:
                    raise OSError("unexpected Node executable")
                if (
                    binary.is_file()
                    and (folder / NPM).is_file()
                    and digest(binary) == expected
                ):
                    return binary
                z.extractall(tmp)
        else:
            with tarfile.open(cache) as t:
                binary_stream = t.extractfile(member)
                if binary_stream is None:
                    raise OSError("Node entry missing")
                with binary_stream as stream:
                    expected = _member_digest(stream)
                pin = {"darwin-arm64": DARWIN_ARM64, "darwin-x64": DARWIN_X64}.get(
                    target
                )
                if pin and expected != pin:
                    raise OSError("unexpected Node executable")
                if (
                    binary.is_file()
                    and os.access(binary, os.X_OK)
                    and (folder / NPM).is_file()
                    and digest(binary) == expected
                ):
                    return binary
                t.extractall(tmp, filter="data")
        if digest(tmp / name / NODE) != expected or (
            target == "linux-x64" and expected != LINUX_X64
        ):
            raise OSError("unexpected Node executable")
        old = _internal(TOOLS / ("node-old-" + uuid4().hex))
        if folder.exists():
            folder.rename(old)
        try:
            (tmp / name).rename(folder)
        except BaseException:
            if old.exists() and not folder.exists():
                old.rename(folder)
            raise
        if old.exists():
            shutil.rmtree(old, ignore_errors=True)
    return binary


if __name__ == "__main__":
    ensure(cn="--cn" in sys.argv)
