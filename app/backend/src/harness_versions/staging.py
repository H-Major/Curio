"""Stage a whole approved combination. Leave active paths untouched until commit."""

import errno
import shutil
import tarfile
import zipfile
from contextlib import ExitStack, asynccontextmanager
from pathlib import Path
from uuid import uuid4

import httpx

from codex_programs import artifacts as codex
from db import Fault, file_io, require
from opencode import installer as opencode
from private_files import write_private

from . import download, files, layout, storage
from . import metadata as md
from .catalog import Catalog
from .models import File, Installation, Source


def failure_code(exc: Exception):
    if isinstance(exc, Fault):
        return exc.code
    if isinstance(exc, PermissionError):
        return "INSTALL_PERMISSION"
    if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
        return "INSTALL_SPACE"
    if isinstance(exc, TimeoutError):
        return "PROGRAM_TIMEOUT"
    if isinstance(exc, httpx.HTTPError):
        return "INSTALL_NETWORK"
    return "INSTALL_FAILED"


def extract_google(stream, folder: Path, item: files.Artifact):
    """Google ships one executable. Never let the archive choose its path."""
    require(
        (
            item.package.origin == "google"
            or (item.package.origin == "github" and item.platform == "linux-x64")
        )
        and layout.profile(item.target) == "google_cli",
        "INSTALL_INTEGRITY",
        503,
    )
    folder.mkdir(mode=0o700, parents=True)
    target = storage.executable(folder, item.target)
    stream.seek(0)
    if item.platform.startswith("windows-"):
        with target.open("xb") as dest:
            shutil.copyfileobj(stream, dest)
    else:
        with tarfile.open(fileobj=stream, mode="r:gz") as archive:
            part = archive.next()
            if (
                not part
                or not part.isfile()
                or part.name != "antigravity"
                or part.sparse
                or not 0 < part.size <= 768 * 1024**2
            ):
                raise Fault("INSTALL_INTEGRITY", 503)
            source = archive.extractfile(part)
            if not source:
                raise Fault("INSTALL_INTEGRITY", 503)
            with source, target.open("xb") as dest:
                shutil.copyfileobj(source, dest)
            require(
                archive.next() is None and target.stat().st_size == part.size,
                "INSTALL_INTEGRITY",
                503,
            )
    target.chmod(0o500)


def unpack(stream, folder, item: files.Artifact):
    digest = extract_entry(stream, folder, item)
    require(digest == item.package.entry, "INSTALL_INTEGRITY", 503)


def extract_entry(stream, folder, item: files.Artifact):
    try:
        profile = layout.profile(item.target)
        if profile == "wheel":
            from .wheel import extract

            extract(stream, folder, item)
        elif profile == "google_cli":
            extract_google(stream, folder, item)
        elif profile == "github_cli":
            opencode.extract(stream, folder, item)
        else:
            codex.extract(stream, folder)
        path = storage.executable(folder, item.target)
        return files.entry_digest(path)
    except (
        tarfile.TarError,
        zipfile.BadZipFile,
        EOFError,
        ValueError,
        FileExistsError,
        FileNotFoundError,
    ):
        raise Fault("INSTALL_INTEGRITY", 503) from None


def packages(root: Path, release: md.Release, component: md.Component, source: Source):
    primary = release.components()[component]
    options = [files.Artifact(component, primary, release.platform)]
    if release.alternate and layout.profile(component) == "github_cli":
        options.append(files.Artifact(component, release.alternate, release.platform))
    # Complete and resumable archives first. Otherwise honor the preferred line.
    options.sort(
        key=lambda a: (
            files.cached_bytes(root, a) == a.size,
            files.cached_bytes(root, a) > 0,
            source == "domestic_first" and a.package.mirror,
        ),
        reverse=True,
    )
    return options


async def receive(
    root: Path,
    item: files.Artifact,
    other: list[files.Artifact],
    client,
    stack,
    source,
    progress,
    base,
):
    transient = False
    for index, artifact in enumerate([item, *other]):
        if index:
            progress.detail = "repacking"
            progress.total += artifact.size - item.size
            progress.downloaded = base
        stream = stack.enter_context(files.open_cache(root, artifact))
        try:
            await download.download(client, artifact, stream, source, progress, base)
            return artifact, stream
        except Fault as exc:
            if exc.code not in {"INSTALL_MISSING", "INSTALL_NETWORK"}:
                raise
            transient |= exc.code == "INSTALL_NETWORK"
    # A missing secondary archive cannot turn an earlier timeout into a delisting.
    raise Fault("INSTALL_NETWORK" if transient else "INSTALL_MISSING", 503)


@asynccontextmanager
async def staged(
    root: Path,
    catalog: Catalog,
    release: md.Release,
    components: list[md.Component],
    source: Source,
    progress: Installation,
    *,
    retained=None,
):
    files.private_dir(root)
    files.private_dir(root / "releases")
    revision = catalog.revision
    catalog.ensure(revision)
    assert catalog.record
    require(release in catalog.match(release.harness), "VERSION_CHANGED")
    receipt = catalog.record.envelope.model_dump()
    groups = [packages(root, release, c, source) for c in components]
    progress.total = sum(g[0].size for g in groups)
    cached = [files.cached_bytes(root, g[0]) for g in groups]
    base = sum(cached)
    folders: list[Path] = []
    selected: dict[md.Component, File] = {}
    try:
        with ExitStack() as stack:
            streams = []
            async with httpx.AsyncClient(
                trust_env=False, timeout=httpx.Timeout(15, connect=6)
            ) as client:
                for group, count in zip(groups, cached, strict=True):
                    base -= count
                    item, stream = await receive(
                        root, group[0], group[1:], client, stack, source, progress, base
                    )
                    streams.append((item, stream))
                    base += item.size
            progress.cancellable = False
            progress.stage = "installing"
            progress.detail = None
            catalog.ensure(revision)
            for item, stream in streams:
                folder = root / "releases" / uuid4().hex
                folders.append(folder)
                await file_io(unpack, stream, folder, item)
                write_private(folder / "receipt.json", receipt)
                selected[item.target] = storage.stored(
                    folder.name, release, release.components()[item.target]
                )
        progress.stage = "checking"
        catalog.ensure(revision)
        yield selected
    except BaseException:
        if retained and retained():
            raise
        for folder in folders:
            shutil.rmtree(folder, ignore_errors=True)
        raise
